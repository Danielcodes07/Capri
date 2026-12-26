"""Bring a window to the foreground on Windows despite the foreground lock.

Windows only lets the process that received the last input event take the foreground. A global
hotkey seen through a low-level keyboard hook does not count, so a plain activateWindow() leaves
the keyboard in the previous app while our pop-up looks focused. Attaching our input queue to the
foreground thread for the duration of SetForegroundWindow is the documented way around it.
"""
from __future__ import annotations

import sys


def force_foreground(hwnd: int) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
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
    user32.SetFocus.argtypes = [wintypes.HWND]

    target = wintypes.HWND(hwnd)
    foreground = user32.GetForegroundWindow()
    if foreground == hwnd:
        return True
    our_thread = kernel32.GetCurrentThreadId()
    their_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = bool(their_thread and their_thread != our_thread
                    and user32.AttachThreadInput(our_thread, their_thread, True))
    try:
        user32.BringWindowToTop(target)
        ok = bool(user32.SetForegroundWindow(target))
        user32.SetFocus(target)
    finally:
        if attached:
            user32.AttachThreadInput(our_thread, their_thread, False)
    return ok
