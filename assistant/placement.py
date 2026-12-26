"""Pop-up geometry as pure functions over plain rectangles (unit-tested).

Always computed from the monitor's usable area (Qt availableGeometry), which
already excludes the taskbar, Dock, menu bar and Linux panels.
"""
from __future__ import annotations

from dataclasses import dataclass

from assistant import theme


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h


def safe_area(available: Rect, full: Rect) -> Rect:
    """Shrink the usable area when the OS reserves nothing (auto-hide taskbar, some Linux/Wayland)."""
    top = available.y
    bottom = available.bottom
    if available.bottom >= full.bottom:
        bottom = full.bottom - theme.SAFE_EDGE_MARGIN
    if available.y <= full.y and available == full:
        top = full.y + theme.SAFE_EDGE_MARGIN // 2
    return Rect(available.x, top, available.w, max(200, bottom - top))


def popup_width(area: Rect, monitor_width: int) -> int:
    wanted = round(monitor_width * theme.WIDTH_FRACTION)
    clamped = max(theme.MIN_WIDTH, min(theme.MAX_WIDTH, wanted))
    return min(clamped, area.w - 2 * 16)


def max_height(area: Rect) -> int:
    return round(area.h * theme.MAX_HEIGHT_FRACTION)


def default_anchor(area: Rect, width: int) -> tuple[int, int]:
    """Top-left x and the bottom edge y of the pop-up's default position (bottom-centre)."""
    return area.x + (area.w - width) // 2, area.bottom - theme.BOTTOM_GAP


def place(area: Rect, width: int, height: int, anchor: tuple[int, int] | None) -> Rect:
    """Clamp a bottom-anchored pop-up fully inside the usable area."""
    height = min(height, max_height(area))
    x, bottom = anchor if anchor is not None else default_anchor(area, width)
    x = max(area.x, min(x, area.right - width))
    bottom = max(area.y + height, min(bottom, area.bottom - theme.BOTTOM_GAP // 2))
    return Rect(x, bottom - height, width, height)
