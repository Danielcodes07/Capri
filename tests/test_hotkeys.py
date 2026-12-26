import pytest

from assistant.hotkeys import HotkeyFormatError, HotkeyMatcher, parse_combo


def test_parse_combo_normalises_sides_and_case():
    assert parse_combo("<ctrl>+<shift>+<space>") == {"ctrl", "shift", "space"}
    assert parse_combo("<Ctrl_L>+K") == {"ctrl", "k"}


@pytest.mark.parametrize("bad", ["space", "<ctrl>", "<ctrl>+spacebar"])
def test_parse_combo_rejects_unreadable_hotkeys(bad):
    with pytest.raises(HotkeyFormatError):
        parse_combo(bad)


def test_matcher_fires_once_per_press_and_again_after_release():
    hits = []
    m = HotkeyMatcher({"<ctrl>+<shift>+<space>": lambda: hits.append(1)})
    for name in ("ctrl", "shift"):
        assert m.press(name) is None
    m.press("space")()
    assert m.press("space") is None  # key repeat while held does not refire
    m.release("space")
    m.press("space")()
    assert hits == [1, 1]


def test_matcher_ignores_partial_combo():
    m = HotkeyMatcher({"<ctrl>+<alt>+<esc>": lambda: None})
    m.press("ctrl")
    assert m.press("esc") is None
