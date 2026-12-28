"""Open websites, web searches, apps and folders through the operating system: faster and surer than finding an icon.

Only http and https addresses are opened. Apps are found by name in the installed-apps list (Windows' Start menu
"All apps"), with `open -a` (macOS) or on the PATH (Linux), then among the files and shortcuts on the desktop;
nothing is guessed when two match.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

log = logging.getLogger("capri.launcher")

SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com", "google docs": "https://docs.google.com",
    "wikipedia": "https://www.wikipedia.org", "amazon": "https://www.amazon.com", "netflix": "https://www.netflix.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "twitter": "https://x.com", "reddit": "https://www.reddit.com", "linkedin": "https://www.linkedin.com",
    "github": "https://github.com", "bing": "https://www.bing.com", "duckduckgo": "https://duckduckgo.com",
    "whatsapp web": "https://web.whatsapp.com", "outlook.com": "https://outlook.live.com",
}
SEARCH_URLS: dict[str, str] = {
    "google": "https://www.google.com/search?q={}", "youtube": "https://www.youtube.com/results?search_query={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}", "amazon": "https://www.amazon.com/s?k={}",
    "bing": "https://www.bing.com/search?q={}", "duckduckgo": "https://duckduckgo.com/?q={}",
    "github": "https://github.com/search?q={}", "reddit": "https://www.reddit.com/search/?q={}",
    "maps": "https://www.google.com/maps/search/{}", "google maps": "https://www.google.com/maps/search/{}",
    "spotify": "https://open.spotify.com/search/{}", "images": "https://www.google.com/search?tbm=isch&q={}",
}
SEARCH_HOSTS = {"youtube.com": "youtube", "wikipedia.org": "wikipedia", "amazon.com": "amazon", "google.com": "google",
                "bing.com": "bing", "duckduckgo.com": "duckduckgo", "github.com": "github", "reddit.com": "reddit",
                "maps.google.com": "maps", "spotify.com": "spotify"}
BROWSERS = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
            "firefox": "firefox.exe", "mozilla firefox": "firefox.exe", "brave": "brave.exe", "opera": "opera.exe"}
MAC_BROWSERS = {"chrome.exe": "Google Chrome", "msedge.exe": "Microsoft Edge", "firefox.exe": "Firefox",
                "brave.exe": "Brave Browser", "opera.exe": "Opera"}
URL_LIKE = re.compile(r"^(?:https?://)?(?:www\.)?[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9-]+)*\.[a-z]{2,}"
                      r"(?::\d{1,5})?(?:[/?#]\S*)?$", re.IGNORECASE)
DESKTOP_APP_SUFFIXES = (".lnk", ".exe", ".appref-ms")
# endings that make "budget.xlsx" a file name, not a web address (a few, like .zip and .mov, are also real domains)
FILE_ENDINGS = {"doc", "docx", "xls", "xlsx", "csv", "ppt", "pptx", "pdf", "txt", "rtf", "odt", "ods", "png", "jpg",
                "jpeg", "gif", "bmp", "webp", "svg", "mp3", "wav", "mp4", "mov", "mkv", "avi", "zip", "rar", "7z",
                "exe", "msi", "lnk", "py", "js", "json", "md", "html", "htm", "psd", "ai", "epub"}  # opening these starts a program
APP_LIST_MAX_AGE_S = 60.0  # an unknown name re-reads the app list if it is older than this
NOT_APP_WORDS = re.compile(r"\b(?:uninstall\w*|readme|help|manual|documentation|website|license|release notes|"
                           r"support|feedback)\b", re.IGNORECASE)

FOLDERS = {"downloads": "Downloads", "documents": "Documents", "my documents": "Documents", "desktop": "Desktop",
           "pictures": "Pictures", "photos folder": "Pictures", "music": "Music", "videos": "Videos",
           "home folder": "", "my files": ""}
WINDOWS_FOLDERS = {"Downloads": "shell:Downloads", "Documents": "shell:Personal", "Desktop": "shell:Desktop",
                   "Pictures": "shell:My Pictures", "Music": "shell:My Music", "Videos": "shell:My Video"}
WINDOWS_SPECIAL = {
    "recycle bin": "shell:RecycleBinFolder", "trash": "shell:RecycleBinFolder", "bin": "shell:RecycleBinFolder",
    "this pc": "shell:MyComputerFolder", "my computer": "shell:MyComputerFolder", "computer": "shell:MyComputerFolder",
    "control panel": "control", "settings": "ms-settings:", "windows settings": "ms-settings:",
    "task manager": "taskmgr", "command prompt": "cmd", "cmd": "cmd", "powershell": "powershell",
    "file explorer": "explorer", "explorer": "explorer", "files": "explorer", "file manager": "explorer",
    "notepad": "notepad", "paint": "mspaint", "calculator": "calc", "calc": "calc",
    "snipping tool": "snippingtool", "microsoft store": "ms-windows-store:", "store": "ms-windows-store:",
    "terminal": "wt", "windows terminal": "wt",
}


class LaunchError(Exception):
    """Raised with a short, user-facing reason."""


@dataclass(frozen=True)
class Resolved:
    name: str      # what it's called on screen ("Word", "Downloads")
    kind: str      # "app", "folder" or "site"
    command: str   # what the OS is asked to open


def normalize_url(text: str) -> str:
    """'youtube.com' -> 'https://youtube.com'. Refuses anything but plain http/https web addresses."""
    raw = text.strip().rstrip(".,!?").strip("<>\"'“”‘’").rstrip(".,!?")
    if not raw or any(c.isspace() for c in raw):
        raise LaunchError("That doesn't look like a web address.")
    if re.match(r"^[a-z][a-z0-9+.-]*:", raw, re.IGNORECASE) and not re.match(r"^https?://", raw, re.IGNORECASE):
        raise LaunchError("I only open http and https web addresses.")
    url = raw if re.match(r"^https?://", raw, re.IGNORECASE) else "https://" + raw
    parts = urlsplit(url)
    if parts.username or parts.password or "@" in parts.netloc:
        raise LaunchError("I don't open addresses with a user name or password in them.")
    host = parts.hostname or ""
    if not host or ("." not in host and host != "localhost"):
        raise LaunchError("That doesn't look like a web address.")
    return url


def looks_like_url(text: str) -> bool:
    text = text.strip().rstrip(".,!?")
    if not URL_LIKE.match(text):
        return False
    bare = not re.match(r"^(?:https?://|www\.)", text, re.IGNORECASE) and not re.search(r"[/?#:]", text)
    return not (bare and text.rsplit(".", 1)[-1].lower() in FILE_ENDINGS)


def site_url(name: str) -> str | None:
    return SITES.get(name.strip().lower())


def search_url(query: str, site: str = "") -> str:
    template = SEARCH_URLS.get((site or "google").lower(), SEARCH_URLS["google"])
    return template.format(quote_plus(query.strip()))


def search_site_of(url: str) -> str:
    """The search site an address belongs to ('https://www.youtube.com' -> 'youtube'), or ''."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host in SEARCH_HOSTS:
        return SEARCH_HOSTS[host]
    return next((site for h, site in SEARCH_HOSTS.items() if host.endswith("." + h)), "")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def match_app(name: str, apps: dict[str, str], skip_helpers: bool = True) -> tuple[str, str] | None:
    """Pick the one app called `name` from {display name: id}. Exact name first, then a whole-word match.
    Raises LaunchError when several different apps match. `skip_helpers` leaves out uninstallers, readmes and such."""
    want = _words(name)
    if not want:
        return None
    candidates = {n: i for n, i in apps.items() if not (skip_helpers and NOT_APP_WORDS.search(n))}
    exact = [(n, i) for n, i in candidates.items() if _words(n) == want]
    if exact:
        return exact[0]
    size = len(want)
    partial: list[tuple[str, str]] = []
    for n, i in candidates.items():
        words = _words(n)
        if any(words[k:k + size] == want for k in range(len(words) - size + 1)) and all(i != j for _, j in partial):
            partial.append((n, i))  # one entry per thing: "budget.xlsx" and "budget" are the same file
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        names = ", ".join(sorted(n for n, _ in partial)[:4])
        raise LaunchError(f"More than one app matches “{name}”: {names}. Say the full name.")
    return None


