"""Open a mock-app page in a fresh, visible browser window (benchmark side only)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

WINDOWS_CANDIDATES = (
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
)
MAC_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)
LINUX_NAMES = ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")


def find_chromium() -> str | None:
    override = os.environ.get("CAPRI_BROWSER")
    if override and Path(override).exists():
        return override
    if sys.platform == "win32":
        for raw in WINDOWS_CANDIDATES:
            path = Path(os.path.expandvars(raw))
            if path.is_file():
                return str(path)
    elif sys.platform == "darwin":
        for raw in MAC_CANDIDATES:
            if Path(raw).exists():
                return raw
    for name in LINUX_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


@dataclass
class BrowserWindow:
    process: subprocess.Popen | None
    profile: Path | None

    def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self.profile is not None:
            time.sleep(0.5)
            shutil.rmtree(self.profile, ignore_errors=True)


def open_page(url: str) -> BrowserWindow:
    binary = find_chromium()
    if binary is None:
        webbrowser.open(url, new=1)
        return BrowserWindow(process=None, profile=None)
    profile = Path(tempfile.mkdtemp(prefix="capri-browser-"))
    process = subprocess.Popen(
        [
            binary,
            f"--app={url}",
            "--start-maximized",
            "--new-window",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            *(["--inprivate"] if "msedge" in Path(binary).name.lower() else ["--incognito"]),
            "--disable-sync",
            "--disable-features=Translate,msImplicitSignin,msEdgeSidebarV2,EdgeCollections,msShowSignInPrompt",
            f"--user-data-dir={profile}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return BrowserWindow(process=process, profile=profile)
