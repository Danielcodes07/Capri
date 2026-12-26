"""Liquid glass: the screen behind the pop-up, bent the way light bends through moving water.

The app already takes a screenshot (with the pop-up hidden) every time the pop-up opens. That
screenshot is the backdrop. Each frame, every pixel of the panel samples the backdrop at a shifted
position:

- ripples: travelling waves on a water surface. The shift follows the slope of the surface, so the
  scene behind wobbles and drifts like the floor of a pool seen through moving water. Crests focus
  light, so they are drawn slightly brighter (caustics);
- rim: near the capsule edge the "glass" curves down, so the rim samples from outside the panel
  and the scene behind bends around the edge;
- tint: a dark Lagoon tint keeps text readable, lighter at the rim so the bending shows there.

The backdrop is blurred, so the glass is rendered at half resolution and smoothly upscaled when
drawn; that keeps a tall answer panel at about 5-10 ms a frame on a laptop CPU.
Pure numpy/OpenCV, no Qt: popup code turns the result into an image.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from assistant import theme

RIM_BAND_PX = 26          # width of the curved rim, logical px
RIM_SHIFT_PX = 22         # at the very edge, the rim samples this far outside the panel
RIPPLE_SHIFT_PX = 5.0     # strongest ripple bend
BLUR_SIGMA_PX = 1.4       # light blur of the backdrop so it reads as "behind" the glass
RENDER_SCALE = 0.5        # glass pixels per physical pixel
CAUSTIC_GAIN = 0.10       # how much brighter the ripple crests are
TINT_CORE = 0.66         # tint over the content area (keeps text readable)
TINT_RIM = 0.30           # tint at the edge, where the bending should show
FIELD_STEP = 4            # ripples are smooth: compute them on a coarse grid and upscale


@dataclass(frozen=True)
class Ripple:
    wavelength_px: float
    direction_deg: float
    speed_px_s: float
    amplitude: float
    phase: float


RIPPLES = (
    Ripple(210, 18, 34, 1.00, 0.0),
    Ripple(130, 152, 26, 0.65, 1.7),
    Ripple(85, 255, 40, 0.40, 3.1),
    Ripple(160, 300, 18, 0.55, 4.4),
)


def capsule_depth(width: int, height: int, radius: float) -> np.ndarray:
    """Distance (px) from each pixel centre to the capsule edge: positive inside, negative outside."""
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    qx = np.abs(xs + 0.5 - width / 2) - (width / 2 - radius)
    qy = np.abs(ys + 0.5 - height / 2) - (height / 2 - radius)
    outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
    inside = np.minimum(np.maximum(qx, qy), 0)
    return -(outside + inside - radius)


def rim_field(width: int, height: int, radius: float, band: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Outward unit normal (nx, ny) and rim weight (1 at the edge, 0 deeper than `band`)."""
    depth = capsule_depth(width, height, radius)
    gy, gx = np.gradient(depth)
    norm = np.hypot(gx, gy) + 1e-6
    weight = np.clip(1.0 - depth / band, 0.0, 1.0) ** 2
    return -gx / norm, -gy / norm, weight.astype(np.float32)


