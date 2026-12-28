"""The agent actions: opening addresses, apps and windows, keys, stopping, and asking only when it should."""
import json
import os
import threading

import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from agent import direct as direct_mod  # noqa: E402
from agent import loop as loop_mod  # noqa: E402
from agent.direct import Desk, existing_window, run_direct  # noqa: E402
from agent.loop import Approval  # noqa: E402
from assistant.live_agent import LiveAgent  # noqa: E402
from core import settings as settings_mod  # noqa: E402
from core.actions import DryRunExecutor  # noqa: E402
from core.intent import assess  # noqa: E402
from core.launcher import LaunchError, Resolved, match_app, normalize_url, search_site_of, search_url  # noqa: E402
from core.logging_utils import RunLogger  # noqa: E402
from core.safety import sensitive_reason  # noqa: E402
from core.screen import Capture, Monitor  # noqa: E402
from core.windows import WindowError, WindowInfo, find_window  # noqa: E402

MONITOR = Monitor(0, 0, 1920, 1080)
BLANK = Image.new("RGB", (1920, 1080), (20, 30, 60))
CHANGED = Image.new("RGB", (1920, 1080), (240, 240, 240))


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(direct_mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(loop_mod.time, "sleep", lambda s: None)


# --- addresses and apps ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, url", [
    ("youtube.com", "https://youtube.com"), ("https://example.org/a?b=1", "https://example.org/a?b=1"),
    ("http://localhost:8000/x", "http://localhost:8000/x"), ("<www.bbc.co.uk>.", "https://www.bbc.co.uk"),
])
def test_web_addresses_become_https_links(text, url):
    assert normalize_url(text) == url


@pytest.mark.parametrize("text", ["file:///C:/secret.txt", "javascript:alert(1)", "https://user:pw@bank.com",
                                  "ftp://example.org", "not a url", "intranet"])
def test_anything_but_plain_web_addresses_is_refused(text):
    with pytest.raises(LaunchError):
        normalize_url(text)


def test_searches_build_the_site_search_link():
    assert search_url("lo-fi music", "youtube") == "https://www.youtube.com/results?search_query=lo-fi+music"
    assert search_url("a&b") == "https://www.google.com/search?q=a%26b"
    assert search_site_of("https://www.youtube.com/watch?v=1") == "youtube"
    assert search_site_of("https://example.org") == ""


APPS = {"Word": "Microsoft.Office.WINWORD.EXE.15", "WordPad": "wordpad", "Google Chrome": "Chrome",
        "Microsoft Edge": "MSEdge", "Visual Studio Code": "code", "Visual Studio 2022": "vs", "Uninstall Foo": "u",
        "Foo": "foo"}


def test_apps_are_matched_by_exact_name_then_whole_words():
    assert match_app("word", APPS) == ("Word", "Microsoft.Office.WINWORD.EXE.15")
    assert match_app("Chrome", APPS) == ("Google Chrome", "Chrome")
    assert match_app("edge", APPS) == ("Microsoft Edge", "MSEdge")
    assert match_app("foo", APPS) == ("Foo", "foo")          # never the uninstaller
    assert match_app("photoshop", APPS) is None


def test_two_matching_apps_are_never_guessed():
    with pytest.raises(LaunchError, match="Visual Studio 2022, Visual Studio Code"):
        match_app("visual studio", APPS)


# --- windows --------------------------------------------------------------------------------------------------------

NOTEPAD = WindowInfo(1, "Untitled - Notepad", "notepad", (100, 100, 800, 600))
CHROME_A = WindowInfo(2, "News - Google Chrome", "chrome", (0, 0, 1920, 1040))
CHROME_B = WindowInfo(3, "Mail - Google Chrome", "chrome", (0, 0, 1920, 1040))
WORD = WindowInfo(4, "Report.docx - Word", "WINWORD", (0, 0, 1920, 1040))
OPEN = [NOTEPAD, CHROME_A, CHROME_B, WORD]


def test_a_window_is_found_by_title_or_app_name():
    assert find_window("Notepad", OPEN, None) == NOTEPAD
    assert find_window("the word window", OPEN, None) == WORD
    assert find_window("this window", OPEN, WORD) == WORD
    assert find_window("chrome", OPEN, CHROME_B) == CHROME_B    # two match: the one you're using


def test_missing_or_ambiguous_windows_are_named():
    with pytest.raises(WindowError, match="couldn't find an open window called “Paint”"):
        find_window("Paint", OPEN, None)
    with pytest.raises(WindowError, match="More than one window matches"):
        find_window("chrome", OPEN, NOTEPAD)


def test_an_app_already_open_is_switched_to():
    assert existing_window("Word", OPEN) == WORD
    assert existing_window("Google Chrome", OPEN) is None       # two windows: launch a fresh one instead
    assert existing_window("Excel", OPEN) is None


# --- direct steps with fakes ----------------------------------------------------------------------------------------

class FakeLauncher:
    def __init__(self, resolved=None):
        self.resolved = resolved
        self.opened = []

    def resolve(self, names):
        return self.resolved

    def open(self, resolved):
        self.opened.append(resolved.command)

    def open_url(self, url, browser=""):
        self.opened.append((url, browser))