class Launcher:
    """Finds and opens things. The app list is read once (about 1.5 s on Windows) and again when a name isn't in it,
    in case that read failed or the app was installed since. The desktop is listed fresh each time (milliseconds)."""

    def __init__(self) -> None:
        self._apps: dict[str, str] | None = None
        self._read_at = 0.0
        self._lock = threading.Lock()

    def warm_up(self) -> None:
        threading.Thread(target=self.installed_apps, daemon=True).start()

    def installed_apps(self, refresh: bool = False) -> dict[str, str]:
        with self._lock:
            stale = refresh and (not self._apps or time.monotonic() - self._read_at > APP_LIST_MAX_AGE_S)
            if self._apps is None or stale:
                self._apps = _read_start_apps() if sys.platform == "win32" else {}
                self._read_at = time.monotonic()
            return self._apps

    def resolve(self, names: list[str]) -> Resolved | None:
        """The first of `names` that is a folder, an installed app, a desktop item or a known website. Checked in
        that order, quickest and surest first; the app list is re-read once before giving up."""
        found = self._resolve(names, self.installed_apps())
        if found is None and sys.platform == "win32":
            apps = self.installed_apps(refresh=True)
            found = self._resolve(names, apps, apps_only=True)
        return found

    def _resolve(self, names: list[str], apps: dict[str, str], apps_only: bool = False) -> Resolved | None:
        if apps_only:
            for name in names:
                found = match_app(name, apps)
                if found:
                    return Resolved(found[0], "app", "shell:AppsFolder\\" + found[1])
            return None
        desktop: dict[str, str] | None = None
        for name in names:
            key = name.strip().lower()
            if key in FOLDERS:
                folder = FOLDERS[key]
                if sys.platform == "win32" and folder in WINDOWS_FOLDERS:
                    return Resolved(folder, "folder", WINDOWS_FOLDERS[folder])  # follows OneDrive redirection
                return Resolved(folder or "Home", "folder", str(Path.home() / folder))
            if sys.platform == "win32" and key in WINDOWS_SPECIAL:
                return Resolved(name, "app", WINDOWS_SPECIAL[key])
            found = match_app(name, apps) if sys.platform == "win32" else None
            if found:
                return Resolved(found[0], "app", "shell:AppsFolder\\" + found[1])
            if sys.platform == "win32":
                exe = _app_path(key.replace(" ", "") + ".exe")
                if exe:
                    return Resolved(name, "app", exe)
            elif sys.platform == "darwin":
                if subprocess.run(["open", "-Ra", name], capture_output=True).returncode == 0:
                    return Resolved(name, "app", name)
            elif shutil.which(key.replace(" ", "-")):
                return Resolved(name, "app", shutil.which(key.replace(" ", "-")) or "")
            desktop = desktop_items() if desktop is None else desktop
            on_desktop = match_app(name, desktop, skip_helpers=False)
            if on_desktop:
                path = on_desktop[1]
                kind = "app" if path.lower().endswith(DESKTOP_APP_SUFFIXES) else "file"
                return Resolved(on_desktop[0], kind, path)
        for name in names:
            url = site_url(name)
            if url:
                return Resolved(name, "site", url)
        return None

    def open(self, resolved: Resolved) -> None:
        if resolved.kind == "site":
            self.open_url(resolved.command)
            return
        try:
            if sys.platform == "win32":
                os.startfile(resolved.command)  # noqa: S606 (a resolved app, folder or shell location)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", resolved.command] if resolved.kind == "folder" else ["open", "-a", resolved.command])
            else:
                subprocess.Popen(["xdg-open", resolved.command] if resolved.kind == "folder" else [resolved.command],
                                 start_new_session=True)
        except OSError as error:
            raise LaunchError(f"I couldn't open {resolved.name} ({error.strerror or error}).") from error

    def open_url(self, url: str, browser: str = "") -> None:
        url = normalize_url(url)
        exe = BROWSERS.get(browser.lower(), "") if browser else ""
        try:
            if exe and sys.platform == "win32" and _app_path(exe):
                subprocess.Popen([_app_path(exe) or exe, url])
                return
            if exe and sys.platform == "darwin":
                subprocess.Popen(["open", "-a", MAC_BROWSERS.get(exe, browser), url])
                return
        except OSError as error:
            log.warning("could not open %s in %s (%s); using the default browser", url, browser, error)
        if not webbrowser.open(url, new=2):
            raise LaunchError("I couldn't find a web browser to open it in.")


