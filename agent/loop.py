"""The computer-use loop: look -> mark -> ask VisionPsy2 -> plan -> act -> look.

STOP from VisionPsy2 always wins. A click that may already have happened is
never retried. Every step leaves screenshots and raw answers in the run folder.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from PIL import Image

from core import config
from core.actions import Executor, type_text
from core.errors import CapriError, Code
from core.logging_utils import RunLogger
from core.marks import Box
from core.perception import Perceiver
from core.planner import PlannerState, Target, enforce_stop
from core.safety import sensitive_reason
from core.screen import Capture, changed_percent

log = logging.getLogger("capri.agent")

CLICK_ACTIONS = ("click", "double_click", "right_click")
MIN_CHANGED_PERCENT = 0.05
MAX_LOCAL_CHANGE_PERCENT = 25.0
MAX_PRECLICK_DRIFT_PERCENT = 0.5
OPEN_WAIT_STEPS_S = (0.3, 0.4, 0.6, 0.8, 1.0, 1.5, 2.0, 2.0, 2.0, 2.0)  # check often early; slow apps still get ~12 s
ENTER_WAIT_STEPS_S = (0.3, 0.5, 0.7, 1.0, 1.5)                       # after Enter: a page or result usually loads
OPEN_CHANGED_PERCENT = 1.5   # a new window or menu, not just a highlighted icon
OPEN_SETTLE_S = 0.5
FOCUS_SETTLE_S = 0.3         # after clicking a box, before typing into it
TASKBAR_FRACTION = 0.065     # bottom strip of the screen: taskbar or Dock, where one click opens an app
CLICK_VERBS = {"click": "Click", "double_click": "Open", "right_click": "Right-click"}


@dataclass(frozen=True)
class Approval:
    """One action waiting for the user's OK."""
    action: str                  # click, double_click, right_click, type, open_url, open_app, window, key, scroll
    summary: str                 # one line for the pop-up; secrets are already hidden
    box: Box | None = None       # highlighted on screen when given
    shot: Capture | None = None
    sensitive: str = ""          # why it always needs approval, even with full control ("" = it doesn't)


Approver = Callable[[Approval], bool]


@dataclass(frozen=True)
class Typing:
    """Text to type after clicking the box the loop finds."""
    text: str
    enter: bool = False
    secret: bool = False

    def summary(self) -> str:
        what = f"the password ({len(self.text)} characters)" if self.secret else f"“{_short(self.text)}”"
        return f"type {what}" + (" and press Enter" if self.enter else "")


def _short(text: str, size: int = 40) -> str:
    return text if len(text) <= size else text[: size - 1] + "…"


@dataclass
class AgentConfig:
    max_steps: int = config.AGENT_MAX_STEPS
    timeout_s: float = config.AGENT_RUN_TIMEOUT_S


