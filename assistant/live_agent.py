"""The agent: Capri acts on the user's screen, behind safety rules.

Each step waits for Enter (approve) or Esc; no answer means cancel. Full control skips that, except for sign-ins,
passwords, payments, sending, deleting and installing. Esc, the stop hotkey or Stop end a run at once.
STOP from VisionPsy2 always wins. Logs go to runs/live/.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from PySide6.QtCore import QMetaObject, QObject, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from agent.direct import Desk, run_direct
from agent.loop import AgentConfig, Approval
from agent.runner import run_goal
from assistant import theme
from core import config
from core.actions import RealExecutor
from core.errors import CapriError, Code
from core.intent import Assessment, Step, assess, assess_steps
from core.launcher import Launcher
from core.logging_utils import RunLogger
from core.marks import Box
from core.planner import LlmPlanner
from core.screen import Capture, capture
from core.vision_client import Cancel
from core.windows import WindowError, WindowInfo, Windows

log = logging.getLogger("capri.live")

LIVE_MAX_STEPS = 6
LIVE_TIMEOUT_S = 300
STEP_PAUSE_S = 0.4
MAX_LABEL_IN_MESSAGE = 40


class Highlight(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

    def show_box(self, box: Box, shot: Capture) -> None:
        screen = QGuiApplication.screenAt(QGuiApplication.primaryScreen().geometry().center())
        for candidate in QGuiApplication.screens():
            geo = candidate.geometry()
            ratio = candidate.devicePixelRatio()
            if abs(geo.x() * ratio - shot.monitor.left) < 2 and abs(geo.y() * ratio - shot.monitor.top) < 2:
                screen = candidate
        ratio = screen.devicePixelRatio() if screen else 1.0
        x = (shot.monitor.left + box.x * shot.scale_x) / ratio
        y = (shot.monitor.top + box.y * shot.scale_y) / ratio
        w, h = box.w * shot.scale_x / ratio, box.h * shot.scale_y / ratio
        self.setGeometry(int(x) - 8, int(y) - 8, int(w) + 16, int(h) + 16)
        self.show()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(theme.MINT), 4))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 8, 8)


class OutOfTheWay:
    """Hides Capri's pop-up and outline before each click, key press or scroll, so a click can't land on Capri
    (it grows over the middle of the screen while asking) and keys reach the app being worked on."""

    def __init__(self, inner, hide, show):
        self.inner, self.hide, self.show = inner, hide, show
        self.name = getattr(inner, "name", "real")

    def perform(self, kind, capture, px, py, text=""):
        self.hide()
        try:
            return self.inner.perform(kind, capture, px, py, text)
        finally:
            self.show()


class UiBridge(QObject):
    # each signal carries the AgentThread that sent it, so a stopped run can't change the pop-up
    hide_ui = Signal(object)
    show_ui = Signal(object)
    ask_approval = Signal(object, object)
    progress = Signal(object, str)
    finished = Signal(object, dict)


def plan_heading(steps: list[Step], full_control: bool) -> str:
    if len(steps) == 1:
        text = f"**Agent:** {steps[0].describe()}"
    else:
        text = f"**Agent:** {len(steps)} steps\n\n" + "\n".join(f"{i}. {s.describe()}" for i, s in enumerate(steps, 1))
    if full_control:
        text += "\n\nFull control is on: I'll only stop to ask before sign-ins, payments, sending or deleting."
    return text


class AgentThread(QThread):
    def __init__(self, live: "LiveAgent", steps: list[Step] | None, goal: str = ""):
        super().__init__()
        self.live = live
        self.steps = steps   # None: ask the planner model to split `goal` into steps first
        self.goal = goal
        self.stop_flag = threading.Event()
        self.cancel = Cancel()  # drops this run's VisionPsy2 requests

    def stop(self) -> bool:
        """True if VisionPsy2 was still reading a screenshot for this run."""
        self.stop_flag.set()
        return self.cancel.cancel()

    def capture(self) -> Capture:
        return self.live.capture_without_ui(self)

    def approve(self, request: Approval) -> bool:
        return self.live.approve(request, self)

    def run(self) -> None:
        try:
            outcome = self._run()
        except CapriError as error:
            outcome = {"status": "interrupted" if error.code == Code.INTERRUPTED else "error", "reason": str(error)}
        except Exception as error:  # noqa: BLE001 (reported in the pop-up, never raised into Qt)
            log.exception("agent run failed")
            outcome = {"status": "error", "reason": str(error)}
        self.live.bridge.finished.emit(self, outcome)

    def _run(self) -> dict:
        live = self.live
        if not live.assistant.starter.is_ready.wait(600):
            return {"status": "error", "reason": "the model did not finish loading"}
        try:
            executor = OutOfTheWay(RealExecutor(), lambda: live.hide_for_action(self),
                                   lambda: live.bridge.show_ui.emit(self))
        except Exception as error:
            return {"status": "error", "reason": f"cannot control the mouse: {error}"}
        steps = self.steps
        if steps is None:
            steps, reply = live.plan(self.goal)
            if steps is None:
                return {"status": "unsupported", "text": reply} if reply else {"status": "answer_instead"}
            live.bridge.progress.emit(self, plan_heading(steps, live.full_control()) + "\n\nWorking…")
        desk = Desk(launcher=live.launcher, windows=live.windows, executor=executor,
                    capture_screen=self.capture, approve=self.approve,
                    should_stop=self.stop_flag.is_set, work_window=live.work_window)
        run_folder = time.strftime("%Y%m%d-%H%M%S")
        total = len(steps)
        outcome: dict = {}
        says: list[str] = []
        index, step = 0, steps[0]
        for index, step in enumerate(steps, start=1):
            if self.stop_flag.is_set():
                outcome = {"status": "interrupted"}
                break
            if index > 1:
                time.sleep(STEP_PAUSE_S)  # let a menu or window finish appearing before the next step
                live.bridge.progress.emit(self, f"**Agent:** step {index} of {total}: {step.describe()}\n\nWorking…")
            folder = config.RUNS_DIR / "live" / (run_folder if total == 1 else f"{run_folder}-step{index}")
            outcome = self._run_step(step, folder, executor, desk)
            outcome["folder"] = str(folder)
            live.record_window()
            if outcome.get("status") != "done":
                break
            says.append(done_sentence(outcome))
        outcome.update(step_index=index, step_total=total, step_goal=step.describe(), says=says)
        return outcome

    def _run_step(self, step: Step, folder: Path, executor, desk: Desk) -> dict:
        live = self.live
        save = bool(live.assistant.settings.get("agent_save_screenshots", True))
        on_screen = dict(capture_screen=self.capture, approve=self.approve, should_stop=self.stop_flag.is_set,
                         save_images=save, settings=AgentConfig(max_steps=LIVE_MAX_STEPS, timeout_s=LIVE_TIMEOUT_S),
                         sensitive=step.sensitive, cancel=self.cancel)
        if step.kind == "click":
            return run_goal(step.target, folder, live.assistant.models, executor, **on_screen)
        outcome = run_direct(step, desk, RunLogger(folder, save_images=save))
        if outcome.get("status") == "unresolved" and not self.stop_flag.is_set():  # not installed: look on screen
            name = step.names[0] if step.names else step.target
            live.bridge.progress.emit(self, f"**Agent:** {step.describe()}\n\nI couldn't find an app or desktop item "
                                      f"called “{name}”, so I'm looking for it on the screen. This can take a minute…")
            return run_goal(step.target, folder.with_name(folder.name + "-screen"), live.assistant.models, executor,
                            **on_screen)
        return outcome


class LiveAgent:
    def __init__(self, assistant):
        self.assistant = assistant
        self.popup = assistant.popup
        self.bridge = UiBridge()
        self.bridge.hide_ui.connect(self._hide_ui)
        self.bridge.show_ui.connect(self._show_ui)
        self.bridge.ask_approval.connect(self._show_approval)
        self.bridge.progress.connect(self._progress)
        self.bridge.finished.connect(self._finished)
        self.highlight = Highlight()
        self.thread: AgentThread | None = None
        self._retired: list[AgentThread] = []  # stopped runs still finishing; kept so Qt doesn't delete them
        self.launcher = Launcher()
        self.launcher.warm_up()
        self.windows = Windows()
        self.last_window: WindowInfo | None = None
        self._ui_hidden = threading.Event()
        self._backdrop = None  # latest UI-free screenshot, shown through the pop-up's liquid glass
        self._decision = threading.Event()
        self._approved = False
        self.awaiting = False

    def is_running(self) -> bool:
        thread = self.thread
        return thread is not None and thread.isRunning() and not thread.stop_flag.is_set()

    def full_control(self) -> bool:
        return self.assistant.settings.get("agent_confirm") == "full_control"

    def start(self, goal: str, assessment: Assessment | None = None) -> None:
        if self.is_running():
            return
        assessment = assessment or assess(goal)
        self.popup.clear_input()
        can_plan = assessment.needs_model and getattr(self.assistant.models, "planner", None) is not None
        if not assessment.supported and not can_plan:
            self.popup.show_message(assessment.text())
            return
        self.last_window = None
        self.popup.setAttribute(Qt.WA_ShowWithoutActivating, True)  # the app being worked on keeps the focus
        self.popup.set_agent_running(True)
        self.popup.set_thinking(True)
        if assessment.supported:
            self.popup.show_message(plan_heading(assessment.steps, self.full_control()) + "\n\nWorking…")
            self.thread = AgentThread(self, assessment.steps)
        else:
            self.popup.show_message("**Agent:** working out the steps…")
            self.thread = AgentThread(self, None, goal)
        self.thread.start()

    def plan(self, goal: str) -> tuple[list[Step] | None, str]:
        """Ask the planner model to split a request the rules couldn't read; check its steps with the rules.
        (None, "") means it isn't something to do on the computer, so Capri answers it instead."""
        models = self.assistant.models
        planner = LlmPlanner(ensure_server=models.ensure_planner)
        commands = planner.plan_steps(goal)
        if not commands:
            return None, ""  # no steps: answer it from the screen instead
        assessment = assess_steps(goal, commands, from_model=True)
        if not assessment.supported:
            return None, assessment.text()
        return assessment.steps, ""

    def stop(self) -> None:
        """Stop the run and make the pop-up ready for a new request straight away."""
        thread = self.thread
        if thread is None or thread.stop_flag.is_set() or not thread.isRunning():
            return
        busy = thread.stop()
        self._approved = False
        self._decision.set()
        if busy:
            self.assistant.models.restart_vision()
        self._retired.append(thread)
        thread.finished.connect(lambda t=thread: self._retired.remove(t) if t in self._retired else None)
        self._reset_ui("**Stopped by you.**")

    def handle_escape(self) -> None:
        if self.awaiting:
            self._approved = False
            self._decision.set()
        else:
            self.stop()

    def approve_current(self) -> bool:
        if not self.awaiting:
            return False
        self._approved = True
        self._decision.set()
        return True

    def hide_for_action(self, thread: AgentThread) -> None:
        if thread.stop_flag.is_set():
            raise CapriError(Code.INTERRUPTED, "stopped")
        self._ui_hidden.clear()
        self.bridge.hide_ui.emit(thread)
        self._ui_hidden.wait(3)
        if thread.stop_flag.is_set():
            raise CapriError(Code.INTERRUPTED, "stopped")

    def capture_without_ui(self, thread: AgentThread) -> Capture:
        if thread.stop_flag.is_set():
            raise CapriError(Code.INTERRUPTED, "stopped")
        self._ui_hidden.clear()
        self.bridge.hide_ui.emit(thread)
        self._ui_hidden.wait(3)
        try:
            if thread.stop_flag.is_set():
                raise CapriError(Code.INTERRUPTED, "stopped")
            shot = capture()
            self._backdrop = shot.image
            return shot
        finally:
            self.bridge.show_ui.emit(thread)

    def work_window(self) -> WindowInfo | None:
        """Where keys and scrolling go: the window the agent last worked in, else the one in front when Capri opened,
        else the front-most window."""
        try:
            windows = self.windows.list()
        except WindowError:
            return None
        by_handle = {w.handle: w for w in windows}
        for candidate in (self.last_window, getattr(self.assistant, "front_window", None)):
            if candidate is not None and candidate.handle in by_handle:
                return by_handle[candidate.handle]
        return windows[0] if windows else None

    def record_window(self) -> None:
        try:
            active = self.windows.active()
        except WindowError:
            return
        if active is not None:
            self.last_window = active

    def _current(self, thread: AgentThread) -> bool:
        return thread is self.thread and not thread.stop_flag.is_set()

    def _hide_ui(self, thread: AgentThread) -> None:
        if not self._current(thread):
            self._ui_hidden.set()
            return
        self.highlight.hide()
        self.assistant.pulse.stop()
        self.popup.hide()
        QTimer.singleShot(theme.RECAPTURE_SETTLE_MS, self._ui_hidden.set)

    def _show_ui(self, thread: AgentThread) -> None:
        backdrop, self._backdrop = self._backdrop, None
        if backdrop is not None:
            self.popup.set_backdrop(backdrop)
        if self._current(thread):
            self.popup.setWindowOpacity(1.0)
            self.popup.show()

    def approve(self, request: Approval, thread: AgentThread) -> bool:
        if thread.stop_flag.is_set():
            return False
        if self.full_control() and not request.sensitive:
            return True
        self._decision.clear()
        self._approved = False
        self.bridge.ask_approval.emit(thread, request)
        timeout = float(self.assistant.settings.get("agent_approval_timeout_s", 30))
        answered = self._decision.wait(timeout)
        if self._current(thread):
            self.awaiting = False
            QMetaObject.invokeMethod(self.highlight, "hide", Qt.QueuedConnection)
        return answered and self._approved and not thread.stop_flag.is_set()

    def _show_approval(self, thread: AgentThread, request: Approval) -> None:
        if not self._current(thread):
            self._decision.set()
            return
        self.awaiting = True
        if request.box is not None and request.shot is not None:
            self.highlight.show_box(request.box, request.shot)
        lines = [f"**{request.summary}?**" + (" (highlighted)" if request.box is not None else "")]
        if request.sensitive and self.full_control():
            lines.append(f"This is {request.sensitive}, so I always ask, even with full control.")
        lines.append("Press **Enter** to approve or **Esc** to cancel. No answer cancels it.")
        self.popup.set_thinking(False)
        self.popup.show_message("\n\n".join(lines))
        self.popup.setWindowOpacity(1.0)
        self.popup.show()
        self.popup._take_focus()

    def _progress(self, thread: AgentThread, text: str) -> None:
        if self._current(thread):
            self.popup.set_thinking(True)
            self.popup.show_message(text)

    def _finished(self, thread: AgentThread, outcome: dict) -> None:
        if not self._current(thread):
            return
        if outcome.get("status") == "answer_instead":
            self._reset_ui("")
            self.assistant.answer(thread.goal)
            return
        self._reset_ui(outcome_message(outcome))

    def _reset_ui(self, message: str) -> None:
        self.awaiting = False
        self.highlight.hide()
        self.popup.setAttribute(Qt.WA_ShowWithoutActivating, False)
        self.popup.set_agent_running(False)
        self.popup.set_thinking(False)
        self.popup.show_message(message)
        if self.popup.isVisible():
            self.popup.setWindowOpacity(1.0)
            self.popup._take_focus()
        else:
            self.popup.open()


