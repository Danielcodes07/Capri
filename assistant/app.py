"""Capri assistant: tray icon, global hotkey, pop-up, and the VisionPsy2 server lifecycle.

  python -m assistant.app          start (or, if already running, open the pop-up)
  python -m assistant.app --show   open the pop-up right away (the desktop shortcut does this)
"""
from __future__ import annotations

import argparse
import getpass
import logging
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMenu, QSystemTrayIcon

from agent.runner import Models
from assistant import theme
from assistant.edge_pulse import EdgePulse
from assistant.popup import Popup
from assistant.workers import AnswerWorker, AskContext, Conversation, ModelStarter, Prereader
from core import settings as user_settings
from core.about import ABOUT_CAPRI
from core.errors import CapriError
from core.launcher import LaunchError, Launcher, search_url
from core.logging_utils import setup_app_logging
from core.route import route
from core.screen import capture, changed_percent

log = logging.getLogger("capri.assistant")
INSTANCE_KEY = f"capri-assistant-{getpass.getuser()}"
SAME_SCREEN_PERCENT = 0.3  # below this, Send keeps the screenshot that was already read
LIVE_OFF_LABEL = "Live Mode off: not reading your screen"
DEFAULT_KINDS = ("screen", "knowledge")  # what Capri uses when nothing is attached or circled


def pil_to_pixmap(image: Image.Image) -> QPixmap:
    rgb = image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimage)


def qimage_to_pil(qimage: QImage) -> Image.Image:
    converted = qimage.convertToFormat(QImage.Format_RGB888)
    width, height = converted.width(), converted.height()
    raw = bytes(converted.constBits())[: converted.bytesPerLine() * height]
    return Image.frombuffer("RGB", (width, height), raw, "raw", "RGB", converted.bytesPerLine(), 1).copy()


def tray_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, 64, 64)
    for stop, color in zip((0.0, 0.5, 1.0), theme.GRADIENT):
        grad.setColorAt(stop, QColor(color))
    p.setBrush(grad)
    p.setPen(Qt.NoPen)
    p.drawEllipse(4, 4, 56, 56)
    p.setBrush(QColor(theme.PANEL_OPAQUE))
    p.drawEllipse(20, 20, 24, 24)
    p.end()
    return QIcon(pixmap)


def front_window():
    try:
        from core.windows import Windows

        return Windows().active()
    except Exception as error:  # noqa: BLE001 (no window control on this system)
        log.debug("could not read the front window: %s", error)
        return None


class HotkeyBridge(QObject):
    toggle = Signal()
    stop = Signal()


