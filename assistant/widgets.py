"""Small painted widgets: icon buttons, a toggle switch, the drag bar, the pill text box and the liquid-glass panel."""
from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from assistant import theme

ICONS = ("plus", "send", "circle", "mic", "refresh", "close", "stop", "copy", "check")


class IconButton(QAbstractButton):
    hovered = Signal(object, bool)  # (button, mouse is over it)

    def __init__(self, icon: str, hint: str, parent: QWidget | None = None, accent: bool = False):
        super().__init__(parent)
        assert icon in ICONS
        self.icon = icon
        self.accent = accent
        self.active = False
        self.pulse = 0.0
        self.set_hint(hint)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(theme.ICON_BUTTON, theme.ICON_BUTTON)
        self.setFocusPolicy(Qt.TabFocus)
        self._pulse_anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=1000, loopCount=-1)
        self._pulse_anim.valueChanged.connect(self._on_pulse)

    def set_hint(self, hint: str) -> None:
        self.hint = hint
        self.setAccessibleName(hint)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.hovered.emit(self, True)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.hovered.emit(self, False)

    def mousePressEvent(self, event) -> None:
        self.hovered.emit(self, False)
        super().mousePressEvent(event)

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
        elif self.icon == "copy":
            front = QRectF(c.x() - s * 0.35, c.y() - s * 0.45, s * 1.2, s * 1.4)
            back = front.translated(-s * 0.55, -s * 0.5)
            behind = QPainterPath()
            behind.addRect(rect)
            covered = QPainterPath()
            covered.addRoundedRect(front.adjusted(-2, -2, 2, 2), 3, 3)
            p.save()
            p.setClipPath(behind.subtracted(covered))
            p.drawRoundedRect(back, 2.5, 2.5)
            p.restore()
            p.drawRoundedRect(front, 2.5, 2.5)
        elif self.icon == "check":
            p.drawPolyline([QPointF(c.x() - s * 0.8, c.y() + s * 0.05), QPointF(c.x() - s * 0.2, c.y() + s * 0.65),
                            QPointF(c.x() + s * 0.85, c.y() - s * 0.6)])


class ToggleSwitch(QAbstractButton):
    """A labelled on/off switch: a pill track with a sliding knob."""

    hovered = Signal(object, bool)
    TRACK_W, TRACK_H, GAP = 34, 20, 7

    def __init__(self, label: str, hint: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.label = label
        self.set_hint(hint)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setObjectName("hint")  # small text, from the theme stylesheet
        self._knob = 0.0  # 0 = off (left), 1 = on (right)
        self._anim = QVariantAnimation(self, duration=160)
        self._anim.valueChanged.connect(self._on_slide)
        self.toggled.connect(self._slide)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self.label) + self.GAP + self.TRACK_W + 6, theme.ICON_BUTTON)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.FontChange:  # the stylesheet's font arrives after construction
            self.updateGeometry()

    def set_hint(self, hint: str) -> None:
        self.hint = hint
        self.setAccessibleName(hint)

    def set_on(self, on: bool) -> None:
        """Change the state without emitting `clicked` (the knob still slides)."""
        self.setChecked(on)

    def _slide(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._knob)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _on_slide(self, value: float) -> None:
        self._knob = value
        self.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.hovered.emit(self, True)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.hovered.emit(self, False)
        self.update()

    def mousePressEvent(self, event) -> None:
        self.hovered.emit(self, False)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hovered = self.underMouse() or self.hasFocus()
        text_w = self.width() - self.TRACK_W - self.GAP - 6
        p.setPen(QColor(theme.TEXT if hovered or self.isChecked() else theme.TEXT_MUTED))
        p.drawText(QRectF(0, 0, text_w, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        track = QRectF(text_w + self.GAP, (self.height() - self.TRACK_H) / 2, self.TRACK_W, self.TRACK_H)
        radius = self.TRACK_H / 2
        off = QColor(theme.PANEL_RAISED)
        p.setPen(QPen(QColor(theme.TEAL if hovered else theme.PANEL_BORDER), 1))
        p.setBrush(off)
        p.drawRoundedRect(track, radius, radius)
        if self._knob > 0:
            grad = QLinearGradient(track.topLeft(), track.bottomRight())
            for stop, color in zip((0.0, 0.5, 1.0), theme.GRADIENT):
                grad.setColorAt(stop, QColor(color))
            p.setOpacity(self._knob)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(track, radius, radius)
            p.setOpacity(1.0)
        knob_d = self.TRACK_H - 6
        x = track.left() + 3 + (track.width() - 6 - knob_d) * self._knob
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.TEXT if self._knob > 0.5 else theme.TEXT_MUTED))
        p.drawEllipse(QRectF(x, track.top() + 3, knob_d, knob_d))


