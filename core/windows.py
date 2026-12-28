"""Open windows, through pywinctl: find one by name, bring it forward, minimise, maximise, restore or close it.

Capri's own windows are never listed, so the agent can't act on itself.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import time
from dataclasses import dataclass

log = logging.getLogger("capri.windows")

SKIP_TITLES = {"program manager", "windows input experience", "microsoft text input application"}
CURRENT_WINDOW = {"", "this", "it", "this window", "the window", "current window", "the current window",
                  "this app", "the app", "this program", "active window", "the active window"}
NAME_SUFFIXES = re.compile(r"\s+(?:window|app|application|program|tab)$", re.IGNORECASE)
ACTION_WAIT_S = 3.0
MAX_LISTED = 4


class WindowError(Exception):
    """Raised with a short, user-facing reason."""


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str
    app: str
    box: tuple[int, int, int, int] = (0, 0, 0, 0)   # left, top, width, height in screen pixels


def _pywinctl():
    try:
        import pywinctl
    except Exception as error:  # noqa: BLE001 (missing package or no display server)
        raise WindowError("Window control isn't available on this computer.") from error
    if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
        raise WindowError("Wayland doesn't let apps control other windows. Log in with an X11 session to use this.")
    return pywinctl


def _app_name(window) -> str:
    if sys.platform != "win32":
        return window.getAppName() or ""
    import win32api
    import win32con
    import win32process

    handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, window.getPID())
    try:
        return os.path.basename(win32process.GetModuleFileNameEx(handle, 0))
    finally:
        win32api.CloseHandle(handle)


def _info(window) -> WindowInfo:
    try:
        app = _app_name(window)
    except Exception:  # noqa: BLE001 (protected or exited process)
        app = ""
    try:
        box = (int(window.left), int(window.top), int(window.width), int(window.height))
    except Exception:  # noqa: BLE001
        box = (0, 0, 0, 0)
    return WindowInfo(int(window.getHandle()), str(window.title or ""), re.sub(r"\.exe$", "", app, flags=re.I), box)


def _is_ours(window) -> bool:
    try:
        return window.getPID() == os.getpid()
    except Exception:  # noqa: BLE001
        return False


class Windows:
    """The real desktop. Tests use a fake with the same methods."""

    def _all(self) -> list:
        """Visible, titled windows that aren't Capri's, front-most first."""
        pwc = _pywinctl()
        if sys.platform == "win32":
            candidates = []
            for handle in _top_level_windows():
                try:
                    candidates.append(pwc.Window(handle))
                except Exception:  # noqa: BLE001
                    continue
        else:
            candidates = pwc.getAllWindows()
        out = []
        for window in candidates:
            try:
                title = (window.title or "").strip()
                if not title or title.lower() in SKIP_TITLES or _is_ours(window) or not window.isVisible:
                    continue
                if window.width < 40 or window.height < 40:
                    continue
                out.append(window)
            except Exception:  # noqa: BLE001 (windows close while we look)
                continue
        return out

    def list(self) -> list[WindowInfo]:
        return [_info(w) for w in self._all()]

    def _by_handle(self, handle: int):
        return next((w for w in self._all() if int(w.getHandle()) == handle), None)

    def active(self) -> WindowInfo | None:
        """The focused window, or None when it is Capri's or there is none."""
        window = _pywinctl().getActiveWindow()
        if window is None or _is_ours(window):
            return None
        return _info(window)

    def exists(self, handle: int) -> bool:
        return self._by_handle(handle) is not None

    def activate(self, handle: int) -> bool:
        window = self._by_handle(handle)
        if window is None:
            return False
        if window.isMinimized:
            window.restore()
        if sys.platform == "win32":
            _force_foreground(handle)
        else:
            window.activate()
        deadline = time.monotonic() + ACTION_WAIT_S
        while time.monotonic() < deadline:
            active = self.active()
            if active is not None and active.handle == handle:
                return True
            time.sleep(0.1)
        return False

    def act(self, handle: int, action: str) -> bool:
        """close / minimize / maximize / restore / focus, then wait until the window says it happened."""
        window = self._by_handle(handle)
        if window is None:
            return action == "close"
        if action == "focus":
            return self.activate(handle)
        {"close": window.close, "minimize": window.minimize, "maximize": window.maximize,
         "restore": window.restore}[action]()
        deadline = time.monotonic() + ACTION_WAIT_S
        while time.monotonic() < deadline:
            current = self._by_handle(handle)
            if action == "close" and current is None:
                return True
            if current is not None and ((action == "minimize" and current.isMinimized)
                                        or (action == "maximize" and current.isMaximized)
                                        or (action == "restore" and not current.isMinimized and not current.isMaximized)):
                return True
            time.sleep(0.15)
        return False


