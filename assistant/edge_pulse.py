"""Edge glow: a click-through wave of Capri's colours around the screen edge, driven by state.

States: idle (hidden, no timer), opening (sweeps out from the pop-up), listening (the rolling hold after opening),
thinking (faster colour spin, calm waves), speaking, closing (bloom collapses and fades, then idle).

The bloom is a signed-distance field to a rounded rectangle, computed with numpy on a quarter-resolution grid of
the edge band only and scaled up smoothly; a thin full-resolution line hugs the bezel. The centre is never painted.
`stop()` hides the glow at once, before every screenshot.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from assistant import theme

State = Literal["idle", "opening", "listening", "thinking", "speaking", "closing"]
GRID = 4                 # logical px per bloom pixel (the bloom is soft, so a coarse grid scaled up looks the same)
FIELD_RADIUS = 160       # the bloom follows a rounded rectangle, so it pools smoothly into the corners
MAX_REACH_PX = 230       # deepest the bloom can go (opening + waves + loud voice)
FALLOFF = 2.4            # inward fade curve: higher = tighter to the edge
BLOOM_ALPHA = 0.6        # at the very edge
EDGE_RADIUS = 8          # the bright line's corner rounding
CORE_PX = 3.0
CORE_ALPHA = 0.95
LUT = 720                # angular resolution of the colour and wave tables
OPENING_S = 0.35
SWEEP_SOFT = 0.06        # soft front of the entry sweep, as a share of the way round
BREATH_S = 3.0
ACTIVE_FPS, CALM_FPS, THINK_FPS = 60, 30, 20  # calmer states leave the CPU to VisionPsy2
PALETTE = (theme.TEAL, theme.MINT, theme.GOLD, theme.MINT, theme.TEAL, theme.MINT, theme.GOLD, theme.TEAL)


@dataclass(frozen=True)
class Look:
    intensity: float  # overall opacity, 0..1
    bloom_px: float   # how far the glow reaches inward
    amp: float        # wave height, as a share of the bloom
    spin: float       # colour rotation, turns per second
    flow: float       # wave travel speed
    breathe: float    # breathing depth, 0..1


LOOKS: dict[str, Look] = {
    "idle": Look(0.0, 0.0, 0.0, 0.1, 1.0, 0.0),
    "opening": Look(1.0, 95.0, 0.45, 0.22, 6.0, 0.0),
    "listening": Look(0.85, 80.0, 0.42, 0.15, 5.0, 0.3),  # also the hold after opening
    "thinking": Look(0.75, 60.0, 0.12, 0.5, 2.8, 0.12),
    "speaking": Look(0.85, 75.0, 0.24, 0.25, 2.2, 0.18),
    "closing": Look(0.0, 0.0, 0.0, 0.22, 2.2, 0.0),
}
EASE_S = {"closing": 0.06}  # time constant of the lerp towards the target look
DEFAULT_EASE_S = 0.18
AUDIO_EASE_S = 0.12


def ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def reveal(u, origin: float, progress: float):
    """0..1 visibility at angle u (turns, may be an array) while the entry sweep spreads both ways from `origin`."""
    d = np.abs(np.asarray(u) - origin) % 1.0
    d = np.minimum(d, 1.0 - d)  # 0..0.5 around the edge
    front = (0.5 + SWEEP_SOFT) * ease_out(progress)
    return np.clip((front - d) / SWEEP_SOFT, 0.0, 1.0)


def wave(u, t: float, amp: float):
    """Relative bloom depth around the edge (about 1 ± amp): swells and ripples rolling the same way round, at
    about the same speed, so the crests travel like waves instead of standing still."""
    a = 2 * np.pi * np.asarray(u)
    return 1.0 + amp * (0.55 * np.sin(4 * a - t) + 0.3 * np.sin(7 * a - 1.5 * t + 1.3)
                        + 0.15 * np.sin(11 * a - 2.2 * t + 2.1))


def palette_table(count: int = LUT) -> np.ndarray:
    """count x 3 RGB values blending smoothly through PALETTE (and back to its start)."""
    stops = np.array([[QColor(c).red(), QColor(c).green(), QColor(c).blue()] for c in PALETTE], dtype=np.float32)
    x = np.arange(count) / count * (len(PALETTE) - 1)
    i = np.minimum(x.astype(int), len(PALETTE) - 2)
    f = (x - i)[:, None]
    return stops[i] * (1 - f) + stops[i + 1] * f


def turns(dx, dy):
    """Angle around the screen centre in turns, counter-clockwise from 3 o'clock (as QConicalGradient counts)."""
    return (-np.arctan2(dy, dx) / (2 * np.pi)) % 1.0