def desktop_folders() -> list[Path]:
    """The user's desktop (wherever Windows has moved it, e.g. into OneDrive) and the desktop shared by all users."""
    folders: list[Path] = []
    if sys.platform == "win32":
        import ctypes

        for csidl in (0x0010, 0x0019):  # CSIDL_DESKTOPDIRECTORY, CSIDL_COMMON_DESKTOPDIRECTORY
            buffer = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer) == 0 and buffer.value:
                folders.append(Path(buffer.value))
    folders.append(Path.home() / "Desktop")
    unique: list[Path] = []
    for folder in folders:
        if folder.is_dir() and all(not _same(folder, seen) for seen in unique):
            unique.append(folder)
    return unique


def _same(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False


def desktop_items() -> dict[str, str]:
    """What's on the desktop, by the name shown under each icon: {name: full path}. Shortcuts show without their
    .lnk/.url ending; other files keep theirs, and also answer to the name without it."""
    items: dict[str, str] = {}
    for folder in desktop_folders():
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.name.lower() == "desktop.ini":
                continue
            suffix = entry.suffix.lower()
            if entry.is_dir():
                items.setdefault(entry.name, str(entry))
            elif suffix in (".lnk", ".url", ".appref-ms"):
                items.setdefault(entry.stem, str(entry))
            else:
                items.setdefault(entry.name, str(entry))
                items.setdefault(entry.stem, str(entry))
    return items


def _app_path(exe: str) -> str | None:
    """Windows' App Paths registry: where installers say an app's .exe is."""
    if sys.platform != "win32":
        return None
    import winreg

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                value, _ = winreg.QueryValueEx(key, "")
                path = os.path.expandvars(str(value).strip('"'))
                if os.path.isfile(path):
                    return path
        except OSError:
            continue
    return None


def _read_start_apps() -> dict[str, str]:
    """Every app in the Start menu, including Store apps: {name: AppID}."""
    command = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress")
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                                capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = json.loads(result.stdout.decode("utf-8", "replace") or "[]")
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        log.warning("could not list Start menu apps: %s", error)
        return {}
    rows = [rows] if isinstance(rows, dict) else rows
    return {str(r["Name"]): str(r["AppID"]) for r in rows if isinstance(r, dict) and r.get("Name") and r.get("AppID")}
