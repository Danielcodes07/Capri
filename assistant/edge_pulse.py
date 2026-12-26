"""Edge pulse: Lagoon colours rolling around the screen edge like ocean waves when the pop-up opens.

A band hugs the screen edge. Its inner edge is shaped by travelling sine waves running in opposite
directions, so crests rise, meet and fall like a swell, and three layers (deep swell, mid wave,
bright crest) give it depth. The colours drift along the edge, and the whole band rolls in and
recedes like a tide.

A separate transparent window that ignores mouse and keyboard input, sized to the usable area so
it never draws over the taskbar, Dock or menu bar. It is always shown after the screenshot is taken
and hidden before any recapture.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QConicalGradient, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from assistant import theme

SAMPLES = 360          # points around the edge (an even spacing by arc length)
CORNER_RADIUS = 60     # rounds the band's path at the screen corners so the waves flow around them;
                       # must exceed the deepest wave, or the inner edge folds over itself at a corner
MAX_DEPTH_PX = CORNER_RADIUS - 6
COLOR_DRIFT = 0.18     # turns of the colour gradient per second


@dataclass(frozen=True)
class WaveLayer:
    base_px: float      # band depth at rest
    amp_px: float       # wave height
    alpha: float
    waves: tuple[tuple[int, float, float, float], ...]  # (crests around the edge, speed in turns/s, weight, phase)
    color: str | None = None  # a plain colour; None = the flowing Lagoon gradient (costs about twice as much to fill)


LAYERS = (
    WaveLayer(26, 18, 0.20, ((7, 0.14, 0.65, 0.0), (12, -0.10, 0.35, 1.3)), theme.TEAL),   # deep, slow swell
    WaveLayer(16, 11, 0.30, ((10, 0.22, 0.6, 0.7), (17, -0.15, 0.4, 2.1)), theme.MINT),    # mid wave
    WaveLayer(8, 5, 0.75, ((15, 0.30, 0.55, 1.9), (23, -0.24, 0.45, 0.4))),                # front wave, flowing colours
)
FOAM_PX = 2.0          # bright line along the front wave's crest
FOAM_ALPHA = 0.85


def edge_samples(rect: QRectF, count: int = SAMPLES) -> list[tuple[QPointF, QPointF]]:
    """Evenly spaced points on the rounded edge of `rect`, each with its inward unit normal."""
    path = QPainterPath()
    path.addRoundedRect(rect, CORNER_RADIUS, CORNER_RADIUS)
    points = [path.pointAtPercent(i / count) for i in range(count)]
    samples = []
    for i, point in enumerate(points):
        # Tangent from the neighbours: angleAtPercent jumps where the straight edges meet the corner arcs.
        ahead, behind = points[(i + 1) % count], points[i - 1]
        tx, ty = ahead.x() - behind.x(), ahead.y() - behind.y()
        length = math.hypot(tx, ty) or 1.0
        normal = QPointF(-ty / length, tx / length)
        to_center = rect.center() - point
        if normal.x() * to_center.x() + normal.y() * to_center.y() < 0:
            normal = QPointF(-normal.x(), -normal.y())
        samples.append((point, normal))
    return samples


def wave_depth(layer: WaveLayer, u: float, seconds: float, strength: float) -> float:
    """Depth of the band at position u (0..1 around the edge) at time `seconds`."""
    swell = sum(weight * math.sin(2 * math.pi * (crests * u - speed * seconds) + phase)
                for crests, speed, weight, phase in layer.waves)
    return min(MAX_DEPTH_PX, max(0.0, (layer.base_px + layer.amp_px * swell) * strength))


class EdgePulse(QWidget):
    def __init__(self):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.progress = 0.0
        self._samples: list[tuple[QPointF, QPointF]] = []
        self._clock = QElapsedTimer()
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=theme.PULSE_MS)
        self._anim.valueChanged.connect(self._on_progress)
        self._anim.finished.connect(self.hide)

    def play(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.setGeometry(screen.availableGeometry())
        self._samples = edge_samples(QRectF(0, 0, self.width(), self.height()))
        self.progress = 0.0
        self._clock.start()
        self.show()
        self._anim.stop()
        self._anim.start()

    def stop(self) -> None:
        self._anim.stop()
        self.hide()

    def _on_progress(self, value: float) -> None:
        self.progress = value
        self.update()

    def tide(self) -> float:
        """Rolls in over the first quarter, holds, recedes over the last 40 percent (eased)."""
        t = self.progress
        rise = min(1.0, t / 0.25)
        fall = min(1.0, (1.0 - t) / 0.40)
        level = max(0.0, min(rise, fall))
        return level * level * (3 - 2 * level)  # smoothstep

    def paintEvent(self, _event) -> None:
        if not self._samples:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        seconds = self._clock.elapsed() / 1000.0
        strength = self.tide()
        rect = QRectF(self.rect())
        gradient = QConicalGradient(rect.center(), -360.0 * COLOR_DRIFT * seconds)
        stops = [theme.TEAL, theme.MINT, theme.GOLD, theme.MINT, theme.TEAL, theme.MINT, theme.GOLD, theme.TEAL]
        for i, color in enumerate(stops):
            gradient.setColorAt(i / (len(stops) - 1), QColor(color))
        outer = QPolygonF([point for point, _normal in self._samples])
        count = len(self._samples)
        inner = outer
        for layer in LAYERS:
            inner = QPolygonF([
                point + normal * wave_depth(layer, i / count, seconds, strength)
                for i, (point, normal) in enumerate(self._samples)
            ])
            band = QPainterPath()
            band.setFillRule(Qt.OddEvenFill)
            band.addPolygon(outer)
            band.addPolygon(inner)
            p.setOpacity(layer.alpha * (0.35 + 0.65 * strength))
            p.setBrush(QColor(layer.color) if layer.color else gradient)
            p.drawPath(band)
        if strength > 0.02:  # foam on the front wave's crest
            crest = QPainterPath()
            crest.addPolygon(inner)
            crest.closeSubpath()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.GOLD), FOAM_PX))
            p.setOpacity(FOAM_ALPHA * strength)
            p.drawPath(crest)
