"""Live agent mode: the benchmark loop acting on the user's own screen, behind safety rules.

- Started only from the pop-up's Agent toggle; a normal question never clicks.
- Highlights the chosen element and waits for Enter (approve) or Esc (cancel).
  "ask every step" (default) or "risky only"; risky goals always ask.
- No answer before the timeout = cancel. Never auto-approves.
- Esc, the stop hotkey, the Stop button or the pyautogui corner failsafe stop it.
- STOP from VisionPsy2 always wins. Logs go to runs/live/ (screenshot saving can be turned off).
"""
from __future__ import annotations

import logging
import re
import threading
import time

from PySide6.QtCore import QObject, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from agent.loop import AgentConfig
from agent.runner import run_goal
from assistant import theme
from core import config
from core.actions import RealExecutor
from core.marks import Box
from core.screen import Capture, capture

log = logging.getLogger("capri.live")

RISKY_WORDS = re.compile(
    r"\b(pay|payment|purchase|buy|order|checkout|delete|remove|erase|trash|empty|send|email|e-mail|message|post|"
    r"password|passcode|pin|security|account|bank|transfer|install|uninstall|rename|move|format|settings?|"
    r"personal|credit|card|sign out|log out)\b", re.IGNORECASE)
LIVE_MAX_STEPS = 6
LIVE_TIMEOUT_S = 300


def is_risky(goal: str) -> bool:
    return bool(RISKY_WORDS.search(goal))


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


class UiBridge(QObject):
    hide_ui = Signal()
    show_ui = Signal()
    ask_approval = Signal(str, object, object)
    finished = Signal(dict)


class AgentThread(QThread):
    def __init__(self, live: "LiveAgent", goal: str):
        super().__init__()
        self.live = live
        self.goal = goal

    def run(self) -> None:
        live = self.live
        if not live.assistant.starter.is_ready.wait(600):
            live.bridge.finished.emit({"status": "error", "reason": "the model did not finish loading"})
            return
        folder = config.RUNS_DIR / "live" / time.strftime("%Y%m%d-%H%M%S")
        try:
            executor = RealExecutor()
        except Exception as error:
            live.bridge.finished.emit({"status": "error", "reason": f"cannot control the mouse: {error}"})
            return
        outcome = run_goal(
            self.goal, folder, live.assistant.models, executor,
            capture_screen=live.capture_without_ui, approve=live.approve,
            should_stop=live.stop_flag.is_set,
            save_images=bool(live.assistant.settings.get("agent_save_screenshots", True)),
            settings=AgentConfig(max_steps=LIVE_MAX_STEPS, timeout_s=LIVE_TIMEOUT_S),
        )
        outcome["folder"] = str(folder)
        live.bridge.finished.emit(outcome)


class LiveAgent:
    def __init__(self, assistant):
        self.assistant = assistant
        self.popup = assistant.popup
        self.stop_flag = threading.Event()
        self.bridge = UiBridge()
        self.bridge.hide_ui.connect(self._hide_ui)
        self.bridge.show_ui.connect(self._show_ui)
        self.bridge.ask_approval.connect(self._show_approval)
        self.bridge.finished.connect(self._finished)
        self.highlight = Highlight()
        self.thread: AgentThread | None = None
        self._ui_hidden = threading.Event()
        self._backdrop = None  # latest UI-free screenshot, shown through the pop-up's liquid glass
        self._decision = threading.Event()
        self._approved = False
        self.awaiting = False
        self.risky_goal = False

    def is_running(self) -> bool:
        return self.thread is not None and self.thread.isRunning()

    def start(self, goal: str) -> None:
        if self.is_running():
            return
        self.stop_flag.clear()
        self.risky_goal = is_risky(goal)
        self.popup.clear_input()
        self.popup.set_agent_running(True)
        self.popup.set_thinking(True)
        self.popup.show_message(f"**Agent:** {goal}\n\nLooking at the screen…"
                                + ("\n\nThis looks like a risky task, so every action needs your approval." if self.risky_goal else ""))
        self.thread = AgentThread(self, goal)
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()
        self._approved = False
        self._decision.set()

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

    def capture_without_ui(self) -> Capture:
        self._ui_hidden.clear()
        self.bridge.hide_ui.emit()
        self._ui_hidden.wait(3)
        try:
            shot = capture()
            self._backdrop = shot.image
            return shot
        finally:
            self.bridge.show_ui.emit()

    def _hide_ui(self) -> None:
        self.highlight.hide()
        self.assistant.pulse.stop()
        self.popup.hide()
        QTimer.singleShot(theme.RECAPTURE_SETTLE_MS, self._ui_hidden.set)

    def _show_ui(self) -> None:
        backdrop, self._backdrop = self._backdrop, None
        if backdrop is not None:
            self.popup.set_backdrop(backdrop)
        if self.is_running():
            self.popup.setWindowOpacity(1.0)
            self.popup.show()

    def approve(self, action: str, box: Box, shot: Capture) -> bool:
        if self.stop_flag.is_set():
            return False
        always_ask = self.risky_goal or action in ("right_click",)
        if self.assistant.settings.get("agent_confirm") == "risky_only" and not always_ask:
            return True
        self._decision.clear()
        self._approved = False
        self.bridge.ask_approval.emit(action, box, shot)
        timeout = float(self.assistant.settings.get("agent_approval_timeout_s", 30))
        answered = self._decision.wait(timeout)
        self.awaiting = False
        self.highlight.hide()
        return answered and self._approved and not self.stop_flag.is_set()

    def _show_approval(self, action: str, box: Box, shot: Capture) -> None:
        self.awaiting = True
        self.highlight.show_box(box, shot)
        self.popup.set_thinking(False)
        self.popup.show_message(f"**Approve this {action.replace('_', ' ')}?** The highlighted element will be clicked.\n\n"
                                "Press **Enter** to approve or **Esc** to cancel. No answer cancels it.")
        self.popup.setWindowOpacity(1.0)
        self.popup.show()
        self.popup._take_focus()

    def _finished(self, outcome: dict) -> None:
        self.awaiting = False
        self.highlight.hide()
        self.popup.set_agent_running(False)
        self.popup.set_thinking(False)
        self.popup.show_message(outcome_message(outcome))
        self.popup.open()


def outcome_message(outcome: dict) -> str:
    """A short, plain summary of how an agent run ended."""
    status = outcome.get("status")
    vision = outcome.get("vision") or {}
    nothing_clicked = " Nothing was clicked." if outcome.get("steps") == 1 else ""
    if status == "done":
        return "**Done.**"
    if status == "stop":
        if vision.get("decision") == "after_action":
            return "**Stopped.** I couldn't confirm the last step worked."
        if vision.get("reason") == "not_found":
            return "**I couldn't find that on the screen.**" + nothing_clicked
        if vision.get("reason") == "ambiguous":
            return "**I found more than one match**, so I stopped." + nothing_clicked
        return "**Stopped.**" + nothing_clicked
    if status == "interrupted":
        return "**Stopped by you.**"
    if status == "timeout":
        return "**Stopped:** it took too long."
    return "**Something went wrong, so I stopped.** Try again."