class HoverHint(QWidget):
    """A small bubble that names the icon under the cursor, placed inside the pop-up next to it."""

    PAD_X, PAD_Y = 10, 4

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.text = ""
        self.opacity = 0.0
        self.setObjectName("hint")  # font size comes from the theme stylesheet
        self._anim = QVariantAnimation(self, duration=theme.HINT_FADE_MS)
        self._anim.valueChanged.connect(self._on_fade)
        self.hide()

    def _on_fade(self, value: float) -> None:
        self.opacity = value
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self.opacity)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.PANEL_BORDER), 1))
        p.setBrush(QColor(theme.PANEL_RAISED))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(QColor(theme.TEXT))
        p.drawText(self.rect().adjusted(self.PAD_X, self.PAD_Y, -self.PAD_X, -self.PAD_Y),
                   Qt.AlignCenter | Qt.TextWordWrap, self.text)

    def show_for(self, button: QWidget, side_margin: int) -> None:
        frame = self.parentWidget()
        self.text = getattr(button, "hint", "")
        limit = max(80, frame.width() - 2 * side_margin)
        text_rect = self.fontMetrics().boundingRect(0, 0, limit - 2 * self.PAD_X, 1000, Qt.TextWordWrap, self.text)
        self.resize(text_rect.width() + 2 * self.PAD_X + 2, text_rect.height() + 2 * self.PAD_Y + 2)
        top_left = button.mapTo(frame, QPoint(0, 0))
        below = top_left.y() + button.height() / 2 < frame.height() / 2
        y = top_left.y() + button.height() + 4 if below else top_left.y() - self.height() - 4
        x = top_left.x() + (button.width() - self.width()) // 2
        x = max(side_margin, min(x, frame.width() - side_margin - self.width()))
        y = max(2, min(y, frame.height() - self.height() - 2))
        was_visible = self.isVisible()
        self.move(x, int(y))
        self.raise_()
        self.show()
        self._anim.stop()
        self._anim.setStartValue(self.opacity if was_visible else 0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def dismiss(self) -> None:
        self._anim.stop()
        self.opacity = 0.0
        self.hide()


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

    HANDLE_W, HANDLE_H = 48, 5

    def handle_rect(self) -> QRectF:
        """Centred on the whole pop-up, not on this bar (the buttons sit to its right)."""
        parent = self.parentWidget()
        centre = parent.width() / 2 - self.x() if parent is not None else self.width() / 2
        centre = min(max(centre, self.HANDLE_W / 2), self.width() - self.HANDLE_W / 2)
        return QRectF(centre - self.HANDLE_W / 2, (self.height() - self.HANDLE_H) / 2, self.HANDLE_W, self.HANDLE_H)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = QColor(theme.TEXT if self.underMouse() or self._origin is not None else theme.TEXT_MUTED)
        color.setAlphaF(0.75 if self.underMouse() or self._origin is not None else 0.45)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(self.handle_rect(), self.HANDLE_H / 2, self.HANDLE_H / 2)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.update()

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
    """Paints the pill around a transparent text field; the border turns teal while it has focus."""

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
    """The capsule panel: liquid glass (or a plain fill when `glass` returns None) and a Lagoon border."""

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
        """The refracted backdrop, a top sheen and a bright rim."""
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