def _quoted_label(outcome: dict) -> str:
    label = str(outcome.get("label") or "").strip()
    return f"“{label}”" if label and len(label) <= MAX_LABEL_IN_MESSAGE else ""


def done_sentence(outcome: dict) -> str:
    """What a finished step did, in one plain sentence."""
    if outcome.get("say"):
        return str(outcome["say"])
    label = _quoted_label(outcome)
    if label:
        verb = {"double_click": "Opened", "right_click": "Right-clicked"}.get(str(outcome.get("action")), "Clicked")
        return f"{verb} {label}."
    return "Done."


def _bold_first(text: str) -> str:
    head, sep, tail = text.partition(". ")
    return f"**{head}{'.' if sep else ''}**" + (f" {tail}" if tail else "")


def outcome_message(outcome: dict) -> str:
    """A short, plain summary of how an agent run ended."""
    if outcome.get("text"):
        return str(outcome["text"])
    index, total = outcome.get("step_index", 1), outcome.get("step_total", 1)
    status = outcome.get("status")
    if status == "done" and total > 1:
        says = [s for s in outcome.get("says", []) if s and s != "Done."]
        return "**Done.**" + (" " + " ".join(says) if says else "")
    message = _step_message(outcome, first_step=index == 1)
    if total > 1 and status != "done" and index > 1:
        message = f"Finished {index - 1} of {total} steps. " + message
    return message