def ripple_field(width: int, height: int, origin: tuple[float, float], seconds: float,
                 step: int = FIELD_STEP, scale: float = 1.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Surface slope (sx, sy) scaled to at most 1, and crest brightness in [-1, 1], as width x height maps.

    `origin` is the panel's position on screen in logical px, so the water stays put when the pop-up
    moves; `scale` is output pixels per logical px.
    """
    cols, rows = width // step + 2, height // step + 2
    ys, xs = np.mgrid[0:rows, 0:cols].astype(np.float32)
    xs = xs * (step / scale) + origin[0]
    ys = ys * (step / scale) + origin[1]
    slope_x = np.zeros_like(xs)
    slope_y = np.zeros_like(xs)
    crest = np.zeros_like(xs)
    slope_total = curve_total = 0.0
    for r in RIPPLES:
        k = 2 * math.pi / r.wavelength_px
        dx, dy = math.cos(math.radians(r.direction_deg)), math.sin(math.radians(r.direction_deg))
        angle = k * (dx * xs + dy * ys - r.speed_px_s * seconds) + r.phase
        cos_a = np.cos(angle)
        slope_x += r.amplitude * k * dx * cos_a
        slope_y += r.amplitude * k * dy * cos_a
        crest += r.amplitude * k * k * np.sin(angle)
        slope_total += r.amplitude * k
        curve_total += r.amplitude * k * k
    size = (cols * step, rows * step)
    up = [cv2.resize(f, size, interpolation=cv2.INTER_LINEAR)[:height, :width]
          for f in (slope_x / slope_total, slope_y / slope_total, crest / curve_total)]
    return up[0], up[1], up[2]


def water_energy(since_stir_s: float, active_s: float, settle_s: float) -> float:
    """1 while the water is stirred, easing to 0 (still) over `settle_s` once `active_s` has passed."""
    if since_stir_s <= active_s:
        return 1.0
    t = min(1.0, (since_stir_s - active_s) / max(settle_s, 1e-6))
    return 1.0 - t * t * (3 - 2 * t)


class LiquidGlass:
    """Holds the blurred backdrop and renders the refracted panel for a given place and time."""

    def __init__(self) -> None:
        self._backdrop: np.ndarray | None = None
        self._scale = 1.0  # glass pixels per logical px
        self._field_key: tuple | None = None
        self._field: tuple[np.ndarray, ...] = ()

    @property
    def ready(self) -> bool:
        return self._backdrop is not None

    def set_backdrop(self, rgb: np.ndarray | None, scale: float = 1.0) -> None:
        """`rgb` is the screen behind the pop-up (H x W x 3, physical px); `scale` is physical px per logical px."""
        if rgb is None:
            self._backdrop = None
            return
        blurred = cv2.GaussianBlur(np.ascontiguousarray(rgb, dtype=np.uint8), (0, 0), BLUR_SIGMA_PX * scale)
        self._backdrop = cv2.resize(blurred, None, fx=RENDER_SCALE, fy=RENDER_SCALE, interpolation=cv2.INTER_AREA)
        self._scale = scale * RENDER_SCALE
        self._field_key = None

    def _fields_for(self, w: int, h: int, radius: float) -> tuple[np.ndarray, ...]:
        """Per-size constants: pixel grid plus rim bend, and the tint (keep factor, added panel colour)."""
        key = (w, h, round(radius, 2))
        if key != self._field_key:
            nx, ny, weight = rim_field(w, h, radius, RIM_BAND_PX * self._scale)
            shift = weight * RIM_SHIFT_PX * self._scale
            ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
            alpha = TINT_CORE - (TINT_CORE - TINT_RIM) * weight
            panel = np.array(theme.PANEL_RGB, dtype=np.float32)
            self._field = (xs + nx * shift, ys + ny * shift, (1.0 - alpha).astype(np.float32),
                           (alpha[..., None] * panel).astype(np.float32))
            self._field_key = key
        return self._field

    def render(self, x: float, y: float, w: float, h: float, radius: float, seconds: float,
               strength: float = 1.0) -> np.ndarray | None:
        """The refracted panel as an H x W x 3 uint8 image (half resolution; draw it stretched over the
        panel). (x, y, w, h, radius) are logical px relative to the backdrop's top-left corner;
        `strength` scales the ripples (calm water is weaker)."""
        if self._backdrop is None:
            return None
        s = self._scale
        gw, gh = max(1, round(w * s)), max(1, round(h * s))
        ox, oy = x * s, y * s
        grid_x, grid_y, keep, tint = self._fields_for(gw, gh, radius * s)
        slope_x, slope_y, crest = ripple_field(gw, gh, (x, y), seconds, FIELD_STEP, s)
        ripple = RIPPLE_SHIFT_PX * s * strength
        map_x = cv2.scaleAdd(slope_x, ripple, grid_x) + np.float32(ox)
        map_y = cv2.scaleAdd(slope_y, ripple, grid_y) + np.float32(oy)
        bent = cv2.remap(self._backdrop, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
        light = keep * (1.0 + CAUSTIC_GAIN * strength * crest)
        out = bent.astype(np.float32) * light[..., None] + tint
        return np.clip(out, 0, 255).astype(np.uint8)
