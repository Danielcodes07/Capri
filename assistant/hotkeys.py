"""Global hotkeys matched by key name, not by pynput's GlobalHotKeys.

pynput's GlobalHotKeys never fires for combos containing <space> on Windows (its canonical form of
the space key differs from the parsed one), and holding Ctrl turns letter chars into control codes.
This matcher compares normalised names: modifiers lose their _l/_r side, special keys use their
Key name, and printable keys use the virtual-key code so Ctrl+letter still reads as the letter.
"""
from __future__ import annotations

import logging
from typing import Callable

log = logging.getLogger("capri.hotkeys")

MODIFIER_ALIASES = {"ctrl_l": "ctrl", "ctrl_r": "ctrl", "shift_l": "shift", "shift_r": "shift",
                    "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt", "cmd_l": "cmd", "cmd_r": "cmd"}


class HotkeyFormatError(ValueError):
    pass


def parse_combo(combo: str) -> frozenset[str]:
    """'<ctrl>+<shift>+<space>' or '<ctrl>+k' -> {'ctrl', 'shift', 'space'} / {'ctrl', 'k'}."""
    parts = [p.strip().lower() for p in combo.split("+")]
    names = set()
    for part in parts:
        if part.startswith("<") and part.endswith(">") and len(part) > 2:
            name = part[1:-1]
        elif len(part) == 1:
            name = part
        else:
            raise HotkeyFormatError(f"cannot read hotkey part {part!r} in {combo!r}")
        names.add(MODIFIER_ALIASES.get(name, name))
    if len(names) < 2:
        raise HotkeyFormatError(f"hotkey {combo!r} needs a modifier and a key")
    return frozenset(names)


def key_name(key) -> str | None:
    """Normalise a pynput key to the names parse_combo uses."""
    name = getattr(key, "name", None)
    if name:  # a pynput Key enum member
        return MODIFIER_ALIASES.get(name, name)
    vk = getattr(key, "vk", None)
    if vk is not None and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
        return chr(vk).lower()
    char = getattr(key, "char", None)
    if char and char.isprintable():
        return char.lower()
    return None


class HotkeyMatcher:
    """Pure matching state: feed press/release names, get the callback to fire (once per press)."""

    def __init__(self, bindings: dict[str, Callable[[], None]]):
        self.bindings = {parse_combo(combo): callback for combo, callback in bindings.items()}
        self.held: set[str] = set()
        self.fired: set[frozenset[str]] = set()

    def press(self, name: str | None) -> Callable[[], None] | None:
        if name is None:
            return None
        self.held.add(name)
        for combo, callback in self.bindings.items():
            if combo <= self.held and combo not in self.fired:
                self.fired.add(combo)
                return callback
        return None

    def release(self, name: str | None) -> None:
        if name is None:
            return
        self.held.discard(name)
        self.fired = {combo for combo in self.fired if combo <= self.held}


class GlobalHotkeys:
    def __init__(self, bindings: dict[str, Callable[[], None]]):
        self.matcher = HotkeyMatcher(bindings)
        self.listener = None

    def start(self) -> None:
        from pynput import keyboard

        def on_press(key):
            callback = self.matcher.press(key_name(key))
            if callback is not None:
                try:
                    callback()
                except Exception:
                    log.exception("hotkey callback failed")

        def on_release(key):
            self.matcher.release(key_name(key))

        self.listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self.listener.start()

    def stop(self) -> None:
        if self.listener is not None:
            self.listener.stop()
            self.listener = None