def _step_message(outcome: dict, first_step: bool) -> str:
    status = outcome.get("status")
    vision = outcome.get("vision") or {}
    nothing_clicked = " Nothing was clicked." if first_step and outcome.get("steps") == 1 else ""
    if outcome.get("declined"):
        return "**Cancelled.**" + (" Nothing was done." if first_step else "")
    if status == "done":
        sentence = done_sentence(outcome)
        return "**Done.**" if sentence == "Done." else f"**{sentence}**"
    if status == "stop":
        if outcome.get("say"):
            return _bold_first(str(outcome["say"]))
        if vision.get("decision") == "after_action":
            return "**Stopped.** I couldn't confirm the last step worked."
        if vision.get("reason") == "not_found":
            what = _quoted_label(outcome) or "that"
            return (f"**I couldn't find {what} on the screen.**{nothing_clicked} "
                    "Make sure it's visible, or use the exact text shown on or under it.")
        if vision.get("reason") == "ambiguous":
            return ("**I found more than one match**, so I stopped." + nothing_clicked
                    + " Add a detail that tells them apart, like the row or the window it's in.")
        return "**Stopped.**" + nothing_clicked
    if status == "interrupted":
        return "**Stopped by you.**"
    if status == "timeout":
        return "**Stopped:** it took too long."
    return "**Something went wrong, so I stopped.** Try again."