def rounded_box_inside(x, y, w: float, h: float, radius: float):
    """Distance inward from the edge of a w x h rounded rectangle (0 outside it, i.e. in the corners)."""
    qx = np.abs(x - w / 2) - (w / 2 - radius)
    qy = np.abs(y - h / 2) - (h / 2 - radius)
    outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - radius
    return np.maximum(-outside, 0.0)


class GlowModel:
    """The state machine and eased parameters, without any drawing (unit-tested)."""

    def __init__(self):
        self.state: State = "idle"
        self.look = LOOKS["idle"]
        self.audio = 0.0
        self._audio_target = 0.0
        self.origin = 0.75      # turns; 0.75 is bottom centre, where the pop-up sits
        self.clock = 0.0        # seconds since the glow appeared (or the last opening)
        self.spin_phase = 0.0   # colour rotation in turns, and wave travel; summed per frame so speed changes are smooth
        self.flow_phase = 0.0
        self.close_at: float | None = None  # after the opening hold, fade unless something else started

    def set_state(self, state: State, linger_s: float | None = None) -> None:
        if state == "opening" or (self.state == "idle" and state != "idle"):
            self.clock = 0.0
        self.state = state
        self.close_at = linger_s if state == "opening" else None
        if state != "listening":
            self._audio_target = 0.0

    def set_audio_level(self, level: float) -> None:
        self._audio_target = min(1.0, max(0.0, level))

    def reset(self) -> None:
        self.state, self.look, self.audio, self._audio_target, self.close_at = "idle", LOOKS["idle"], 0.0, 0.0, None

    def step(self, dt: float) -> None:
        self.clock += dt
        self.spin_phase = (self.spin_phase + self.look.spin * dt) % 1.0
        self.flow_phase += self.look.flow * dt
        if self.state == "opening" and self.clock >= OPENING_S:
            self.state = "listening"
        if self.close_at is not None and self.clock >= self.close_at and self.state == "listening":
            self.state, self.close_at = "closing", None
        k = 1 - math.exp(-dt / EASE_S.get(self.state, DEFAULT_EASE_S)) if dt > 0 else 0.0
        current, target = self.look, LOOKS[self.state]
        self.look = Look(*(c + (t - c) * k for c, t in zip(
            (current.intensity, current.bloom_px, current.amp, current.spin, current.flow, current.breathe),
            (target.intensity, target.bloom_px, target.amp, target.spin, target.flow, target.breathe))))
        if dt > 0:
            self.audio += (self._audio_target - self.audio) * (1 - math.exp(-dt / AUDIO_EASE_S))
        if self.state in ("closing", "idle") and self.look.intensity < 0.01:
            self.state, self.look, self.audio = "idle", LOOKS["idle"], 0.0

    def sweep(self) -> float:
        """Entry sweep progress, 1 once it has gone all the way round."""
        return min(1.0, self.clock / OPENING_S)

    def frame_look(self) -> Look:
        """This frame's look, with breathing and the mic level folded in."""
        breath = 1.0 - self.look.breathe * 0.5 * (1 - math.cos(2 * math.pi * self.clock / BREATH_S))
        voice = self.audio if self.state == "listening" else 0.0
        return replace(self.look, bloom_px=self.look.bloom_px * breath * (1 + 0.6 * voice),
                       amp=self.look.amp + 0.3 * voice)


class BloomField:
    """The edge band of a w x h screen on a coarse grid: each cell's distance from the edge and angle."""

    def __init__(self, w: int, h: int):
        self.w, self.h = max(1, math.ceil(w / GRID)), max(1, math.ceil(h / GRID))
        xs = (np.arange(self.w) + 0.5) * GRID
        ys = (np.arange(self.h) + 0.5) * GRID
        x, y = np.meshgrid(xs, ys)
        inside = rounded_box_inside(x, y, w, h, FIELD_RADIUS)
        band = (inside <= MAX_REACH_PX).ravel()
        self.cells = np.flatnonzero(band)
        self.distance = inside.ravel()[self.cells].astype(np.float32)
        self.angle = (turns(x - w / 2, y - h / 2).ravel()[self.cells] * LUT).astype(np.int32) % LUT
        self.pixels = np.zeros((self.h, self.w, 4), dtype=np.uint8)  # BGRA, premultiplied; the centre stays 0
        self.colors = palette_table()

    def render(self, look: Look, spin_phase: float, flow_phase: float, origin: float, progress: float) -> QImage:
        u = np.arange(LUT) / LUT
        depth = look.bloom_px * wave(u, flow_phase, look.amp)
        if progress < 1.0:
            depth = depth * reveal(u, origin, progress)
        depth = np.maximum(depth, 1e-3)[self.angle]
        alpha = np.clip(1.0 - self.distance / depth, 0.0, 1.0) ** FALLOFF * (BLOOM_ALPHA * look.intensity)
        spin = int(spin_phase * LUT)
        rgb = self.colors[(self.angle - spin) % LUT]
        flat = self.pixels.reshape(-1, 4)
        flat[self.cells, 0] = rgb[:, 2] * alpha
        flat[self.cells, 1] = rgb[:, 1] * alpha
        flat[self.cells, 2] = rgb[:, 0] * alpha
        flat[self.cells, 3] = 255 * alpha
        return QImage(self.pixels.data, self.w, self.h, self.w * 4, QImage.Format_ARGB32_Premultiplied)


