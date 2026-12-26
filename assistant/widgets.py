"""Small painted widgets: icon buttons, the drag bar, the pill text box and the liquid-glass panel."""
from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from assistant import theme

ICONS = ("plus", "send", "circle", "mic", "refresh", "close", "stop", "agent")


class IconButton(QAbstractButton):
    def __init__(self, icon: str, tooltip: str, parent: QWidget | None = None, accent: bool = False):
        super().__init__(parent)
        assert icon in ICONS
        self.icon = icon
        self.accent = accent
        self.active = False
        self.pulse = 0.0
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(theme.ICON_BUTTON, theme.ICON_BUTTON)
        self.setFocusPolicy(Qt.TabFocus)
        self._pulse_anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=1000, loopCount=-1)
        self._pulse_anim.valueChanged.connect(self._on_pulse)

    def set_active(self, active: bool) -> None:
        self.active = active
        if active:
            self._pulse_anim.start()
        else:
            self._pulse_anim.stop()
            self.pulse = 0.0
        self.update()

    def _on_pulse(self, value: float) -> None:
        self.pulse = value
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        hovered = self.underMouse() or self.hasFocus()
        if self.accent or self.active:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            for stop, color in zip((0.0, 0.5, 1.0), theme.GRADIENT):
                grad.setColorAt(stop, QColor(color))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawEllipse(rect)
            ink = QColor(theme.TEXT_ON_ACCENT)
        else:
            p.setBrush(QColor(theme.PANEL_RAISED if hovered else "transparent"))
            p.setPen(QPen(QColor(theme.PANEL_BORDER if hovered else "transparent"), 1))
            p.drawEllipse(rect)
            ink = QColor(theme.TEXT)
        if self.active and self.pulse:
            ring = QColor(theme.MINT)
            ring.setAlphaF(max(0.0, 0.7 * (1 - self.pulse)))
            p.setPen(QPen(ring, 2))
            p.setBrush(Qt.NoBrush)
            grow = 6 * self.pulse
            p.drawEllipse(rect.adjusted(-grow + 2, -grow + 2, grow - 2, grow - 2))
        self._draw_icon(p, rect, ink)

    def _draw_icon(self, p: QPainter, rect: QRectF, ink: QColor) -> None:
        c = rect.center()
        s = rect.width() * 0.26
        pen = QPen(ink, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if self.icon == "plus":
            p.drawLine(QPointF(c.x() - s, c.y()), QPointF(c.x() + s, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - s), QPointF(c.x(), c.y() + s))
        elif self.icon == "send":
            p.drawLine(QPointF(c.x(), c.y() + s), QPointF(c.x(), c.y() - s))
            p.drawLine(QPointF(c.x() - s * 0.8, c.y() - s * 0.2), QPointF(c.x(), c.y() - s))
            p.drawLine(QPointF(c.x() + s * 0.8, c.y() - s * 0.2), QPointF(c.x(), c.y() - s))
        elif self.icon == "circle":
            path = QPainterPath()
            for i in range(0, 331, 15):
                angle = math.radians(i + 20)
                radius = s * (1.0 + 0.12 * math.sin(i / 30))
                point = QPointF(c.x() + radius * math.cos(angle), c.y() + radius * 0.85 * math.sin(angle))
                path.moveTo(point) if i == 0 else path.lineTo(point)
            p.drawPath(path)
        elif self.icon == "mic":
            body = QRectF(c.x() - s * 0.42, c.y() - s * 1.05, s * 0.84, s * 1.35)
            p.drawRoundedRect(body, s * 0.42, s * 0.42)
            p.drawArc(QRectF(c.x() - s * 0.8, c.y() - s * 0.6, s * 1.6, s * 1.3), 200 * 16, 140 * 16)
            p.drawLine(QPointF(c.x(), c.y() + s * 0.72), QPointF(c.x(), c.y() + s * 1.05))
        elif self.icon == "refresh":
            p.drawArc(QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s), 40 * 16, 290 * 16)
            tip = QPointF(c.x() + s * math.cos(math.radians(40)), c.y() - s * math.sin(math.radians(40)))
            p.drawLine(tip, QPointF(tip.x() - s * 0.55, tip.y() - s * 0.05))
            p.drawLine(tip, QPointF(tip.x() + s * 0.05, tip.y() - s * 0.6))
        elif self.icon == "close":
            p.drawLine(QPointF(c.x() - s * 0.7, c.y() - s * 0.7), QPointF(c.x() + s * 0.7, c.y() + s * 0.7))
            p.drawLine(QPointF(c.x() + s * 0.7, c.y() - s * 0.7), QPointF(c.x() - s * 0.7, c.y() + s * 0.7))
        elif self.icon == "stop":
            p.setBrush(ink)
            p.drawRoundedRect(QRectF(c.x() - s * 0.65, c.y() - s * 0.65, s * 1.3, s * 1.3), 2, 2)
        elif self.icon == "agent":
            p.drawEllipse(QPointF(c.x(), c.y()), s * 0.9, s * 0.9)
            p.drawLine(QPointF(c.x(), c.y() - s * 0.9), QPointF(c.x(), c.y() - s * 1.3))
            p.setBrush(ink)
            p.drawEllipse(QPointF(c.x(), c.y()), s * 0.28, s * 0.28)


