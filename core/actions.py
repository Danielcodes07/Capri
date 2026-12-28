"""Click, type, key and scroll at a point chosen in screenshot pixels.

Screenshot pixels are mapped to screen coordinates at runtime, so Windows
display scaling, macOS Retina and multi-monitor setups are handled the same way.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Literal, Protocol

from core.errors import CapriError, Code
from core.screen import Capture

ActionKind = Literal["click", "double_click", "right_click", "type", "key", "scroll"]
MOVE_SECONDS = 0.25
SETTLE_SECONDS = 0.5
TYPE_CHUNK = 12          # characters between stop checks
TYPE_INTERVAL_S = 0.02
PASTE_SETTLE_S = 0.15
TYPABLE = set(map(chr, range(32, 127))) | {"\n", "\t"}


def type_text(executor: "Executor", text: str, should_stop) -> None:
    """Type in short pieces so Esc or the stop hotkey can end it partway."""
    for start in range(0, len(text), TYPE_CHUNK):
        if should_stop():
            raise CapriError(Code.INTERRUPTED, "stop requested while typing")
        executor.perform("type", None, None, None, text=text[start:start + TYPE_CHUNK])


@dataclass(frozen=True)
class ScreenPoint:
    x: int
    y: int


def to_screen(capture: Capture, px: int, py: int, logical_size: tuple[int, int] | None, primary_size: tuple[int, int] | None) -> ScreenPoint:
    """Map a pixel in the captured image to the coordinate space pyautogui uses."""
    sx = capture.monitor.left + px * capture.scale_x
    sy = capture.monitor.top + py * capture.scale_y
    if logical_size and primary_size and primary_size[0] and primary_size[1]:
        sx *= logical_size[0] / primary_size[0]
        sy *= logical_size[1] / primary_size[1]
    return ScreenPoint(round(sx), round(sy))


class Executor(Protocol):
    name: str

    def perform(self, kind: ActionKind, capture: Capture | None, px: int | None, py: int | None, text: str = "") -> ScreenPoint | None: ...


@dataclass
class DryRunExecutor:
    """Records what would have happened. Never touches the mouse or keyboard."""

    name: str = "dry_run"
    performed: list[dict] = field(default_factory=list)

    def perform(self, kind: ActionKind, capture: Capture | None, px: int | None, py: int | None, text: str = "") -> ScreenPoint | None:
        self.performed.append({"kind": kind, "px": px, "py": py, "text": text})
        return None


class RealExecutor:
    name = "real"

    def __init__(self) -> None:
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.05
        self._gui = pyautogui

    def _sizes(self) -> tuple[tuple[int, int], tuple[int, int] | None]:
        import mss

        logical = tuple(self._gui.size())
        with mss.mss() as grabber:
            primary = next((m for m in grabber.monitors[1:] if m["left"] == 0 and m["top"] == 0), None)
        return logical, (primary["width"], primary["height"]) if primary else None  # type: ignore[return-value]

    def _paste(self, text: str) -> None:
        """Accents and other alphabets can't be typed key by key everywhere: paste them, then put back the
        clipboard's previous text."""
        import sys

        import pyperclip

        try:
            previous = pyperclip.paste()
        except pyperclip.PyperclipException:
            previous = None
        pyperclip.copy(text)
        self._gui.hotkey("command" if sys.platform == "darwin" else "ctrl", "v")
        time.sleep(PASTE_SETTLE_S)
        if previous is not None:
            pyperclip.copy(previous)

    def perform(self, kind: ActionKind, capture: Capture | None, px: int | None, py: int | None, text: str = "") -> ScreenPoint | None:
        gui = self._gui
        point = None
        try:
            if kind in ("click", "double_click", "right_click", "scroll"):
                if capture is None or px is None or py is None:
                    raise CapriError(Code.ACTION_FAILED, f"{kind} needs a target")
                logical, primary = self._sizes()
                point = to_screen(capture, px, py, logical, primary)
                gui.moveTo(point.x, point.y, duration=MOVE_SECONDS)
                if kind == "click":
                    gui.click()
                elif kind == "double_click":
                    gui.doubleClick()
                elif kind == "right_click":
                    gui.rightClick()
                else:
                    gui.scroll(int(text or "-5"))
            elif kind == "type":
                if set(text) <= TYPABLE:
                    gui.typewrite(text, interval=TYPE_INTERVAL_S)
                else:
                    self._paste(text)
                return None  # typing is checked once at the end, not after each piece
            elif kind == "key":
                gui.hotkey(*[k.strip() for k in text.split("+") if k.strip()])
            time.sleep(SETTLE_SECONDS)
        except gui.FailSafeException as error:
            raise CapriError(Code.INTERRUPTED, "mouse moved to a screen corner (failsafe)") from error
        except CapriError:
            raise
        except Exception as error:
            raise CapriError(Code.ACTION_FAILED, str(error)) from error
        return point
