"""Circle-to-search: dim the frozen screenshot, let the user draw a freehand stroke, crop its bounding box.

Esc or a tiny stroke cancels and keeps the full screen.
"""
from __future__ import annotations

from collections.abc import Callable

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from assistant import theme

MIN_SELECTION_PX = 24
CROP_PAD_PX = 8


class SelectOverlay(QWidget):
    def __init__(self, frozen: Image.Image, on_done: Callable[[Image.Image | None], None]):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.frozen = frozen
        self.on_done = on_done
        rgb = frozen.convert("RGB")
        qimage = QImage(rgb.tobytes("raw", "RGB"), rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()
        self.pixmap = QPixmap.fromImage(qimage)
        self.path = QPainterPath()
        self.points: list[QPointF] = []
        self.setCursor(Qt.CrossCursor)
        self._finished = False

    def start(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(self.rect(), self.pixmap)
        p.fillRect(self.rect(), QColor(5, 10, 12, 140))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(0, 24, self.width(), 30), Qt.AlignHCenter,
                   "Circle or scribble over what you want to ask about. Esc to cancel.")
        if self.points:
            grad = QLinearGradient(self.path.boundingRect().topLeft(), self.path.boundingRect().bottomRight())
            for stop, color in zip((0.0, 0.5, 1.0), theme.GRADIENT):
                grad.setColorAt(stop, QColor(color))
            p.setPen(QPen(grad, 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(self.path)

    def mousePressEvent(self, event) -> None:
        self.path = QPainterPath(event.position())
        self.points = [event.position()]
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self.points:
            self.points.append(event.position())
            self.path.lineTo(event.position())
            self.update()

    def mouseReleaseEvent(self, _event) -> None:
        if not self.points:
            return
        box = self.path.boundingRect()
        if box.width() < MIN_SELECTION_PX or box.height() < MIN_SELECTION_PX:
            self._finish(None)
            return
        sx, sy = self.frozen.width / self.width(), self.frozen.height / self.height()
        x0 = max(0, int((box.left() - CROP_PAD_PX) * sx))
        y0 = max(0, int((box.top() - CROP_PAD_PX) * sy))
        x1 = min(self.frozen.width, int((box.right() + CROP_PAD_PX) * sx))
        y1 = min(self.frozen.height, int((box.bottom() + CROP_PAD_PX) * sy))
        self._finish(self.frozen.crop((x0, y0, x1, y1)) if x1 > x0 and y1 > y0 else None)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self._finish(None)

    def _finish(self, crop: Image.Image | None) -> None:
        if self._finished:
            return
        self._finished = True
        self.close()
        self.on_done(crop)
