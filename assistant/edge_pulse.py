"""Edge pulse: Lagoon colours flowing around the screen edge for ~1.35 s when the pop-up opens.

A separate transparent window that ignores mouse and keyboard input, sized to
the usable area so it never draws over the taskbar, Dock or menu bar. It is
always shown after the screenshot is taken and hidden before any recapture.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QConicalGradient, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from assistant import theme

BAND_PX = 7
GLOW_LAYERS = ((22, 0.10), (14, 0.18), (BAND_PX, 0.55))


class EdgePulse(QWidget):
    def __init__(self):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.progress = 0.0
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=theme.PULSE_MS)
        self._anim.valueChanged.connect(self._on_progress)
        self._anim.finished.connect(self.hide)

    def play(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.setGeometry(screen.availableGeometry())
        self.progress = 0.0
        self.show()
        self._anim.stop()
        self._anim.start()

    def stop(self) -> None:
        self._anim.stop()
        self.hide()

    def _on_progress(self, value: float) -> None:
        self.progress = value
        self.update()

    def envelope(self) -> float:
        t = self.progress
        fade_in = min(1.0, t / 0.15)
        fade_out = min(1.0, (1.0 - t) / 0.35)
        breathe = 0.75 + 0.25 * math.sin(t * math.pi * 3)
        return max(0.0, min(fade_in, fade_out)) * breathe

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        gradient = QConicalGradient(rect.center(), -360 * self.progress * 1.5)
        stops = [theme.TEAL, theme.MINT, theme.GOLD, theme.MINT, theme.TEAL]
        for i, color in enumerate(stops):
            gradient.setColorAt(i / (len(stops) - 1), QColor(color))
        strength = self.envelope()
        for width, alpha in GLOW_LAYERS:
            p.setOpacity(alpha * strength)
            p.setPen(QPen(gradient, width))
            p.setBrush(Qt.NoBrush)
            half = width / 2
            p.drawRoundedRect(rect.adjusted(half, half, -half, -half), 14, 14)
