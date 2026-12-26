"""Lagoon theme: the single source for every colour and size in the assistant."""
from __future__ import annotations

TEAL = "#00C2A8"
MINT = "#3DDC97"
GOLD = "#F4E285"
GRADIENT = (TEAL, MINT, GOLD)

PANEL_RGB = (15, 20, 24)
PANEL_ALPHA = 0.93
PANEL_OPAQUE = "#0F1418"
PANEL_RAISED = "#18222A"
PANEL_BORDER = "#24323C"
TEXT = "#E8F1F2"
TEXT_MUTED = "#9DB0B6"
TEXT_ON_ACCENT = "#06221D"
DANGER = "#FF8A7A"

FONT_FAMILY = "Segoe UI, Inter, Helvetica Neue, Arial, sans-serif"
FONT_PX = 15
SMALL_PX = 12

RADIUS = 18
PILL_MAX_RADIUS = 84      # capsule ends: radius = half the panel height, capped once an answer makes it tall
PILL_ROW_EDGE_PX = 14     # how far below the top edge the first row's corners sit (for side padding)
INPUT_MAX_RADIUS = 22     # one line: a full pill; taller (multi-line) boxes keep this corner radius
INPUT_SIDE_PAD = 12       # keeps the text clear of the pill's rounded ends
BORDER_PX = 2
GLOW_PX = 3

WIDTH_FRACTION = 0.50
MIN_WIDTH = 560
MAX_WIDTH = 1000
MAX_HEIGHT_FRACTION = 0.60
BOTTOM_GAP = 20
SAFE_EDGE_MARGIN = 48
DRAG_BAR_HEIGHT = 22
ICON_BUTTON = 36
THUMB_HEIGHT = 34

OPEN_MS = 240
CLOSE_MS = 160
SLIDE_PX = 18
PULSE_MS = 2200
THINK_CYCLE_MS = 1800
RECAPTURE_SETTLE_MS = 180
GLASS_FPS = 20            # the water moves slowly; 20 fps looks smooth
GLASS_ACTIVE_S = 4.0      # the water keeps moving this long after the last stir (open, typing, hover, answer)
GLASS_SETTLE_S = 2.5      # then slows to a stop over this long, and redraws stop (saves CPU)
GLASS_CALM_RIPPLE = 0.45  # ripple strength left in the still water, as a fraction of full


def pill_radius(panel_height: float) -> float:
    return max(RADIUS, min(panel_height / 2, PILL_MAX_RADIUS))


def pill_side_margin(radius: float) -> int:
    """Horizontal padding that keeps the first and last rows inside the capsule's curved ends."""
    depth = max(0.0, radius - PILL_ROW_EDGE_PX)
    curve_inset = radius - (radius * radius - depth * depth) ** 0.5
    return int(curve_inset) + 10


def panel_rgba(alpha: float = PANEL_ALPHA) -> str:
    r, g, b = PANEL_RGB
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def stylesheet(translucent: bool) -> str:
    panel = panel_rgba() if translucent else PANEL_OPAQUE
    return f"""
    #panel {{ background: {panel}; border-radius: {RADIUS}px; }}
    QWidget {{ color: {TEXT}; font-family: {FONT_FAMILY}; font-size: {FONT_PX}px; }}
    #usingLabel {{ color: {TEXT_MUTED}; font-size: {SMALL_PX + 1}px; }}
    #chip {{ background: {PANEL_RAISED}; border: 1px solid {PANEL_BORDER}; border-radius: 12px; padding: 2px 8px; }}
    #status {{ color: {TEXT_MUTED}; font-size: {SMALL_PX}px; }}
    #error {{ color: {DANGER}; font-size: {SMALL_PX + 1}px; }}
    QTextBrowser#answer {{ background: transparent; border: none; selection-background-color: {TEAL};
                           selection-color: {TEXT_ON_ACCENT}; }}
    QPlainTextEdit#input {{ background: transparent; border: none; padding: 7px 0px;
                            selection-background-color: {TEAL}; selection-color: {TEXT_ON_ACCENT}; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {PANEL_BORDER}; border-radius: 4px; min-height: 24px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QToolTip {{ background: {PANEL_RAISED}; color: {TEXT}; border: 1px solid {PANEL_BORDER}; }}
    """