class Assistant(QObject):
    def __init__(self, app: QApplication, show_now: bool):
        super().__init__()
        self.app = app
        self.settings = user_settings.load()
        self.models = Models(use_planner=True)
        self.starter = ModelStarter(self.models)
        self.starter.ready.connect(self._on_model_ready)
        self.starter.failed.connect(self._on_model_failed)
        self.prereader = Prereader(self.starter)
        self.model_error = ""
        self.popup = Popup(translucent=True, animate=True)
        self.popup.glass_enabled = bool(self.settings.get("liquid_glass", True))
        self.pulse = EdgePulse()
        self.context: AskContext | None = None
        self.full_screen: Image.Image | None = None
        self.worker: AnswerWorker | None = None
        self.conversation = Conversation()
        self.live_mode = bool(self.settings.get("live_mode", False))
        self._retired: list[AnswerWorker] = []  # stopped answers still winding down; kept so Qt doesn't delete them
        self.agent = None
        self.front_window = None  # the window in front when Capri opened: where agent keys and scrolling go
        self._wire_popup()
        self.bridge = HotkeyBridge()
        self.bridge.toggle.connect(self.toggle)
        self.bridge.stop.connect(self.emergency_stop)
        self.hotkeys = None
        self.tray = None
        self._setup_tray()
        self._setup_hotkeys()
        self.starter.start()
        if show_now or self.tray is None:
            QTimer.singleShot(300, self.open)

    def _wire_popup(self) -> None:
        p = self.popup
        p.send_requested.connect(self.on_send)
        p.closed.connect(self.close_popup)
        p.escape_pressed.connect(self.on_escape)
        p.refresh_requested.connect(self.refresh)
        p.clear_selection_requested.connect(self.use_full_screen)
        p.circle_requested.connect(self.start_selection)
        p.mic_requested.connect(self.start_voice)
        p.upload_requested.connect(self.pick_files)
        p.files_dropped.connect(self.load_files)
        p.image_pasted.connect(lambda img: self.use_images([qimage_to_pil(img)], "Using: pasted image"))
        p.stop_requested.connect(self.stop_current)
        p.approve_requested.connect(lambda: self.agent is not None and self.agent.approve_current())
        p.full_control_toggled.connect(self.set_full_control)
        p.live_mode_toggled.connect(self.set_live_mode)
        p.set_live_mode(self.live_mode)
        p.set_full_control(self.settings.get("agent_confirm") == "full_control")
        p.position_saved.connect(lambda anchor: user_settings.save({"popup_position": list(anchor) if anchor else None}))
        stored = self.settings.get("popup_position")
        if isinstance(stored, list) and len(stored) == 2:
            p.anchor = (int(stored[0]), int(stored[1]))

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log.warning("no system tray; use the hotkey or `python -m assistant.app --show`")
            return
        self.tray = QSystemTrayIcon(tray_icon(), self.app)
        self.tray.setToolTip("Capri: loading model…")
        menu = QMenu()
        menu.addAction("Open Capri", self.open)
        self.pulse_action = QAction("Edge glow", menu, checkable=True)
        self.pulse_action.setChecked(bool(self.settings.get("edge_pulse", True)))
        self.pulse_action.toggled.connect(self._set_edge_glow)
        menu.addAction(self.pulse_action)
        self.full_control_action = QAction("Agent full control (still asks for sign-ins and payments)", menu,
                                           checkable=True)
        self.full_control_action.setChecked(self.settings.get("agent_confirm") == "full_control")
        self.full_control_action.toggled.connect(self.set_full_control)
        menu.addAction(self.full_control_action)
        menu.addAction("Change hotkey…", self.change_hotkey)
        menu.addAction("Reset pop-up position", self.popup.reset_position)
        menu.addSeparator()
        menu.addAction("Quit Capri", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.toggle() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _setup_hotkeys(self) -> None:
        if self.hotkeys is not None:
            self.hotkeys.stop()
            self.hotkeys = None
        try:
            from assistant.hotkeys import GlobalHotkeys

            self.hotkeys = GlobalHotkeys({
                self.settings["hotkey"]: self.bridge.toggle.emit,
                self.settings["stop_hotkey"]: self.bridge.stop.emit,
            })
            self.hotkeys.start()
            log.info("hotkeys registered: %s (open), %s (stop)", self.settings["hotkey"], self.settings["stop_hotkey"])
        except Exception as error:
            self.hotkeys = None
            self._notify(f"Could not register the hotkey {self.settings['hotkey']} ({error}). Use the tray icon instead.")

    def change_hotkey(self) -> None:
        text, ok = QInputDialog.getText(None, "Capri hotkey", "Hotkey (pynput format, e.g. <ctrl>+<alt>+<space>):",
                                        text=self.settings["hotkey"])
        if ok and text.strip():
            self.settings = user_settings.save({"hotkey": text.strip()})
            self._setup_hotkeys()

    def _notify(self, message: str) -> None:
        log.warning(message)
        if self.tray is not None:
            self.tray.showMessage("Capri", message, QSystemTrayIcon.Warning, 6000)

    def _on_model_ready(self) -> None:
        if self.tray is not None:
            self.tray.setToolTip(f"Capri: ready ({self.settings['hotkey']})")
        self.popup.set_status("")

    def _on_model_failed(self, message: str) -> None:
        self.model_error = message
        if self.tray is not None:
            self.tray.setToolTip("Capri: model failed to start")
        self.popup.set_status("Model failed to start", error=True)
        self.popup.show_message(message)

    def toggle(self) -> None:
        if self.popup.isVisible():
            self.close_popup()
        else:
            self.open()

    def open(self) -> None:
        if self.popup.isVisible():
            self.popup._take_focus()
            return
        self.front_window = front_window()
        self.pulse.stop()  # a glow still fading out must not end up in the screenshot
        try:
            shot = capture()
            self.full_screen = shot.image
            self.use_full_screen(refresh_view=False)
            self.popup.set_backdrop(shot.image)
        except CapriError as error:
            self.full_screen = None
            self.popup.set_backdrop(None)
            self.context = None
            self.popup.set_context("Using: nothing (screen capture failed)", None, False)
            if not self.live_mode:
                self.use_full_screen()
            self.popup.show_message(error.user_message)
        if self.model_error:
            self.popup.set_status("Model failed to start", error=True)
        elif not self.starter.is_ready.is_set():
            self.popup.set_status("Loading model…")
        self.popup.open()
        self._glow("opening")
        if self.agent is None:
            QTimer.singleShot(0, self._ensure_agent)

    def close_popup(self) -> None:
        self._stop_answer()
        self.pulse.set_state("closing")
        self.popup.dismiss()

    def _glow(self, state: str) -> None:
        """Show the edge glow in this state, spreading from the pop-up, if the glow is turned on."""
        if not self.pulse_action.isChecked() or not self.popup.animate:
            return
        g = self.popup.frameGeometry()
        self.pulse.set_origin(g.center().x(), g.bottom())
        if state == "opening":
            self.pulse.play()
        else:
            self.pulse.set_state(state)

    def _set_edge_glow(self, on: bool) -> None:
        self.settings = user_settings.save({"edge_pulse": on})
        if not on:
            self.pulse.stop()

    def _voice_glow(self, stage: str) -> None:
        if stage == "listening":
            self._glow("listening")
        elif stage == "transcribing":
            self._glow("thinking")
        elif self.worker is None:
            self.pulse.set_state("closing")

    def on_escape(self) -> None:
        if self.agent is not None and self.agent.is_running():
            self.agent.handle_escape()
        elif self.popup.answering:
            self.stop_current()
        else:
            self.close_popup()

    def emergency_stop(self) -> None:
        self.stop_current()

    def stop_current(self) -> None:
        """Stop the agent or the answer; the text box is ready for the next request at once."""
        if self.agent is not None and self.agent.is_running():
            self.agent.stop()
        elif self._stop_answer():
            if not self.popup.has_answer_text():
                self.popup.show_message("Stopped.")
            self.popup.set_status("Stopped")
            if self.popup.isVisible():
                self.popup._take_focus()

    def _stop_answer(self) -> bool:
        """Drop the answer being written, if any. True if there was one."""
        worker, self.worker = self.worker, None
        self.popup.set_answering(False)
        self.popup.set_thinking(False)
        self.pulse.set_state("closing")
        if worker is None or not worker.isRunning():
            return False
        if worker.cancel():
            self.models.restart_vision()  # it was still reading the screenshot: restarting is quicker than waiting
        self._retired.append(worker)
        worker.finished.connect(lambda w=worker: self._retired.remove(w) if w in self._retired else None)
        return True

    def use_full_screen(self, refresh_view: bool = True, preread: bool = True) -> None:
        """Back to the default context: the full screen in Live Mode, otherwise no screen at all."""
        if not self.live_mode:
            self.context = AskContext(kind="knowledge", label=LIVE_OFF_LABEL)
            self.popup.set_context(LIVE_OFF_LABEL, None, False)
            return
        if self.full_screen is None:
            return
        self.context = AskContext(kind="screen", label="Using: full screen", images=[self.full_screen])
        self.popup.set_context(self.context.label, pil_to_pixmap(self.full_screen), False)
        if preread:
            self._preread()

    def use_images(self, images: list[Image.Image], label: str, note: str = "", text: str = "",
                   thumbnail: Image.Image | None = None) -> None:
        self.context = AskContext(kind="file", label=label, images=images, note=note, text=text)
        self.popup.set_context(label, pil_to_pixmap(thumbnail or images[0]), True)
        self._preread()

    def _preread(self) -> None:
        """Start reading what the next question is about while the user types."""
        if self.context is not None and not self.model_error:
            self.prereader.start(self.context)

    def recapture_then(self, after, preread: bool = False) -> None:
        self.pulse.stop()

        def grab() -> None:
            try:
                fresh = capture().image
                changed = changed_percent(self.full_screen, fresh)
                if changed is None or changed > SAME_SCREEN_PERCENT:
                    self.full_screen = fresh
                    self.popup.set_backdrop(fresh)
                    if self.context is None or self.context.kind in DEFAULT_KINDS:
                        self.use_full_screen(preread=preread)
            except CapriError as error:
                self.popup.show_message(error.user_message)
            self.popup.open()
            after()

        self.popup.dismiss(after=lambda: QTimer.singleShot(theme.RECAPTURE_SETTLE_MS, grab), instant=True)

    def refresh(self) -> None:
        self.recapture_then(lambda: None, preread=True)

    def on_send(self, text: str) -> None:
        """One box for everything: answer from the screen or file, act on the computer, or say why not."""
        attached = self.context is not None and self.context.kind not in DEFAULT_KINDS
        can_plan = getattr(self.models, "planner", None) is not None
        self.conversation.fresh_for(self.context)
        decision = route(text, attached=attached, can_plan=can_plan, in_conversation=bool(self.conversation.turns()))
        if decision.kind == "about":
            self._reply(text, ABOUT_CAPRI)
            return
        if decision.kind == "limit":
            self.popup.clear_input()
            self.popup.show_message(decision.assessment.text())
            return
        if decision.kind in ("act", "plan"):
            self.run_agent(text, decision.assessment)
            return
        self.answer(text)

    def answer(self, question: str) -> None:
        if self.model_error:
            self.popup.show_message(self.model_error)
            return
        if self.live_mode and (self.context is None or self.context.kind == "screen"):
            self.recapture_then(lambda: self._ask(question))
        else:
            self._ask(question)

    def _ask(self, question: str) -> None:
        if self.context is None:
            self.popup.show_message("There is no screenshot to look at. Press refresh to try again.")
            return
        self._stop_answer()
        self.popup.clear_input()
        self.popup.set_status("")
        self.popup.start_answer()
        self.popup.set_thinking(True)
        self.popup.set_answering(True)
        self._glow("thinking")
        if not self.starter.is_ready.is_set():
            self.popup.set_status("Loading model… your question is queued")
        self.conversation.fresh_for(self.context)
        worker = AnswerWorker(self.starter, self.context, question, history=self.conversation.turns(),
                              web_fallback=bool(self.settings.get("web_search_fallback", True)))
        # a stopped answer's last pieces may still be queued: only the current worker reaches the pop-up
        worker.chunk.connect(lambda piece: self.worker is worker and self._answer_piece(piece))
        worker.searching.connect(
            lambda: self.worker is worker and self.popup.set_status("Finding what to search for…"))
        worker.done.connect(lambda: self.worker is worker and self._answer_done(worker))
        worker.failed.connect(lambda message: self.worker is worker and self._answer_failed(message))
        self.worker = worker
        worker.start()

    def _answer_piece(self, piece: str) -> None:
        if self.pulse.model.state == "thinking":
            self._glow("speaking")
        self.popup.append_answer(piece)

    def _answer_done(self, worker: AnswerWorker | None = None) -> None:
        self.pulse.set_state("closing")
        if worker is not None:
            self.conversation.add(worker.question, "".join(worker.pieces))
            self._search_instead(worker)
        self.worker = None
        self.popup.set_answering(False)
        self.popup.set_thinking(False)
        self.popup.set_status("")

    def _search_instead(self, worker: AnswerWorker) -> None:
        """The answer needed the internet: open a web search in the default browser and say so under the answer."""
        if worker.needs_live:
            self.popup.append_answer("\n\n*To answer questions about your screen, turn on **Live** next to the circle "
                                     "button, or circle the part you mean.*")
            return
        if worker.search_unclear:
            self.popup.append_answer("\n\n*To search the web for it, circle the word or name with the circle button "
                                     "and ask again.*")
            return
        if not worker.search:
            return
        try:
            Launcher().open_url(search_url(worker.search))
            if not worker.answered:
                note = f"I couldn't answer that myself, so I searched the web for “{worker.search}” in your browser."
            elif worker.context.kind == "knowledge":
                note = f"My facts may be out of date, so I also searched the web for “{worker.search}”."
            else:
                note = f"To learn more, I searched the web for “{worker.search}” in your browser."
        except LaunchError:
            note = f"I couldn't open a web browser to search for “{worker.search}”."
        self.popup.append_answer(f"\n\n*{note}*")

    def _reply(self, question: str, text: str) -> None:
        """A fixed answer, shown like a model answer (with the copy button) and remembered for follow-ups."""
        self._stop_answer()
        self.popup.clear_input()
        self.popup.set_status("")
        self.popup.start_answer()
        self.popup.append_answer(text)
        self.popup.set_thinking(False)
        self.popup.scroll_answer_to_top()
        self.conversation.add(question, text)

    def _answer_failed(self, message: str) -> None:
        self.pulse.set_state("closing")
        self.worker = None
        self.popup.set_answering(False)
        self.popup.set_thinking(False)
        self.popup.set_status("Could not answer", error=True)
        self.popup.show_message(message)

    def start_selection(self) -> None:
        from assistant.select_overlay import SelectOverlay

        if self.full_screen is None:
            return
        self.pulse.stop()
        frozen = self.full_screen

        def selected(crop: Image.Image | None) -> None:
            self.popup.open()
            if crop is None:
                return
            images = [crop] + ([frozen] if self.settings.get("send_full_screen_with_selection", True) else [])
            note = "The first image is the area the user circled; the second is the whole screen for context." if len(images) > 1 else ""
            self.context = AskContext(kind="selection", label="Using: selected area", images=images, note=note)
            self.popup.set_context("Using: selected area", pil_to_pixmap(crop), True)
            self._preread()

        def show_overlay() -> None:
            self.overlay = SelectOverlay(frozen, selected)
            self.overlay.start()

        self.popup.dismiss(after=show_overlay)

    def start_voice(self) -> None:
        from assistant.voice import VoiceController

        if getattr(self, "voice", None) is None:
            self.voice = VoiceController(self.popup, str(self.settings.get("voice_language") or "en"),
                                         on_stage=self._voice_glow, on_level=self.pulse.set_audio_level)
        self.voice.toggle()

    def pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self.popup, "Add an image or document", str(Path.home()),
                                                "Images and documents (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.pdf *.docx)")
        if paths:
            self.load_files(paths)

    def load_files(self, paths: list[str]) -> None:
        from assistant.files import FileError, load_for_question

        try:
            loaded = load_for_question([Path(p) for p in paths])
        except FileError as error:
            self.popup.show_message(str(error))
            return
        self.use_images(loaded.images, loaded.label, loaded.note, text=loaded.text, thumbnail=loaded.thumbnail)

    def _ensure_agent(self):
        from assistant.live_agent import LiveAgent

        if self.agent is None:
            self.agent = LiveAgent(self)  # starts reading the app list, so the first "open …" is quick
        return self.agent

    def set_live_mode(self, on: bool) -> None:
        self.live_mode = on
        self.settings = user_settings.save({"live_mode": on})
        self.popup.set_live_mode(on)
        if self.context is None or self.context.kind in DEFAULT_KINDS:
            if not on and self.prereader.cancel():
                self.models.restart_vision()  # drop a screenshot read that is no longer needed
            self.use_full_screen()

    def set_full_control(self, on: bool) -> None:
        self.settings = user_settings.save({"agent_confirm": "full_control" if on else "every_step"})
        self.popup.set_full_control(on)
        action = getattr(self, "full_control_action", None)
        if action is not None and action.isChecked() != on:
            action.setChecked(on)

    def run_agent(self, goal: str, assessment=None) -> None:
        agent = self._ensure_agent()
        self._stop_answer()
        looks = assessment is None or not assessment.supported or any(s.kind == "click" for s in assessment.steps)
        if looks and self.prereader.cancel():
            self.models.restart_vision()  # don't make the agent's first look wait for a screenshot read it won't use
        agent.start(goal, assessment)

    def quit(self) -> None:
        if self.agent is not None:
            self.agent.stop()
        if self.hotkeys is not None:
            self.hotkeys.stop()
        if self.worker is not None:
            self.worker.cancel()
        self.prereader.cancel()
        self.models.stop()
        self.app.quit()


