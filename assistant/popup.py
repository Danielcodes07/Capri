"""The pop-up: a liquid-glass capsule, always on top, bottom-centre, grows upward.

This is the view. assistant/app.py decides what each button does.
"""
from __future__ import annotations

import numpy as np
from PIL import Image
from PySide6.QtCore import (QElapsedTimer, QEasingCurve, QParallelAnimationGroup, QPoint, QPointF, QPropertyAnimation,
                            QRect, QRectF, Qt, QTimer, Signal)
from PySide6.QtGui import QCursor, QGuiApplication, QImage, QKeyEvent, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget)

from assistant import placement, theme
from assistant.glass import LiquidGlass, water_energy
from assistant.widgets import DragBar, GlowFrame, HoverHint, IconButton, PillField, ToggleSwitch
from assistant.win_focus import force_foreground

INPUT_MAX_LINES = 5
ANSWER_MIN_HEIGHT = 28
COPY_FEEDBACK_MS = 1500
FULL_CONTROL_HINTS = {
    False: "Full control is off: Capri asks before every step. Click to let it act on its own",
    True: "Full control is on: Capri acts on its own, but still asks before sign-ins, passwords, payments, "
          "sending and deleting",
}


class InputBox(QPlainTextEdit):
    submitted = Signal()
    image_pasted = Signal(QImage)
    files_dropped = Signal(list)
    height_changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("input")
        self.setPlaceholderText("Ask about your screen…")
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self._fit_height()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
            return
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    def canInsertFromMimeData(self, source) -> bool:
        return source.hasImage() or source.hasUrls() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:
        if source.hasImage():
            image = source.imageData()
            if isinstance(image, QImage) and not image.isNull():
                self.image_pasted.emit(image)
                return
        if source.hasUrls():
            paths = [u.toLocalFile() for u in source.urls() if u.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
                return
        super().insertFromMimeData(source)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_height()  # a new width re-wraps the text

    def _fit_height(self, *_args) -> None:
        """Grow with the text (wrapped lines included), up to INPUT_MAX_LINES, then scroll."""
        lines = max(1, min(INPUT_MAX_LINES, round(self.document().size().height())))
        height = lines * self.fontMetrics().lineSpacing() + 20
        full = self.document().size().height() > INPUT_MAX_LINES
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if full else Qt.ScrollBarAlwaysOff)
        if height != self.height() or self.minimumHeight() != height:
            self.setFixedHeight(height)
            self.height_changed.emit()


