"""Build and run one agent task. Shared by the benchmark, replay and live mode."""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from agent.loop import AgentConfig, AgentRun, Approver, Typing
from core import assets, model_server
from core.actions import Executor
from core.logging_utils import RunLogger
from core.perception import Perceiver
from core.planner import LlmPlanner, RuleBasedPlanner
from core.screen import Capture, capture
from core.vision_client import VisionClient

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
    typing: Typing | None = None,
    sensitive: str = "",
    focus_check: Callable[[], str | None] | None = None,
) -> dict:
    logger = RunLogger(folder, save_images=save_images)
    if models.planner_note:
        logger.event("note", message=models.planner_note)
    if not models.vision.is_alive():
        models.vision.restart_once_after_crash()
    agent = AgentRun(
        goal=goal,
        perceiver=Perceiver(VisionClient(), logger),
        planner=models.make_planner(),
        executor=executor,
        logger=logger,
        capture_screen=capture_screen,
        approve=approve,
        should_stop=should_stop,
        settings=settings or AgentConfig(),
        typing=typing,
        sensitive=sensitive,
        focus_check=focus_check,
    )
    outcome = agent.run()
    fallbacks = getattr(agent.planner, "fallbacks_used", [])
    if fallbacks:
        outcome["planner_fallbacks"] = fallbacks
    return outcome
