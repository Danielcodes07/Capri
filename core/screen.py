"""Screen capture of the monitor under the cursor, plus the pixel-to-screen mapping."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

import mss
import numpy as np
from PIL import Image

from core.errors import CapriError, Code

BLANK_STDDEV = 2.0


@dataclass(frozen=True)
class Monitor:
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class Capture:
    image: Image.Image
    monitor: Monitor

    @property
    def scale_x(self) -> float:
        return self.monitor.width / self.image.width

    @property
    def scale_y(self) -> float:
        return self.monitor.height / self.image.height


def is_wayland() -> bool:
    return sys.platform.startswith("linux") and (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
    ) and not os.environ.get("DISPLAY")


def cursor_position() -> tuple[int, int] | None:
    try:
        import pyautogui

        point = pyautogui.position()
        return int(point.x), int(point.y)
    except Exception:
        return None


def _monitor_under(point: tuple[int, int] | None, monitors: list[dict]) -> dict:
    physical = monitors[1:] or monitors
    if point is not None:
        for mon in physical:
            if mon["left"] <= point[0] < mon["left"] + mon["width"] and mon["top"] <= point[1] < mon["top"] + mon["height"]:
                return mon
    return physical[0]


def looks_blank(image: Image.Image) -> bool:
    small = np.asarray(image.convert("L").resize((96, 54)), dtype=np.float32)
    return float(small.std()) < BLANK_STDDEV


def capture(point: tuple[int, int] | None = None, reject_blank: bool = True) -> Capture:
    if is_wayland():
        raise CapriError(Code.WAYLAND_UNSUPPORTED)
    try:
        with mss.mss() as grabber:
            mon = _monitor_under(point if point is not None else cursor_position(), grabber.monitors)
            shot = grabber.grab(mon)
            image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    except CapriError:
        raise
    except Exception as error:
        raise CapriError(Code.SCREEN_CAPTURE_FAILED, str(error)) from error
    if reject_blank and looks_blank(image):
        raise CapriError(Code.SCREEN_CAPTURE_BLANK)
    return Capture(image=image, monitor=Monitor(mon["left"], mon["top"], mon["width"], mon["height"]))


def changed_percent(before: Image.Image | None, after: Image.Image) -> float | None:
    """Share of the screen (percent) that differs between two screenshots, on a small grey copy."""
    if before is None or before.size != after.size:
        return None
    a = np.asarray(before.convert("L").resize((320, 180)), dtype=np.int16)
    b = np.asarray(after.convert("L").resize((320, 180)), dtype=np.int16)
    return round(float((np.abs(a - b) > 12).mean() * 100), 3)