class EdgePulse(QWidget):
    def __init__(self):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.model = GlowModel()
        self.field: BloomField | None = None
        self._origin_point: QPointF | None = None
        self._last = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_state(self, state: State, linger_s: float | None = None) -> None:
        if state in ("closing", "idle") and self.model.state == "idle":
            return
        if self.model.state == "idle":
            self._appear()
        self.model.set_state(state, linger_s)

    def set_audio_level(self, level: float) -> None:
        self.model.set_audio_level(level)

    def set_origin(self, x: float, y: float) -> None:
        """Where the entry sweep starts, in global logical pixels (the pop-up's position)."""
        self._origin_point = QPointF(x, y)

    def play(self) -> None:
        """The pop-up opened: sweep out, hold briefly, then fade."""
        self.set_state("opening", linger_s=theme.PULSE_MS / 1000.0)

    def stop(self) -> None:
        """Hide at once (before a screenshot, or while Capri acts on the screen)."""
        self._timer.stop()
        self.model.reset()
        self.hide()

    def _appear(self) -> None:
        screen = QGuiApplication.screenAt(self._origin_point.toPoint()) if self._origin_point else None
        screen = screen or QGuiApplication.primaryScreen()
        geo = screen.geometry()  # the whole monitor, taskbar edge included
        if self.field is None or geo.size() != self.size():
            self.field = BloomField(geo.width(), geo.height())
        self.setGeometry(geo)
        if self._origin_point is not None:
            local = self._origin_point - QPointF(geo.topLeft())
            self.model.origin = float(turns(local.x() - geo.width() / 2, local.y() - geo.height() / 2))
        self._last = time.perf_counter()
        self.show()
        _click_through(self)
        self._timer.start(1000 // ACTIVE_FPS)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt, self._last = min(0.1, now - self._last), now
        self.model.step(dt)
        if self.model.state == "idle":
            self.stop()
            return
        settled = self.model.sweep() >= 1.0
        fps = (THINK_FPS if settled and self.model.state == "thinking"
               else CALM_FPS if settled and self.model.state in ("listening", "speaking") else ACTIVE_FPS)
        interval = 1000 // fps
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)
        self.update()

    def paintEvent(self, _event) -> None:
        model = self.model
        if self.field is None or model.state == "idle":
            return
        look = model.frame_look()
        if look.intensity < 0.005:
            return
        progress = model.sweep()
        rect = QRectF(self.rect())
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(rect, self.field.render(look, model.spin_phase, model.flow_phase, model.origin, progress))
        if progress < 1.0:  # the bright line grows with the sweep
            span = 360.0 * (0.5 + SWEEP_SOFT) * ease_out(progress)
            wedge = QPainterPath(rect.center())
            reach = QRectF(-rect.width(), -rect.height(), rect.width() * 3, rect.height() * 3)
            wedge.arcTo(reach, 360.0 * model.origin - span, 2 * span)
            wedge.closeSubpath()
            p.setClipPath(wedge)
        gradient = QConicalGradient(rect.center(), 360.0 * model.spin_phase)
        for i, color in enumerate(PALETTE):
            gradient.setColorAt(i / (len(PALETTE) - 1), QColor(color))
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(look.intensity * CORE_ALPHA)
        p.setPen(QPen(QBrush(gradient), CORE_PX))
        p.setBrush(Qt.NoBrush)
        half = CORE_PX / 2
        p.drawRoundedRect(rect.adjusted(half, half, -half, -half), EDGE_RADIUS, EDGE_RADIUS)


def _click_through(widget: QWidget) -> None:
    """Make sure Windows never routes clicks or focus to the overlay, whatever Qt's flags did."""
    try:
        import ctypes

        hwnd = int(widget.winId())
        gwl_exstyle = -20
        ws_ex = 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080  # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW
        user32 = ctypes.windll.user32
        user32.SetWindowLongW(hwnd, gwl_exstyle, user32.GetWindowLongW(hwnd, gwl_exstyle) | ws_ex)
    except (AttributeError, OSError):
        pass