class DragBar(QWidget):
    """Only this bar moves the pop-up; double-click resets the position."""

    dragged = Signal(QPointF)
    drag_finished = Signal()
    reset_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(theme.DRAG_BAR_HEIGHT)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("Drag to move. Double-click to reset the position.")
        self._origin: QPointF | None = None

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        handle = QRectF(self.width() / 2 - 22, self.height() / 2 - 2, 44, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.PANEL_BORDER))
        p.drawRoundedRect(handle, 2, 2)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._origin = event.globalPosition()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        if self._origin is not None:
            delta = event.globalPosition() - self._origin
            self._origin = event.globalPosition()
            self.dragged.emit(delta)

    def mouseReleaseEvent(self, _event) -> None:
        if self._origin is not None:
            self._origin = None
            self.setCursor(Qt.OpenHandCursor)
            self.drag_finished.emit()

    def mouseDoubleClickEvent(self, _event) -> None:
        self.reset_requested.emit()


class PillField(QWidget):
    """Draws the rounded box around a text field: a full pill for one line, rounded corners when taller.

    The field itself is transparent; this frame paints the fill and the border (Lagoon teal while the
    field has focus), so the corners are real curves and not a square box under a rounded border.
    """

    def __init__(self, field: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self.field = field
        field.setParent(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.INPUT_SIDE_PAD, 1, theme.INPUT_SIDE_PAD - 4, 1)
        layout.addWidget(field)
        field.installEventFilter(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.field and event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            self.update()
        return False

    def radius(self) -> float:
        return min(self.height() / 2, theme.INPUT_MAX_RADIUS)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self.radius()
        fill = QColor(theme.PANEL_RAISED)
        fill.setAlphaF(0.78)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(rect, radius, radius)
        sheen = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        sheen.setColorAt(0.0, QColor(255, 255, 255, 22))
        sheen.setColorAt(0.5, QColor(255, 255, 255, 0))
        p.setBrush(sheen)
        p.drawRoundedRect(rect, radius, radius)
        focused = self.field.hasFocus()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.TEAL if focused else theme.PANEL_BORDER), 1.2 if focused else 1.0))
        p.drawRoundedRect(rect, radius, radius)


class GlowFrame(QWidget):
    """The capsule-shaped liquid-glass panel with a Lagoon gradient border that flows while the model thinks.

    `glass` (set by the pop-up) returns the refracted screen behind the panel, or None; without it the
    panel falls back to a plain translucent fill.
    """

    def __init__(self, parent: QWidget | None = None, translucent: bool = True):
        super().__init__(parent)
        self.setObjectName("panel")
        self.translucent = translucent
        self.thinking = False
        self.phase = 0.0
        self.glass: Callable[[QRectF, float], QImage | None] | None = None
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=360.0, duration=theme.THINK_CYCLE_MS, loopCount=-1)
        self._anim.valueChanged.connect(self._on_phase)

    def set_thinking(self, thinking: bool) -> None:
        self.thinking = thinking
        self._anim.start() if thinking else self._anim.stop()
        self.update()

    def _on_phase(self, value: float) -> None:
        self.phase = value
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        inset = theme.GLOW_PX + 1
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        radius = theme.pill_radius(rect.height())
        image = self.glass(rect, radius) if (self.glass is not None and self.translucent) else None
        if image is not None:
            self._paint_glass(p, rect, radius, image)
        else:
            r, g, b = theme.PANEL_RGB
            fill = QColor(r, g, b)
            fill.setAlphaF(theme.PANEL_ALPHA if self.translucent else 1.0)
            p.setPen(Qt.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(rect, radius, radius)
        gradient = QConicalGradient(rect.center(), -self.phase)
        stops = [*theme.GRADIENT, theme.MINT, theme.TEAL]
        for i, color in enumerate(stops):
            gradient.setColorAt(i / (len(stops) - 1), QColor(color))
        if self.thinking:
            for width, alpha in ((theme.GLOW_PX * 3, 0.18), (theme.GLOW_PX * 2, 0.32)):
                pen = QPen(gradient, width)
                p.setOpacity(alpha)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect, radius, radius)
            p.setOpacity(1.0)
        p.setPen(QPen(gradient, theme.BORDER_PX if self.thinking else 1.2))
        p.setOpacity(1.0 if self.thinking else 0.55)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, radius, radius)

    @staticmethod
    def _paint_glass(p: QPainter, rect: QRectF, radius: float, image: QImage) -> None:
        """The refracted backdrop, a soft sheen across the top and a bright rim like the lip of a glass."""
        shape = QPainterPath()
        shape.addRoundedRect(rect, radius, radius)
        p.save()
        p.setClipPath(shape)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(rect, image)
        sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(rect.height(), 140) * 0.6))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 30))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(rect, sheen)
        p.restore()
        lip = QLinearGradient(rect.topLeft(), rect.bottomRight())
        lip.setColorAt(0.0, QColor(255, 255, 255, 150))
        lip.setColorAt(0.35, QColor(255, 255, 255, 18))
        lip.setColorAt(0.7, QColor(255, 255, 255, 10))
        lip.setColorAt(1.0, QColor(255, 255, 255, 90))
        p.setPen(QPen(lip, 1.0))
        p.setBrush(Qt.NoBrush)
        inner = rect.adjusted(1.5, 1.5, -1.5, -1.5)
        p.drawRoundedRect(inner, max(0.0, radius - 1.5), max(0.0, radius - 1.5))