@dataclass
class AgentRun:
    goal: str
    perceiver: Perceiver
    planner: object
    executor: Executor
    logger: RunLogger
    capture_screen: Callable[[], Capture]
    approve: Approver | None = None
    settings: AgentConfig = field(default_factory=AgentConfig)
    should_stop: Callable[[], bool] = lambda: False
    typing: Typing | None = None                        # type into the box after clicking it
    sensitive: str = ""                                 # the request itself always needs approval
    focus_check: Callable[[], str | None] | None = None  # before typing: a reason not to, e.g. focus left the app

    def run(self) -> dict:
        try:
            return self._run()
        except CapriError as error:
            status = "interrupted" if error.code == Code.INTERRUPTED else "error"
            log.warning("run ended: %s", error)
            return self.logger.finish(status, error.user_message, seconds=self._seconds())
        except Exception as error:
            log.exception("agent crashed")
            return self.logger.finish("error", f"agent crashed: {error!r}; nothing further was clicked", seconds=self._seconds())

    _first_shot: float | None = None
    _last_action: float | None = None

    def _seconds(self) -> float | None:
        if self._first_shot is None:
            return None
        end = self._last_action or time.monotonic()
        return round(end - self._first_shot, 2)

    def _look(self, step: int) -> Capture:
        shot = self.capture_screen()
        if self._first_shot is None:
            self._first_shot = time.monotonic()
        name = self.logger.image(f"step_{step:02d}_raw.png", shot.image)
        self.logger.event("look", step=step, screenshot=name, size=shot.image.size, monitor=shot.monitor.__dict__)
        return shot

    def _wait_for_open(self, step: int, before: Image.Image, pauses: tuple[float, ...] = OPEN_WAIT_STEPS_S,
                       threshold: float = OPEN_CHANGED_PERCENT) -> None:
        """Give an app, menu or page time to appear before checking whether the action worked."""
        waited = 0.0
        for pause in pauses:
            if self.should_stop():
                return
            time.sleep(pause)
            waited += pause
            changed = changed_percent(before, self.capture_screen().image)
            if changed is not None and changed >= threshold:
                time.sleep(OPEN_SETTLE_S)
                self.logger.event("wait_for_open", step=step, seconds=round(waited + OPEN_SETTLE_S, 1),
                                  changed_percent=changed)
                return
        self.logger.event("wait_for_open", step=step, seconds=round(waited, 1), changed_percent=None,
                          note="nothing new appeared")

    def _approval(self, action: str, target: Target, box: Box, shot: Capture) -> Approval:
        what = f"“{target.label}”" + (f" for {target.context}" if target.context else "")
        sensitive = self.sensitive or sensitive_reason(target.label, target.context)
        if self.typing is not None:
            return Approval("type", f"Click the highlighted box and {self.typing.summary()}", box, shot,
                            sensitive or ("a sign-in or password step" if self.typing.secret else ""))
        return Approval(action, f"{CLICK_VERBS.get(action, action)} {what}", box, shot, sensitive)

    def _type_after_click(self, step: int) -> dict | None:
        """Type into the box just clicked. Returns a finished outcome if it must stop instead."""
        assert self.typing is not None
        time.sleep(FOCUS_SETTLE_S)
        problem = self.focus_check() if self.focus_check else None
        if problem:
            self._last_action = time.monotonic()
            return self.logger.finish("stop", problem, steps=step, typed=False, say=problem, seconds=self._seconds())
        type_text(self.executor, self.typing.text, self.should_stop)
        if self.typing.enter:
            self.executor.perform("key", None, None, None, text="enter")
        self._last_action = time.monotonic()
        self.logger.event("type", step=step, characters=len(self.typing.text), enter=self.typing.enter,
                          secret=self.typing.secret)  # the text itself is never logged
        return None

    def _typed_report(self, step: int, before: Image.Image, shot: Capture, box: Box) -> dict:
        assert self.typing is not None
        changed = changed_percent(before, shot.image)
        if self.typing.enter:
            confirmed = changed is not None and changed >= MIN_CHANGED_PERCENT
            how = "the screen changed after Enter"
        elif self.typing.secret:
            confirmed, how = True, "typed while the app kept focus (hidden text is not read back)"
        else:
            confirmed = self.perceiver.typed_confirmed(shot.image, box, self.typing.text, step) is True
            how = "VisionPsy2 read the text in the box"
        report = {"decision": "after_action", "typed": True, "screen_changed_percent": changed,
                  "effect_confirmed": confirmed, "checked_by": how}
        self.logger.event("after_action", step=step, **report)
        return report

    def _run(self) -> dict:
        candidates = self.planner.goal_candidates(self.goal)
        if not candidates:
            self.logger.event("goal", goal=self.goal, label="", context="", action="", planner=getattr(self.planner, "name", "?"))
            return self.logger.finish("stop", "could not tell what to click from the goal", seconds=0)
        target = candidates[0]
        self.logger.event("goal", goal=self.goal, label=target.label, context=target.context, action=target.action,
                          planner=getattr(self.planner, "name", "?"),
                          alternatives=[{"label": c.label, "context": c.context, "action": c.action} for c in candidates[1:]])
        state = PlannerState(goal=self.goal, target=target)
        started = time.monotonic()
        acted_box: Box | None = None
        before: Image.Image | None = None
        for step in range(1, self.settings.max_steps + 1):
            if self.should_stop():
                raise CapriError(Code.INTERRUPTED, "stop requested")
            if time.monotonic() - started > self.settings.timeout_s:
                self._last_action = time.monotonic()
                return self.logger.finish("timeout", f"time cap of {self.settings.timeout_s:.0f}s reached", seconds=self._seconds())
            shot = self._look(step)
            if acted_box is None:
                decision = self.perceiver.locate(shot.image, target, step, alternatives=candidates[1:])
                if decision.target is not None and decision.target != target:
                    target = decision.target
                    state.target = target
                state.vision = decision.report()
                chosen_box = decision.box
            elif self.typing is not None:
                state.vision = self._typed_report(step, before, shot, acted_box)
                chosen_box = None
            elif target.action in ("double_click", "right_click"):
                # Opening an item or a context menu is expected to change a large part of the screen.
                changed = changed_percent(before, shot.image)
                screen_changed = changed is not None and changed >= MIN_CHANGED_PERCENT
                effect = self.perceiver.opened_confirmed(shot.image, target, step) if screen_changed else None
                state.vision = {"decision": "after_action", "screen_changed_percent": changed,
                                "screen_changed": screen_changed, "visionpsy2_says_it_worked": effect,
                                "effect_confirmed": effect is True}
                self.logger.event("after_action", step=step, **state.vision)
                chosen_box = None
            else:
                changed = changed_percent(before, shot.image)
                local_change = changed is not None and MIN_CHANGED_PERCENT <= changed <= MAX_LOCAL_CHANGE_PERCENT
                effect = self.perceiver.effect_confirmed(shot.image, acted_box, target, step) if local_change else None
                same_item = (self.perceiver.shows_context(shot.image, acted_box, target.context, step)
                             if local_change and target.context else local_change)
                state.vision = {"decision": "after_action", "screen_changed_percent": changed,
                                "change_is_local": local_change, "same_item_still_shown": same_item,
                                "visionpsy2_says_it_worked": effect,
                                "effect_confirmed": effect is True and same_item is True}
                self.logger.event("after_action", step=step, **state.vision)
                chosen_box = None
            planned = enforce_stop(state.vision, self.planner.next_action(state))
            self.logger.event("plan", step=step, action=planned.action, target=planned.target, text=planned.text,
                              reason=planned.reason, source=planned.source)
            typed = {"typed": True} if self.typing is not None and acted_box is not None else {}
            if planned.action == "stop":
                self._last_action = time.monotonic()
                return self.logger.finish("stop", planned.reason, vision=state.vision, steps=step, label=target.label,
                                          seconds=self._seconds(), **typed)
            if planned.action == "done":
                return self.logger.finish("done", planned.reason, steps=step, seconds=self._seconds(), label=target.label,
                                          action=target.action, **typed)
            if planned.action in CLICK_ACTIONS:
                if acted_box is not None or chosen_box is None:
                    self._last_action = time.monotonic()
                    return self.logger.finish("stop", "refused a second click (repeat protection)", steps=step, seconds=self._seconds())
                if self.approve is not None and not self.approve(self._approval(planned.action, target, chosen_box, shot)):
                    self._last_action = time.monotonic()
                    return self.logger.finish("stop", "the user did not approve the action", steps=step, declined=True,
                                              seconds=self._seconds())
                fresh = self.capture_screen()
                drift = changed_percent(shot.image, fresh.image)
                if drift is None or drift > MAX_PRECLICK_DRIFT_PERCENT:
                    name = self.logger.image(f"step_{step:02d}_preclick.png", fresh.image)
                    self.logger.event("stale_screen", step=step, changed_percent=drift, screenshot=name,
                                      note="screen changed while VisionPsy2 was deciding; not clicking, looking again")
                    state.history.append({"step": step, "action": "skipped_click_stale_screen"})
                    continue
                px, py = chosen_box.center
                action = planned.action
                if action == "double_click" and py >= shot.image.height * (1 - TASKBAR_FRACTION):
                    action = "click"  # taskbar / Dock items open with one click; two would open the app twice
                point = self.executor.perform(action, fresh, px, py)
                self._last_action = time.monotonic()
                self.logger.event("act", step=step, action=action, mark=planned.target, pixel=[px, py],
                                  screen=None if point is None else [point.x, point.y], executor=self.executor.name)
                state.history.append({"step": step, "action": planned.action, "mark": planned.target})
                acted_box, before = chosen_box, shot.image
                if self.typing is not None:
                    stopped = self._type_after_click(step)
                    if stopped is not None:
                        return stopped
                    if self.typing.enter:
                        self._wait_for_open(step, shot.image, ENTER_WAIT_STEPS_S, MIN_CHANGED_PERCENT)
                elif target.action in ("double_click", "right_click"):
                    self._wait_for_open(step, shot.image)
                continue
            self._last_action = time.monotonic()
            return self.logger.finish("stop", f"action '{planned.action}' is not supported in this loop", steps=step, seconds=self._seconds())
        return self.logger.finish("stop", f"step cap of {self.settings.max_steps} reached", seconds=self._seconds())
