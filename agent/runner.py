"""Build and run one agent task. Shared by the benchmark, replay and live mode."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from agent.loop import AgentConfig, AgentRun, Approver
from core import assets, model_server, vision_client
from core.actions import Executor
from core.logging_utils import RunLogger
from core.perception import Perceiver
from core.planner import LlmPlanner, RuleBasedPlanner
from core.screen import Capture, capture
from core.vision_client import Cancel, VisionClient

log = logging.getLogger("capri.runner")


class Models:
    """Starts (or reuses) the VisionPsy2 server. The planner server starts only the first time a goal needs it."""

    def __init__(self, gpu: bool = False, use_planner: bool = True):
        self.vision = model_server.ManagedServer(model_server.vision_spec(gpu))
        self.planner: model_server.ManagedServer | None = None
        self.planner_note = ""
        if use_planner and assets.PLANNER_MODEL.path.is_file():
            self.planner = model_server.ManagedServer(model_server.planner_spec(gpu))
        elif use_planner:
            self.planner_note = "planner model not downloaded; using the rule-based planner"

    def start(self) -> None:
        self.vision.ensure_running()

    def ensure_planner(self) -> bool:
        if self.planner is None:
            return False
        try:
            self.planner.ensure_running()
            return True
        except Exception as error:
            log.warning("planner server unavailable (%s); using the rule-based planner", error)
            self.planner_note = f"planner server failed to start ({error}); using the rule-based planner"
            self.planner = None
            return False

    def make_planner(self):
        return LlmPlanner(ensure_server=self.ensure_planner) if self.planner is not None else RuleBasedPlanner()

    def restart_vision(self) -> None:
        """Drop a screenshot the server is still reading by restarting it (about 2 s) instead of waiting for the read
        (up to 20 s). Requests sent meanwhile wait for the restart. Only for a server Capri started itself."""
        if not self.vision.started_by_us:
            return
        vision_client.hold_requests()

        def restart() -> None:
            try:
                self.vision.stop()
                self.vision.ensure_running()
            except Exception as error:  # noqa: BLE001 (the next request reports the problem)
                log.warning("vision server restart failed: %s", error)
            finally:
                vision_client.release_requests()

        threading.Thread(target=restart, name="vision-restart", daemon=True).start()

    def stop(self) -> None:
        if self.planner is not None:
            self.planner.stop()
        self.vision.stop()


def run_goal(
    goal: str,
    folder: Path,
    models: Models,
    executor: Executor,
    capture_screen: Callable[[], Capture] = capture,
    approve: Approver | None = None,
    should_stop: Callable[[], bool] = lambda: False,
    save_images: bool = True,
    settings: AgentConfig | None = None,
    sensitive: str = "",
    cancel: Cancel | None = None,
) -> dict:
    logger = RunLogger(folder, save_images=save_images)
    if models.planner_note:
        logger.event("note", message=models.planner_note)
    if not models.vision.is_alive():
        models.vision.restart_once_after_crash()
    agent = AgentRun(
        goal=goal,
        perceiver=Perceiver(VisionClient(cancel=cancel), logger),
        planner=models.make_planner(),
        executor=executor,
        logger=logger,
        capture_screen=capture_screen,
        approve=approve,
        should_stop=should_stop,
        settings=settings or AgentConfig(),
        sensitive=sensitive,
    )
    outcome = agent.run()
    fallbacks = getattr(agent.planner, "fallbacks_used", [])
    if fallbacks:
        outcome["planner_fallbacks"] = fallbacks
    return outcome