class FakeWindows:
    def __init__(self, windows, active=None):
        self.windows = list(windows)
        self.front = active
        self.actions = []

    def list(self):
        return list(self.windows)

    def active(self):
        return self.front

    def activate(self, handle):
        self.front = next(w for w in self.windows if w.handle == handle)
        return True

    def act(self, handle, action):
        self.actions.append((handle, action))
        if action == "close":
            self.windows = [w for w in self.windows if w.handle != handle]
        return True


class Screens:
    def __init__(self, images):
        self.images = list(images)
        self.last = images[0]

    def __call__(self):
        if self.images:
            self.last = self.images.pop(0)
        return Capture(self.last, MONITOR)


def desk(tmp_path, *, launcher=None, windows=None, screens=(BLANK, CHANGED), approve=None, work=None):
    executor = DryRunExecutor()
    windows = windows or FakeWindows(OPEN)
    return Desk(launcher=launcher or FakeLauncher(), windows=windows, executor=executor,
                capture_screen=Screens(list(screens)), approve=approve,
                work_window=lambda: work), RunLogger(tmp_path, save_images=False)


def events(tmp_path):
    return [json.loads(line) for line in (tmp_path / "steps.jsonl").read_text(encoding="utf-8").splitlines()]


def test_opening_an_address_is_checked_on_screen(tmp_path):
    launcher = FakeLauncher()
    d, logger = desk(tmp_path, launcher=launcher)
    outcome = run_direct(assess("open chrome and go to github.com").steps[0], d, logger)
    assert outcome["status"] == "done" and outcome["say"] == "Opened github.com."
    assert launcher.opened == [("https://github.com", "chrome")]


def test_an_address_that_never_appears_is_reported(tmp_path):
    d, logger = desk(tmp_path, screens=(BLANK,))
    outcome = run_direct(assess("go to example.org").steps[0], d, logger)
    assert outcome["status"] == "stop" and "couldn't see it open" in outcome["say"]


def test_an_installed_app_opens_directly_and_a_missing_one_is_handed_back(tmp_path):
    launcher = FakeLauncher(Resolved("Notepad", "app", "notepad"))
    d, logger = desk(tmp_path, launcher=launcher, windows=FakeWindows([WORD]))
    outcome = run_direct(assess("open notepad").steps[0], d, logger)
    assert outcome["status"] == "done" and launcher.opened == ["notepad"]
    d, logger = desk(tmp_path / "b", launcher=FakeLauncher(None))
    assert run_direct(assess("open Fooapp").steps[0], d, logger) == {"status": "unresolved"}


def test_an_open_app_is_brought_forward_instead_of_launched_again(tmp_path):
    launcher = FakeLauncher(Resolved("Word", "app", "shell:AppsFolder\\word"))
    windows = FakeWindows(OPEN, active=NOTEPAD)
    d, logger = desk(tmp_path, launcher=launcher, windows=windows)
    outcome = run_direct(assess("open word").steps[0], d, logger)
    assert outcome["say"] == "Switched to Word." and launcher.opened == [] and windows.front == WORD


def test_closing_a_window_is_confirmed_by_the_window_list(tmp_path):
    windows = FakeWindows(OPEN)
    d, logger = desk(tmp_path, windows=windows)
    outcome = run_direct(assess("close notepad").steps[0], d, logger)
    assert outcome["status"] == "done" and windows.actions == [(1, "close")]
    assert outcome["say"] == "Closed “Untitled - Notepad”."


def test_a_declined_step_does_nothing(tmp_path):
    launcher = FakeLauncher()
    d, logger = desk(tmp_path, launcher=launcher, approve=lambda request: False)
    outcome = run_direct(assess("go to youtube.com").steps[0], d, logger)
    assert outcome["declined"] and launcher.opened == []


# --- who asks -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words, sensitive", [
    ("click Sign in", True), ("log in to my bank", True), ("click Place order", True), ("click Pay now", True),
    ("click Send", True), ("click Delete", True), ("empty the recycle bin", True), ("click Downloads", False),
    ("open Word", False), ("search YouTube for cats", False),
])
def test_sensitive_words_are_spotted(words, sensitive):
    assert bool(sensitive_reason(words)) is sensitive


class ApprovalHost:
    """Just what LiveAgent.approve needs."""

    def __init__(self, mode):
        self.assistant = type("A", (), {"settings": {"agent_confirm": mode, "agent_approval_timeout_s": 0.01}})()
        self.thread = type("T", (), {"stop_flag": threading.Event()})()
        self._decision = threading.Event()
        self._approved = False
        self.awaiting = False
        self.asked = []
        self.bridge = type("B", (), {"ask_approval": type("S", (), {"emit": lambda _s, t, r: self.asked.append(r)})()})()
        self.highlight = None

    def full_control(self):
        return LiveAgent.full_control(self)

    def _current(self, thread):
        return False  # skip the Qt call that hides the highlight

    def approve(self, request):
        return LiveAgent.approve(self, request, self.thread)