def name_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def find_window(name: str, windows: list[WindowInfo], current: WindowInfo | None) -> WindowInfo:
    """Exactly one window called `name`, or the current one. Raises WindowError naming the problem."""
    key = NAME_SUFFIXES.sub("", name.strip().lower()).removeprefix("the ").strip()
    if key in CURRENT_WINDOW or name.strip().lower() in CURRENT_WINDOW:
        if current is None:
            raise WindowError("I couldn't tell which window you mean. Name it, for example `close Notepad`.")
        return current
    want = name_words(key)
    if not want:
        raise WindowError("Tell me which window, for example `minimise Chrome`.")

    def has_words(text: str) -> bool:
        words = name_words(text)
        return any(words[k:k + len(want)] == want for k in range(len(words) - len(want) + 1))

    by_app = [w for w in windows if name_words(w.app) == want]
    by_title = [w for w in windows if has_words(w.title) or has_words(w.app)]
    matches = by_app if len(by_app) == 1 else by_title
    if len(matches) == 1:
        return matches[0]
    if not matches:
        open_now = ", ".join(f"“{w.title}”" for w in windows[:MAX_LISTED])
        raise WindowError(f"I couldn't find an open window called “{name.strip()}”."
                          + (f" Open now: {open_now}." if open_now else ""))
    if current is not None and current in matches:
        return current  # "close Chrome" with two Chrome windows: the one you're looking at
    listed = ", ".join(f"“{w.title}”" for w in matches[:MAX_LISTED])
    raise WindowError(f"More than one window matches “{name.strip()}”: {listed}. Use more of the title.")


def _top_level_windows() -> list[int]:
    """Top-level app windows in front-to-back order: no child controls, tool windows, owned pop-ups or hidden
    (cloaked) Store-app frames."""
    import ctypes
    from ctypes import wintypes

    import win32con
    import win32gui

    dwm = ctypes.WinDLL("dwmapi")
    handles: list[int] = []

    def cloaked(hwnd: int) -> bool:
        value = wintypes.DWORD(0)
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), ctypes.sizeof(value))  # DWMWA_CLOAKED
        return bool(value.value)

    def visit(hwnd: int, _extra) -> bool:
        if (win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd)
                and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                and not win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW
                and not cloaked(hwnd)):
            handles.append(hwnd)
        return True

    win32gui.EnumWindows(visit, None)
    return handles


def _force_foreground(hwnd: int) -> bool:
    """SetForegroundWindow with the usual AttachThreadInput step, so Windows' foreground lock allows it."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    foreground = user32.GetForegroundWindow()
    our_thread = kernel32.GetCurrentThreadId()
    their_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = bool(their_thread and their_thread != our_thread and user32.AttachThreadInput(our_thread, their_thread, True))
    try:
        user32.BringWindowToTop(wintypes.HWND(hwnd))
        return bool(user32.SetForegroundWindow(wintypes.HWND(hwnd)))
    finally:
        if attached:
            user32.AttachThreadInput(our_thread, their_thread, False)