class Popup(QWidget):
    send_requested = Signal(str)
    approve_requested = Signal()
    stop_requested = Signal()
    refresh_requested = Signal()
    circle_requested = Signal()
    mic_requested = Signal()
    upload_requested = Signal()
    files_dropped = Signal(list)
    image_pasted = Signal(QImage)
    clear_selection_requested = Signal()
    agent_toggled = Signal(bool)
    full_control_toggled = Signal(bool)
    escape_pressed = Signal()
    closed = Signal()
    position_saved = Signal(object)

    def __init__(self, translucent: bool = True, animate: bool = True):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.translucent = translucent
        self.animate = animate
        self.anchor: tuple[int, int] | None = None
        self.agent_mode = False
        self.agent_running = False
        self.answering = False     # an answer is being written: the send button stops it while the box is empty
        self.full_control = False
        if translucent:
            self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.setWindowTitle("Capri")
        self.setStyleSheet(theme.stylesheet(translucent))
        self._build()
        self._anim: QParallelAnimationGroup | None = None
        self.glass = LiquidGlass()
        self.glass_enabled = True
        self._glass_origin = QPointF()
        self._glass_pixels: np.ndarray | None = None
        self._clock = QElapsedTimer()
        self._clock.start()
        self._water_time = 0.0      # ripple time; only advances while the water moves
        self._water_energy = 0.0    # 1 = stirred, 0 = still
        self._stirred_at = 0.0
        self._last_tick = 0.0
        self._glass_timer = QTimer(self)
        self._glass_timer.setInterval(1000 // theme.GLASS_FPS)
        self._glass_timer.timeout.connect(self._water_tick)
        self.frame.glass = self._glass_image
        self.input.textChanged.connect(self.stir)

    def set_backdrop(self, image: Image.Image | None) -> None:
        """The screenshot taken while the pop-up was hidden: what the liquid glass shows, bent."""
        if image is None or not (self.glass_enabled and self.translucent):
            self.glass.set_backdrop(None)
            self._glass_timer.stop()
            return
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.geometry()
        self._glass_origin = QPointF(geo.topLeft())
        self.glass.set_backdrop(np.asarray(image.convert("RGB")), image.width / max(1, geo.width()))
        self.stir()

    def stir(self) -> None:
        """Set the water moving (opening, typing, hovering, dragging, an answer arriving)."""
        now = self._clock.elapsed() / 1000
        self._stirred_at = now
        if self.glass.ready and self.isVisible() and not self._glass_timer.isActive():
            self._last_tick = now
            self._glass_timer.start()

    def _water_tick(self) -> None:
        now = self._clock.elapsed() / 1000
        energy = water_energy(now - self._stirred_at, theme.GLASS_ACTIVE_S, theme.GLASS_SETTLE_S)
        if self.frame.thinking:
            energy, self._stirred_at = 1.0, now
        self._water_time += (now - self._last_tick) * energy
        self._last_tick = now
        self._water_energy = energy
        self.frame.update()
        if energy <= 0.0:
            self._glass_timer.stop()  # still water: nothing changes until the next stir

    def _glass_image(self, rect: QRectF, radius: float) -> QImage | None:
        if not self.glass.ready:
            return None
        corner = self.frame.mapToGlobal(rect.topLeft()) - self._glass_origin
        strength = theme.GLASS_CALM_RIPPLE + (1 - theme.GLASS_CALM_RIPPLE) * self._water_energy
        pixels = self.glass.render(corner.x(), corner.y(), rect.width(), rect.height(), radius,
                                   self._water_time, strength)
        if pixels is None:
            return None
        self._glass_pixels = pixels  # the QImage below borrows this buffer
        h, w = pixels.shape[:2]
        return QImage(pixels.data, w, h, 3 * w, QImage.Format_RGB888)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.stir()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._glass_timer.stop()
        self._hint_timer.stop()
        self.hint.dismiss()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.stir()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = GlowFrame(self, self.translucent)
        outer.addWidget(self.frame)
        body = QVBoxLayout(self.frame)
        self.body = body
        pad = theme.GLOW_PX + 12
        body.setContentsMargins(pad, 6, pad, pad - 2)
        body.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.drag = DragBar(self.frame)
        self.drag.dragged.connect(self._on_drag)
        self.drag.drag_finished.connect(lambda: self.position_saved.emit(self.anchor))
        self.drag.reset_requested.connect(self.reset_position)
        self.agent_btn = IconButton("agent", "Agent mode: Capri does things on your computer for you", self.frame)
        self.agent_btn.clicked.connect(self._toggle_agent)
        self.control_btn = ToggleSwitch("Full control", FULL_CONTROL_HINTS[False], self.frame)
        self.control_btn.clicked.connect(lambda checked: self.full_control_toggled.emit(checked))
        self.control_btn.hide()
        self.refresh_btn = IconButton("refresh", "Take a new screenshot", self.frame)
        self.refresh_btn.clicked.connect(self.refresh_requested)
        self.close_btn = IconButton("close", "Close (Esc)", self.frame)
        self.close_btn.clicked.connect(self.closed)
        top.addWidget(self.drag, 1)
        for button in (self.control_btn, self.agent_btn, self.refresh_btn, self.close_btn):
            top.addWidget(button)
        body.addLayout(top)

        using = QHBoxLayout()
        using.setSpacing(8)
        self.thumb = QLabel(self.frame)
        self.thumb.setFixedHeight(theme.THUMB_HEIGHT)
        self.using_label = QLabel("Using: full screen", self.frame)
        self.using_label.setObjectName("usingLabel")
        self.clear_btn = IconButton("close", "Use the full screen again", self.frame)
        self.clear_btn.setFixedSize(26, 26)
        self.clear_btn.clicked.connect(self.clear_selection_requested)
        self.clear_btn.hide()
        using.addWidget(self.thumb)
        using.addWidget(self.using_label)
        using.addWidget(self.clear_btn)
        using.addStretch(1)
        self.status = QLabel("", self.frame)
        self.status.setObjectName("status")
        using.addWidget(self.status)
        body.addLayout(using)

        self.answer = QTextBrowser(self.frame)
        self.answer.setObjectName("answer")
        self.answer.setOpenExternalLinks(False)
        self.answer.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.answer.hide()
        body.addWidget(self.answer, 1)
        self._answer_text = ""
        self._awaiting_answer = False  # "Thinking…" is shown until the first answer text arrives
        self._is_reply = False         # the answer area holds a model answer (not a status message)

        copy_row = QHBoxLayout()
        copy_row.setContentsMargins(0, 0, 0, 0)
        self.copy_btn = IconButton("copy", "Copy the answer", self.frame)
        self.copy_btn.setFixedSize(32, 32)
        self.copy_btn.clicked.connect(self._copy_answer)
        self.copy_btn.hide()
        copy_row.addWidget(self.copy_btn)
        copy_row.addStretch(1)
        body.addLayout(copy_row)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.input_row = row
        self.plus_btn = IconButton("plus", "Add an image or document", self.frame)
        self.plus_btn.clicked.connect(self.upload_requested)
        self.input = InputBox(self.frame)
        self.input_shell = PillField(self.input, self.frame)
        self.input.submitted.connect(self._submit)
        self.input.image_pasted.connect(self.image_pasted)
        self.input.files_dropped.connect(self.files_dropped)
        self.input.textChanged.connect(self._update_send)
        self.input.height_changed.connect(self._input_grew)
        self.send_btn = IconButton("send", "Send (Enter)", self.frame, accent=True)
        self.send_btn.clicked.connect(self._send_or_stop)
        policy = self.send_btn.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.send_btn.setSizePolicy(policy)
        self.send_btn.hide()
        self.circle_btn = IconButton("circle", "Circle part of the screen", self.frame)
        self.circle_btn.clicked.connect(self.circle_requested)
        self.mic_btn = IconButton("mic", "Speak your question", self.frame)
        self.mic_btn.clicked.connect(self.mic_requested)
        row.addWidget(self.plus_btn, 0, Qt.AlignBottom)
        row.addWidget(self.input_shell, 1)
        for button in (self.send_btn, self.circle_btn, self.mic_btn):
            row.addWidget(button, 0, Qt.AlignBottom)
        body.addLayout(row)
        self.input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.hint = HoverHint(self.frame)
        self._hint_button: QWidget | None = None
        self._regrow_pending = False
        self._hint_timer = QTimer(self)
        self._hint_timer.setSingleShot(True)
        self._hint_timer.setInterval(theme.HINT_DELAY_MS)
        self._hint_timer.timeout.connect(self._show_hint)
        for button in self.frame.findChildren(IconButton) + self.frame.findChildren(ToggleSwitch):
            button.hovered.connect(self._on_icon_hover)

    def _input_grew(self) -> None:
        if self.isVisible() and not self._regrow_pending:
            self._regrow_pending = True
            QTimer.singleShot(0, self._regrow)

    def _regrow(self) -> None:
        self._regrow_pending = False
        for layout in (self.input_shell.layout(), self.input_row, self.body):
            layout.invalidate()  # cached size hints still hold the old height
        self.relayout()

    def _on_icon_hover(self, button: QWidget, inside: bool) -> None:
        if inside:
            self._hint_button = button
            self._hint_timer.start()
        elif button is self._hint_button:
            self._hint_button = None
            self._hint_timer.stop()
            self.hint.dismiss()

    def _show_hint(self) -> None:
        button = self._hint_button
        if button is not None and button.isVisible() and button.underMouse():
            self.hint.show_for(button, self.body.contentsMargins().left())

    def _toggle_agent(self) -> None:
        self.agent_mode = not self.agent_mode
        self.agent_btn.set_active(self.agent_mode)
        self.control_btn.setVisible(self.agent_mode)
        self._update_placeholder()
        self.agent_toggled.emit(self.agent_mode)

    def set_full_control(self, on: bool) -> None:
        """Full control: the agent acts without asking, except for sign-ins, passwords, payments, sending and deleting."""
        self.full_control = on
        self.control_btn.set_on(on)
        self.control_btn.set_hint(FULL_CONTROL_HINTS[on])
        self._update_placeholder()

    def _update_placeholder(self) -> None:
        if not self.agent_mode:
            text = "Ask about your screen…"
        elif self.full_control:
            text = "Tell Capri what to do (full control: asks only for sensitive steps)…"
        else:
            text = "Tell Capri what to do (it asks before each step)…"
        self.input.setPlaceholderText(text)

    def _update_send(self) -> None:
        if self.agent_running:
            return
        has_text = bool(self.input.toPlainText().strip())
        stop = self.answering and not has_text
        self.send_btn.icon = "stop" if stop else "send"
        self.send_btn.set_hint("Stop answering (Esc)" if stop else "Send (Enter)")
        self.send_btn.setVisible(stop or has_text)
        self.send_btn.update()

    def set_answering(self, answering: bool) -> None:
        self.answering = answering
        self._update_send()

    def has_answer_text(self) -> bool:
        return bool(self._answer_text.strip())

    def _submit(self) -> None:
        if self.agent_running:
            self.approve_requested.emit()
            return
        text = self.input.toPlainText().strip()
        if text:
            self.send_requested.emit(text)

    def _send_or_stop(self) -> None:
        if self.agent_running or (self.answering and not self.input.toPlainText().strip()):
            self.stop_requested.emit()
        else:
            self._submit()

    def set_agent_running(self, running: bool) -> None:
        self.agent_running = running
        if not running:
            self._update_send()
            return
        self.send_btn.icon = "stop"
        self.send_btn.set_hint("Stop the agent (Esc)")
        self.send_btn.setVisible(True)
        self.send_btn.update()

    def set_context(self, label: str, thumbnail: QPixmap | None, clearable: bool) -> None:
        self.using_label.setText(label)
        if thumbnail is not None and not thumbnail.isNull():
            self.thumb.setPixmap(thumbnail.scaledToHeight(theme.THUMB_HEIGHT, Qt.SmoothTransformation))
            self.thumb.show()
        else:
            self.thumb.hide()
        self.clear_btn.setVisible(clearable)

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.setObjectName("error" if error else "status")
        self.status.setStyleSheet("")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)
        self.status.setToolTip(text)
        self.relayout()

    def show_message(self, text: str) -> None:
        self._awaiting_answer = False
        self._is_reply = False
        self._set_copy_visible(False)
        self._answer_text = text
        self.answer.setMarkdown(text)
        self.answer.show()
        self.relayout()
        self.stir()

    def start_answer(self) -> None:
        self._answer_text = ""
        self._awaiting_answer = True
        self._is_reply = True
        self._set_copy_visible(False)
        self.answer.setHtml(f'<span style="color: {theme.TEXT_MUTED};">Thinking…</span>')
        self.answer.show()
        self.relayout()
        self.stir()

    def append_answer(self, piece: str) -> None:
        self._awaiting_answer = False
        self._answer_text += piece
        self.answer.setMarkdown(self._answer_text)
        self.answer.verticalScrollBar().setValue(self.answer.verticalScrollBar().maximum())
        self.relayout()
        self.stir()

    def set_thinking(self, thinking: bool) -> None:
        self.frame.set_thinking(thinking)
        if not thinking and self._awaiting_answer:  # finished without any text: drop the placeholder
            self._awaiting_answer = False
            self.answer.clear()
            self.relayout()
        if not thinking and self._is_reply and self._answer_text.strip():
            self._set_copy_visible(True)
        self.stir()

    def _set_copy_visible(self, visible: bool) -> None:
        self._reset_copy()
        if self.copy_btn.isVisibleTo(self) != visible:
            self.copy_btn.setVisible(visible)
            self.relayout()

    def _copy_answer(self) -> None:
        QGuiApplication.clipboard().setText(self.answer.toPlainText().strip())
        self.copy_btn.icon = "check"
        self.copy_btn.set_hint("Copied")
        self.copy_btn.update()
        self.hint.show_for(self.copy_btn, self.body.contentsMargins().left())
        QTimer.singleShot(COPY_FEEDBACK_MS, self._reset_copy)

    def _reset_copy(self) -> None:
        if self.copy_btn.icon == "check":
            self.copy_btn.icon = "copy"
            self.copy_btn.set_hint("Copy the answer")
            self.copy_btn.update()
            if self.hint.text == "Copied":
                self.hint.dismiss()

    def clear_input(self) -> None:
        self.input.clear()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.escape_pressed.emit()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasImage():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        data = event.mimeData()
        if data.hasUrls():
            self.files_dropped.emit([u.toLocalFile() for u in data.urls() if u.isLocalFile()])
        elif data.hasImage():
            self.image_pasted.emit(data.imageData())

    def _screen_rects(self) -> tuple[placement.Rect, int]:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        a, f = screen.availableGeometry(), screen.geometry()
        area = placement.safe_area(placement.Rect(a.x(), a.y(), a.width(), a.height()),
                                   placement.Rect(f.x(), f.y(), f.width(), f.height()))
        return area, f.width()

    def relayout(self) -> None:
        area, monitor_width = self._screen_rects()
        width = placement.popup_width(area, monitor_width)
        self.setFixedWidth(width)
        wanted = 0
        for _pass in range(2):  # the capsule radius depends on the height, the side padding on the radius
            side = self.body.contentsMargins().left()
            if self.answer.isVisibleTo(self):
                self.answer.document().setTextWidth(max(100, width - 2 * side - 12))
                doc_height = int(self.answer.document().size().height()) + 10
                self.answer.setFixedHeight(ANSWER_MIN_HEIGHT)
                chrome = self.body.sizeHint().height() - ANSWER_MIN_HEIGHT  # everything except the answer
                room = placement.max_height(area) - chrome
                self.answer.setFixedHeight(max(ANSWER_MIN_HEIGHT, min(doc_height, room)))
            wanted = self.body.sizeHint().height()
            new_side = max(theme.GLOW_PX + 12, theme.pill_side_margin(theme.pill_radius(wanted - 2 * (theme.GLOW_PX + 1))))
            margins = self.body.contentsMargins()
            if new_side == margins.left():
                break
            self.body.setContentsMargins(new_side, margins.top(), new_side, margins.bottom())
        rect = placement.place(area, width, wanted, self.anchor)
        self.setFixedHeight(rect.h)
        self.move(rect.x, rect.y)

    def _on_drag(self, delta) -> None:
        geo = self.geometry()
        self.anchor = (geo.x() + int(delta.x()), geo.bottom() + 1 + int(delta.y()))
        self.relayout()
        self.stir()

    def reset_position(self) -> None:
        self.anchor = None
        self.relayout()
        self.position_saved.emit(None)

    def open(self) -> None:
        self.relayout()
        target = self.pos()
        if self._anim is not None:
            self._anim.stop()
        if not self.animate:
            self.setWindowOpacity(1.0)
            self.show()
            self._take_focus()
            return
        self.setWindowOpacity(0.0)
        self.move(target + QPoint(0, theme.SLIDE_PX))
        self.show()
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(theme.OPEN_MS)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        slide = QPropertyAnimation(self, b"pos", self)
        slide.setDuration(theme.OPEN_MS)
        slide.setStartValue(target + QPoint(0, theme.SLIDE_PX))
        slide.setEndValue(target)
        slide.setEasingCurve(QEasingCurve.OutCubic)
        self._anim = QParallelAnimationGroup(self)
        self._anim.addAnimation(fade)
        self._anim.addAnimation(slide)
        self._anim.start()
        self._take_focus()

    def _take_focus(self) -> None:
        self.raise_()
        self.activateWindow()
        handle = self.windowHandle()
        if handle is not None:
            handle.requestActivate()
        force_foreground(int(self.winId()))
        self.input.setFocus(Qt.ActiveWindowFocusReason)
        QTimer.singleShot(60, lambda: (self.activateWindow(), self.input.setFocus(Qt.ActiveWindowFocusReason)))

    def dismiss(self, after=None, instant: bool = False) -> None:
        if self._anim is not None:
            self._anim.stop()
        if not self.isVisible():
            if after:
                after()
            return
        if not self.animate or instant:
            self.hide()
            if after:
                after()
            return
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(theme.CLOSE_MS)
        fade.setStartValue(self.windowOpacity())
        fade.setEndValue(0.0)

        def finished() -> None:
            self.hide()
            if after:
                after()

        fade.finished.connect(finished)
        self._anim = QParallelAnimationGroup(self)
        self._anim.addAnimation(fade)
        self._anim.start()

    def screen_rect(self) -> QRect:
        return self.geometry()
