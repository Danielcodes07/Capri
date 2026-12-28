"""Steps that need no on-screen search: open a website, a search, an app or a folder; act on a window; press keys,
scroll, or type where the cursor is. Each asks first when it should, and checks that it worked.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image

from agent.loop import Approval, Approver
from core.actions import Executor, type_text
from core.errors import CapriError, Code
from core.intent import Step, display_url, key_label
from core.launcher import LaunchError, Launcher, Resolved, search_url
from core.logging_utils import RunLogger
from core.safety import sensitive_reason
from core.screen import Capture, changed_percent
from core.windows import WindowError, WindowInfo, Windows, find_window

log = logging.getLogger("capri.direct")

URL_WAIT_STEPS_S = (0.4, 0.6, 0.8, 1.0, 1.5, 2.0, 2.0, 2.0)               # about 10 s
APP_WAIT_STEPS_S = (0.5, 0.8, 1.0, 1.5, 2.0, 2.0, 2.0, 3.0, 3.0, 4.0)     # about 20 s: Office apps are slow
OPENED_PERCENT = 1.5
MOVED_PERCENT = 0.05
FOCUS_KEY_SETTLE_S = 0.2
SCROLL_CLICKS = 5
DONE_VERBS = {"close": "Closed", "minimize": "Minimised", "maximize": "Maximised", "restore": "Restored",
              "focus": "Switched to"}
ASK_VERBS = {"close": "Close", "minimize": "Minimise", "maximize": "Maximise", "restore": "Restore",
             "focus": "Switch to"}


@dataclass
class Desk:
    """What direct steps act on. Tests pass fakes."""
    launcher: Launcher
    windows: Windows
    executor: Executor
    capture_screen: Callable[[], Capture]
    approve: Approver | None = None
    should_stop: Callable[[], bool] = lambda: False
    work_window: Callable[[], WindowInfo | None] = lambda: None   # where typing and keys go when no window is named


def _short(text: str, size: int = 50) -> str:
    return text if len(text) <= size else text[: size - 1] + "…"


def run_direct(step: Step, desk: Desk, logger: RunLogger) -> dict:
    """Run one step. Returns {"status": "unresolved"} for an app that isn't installed, so the caller can look for
    it on screen instead."""
    logger.event("goal", step=step.describe(), step_kind=step.kind)
    try:
        return HANDLERS[step.kind](step, desk, logger)
    except (LaunchError, WindowError) as error:
        return logger.finish("stop", str(error), say=str(error))
    except CapriError as error:
        status = "interrupted" if error.code == Code.INTERRUPTED else "error"
        return logger.finish(status, error.user_message)
    except Exception as error:  # noqa: BLE001
        log.exception("direct step crashed")
        return logger.finish("error", f"crashed: {error!r}; nothing further was done")


def _asked(desk: Desk, step: Step, summary: str, window_title: str = "") -> bool:
    if desk.approve is None:
        return True
    sensitive = step.sensitive or sensitive_reason(window_title) or ("a sign-in or password step" if step.secret else "")
    return bool(desk.approve(Approval(step.kind, summary, sensitive=sensitive)))


def _declined(logger: RunLogger) -> dict:
    return logger.finish("stop", "the user did not approve the action", declined=True)


def _wait(desk: Desk, before: Image.Image, pauses: tuple[float, ...], threshold: float,
          also: Callable[[], bool] = lambda: False) -> float | None:
    """Seconds until the screen changed (or `also` said yes), or None if it never did."""
    waited = 0.0
    for pause in pauses:
        if desk.should_stop():
            raise CapriError(Code.INTERRUPTED, "stop requested")
        time.sleep(pause)
        waited += pause
        changed = changed_percent(before, desk.capture_screen().image)
        if (changed is not None and changed >= threshold) or also():
            return round(waited, 1)
    return None


def _handles(desk: Desk) -> set[int]:
    try:
        return {w.handle for w in desk.windows.list()}
    except WindowError:
        return set()


def _open_url(step: Step, desk: Desk, logger: RunLogger) -> dict:
    url = step.target if step.kind == "open_url" else search_url(step.text, step.target)
    if not _asked(desk, step, step.describe()):
        return _declined(logger)
    before = desk.capture_screen().image
    desk.launcher.open_url(url, step.browser)
    seconds = _wait(desk, before, URL_WAIT_STEPS_S, OPENED_PERCENT)
    shown = display_url(url)
    if seconds is None:
        return logger.finish("stop", "nothing changed on screen after asking the browser to open it",
                             say=f"I asked the browser to open {shown}, but I couldn't see it open.")
    say = (f"Opened {shown}." if step.kind == "open_url"
           else f"Searched {step.target.title() if step.target else 'the web'} for “{_short(step.text, 40)}”.")
    return logger.finish("done", f"the screen changed after {seconds}s", say=say, url=url)


def existing_window(name: str, windows: list[WindowInfo]) -> WindowInfo | None:
    """The one open window of an app ('Word' -> 'Report.docx - Word'), if there is exactly one."""
    low = name.lower()
    matches = [w for w in windows if w.title.lower().endswith(" - " + low) or w.title.lower() == low
               or w.app.lower() == low.replace(" ", "")]
    return matches[0] if len(matches) == 1 else None


def _open_app(step: Step, desk: Desk, logger: RunLogger) -> dict:
    resolved = desk.launcher.resolve(list(step.names))
    if resolved is None:
        logger.event("not_installed", names=list(step.names), note="looking for it on screen instead")
        return {"status": "unresolved"}
    if resolved.kind == "site":
        site = Step("open_url", said=step.said, target=resolved.command, sensitive=step.sensitive)
        return _open_url(site, desk, logger)
    try:
        windows = desk.windows.list() if resolved.kind == "app" else []
    except WindowError:
        windows = []
    existing = existing_window(resolved.name, windows)
    summary = f"Switch to {existing.title}" if existing else f"Open {resolved.name}"
    if not _asked(desk, step, summary):
        return _declined(logger)
    if existing is not None and desk.windows.activate(existing.handle):
        return logger.finish("done", "it was already open; brought it to the front", say=f"Switched to {resolved.name}.")
    return _launch(resolved, desk, logger)


def _launch(resolved: Resolved, desk: Desk, logger: RunLogger) -> dict:
    before = desk.capture_screen().image
    known = _handles(desk)
    desk.launcher.open(resolved)
    seconds = _wait(desk, before, APP_WAIT_STEPS_S, OPENED_PERCENT, also=lambda: bool(_handles(desk) - known))
    if seconds is None:
        return logger.finish("stop", "no new window appeared",
                             say=f"I started {resolved.name}, but no window appeared. It may still be loading.")
    return logger.finish("done", f"a new window appeared after {seconds}s", say=f"Opened {resolved.name}.",
                         command=resolved.command)


def _window(step: Step, desk: Desk, logger: RunLogger) -> dict:
    if step.text == "show_desktop":
        if not _asked(desk, step, "Show the desktop"):
            return _declined(logger)
        desk.executor.perform("key", None, None, None, text="win+d")
        return logger.finish("done", "pressed Windows+D", say="Showed the desktop.")
    window = find_window(step.target, desk.windows.list(), desk.work_window())
    if not _asked(desk, step, f"{ASK_VERBS[step.text]} “{_short(window.title)}”"):
        return _declined(logger)
    if desk.windows.act(window.handle, step.text):
        return logger.finish("done", f"{step.text} confirmed by the window list",
                             say=f"{DONE_VERBS[step.text]} “{_short(window.title)}”.")
    if step.text == "close":
        return logger.finish("stop", "the window is still open",
                             say=f"“{_short(window.title)}” is still open. It may be asking whether to save your changes.")
    return logger.finish("stop", f"{step.text} was not confirmed", say=f"I couldn't {ASK_VERBS[step.text].lower()} "
                                                                      f"“{_short(window.title)}”.")


def _target_window(step: Step, desk: Desk) -> WindowInfo:
    if step.window:
        return find_window(step.window, desk.windows.list(), desk.work_window())
    window = desk.work_window()
    if window is None:
        raise WindowError("I couldn't tell which window to use. Click into it first, or name it, "
                          "like `type hello in Notepad`.")
    return window


def _bring_forward(desk: Desk, window: WindowInfo) -> None:
    if not desk.windows.activate(window.handle):
        raise WindowError(f"I couldn't bring “{_short(window.title)}” to the front, so I didn't do anything.")


def _still_in_front(desk: Desk, window: WindowInfo) -> bool:
    active = desk.windows.active()
    return active is not None and active.handle == window.handle


def _key(step: Step, desk: Desk, logger: RunLogger) -> dict:
    window = _target_window(step, desk)
    label = key_label(step.text)
    if not _asked(desk, step, f"Press {label} in “{_short(window.title)}”", window.title):
        return _declined(logger)
    _bring_forward(desk, window)
    desk.executor.perform("key", None, None, None, text=step.text)
    return logger.finish("done", f"pressed {step.text}", say=f"Pressed {label}.")


def _scroll(step: Step, desk: Desk, logger: RunLogger) -> dict:
    window = _target_window(step, desk)
    if not _asked(desk, step, f"Scroll {step.text} in “{_short(window.title)}”", window.title):
        return _declined(logger)
    _bring_forward(desk, window)
    shot = desk.capture_screen()
    left, top, width, height = window.box
    px = round((left + width / 2 - shot.monitor.left) / shot.scale_x)
    py = round((top + height / 2 - shot.monitor.top) / shot.scale_y)
    if not (0 <= px < shot.image.width and 0 <= py < shot.image.height) or width <= 0:
        raise WindowError(f"“{_short(window.title)}” isn't on the screen I can see, so I didn't scroll.")
    clicks = SCROLL_CLICKS * step.amount * (1 if step.text == "up" else -1)
    desk.executor.perform("scroll", shot, px, py, text=str(clicks))
    changed = changed_percent(shot.image, desk.capture_screen().image)
    if changed is None or changed < MOVED_PERCENT:
        return logger.finish("done", "nothing moved", say="Nothing moved. It may already be at the end, "
                                                          "or that part doesn't scroll.")
    return logger.finish("done", f"{changed}% of the screen changed", say=f"Scrolled {step.text}.")


def _type(step: Step, desk: Desk, logger: RunLogger) -> dict:
    window = _target_window(step, desk)
    what = f"the password ({len(step.text)} characters)" if step.secret else f"“{_short(step.text, 40)}”"
    where = "the address bar of " if step.focus_key else ""
    summary = f"Type {what} into {where}“{_short(window.title)}”" + (" and press Enter" if step.enter else "")
    if not _asked(desk, step, summary, window.title):
        return _declined(logger)
    _bring_forward(desk, window)
    if step.focus_key:
        desk.executor.perform("key", None, None, None, text=step.focus_key)
        time.sleep(FOCUS_KEY_SETTLE_S)
    if not _still_in_front(desk, window):
        return logger.finish("stop", "another window came to the front before typing", typed=False,
                             say="Another window came to the front, so I didn't type anything.")
    type_text(desk.executor, step.text, desk.should_stop)
    if not _still_in_front(desk, window):
        logger.event("type", characters=len(step.text), enter=False, secret=step.secret, completed=False)
        return logger.finish("stop", "another window came to the front while typing", typed=True,
                             say="Another window came to the front while I was typing, so I stopped.")
    if step.enter:
        desk.executor.perform("key", None, None, None, text="enter")
    logger.event("type", characters=len(step.text), enter=step.enter, secret=step.secret)  # never the text itself
    typed = "the password" if step.secret else "it"
    return logger.finish("done", "typed with the window in front", typed=True,
                         say=f"Typed {typed} into “{_short(window.title, 40)}”" + (" and pressed Enter." if step.enter else "."))


HANDLERS: dict[str, Callable[[Step, Desk, RunLogger], dict]] = {
    "open_url": _open_url, "search": _open_url, "open_app": _open_app, "window": _window, "key": _key,
    "scroll": _scroll, "type": _type,
}