def test_full_control_acts_alone_but_still_asks_for_sensitive_steps():
    host = ApprovalHost("full_control")
    assert host.approve(Approval("click", "Click “Downloads”")) is True and host.asked == []
    assert host.approve(Approval("click", "Click “Pay”", sensitive="a payment step")) is False
    assert len(host.asked) == 1                       # it asked, nobody answered: cancelled


def test_ask_every_step_asks_for_everything():
    host = ApprovalHost("every_step")
    assert host.approve(Approval("open_url", "Open youtube.com")) is False
    assert len(host.asked) == 1


def test_old_risky_only_setting_becomes_full_control(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"agent_confirm": "risky_only"}), encoding="utf-8")
    monkeypatch.setattr(settings_mod, "SETTINGS_PATH", path)
    assert settings_mod.load()["agent_confirm"] == "full_control"


# --- stopping -------------------------------------------------------------------------------------------------------

class FakeResponse:
    raw = None


def test_stopping_reports_when_the_server_is_still_reading_images():
    from core.vision_client import Cancel

    token = Cancel()
    response = FakeResponse()
    token._add(response)
    assert token.cancel() is True                    # no answer text yet: the server is reading the screenshot
    other = Cancel()
    other._add(response)
    other._started(response)
    assert other.cancel() is False                   # already answering: the server drops it by itself


def test_requests_wait_while_the_server_restarts():
    import time

    from core import vision_client
    from core.errors import CapriError, Code

    client = vision_client.VisionClient(base_url="http://127.0.0.1:9", timeout=5)
    result = {}

    def ask():
        started = time.monotonic()
        try:
            client._post({}, stream=False)
        except CapriError as error:
            result["code"], result["waited"] = error.code, time.monotonic() - started

    vision_client.hold_requests()
    worker = threading.Thread(target=ask)
    worker.start()
    time.sleep(0.3)
    assert worker.is_alive()                         # held while the server restarts
    vision_client.release_requests()
    worker.join(5)
    assert result["code"] == Code.SERVER_CRASHED and result["waited"] >= 0.3


# --- finding things by name before looking on screen ----------------------------------------------------------------

def fake_desktop(tmp_path, monkeypatch, names):
    from core import launcher as launcher_mod

    for name in names:
        path = tmp_path / name
        path.mkdir() if name.endswith("/") else path.write_text("x", encoding="utf-8")
    monkeypatch.setattr(launcher_mod, "desktop_folders", lambda: [tmp_path])
    return launcher_mod


def test_desktop_items_are_found_by_the_name_under_their_icon(tmp_path, monkeypatch):
    launcher_mod = fake_desktop(tmp_path, monkeypatch, ["Budget 2026.xlsx", "Photoshop.lnk", "Projects/",
                                                        "desktop.ini", "Help.pdf"])
    monkeypatch.setattr(launcher_mod.sys, "platform", "linux")       # no Start menu: the desktop decides
    monkeypatch.setattr(launcher_mod.shutil, "which", lambda name: None)
    found = launcher_mod.Launcher()
    assert found.resolve(["budget 2026"]).command == str(tmp_path / "Budget 2026.xlsx")
    assert found.resolve(["Budget 2026.xlsx"]).kind == "file"
    photoshop = found.resolve(["photoshop"])
    assert photoshop.kind == "app" and photoshop.name == "Photoshop"  # a shortcut starts a program
    assert found.resolve(["projects"]).command == str(tmp_path / "Projects")
    assert found.resolve(["help"]).name.startswith("Help")            # desktop files aren't filtered like apps
    assert found.resolve(["desktop"]).kind == "folder"                # the Desktop folder itself
    assert found.resolve(["zzqx"]) is None


def test_an_unknown_name_re_reads_the_app_list_once(monkeypatch):
    from core import launcher as launcher_mod

    reads = []
    lists = [{}, {"Fooapp": "foo.id"}]
    monkeypatch.setattr(launcher_mod.sys, "platform", "win32")
    monkeypatch.setattr(launcher_mod, "_read_start_apps", lambda: reads.append(1) or lists[len(reads) - 1])
    monkeypatch.setattr(launcher_mod, "_app_path", lambda exe: None)
    monkeypatch.setattr(launcher_mod, "desktop_items", lambda: {})
    found = launcher_mod.Launcher()
    resolved = found.resolve(["fooapp"])                              # the first read came back empty
    assert resolved.command == "shell:AppsFolder\\foo.id" and len(reads) == 2


def test_the_same_file_under_two_names_is_one_match():
    assert match_app("budget", {"budget.xlsx": "C:/d/budget.xlsx", "budget": "C:/d/budget.xlsx"}) is not None


@pytest.mark.parametrize("text, is_url", [
    ("budget.xlsx", False), ("report.pdf", False), ("notes.txt", False), ("youtube.com", True),
    ("www.example.zip", True), ("https://example.com/file.pdf", True),
])
def test_file_names_are_not_mistaken_for_web_addresses(text, is_url):
    from core.launcher import looks_like_url

    assert looks_like_url(text) is is_url
