import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant import theme  # noqa: E402
from assistant.placement import Rect, place, popup_width, safe_area  # noqa: E402

FULL = Rect(0, 0, 1920, 1080)
WITH_TASKBAR = Rect(0, 0, 1920, 1032)


def test_width_is_half_the_monitor_clamped_to_limits():
    assert popup_width(WITH_TASKBAR, 1920) == 960
    assert popup_width(Rect(0, 0, 3440, 1400), 3440) == theme.MAX_WIDTH
    assert popup_width(Rect(0, 0, 1000, 700), 1000) == theme.MIN_WIDTH


def test_default_position_is_bottom_centre_above_the_taskbar():
    rect = place(WITH_TASKBAR, 960, 120, None)
    assert rect.x == 480 and rect.right == 1440
    assert rect.bottom == WITH_TASKBAR.bottom - theme.BOTTOM_GAP


def test_auto_hide_taskbar_keeps_a_safe_margin_from_the_bottom_edge():
    area = safe_area(FULL, FULL)
    rect = place(area, 960, 120, None)
    assert FULL.bottom - rect.bottom >= theme.SAFE_EDGE_MARGIN


def test_growing_answer_moves_the_top_up_and_keeps_the_bottom():
    small = place(WITH_TASKBAR, 960, 120, None)
    big = place(WITH_TASKBAR, 960, 400, None)
    assert big.bottom == small.bottom and big.y < small.y


def test_height_never_exceeds_sixty_percent_of_the_usable_area():
    rect = place(WITH_TASKBAR, 960, 5000, None)
    assert rect.h == round(WITH_TASKBAR.h * theme.MAX_HEIGHT_FRACTION)


def test_a_dragged_position_off_screen_is_clamped_back_inside():
    rect = place(WITH_TASKBAR, 960, 200, (5000, 9000))
    assert rect.right <= WITH_TASKBAR.right and rect.bottom <= WITH_TASKBAR.bottom
    rect = place(WITH_TASKBAR, 960, 200, (-500, -500))
    assert rect.x >= 0 and rect.y >= 0


def test_taskbar_on_the_left_or_top_is_respected():
    left_bar = Rect(60, 0, 1860, 1080)
    rect = place(left_bar, 930, 150, (0, 900))
    assert rect.x >= 60
    top_bar = Rect(0, 48, 1920, 1032)
    rect = place(top_bar, 960, 600, (480, 300))
    assert rect.y >= 48