def _no_console_streams() -> None:
    """Under pythonw there is no console: give libraries that write to stdout/stderr somewhere harmless to write."""
    import os

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _show_fatal(message: str) -> None:
    """Without a console, a start-up error would vanish: show it in a dialog."""
    log.error(message)
    try:
        from PySide6.QtWidgets import QMessageBox

        if QApplication.instance() is None:
            QApplication(sys.argv)
        QMessageBox.critical(None, "Capri", message)
    except Exception:  # noqa: BLE001 (last resort: the log already has it)
        pass


def main() -> int:
    _no_console_streams()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    setup_app_logging()
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_KEY)
    if socket.waitForConnected(400):
        socket.write(b"show")
        socket.flush()
        socket.waitForBytesWritten(400)
        print("Capri is already running; opened its pop-up.")
        return 0
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Capri")
    QLocalServer.removeServer(INSTANCE_KEY)
    server = QLocalServer()
    server.listen(INSTANCE_KEY)
    try:
        assistant = Assistant(app, show_now=args.show)
    except Exception as error:  # noqa: BLE001
        log.exception("Capri could not start")
        _show_fatal(f"Capri could not start: {error}\n\nSee logs\\app.log, or run: .venv\\Scripts\\python.exe "
                    "scripts\\doctor.py")
        return 1

    def on_connection() -> None:
        client = server.nextPendingConnection()
        client.waitForReadyRead(300)
        if bytes(client.readAll()).startswith(b"show"):
            assistant.open()
        client.disconnectFromServer()

    server.newConnection.connect(on_connection)
    if assistant.tray is None:
        print("No system tray found. The pop-up opens now; reopen it with the hotkey or `python -m assistant.app --show`.")
    try:
        return app.exec()
    finally:
        assistant.models.stop()


if __name__ == "__main__":
    sys.exit(main())
