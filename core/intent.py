"""Read an agent-mode request: turn it into steps Capri can run, or say why not and suggest something doable.

Each step uses the quickest sure route: apps, folders, websites and searches open through the operating system;
windows are handled through the window list; only things that must be found on screen go to VisionPsy2.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field, replace
from typing import Literal
from urllib.parse import urlsplit

from core.launcher import BROWSERS, SEARCH_URLS, SITES, LaunchError, looks_like_url, normalize_url, search_site_of
from core.planner import POLITE_PREFIXES, POLITE_SUFFIXES, VERB_PHRASES, _strip_phrases, goal_candidates_rules
from core.safety import is_secret_field, sensitive_reason

MAX_PLAN_STEPS = 6
MAX_SCROLLS = 10
CAPABILITY = ("In agent mode I can open apps, folders and websites, search the web, click things on screen, type "
              "into boxes, press Enter and common shortcuts, scroll, and switch, minimise, maximise or close windows.")
EXAMPLES = ("Try `open Word`, `go to youtube.com`, `search YouTube for cats`, `click Submit`, "
            "`type hello in the search box` or `close Notepad`.")

StepKind = Literal["click", "type", "open_url", "search", "open_app", "window", "key", "scroll"]


@dataclass(frozen=True)
class Step:
    kind: StepKind
    said: str                      # the user's words for this step (a secret is never kept here)
    target: str = ""               # click: the goal for VisionPsy2; type: the box ("" = where the cursor is);
                                   # open_url: the address; search: the site ("" = Google); window: its name
    text: str = ""                 # type: what to type; search: the query; window: the action; key: the keys;
                                   # scroll: up or down
    enter: bool = False            # type: press Enter afterwards
    browser: str = ""              # open_url / search: open in this browser instead of the default one
    names: tuple[str, ...] = ()    # open_app: names to look for, most likely first
    window: str = ""               # type / key / scroll: the window to use ("" = the one you're working in)
    focus_key: str = ""            # type: a shortcut that puts the cursor in the box (the address bar)
    amount: int = 1                # scroll: how many steps of 5 lines
    sensitive: str = ""            # why this step always needs approval ("" = it doesn't)
    secret: bool = False           # type: a password or code, never shown or logged

    def describe(self) -> str:
        """One plain line for the pop-up and the logs. Secrets are replaced by their length."""
        if self.kind == "type":
            where = (f" into the {self.target}" if self.target else f" into {self.window}" if self.window
                     else " into the address bar" if self.focus_key else "")
            what = f"the password ({len(self.text)} characters)" if self.secret else f"“{_short(self.text)}”"
            return f"Type {what}{where}" + (" and press Enter" if self.enter else "")
        if self.kind == "open_url":
            return f"Open {display_url(self.target)}" + (f" in {self.browser.title()}" if self.browser else "")
        if self.kind == "search":
            site = self.target.title() if self.target else "the web"
            return f"Search {site} for “{_short(self.text)}”"
        if self.kind == "open_app":
            return f"Open {self.names[0] if self.names else self.target}"
        if self.kind == "window":
            if self.text == "show_desktop":
                return "Show the desktop"
            verb = {"focus": "Switch to", "minimize": "Minimise", "maximize": "Maximise"}.get(self.text, self.text.title())
            return f"{verb} {self.target or 'this window'}"
        if self.kind == "key":
            return f"Press {key_label(self.text)}"
        if self.kind == "scroll":
            return f"Scroll {self.text}" + (" a lot" if self.amount > 1 else "")
        return self.said[:1].upper() + self.said[1:]


@dataclass(frozen=True)
class Assessment:
    supported: bool
    steps: list[Step] = field(default_factory=list)
    message: str = ""                 # why not, in one short sentence
    suggestion: str = ""              # what to try instead
    needs_model: bool = False         # the rules couldn't read it: the planner model may split it into steps

    def text(self) -> str:
        """The reply shown in the pop-up when the request can't be run."""
        parts = [f"**{self.message}** {CAPABILITY}"]
        if self.suggestion:
            parts.append(self.suggestion)
        return "\n\n".join(parts)


class Limit(Exception):
    def __init__(self, message: str, suggestion: str):
        super().__init__(message)
        self.message, self.suggestion = message, suggestion


def _short(text: str, size: int = 40) -> str:
    return text if len(text) <= size else text[: size - 1] + "…"


def display_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or url).removeprefix("www.")
    path = parts.path.rstrip("/")
    return _short(host + path + (f"?{parts.query}" if parts.query and len(parts.query) < 30 else ""), 50)


# --- keys ---------------------------------------------------------------------------------------------------------

KEY_ALIASES = {"return": "enter", "control": "ctrl", "ctl": "ctrl", "option": "alt", "spacebar": "space",
               "page up": "pageup", "pgup": "pageup", "page down": "pagedown", "pgdn": "pagedown",
               "up arrow": "up", "down arrow": "down", "left arrow": "left", "right arrow": "right",
               "arrow up": "up", "arrow down": "down", "arrow left": "left", "arrow right": "right",
               "cmd": "command", "plus": "+", "minus": "-", "back space": "backspace"}
SAFE_KEYS = {"enter", "tab", "space", "backspace", "up", "down", "left", "right", "pageup", "pagedown", "home", "end",
             "f5", "f11"}
SAFE_LETTER_SHORTCUTS = set("acvxzysftnplrkdw") | {"=", "-", "+", "0", "tab", "home", "end", "enter"}
SAFE_COMBOS = {("ctrl", "shift", "t"), ("ctrl", "shift", "tab"), ("ctrl", "shift", "n"), ("alt", "left"),
               ("alt", "right"), ("shift", "tab"), ("shift", "enter"), ("alt", "tab")}
CLEAR_KEYS = {"enter", "tab", "backspace", "pageup", "pagedown", "f5", "f11"}  # never a button label
BLOCKED_KEY_REASON = {"escape": "Esc is how you stop me, so I don't press it.",
                      "esc": "Esc is how you stop me, so I don't press it.",
                      "delete": "I don't press Delete: it can remove things without asking.",
                      "del": "I don't press Delete: it can remove things without asking."}


def key_label(keys: str) -> str:
    names = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "command": "Cmd", "enter": "Enter", "pageup": "Page Up",
             "pagedown": "Page Down", "backspace": "Backspace", "tab": "Tab", "space": "Space", "win": "Windows"}
    return "+".join(names.get(k, k.upper() if len(k) == 1 or re.fullmatch(r"f\d{1,2}", k) else k.title())
                    for k in keys.split("+"))


def parse_keys(spec: str) -> str | None:
    """'Ctrl + S' -> 'ctrl+s', 'the enter key' -> 'enter'. None if it isn't a key spec."""
    text = spec.lower().strip().removeprefix("the ").strip()
    text = re.sub(r"\s+(?:key|button)s?$", "", text).strip()
    for alias, name in sorted(KEY_ALIASES.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", name, text)
    parts = [p for p in re.split(r"\s*\+\s*|\s+and\s+|\s+", text) if p] if "+" in text or " " in text else [text]
    known = {"ctrl", "shift", "alt", "command", "win", "windows"} | SAFE_KEYS | {"escape", "esc", "delete", "del"}
    if not parts or not all(p in known or re.fullmatch(r"[a-z0-9=\-+]|f\d{1,2}", p) for p in parts):
        return None
    if len(parts) > 1 and not any(p in ("ctrl", "shift", "alt", "command", "win", "windows") for p in parts[:-1]):
        return None
    return "+".join("win" if p == "windows" else p for p in parts)


def check_keys(keys: str) -> str:
    """The keys to press, translated for this computer. Raises Limit for keys Capri doesn't press."""
    parts = keys.split("+")
    for part in parts:
        if part in BLOCKED_KEY_REASON:
            raise Limit(BLOCKED_KEY_REASON[part], "Press it yourself, or tell me a button to click.")
    allowed = (len(parts) == 1 and parts[0] in SAFE_KEYS) or tuple(parts) in SAFE_COMBOS \
        or (len(parts) == 2 and parts[0] in ("ctrl", "command") and parts[1] in SAFE_LETTER_SHORTCUTS)
    if not allowed:
        raise Limit(f"I don't press {key_label(keys)}.",
                    "I press Enter, Tab, arrow keys, Page Up/Down and everyday shortcuts like Ctrl+S, Ctrl+C or "
                    "Ctrl+T. Keys that close, lock or delete things stay with you.")
    if sys.platform == "darwin":
        parts = ["command" if p == "ctrl" else p for p in parts]
        if parts == ["alt", "left"]:
            parts = ["command", "["]
        elif parts == ["alt", "right"]:
            parts = ["command", "]"]
        elif parts == ["f5"]:
            parts = ["command", "r"]
    return "+".join(parts)


SHORTCUTS: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p, re.IGNORECASE), k) for p, k in (
    (r"^(?:open |start )?(?:a )?new (?:browser )?tab$", "ctrl+t"),
    (r"^(?:open |start )?(?:a )?new (?:incognito|private) window$", "ctrl+shift+n"),
    (r"^close (?:this |the |that |my )?(?:current )?tab$", "ctrl+w"),
    (r"^(?:re-?open|bring back) (?:the )?(?:last |closed |last closed )?tab$", "ctrl+shift+t"),
    (r"^(?:go )?back(?: a page)?$|^go to the previous page$", "alt+left"),
    (r"^(?:go )?forward(?: a page)?$|^go to the next page$", "alt+right"),
    (r"^(?:refresh|reload)(?: (?:the|this) (?:page|tab|website|site))?$", "f5"),
    (r"^save(?: (?:it|this|that|the file|the document|my work|my changes|changes))?$", "ctrl+s"),
    (r"^undo(?: (?:it|that|this))?$", "ctrl+z"), (r"^redo(?: (?:it|that|this))?$", "ctrl+y"),
    (r"^select (?:all|everything)(?: the text)?$", "ctrl+a"),
    (r"^copy(?: (?:it|this|that|the selection|the selected text))?$", "ctrl+c"),
    (r"^paste(?: (?:it|this|that))?$", "ctrl+v"), (r"^cut(?: (?:it|this|that))?$", "ctrl+x"),
    (r"^zoom in$", "ctrl+="), (r"^zoom out$", "ctrl+-"), (r"^reset (?:the )?zoom$", "ctrl+0"),
    (r"^print(?: (?:it|this|the page|the document))?$", "ctrl+p"),
    (r"^find (?:on|in) (?:the |this )?page$", "ctrl+f"),
    (r"^(?:go to |switch to )?(?:the )?next tab$", "ctrl+tab"),
    (r"^(?:go to |switch to )?(?:the )?previous tab$", "ctrl+shift+tab"),
    (r"^(?:go |make it |toggle )?full ?screen$", "f11"),
    (r"^(?:scroll|go|jump) to the (?:very )?top(?: of the page)?$", "ctrl+home"),
    (r"^(?:scroll|go|jump) to the (?:very )?bottom(?: of the page)?$|^(?:scroll|go|jump) to the end$", "ctrl+end"),
))


# --- patterns -----------------------------------------------------------------------------------------------------

QUESTION_START = re.compile(
    r"^(?:what|what's|whats|where|which|who|why|how|when|is|are|does|do|did|was|were|tell me|explain|describe|"
    r"summari[sz]e|read|translate|show me what)\b", re.IGNORECASE)
HOW_DO_I = re.compile(r"^how (?:do|can|could|should) i\s+(.+?)\??$", re.IGNORECASE)
QUOTED_TEXT = re.compile(r"[\"“”]([^\"“”]+)[\"“”]|(?:^|\s)['‘’]([^'‘’]+)['‘’](?=$|\s|[.,!?])")
FIELD_WORDS = r"(?:search box|search bar|search field|text box|textbox|box|field|bar|input|area|form|prompt)"
PLACE_WORD = re.compile(r"\s+(?:in|into|inside|on)\s+", re.IGNORECASE)
FIELD_NAMES = re.compile(r"^(?:search|address|url|email|e-mail|username|user name|password|name|subject|message|to|"
                         r"comment|reply|title|description|note|chat|phone|first name|last name)$", re.IGNORECASE)
ADDRESS_BAR = re.compile(r"^(?:the\s+)?(?:address|url|location|web address)(?:\s+(?:bar|box|field))?$", re.IGNORECASE)
KNOWN_TYPING_APPS = ("notepad", "word", "wordpad", "chrome", "edge", "firefox", "excel", "outlook", "teams", "slack",
                     "discord", "whatsapp", "terminal", "command prompt", "powershell", "code", "vs code",
                     "visual studio code", "onenote", "powerpoint", "textedit", "notes", "sticky notes")
TYPE_START = re.compile(r"^(?:type|write|enter|input|key in|put|insert)\s+(?P<rest>.+)$", re.IGNORECASE)
FILL_IN = re.compile(r"^fill(?: in| out)?\s+(?P<field>.+?)\s+with\s+(?P<text>.+)$", re.IGNORECASE)
SECRET_TEXT = re.compile(r"^(?:my|the)\s+(?P<what>password|passcode|pin|code|verification code)"
                         r"(?:\s+(?:is|as|of))?\s*:?\s*(?P<value>.*)$", re.IGNORECASE)
SECRET_AS = re.compile(r"^(?P<value>\S+)\s+as\s+(?:my|the)\s+(?:password|passcode|pin|code)(?P<tail>\s+.*)?$",
                       re.IGNORECASE)
COMPOSE = re.compile(r"^(?:a|an|the|my|some)\s+(?:\w+\s+)?(?:email|e-mail|letter|message|note|story|essay|poem|reply|"
                     r"response|post|tweet|review|summary|report|paragraph|text|cover letter|speech)\b", re.IGNORECASE)
SEARCH_SITE_FIRST = re.compile(r"^(?:search|look up|look for|find)\s+(?:on\s+)?(?P<site>[\w. ]+?)\s+for\s+(?P<q>.+)$",
                               re.IGNORECASE)
SEARCH_START = re.compile(r"^(?:search(?: the web| online| the internet| google| for)*|google|bing|look up|look for|"
                          r"find(?: me)?)\s+(?P<q>.+)$", re.IGNORECASE)
SITE_TAIL = re.compile(r"\s+(?:on|in|at|using|via)\s+", re.IGNORECASE)
LOCAL_PLACE = re.compile(r"^(?:my\s+.+|.+\s+(?:folder|app|application|program|window)|"
                         + "|".join(re.escape(a) for a in KNOWN_TYPING_APPS) + r"|file explorer|explorer|finder)$",
                         re.IGNORECASE)
PLAY_START = re.compile(r"^(?:play|watch|listen to|put on|stream)\s+(?P<q>.+?)(?:\s+on\s+(?P<site>youtube|spotify))?$",
                        re.IGNORECASE)
GENERIC_MEDIA = re.compile(r"^(?:the |this |that |a )?(?:video|song|movie|track|music|audio|it|this|that|clip)$",
                           re.IGNORECASE)
GO_START = re.compile(r"^(?:go to|goto|go on|visit|navigate to|browse to|head to|take me to|open up|open|load|"
                      r"pull up|bring up|show me|launch|start|run|fire up)\s+(?P<x>.+)$", re.IGNORECASE)
BROWSER_TAIL = re.compile(r"\s+(?:in|on|using|with)\s+(?P<browser>" + "|".join(sorted(BROWSERS, key=len, reverse=True))
                          + r")$", re.IGNORECASE)
WEBSITE_WORDS = re.compile(r"^(?:the\s+)?(?P<x>.+?)(?:\s+(?:website|web site|site|homepage|home page|page))?$",
                           re.IGNORECASE)
NOT_AN_APP = re.compile(r"\b(?:menu|tab|link|button|option|dropdown|item|row|email|message|chat|conversation|"
                        r"notification|file|document|attachment|video|picture|photo|image|post)s?$", re.IGNORECASE)
WINDOW_VERBS: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p, re.IGNORECASE), a) for p, a in (
    (r"^(?:close|quit|exit)\s*(?P<x>.*)$", "close"),
    (r"^(?:minimi[sz]e|hide)\s*(?P<x>.*)$", "minimize"),
    (r"^maximi[sz]e\s*(?P<x>.*)$", "maximize"),
    (r"^make\s+(?P<x>.+?)\s+(?:full ?screen|bigger|full size)$", "maximize"),
    (r"^(?:restore|un-?minimi[sz]e)\s*(?P<x>.*)$", "restore"),
    (r"^(?:switch to|focus on|focus|bring up|go back to|return to|activate|jump to)\s+(?P<x>.+)$", "focus"),
    (r"^bring\s+(?P<x>.+?)\s+(?:to the front|forward|up)$", "focus"),
))
SHOW_DESKTOP = re.compile(r"^(?:show|go to)\s+(?:the\s+|my\s+)?desktop$|^minimi[sz]e\s+(?:all|everything|all (?:the )?"
                          r"windows|all apps)$", re.IGNORECASE)
ALL_WINDOWS = re.compile(r"^(?:all|everything|all (?:the |my |open )?(?:windows|apps|programs|tabs))$", re.IGNORECASE)
KEY_START = re.compile(r"^(?:press|hit|push|tap|use)\s+(?P<keys>.+)$", re.IGNORECASE)
SCROLL_START = re.compile(r"^scroll(?:\s+(?P<dir>up|down|left|right))?(?P<amt>\s+(?:a\s+)?(?:little|bit|lot|more|"
                          r"(?:a\s+)?page|\d+\s+times))?(?:\s+(?:in|on)\s+(?P<win>.+))?$", re.IGNORECASE)
SCROLL_OTHER = re.compile(r"^(?:scroll|swipe)\b", re.IGNORECASE)
ZOOM_OTHER = re.compile(r"^zoom\b", re.IGNORECASE)
DRAG_START = re.compile(r"^(?:drag|drop|resize)\b|^move\b.+\b(?:to|into|onto)\b", re.IGNORECASE)
POWER_START = re.compile(r"^(?:shut ?down|restart|reboot|log ?off|log ?out|sign ?out of (?:the |my )?(?:computer|pc)|"
                         r"lock|sleep|hibernate|turn (?:off|on) (?:the |my )?(?:computer|pc|laptop|wifi|wi-fi|bluetooth))\b",
                         re.IGNORECASE)
BUTTON_WORDS = {"approve", "reject", "accept", "decline", "submit", "save", "cancel", "continue", "next", "back",
                "confirm", "delete", "remove", "archive", "send", "reply", "forward", "download", "upload", "share",
                "edit", "add", "create", "ok", "okay", "yes", "no", "allow", "deny", "dismiss", "skip", "finish",
                "done", "apply", "agree", "sign", "join", "follow", "like", "subscribe", "buy", "pay", "checkout",
                "mark", "flag", "pin", "star", "print", "export", "import", "update", "install", "retry", "refresh",
                "play", "pause", "mute", "unmute", "stop", "resume"}
STEP_BREAK = re.compile(r"\s*(?:,|;)?\s*\b(?:and then|then|after that|afterwards|and|next|finally)\b\s+|\s*[,;]\s+",
                        re.IGNORECASE)
COMMAND_START = re.compile(
    r"^(?:click|double[\s-]?click|right[\s-]?click|press|tap|select|choose|pick|hit|push|open|launch|start|run|"
    r"go|goto|visit|navigate|browse|head|take me|load|pull up|bring|show|type|write|enter|input|key in|put|insert|"
    r"fill|search|google|bing|look up|look for|find|play|watch|listen|stream|close|quit|exit|minimi[sz]e|maximi[sz]e|"
    r"restore|switch|focus|return to|activate|jump|hide|make|scroll|swipe|zoom|drag|drop|resize|move|save|undo|redo|"
    r"copy|paste|cut|refresh|reload|print|reopen|re-open|new tab|shut|reboot|lock|sleep)\b", re.IGNORECASE)


def _clean(text: str) -> str:
    return _strip_phrases(text.strip().strip(" .!?"), POLITE_PREFIXES, at_start=True).strip(" .!?,")


def _no_suffix(text: str) -> str:
    return _strip_phrases(text, POLITE_SUFFIXES, at_start=False).strip(" .!?,") or text


def _mask_quotes(text: str) -> str:
    """The same text with quoted parts blanked out, so 'and' or commas inside quotes never split steps."""
    return QUOTED_TEXT.sub(lambda m: "x" * len(m.group(0)), text)


def _starts_a_step(following: str) -> bool:
    words = following.split()
    if not words or not COMMAND_START.match(_clean(following)):
        return False
    return len(words) > 1 or words[0].islower()  # "Click Save and Exit": a capitalised single word is a label


def split_steps(goal: str) -> list[str]:
    """'Open File Explorer and then click Downloads' -> two steps. 'Click Terms and Conditions' stays one."""
    masked = _mask_quotes(goal)
    steps, start = [], 0
    for match in STEP_BREAK.finditer(masked):
        following = goal[match.end():]
        if following and _starts_a_step(following):
            steps.append(goal[start:match.start()])
            start = match.end()
    steps.append(goal[start:])
    return [s.strip(" ,;.") for s in steps if s.strip(" ,;.")]


def _quoted(text: str) -> tuple[str, str] | None:
    """(the quoted text, the rest with the quote removed)."""
    match = QUOTED_TEXT.search(text)
    if not match:
        return None
    inner = match.group(1) if match.group(1) is not None else match.group(2)
    return inner, (text[:match.start()] + " " + text[match.end():]).strip()


def _field_label(phrase: str) -> str:
    return re.sub(r"^(?:the|this|that|my|a)\s+", "", phrase.strip(), flags=re.IGNORECASE).strip()


def _is_field(label: str) -> bool:
    return bool(re.search(rf"\b{FIELD_WORDS}$", label, re.IGNORECASE))


def field_targets(field_: str) -> list[str]:
    """Labels to look for on screen for a box: 'search box' -> 'Search', then 'Search box'."""
    bare = re.sub(rf"\s+{FIELD_WORDS}$", "", field_, flags=re.IGNORECASE).strip()
    labels = [bare, field_] if bare and bare.lower() != field_.lower() else [field_]
    return [label[:1].upper() + label[1:] for label in labels if label]


def _split_place(rest: str) -> tuple[str, str] | None:
    """'hello in the search box' -> ('hello', 'the search box'); uses the last 'in …' that names a box or window."""
    for match in reversed(list(PLACE_WORD.finditer(rest))):
        place = rest[match.end():].strip()
        label = _field_label(place)
        if len(label.split()) <= 5 and (_is_field(label) or ADDRESS_BAR.match(label)
                                        or label.lower() in KNOWN_TYPING_APPS or re.search(r"\swindow$", label, re.I)):
            return rest[:match.start()].strip(), place
    return None


def _type_step(said: str, text: str, place: str, enter: bool = False, secret_hint: bool = False) -> Step:
    if not text.strip():
        raise Limit("Tell me the exact text to type.", "For example: `type \"hello\" in the search box`.")
    label = _field_label(place) if place.strip() else ""
    field_ = window = focus_key = ""
    if label and ADDRESS_BAR.match(label):
        focus_key = check_keys("ctrl+l")
    elif label and _is_field(label):
        field_ = label
    elif label:
        window = re.sub(r"\s+window$", "", label, flags=re.IGNORECASE)
    secret = secret_hint or is_secret_field(field_)
    step = Step("type", said=said, target=field_, text=text, enter=enter, window=window, focus_key=focus_key,
                secret=secret, sensitive="a sign-in or password step" if secret else sensitive_reason(field_))
    return replace(step, said=step.describe()) if secret else step


def _parse_type(said: str, body: str) -> Step | None:
    fill = FILL_IN.match(body)
    if fill:
        quoted = _quoted(fill.group("text"))
        place = fill.group("field")
        if not _is_field(_field_label(place)):
            place += " box"
        return _type_step(said, quoted[0] if quoted else fill.group("text").strip(" .!?"), place)
    match = TYPE_START.match(body)
    if not match:
        return None
    rest = match.group("rest").strip()
    secret_hint = False
    secret = SECRET_TEXT.match(rest) or SECRET_AS.match(rest)
    if secret:
        secret_hint, rest = True, (secret.group("value") + " " + (secret.groupdict().get("tail") or "")).strip()
        if not rest:
            raise Limit("I don't know your passwords.", "Type it yourself, or tell me the exact text to type.")
    quoted = _quoted(rest)
    if quoted:
        text, remainder = quoted
        place = re.sub(r"^(?:in|into|inside|on)\s+", "", remainder.strip(), flags=re.IGNORECASE)
        return _type_step(said, text, place, secret_hint=secret_hint)
    if COMPOSE.match(rest):
        raise Limit("I type exact words, but I don't write emails or letters for you.",
                    "Tell me the words to type, for example `type \"Hi Sam, see you at 3\"`.")
    rest = rest if secret_hint else _no_suffix(rest)
    split = _split_place(rest)
    if split:
        return _type_step(said, split[0], split[1], secret_hint=secret_hint)
    return _type_step(said, rest.strip(), "", secret_hint=secret_hint)


def _site_key(text: str) -> str | None:
    key = text.strip().lower().removeprefix("the ").removesuffix(".com").removesuffix(" website").strip()
    key = {"google images": "images", "google maps": "maps", "the web": "google", "web": "google",
           "internet": "google", "the internet": "google", "online": "google"}.get(key, key)
    return key if key in SEARCH_URLS else None


def _parse_search(said: str, body: str) -> Step | None:
    browser = ""
    bt = BROWSER_TAIL.search(body)
    if bt:
        browser, body = bt.group("browser").lower(), body[:bt.start()]
    first = SEARCH_SITE_FIRST.match(body)
    if first and _site_key(first.group("site")):
        query = first.group("q")
        quoted = _quoted(query)
        return Step("search", said=said, target=_site_key(first.group("site")) or "",
                    text=quoted[0] if quoted else _no_suffix(query).strip(" .!?"), browser=browser)
    match = SEARCH_START.match(body)
    if not match:
        return None
    query = match.group("q").strip()
    quoted = _quoted(query)
    if quoted:
        query, remainder = quoted
        site_text = re.sub(r"^(?:on|in|at|using|via|with)\s+", "", remainder, flags=re.IGNORECASE).strip()
    else:
        query = _no_suffix(query)
        site_text = ""
        for tail in reversed(list(SITE_TAIL.finditer(query))):
            place = query[tail.end():].strip()
            if _site_key(place) or _is_field(_field_label(place)) or LOCAL_PLACE.match(place):
                site_text, query = place, query[:tail.start()].strip()
                break
    if query.lower().startswith("for "):
        query = query[4:]
    if site_text:
        if _is_field(_field_label(site_text)):
            return _type_step(said, query, site_text, enter=True)
        site = _site_key(site_text)
        if site is None:
            raise Limit(f"I can search the web or sites like YouTube, but not inside {site_text}.",
                        f"Try `open {site_text}`, then `type \"{_short(query, 30)}\" in the search box`.")
        return Step("search", said=said, target=site if site != "google" else "", text=query.strip(" .!?"), browser=browser)
    return Step("search", said=said, target="", text=query.strip(" .!?"), browser=browser)


def _parse_go(said: str, body: str) -> Step | None:
    match = GO_START.match(body)
    whole_url = looks_like_url(body)
    if not match and not whole_url:
        return None
    x = body if whole_url else match.group("x").strip()
    browser = ""
    bt = BROWSER_TAIL.search(x)
    if bt:
        browser, x = bt.group("browser").lower(), x[:bt.start()].strip()
    x = _no_suffix(x)
    if looks_like_url(x):
        try:
            return Step("open_url", said=said, target=normalize_url(x), browser=browser)
        except LaunchError as error:
            raise Limit(str(error), "Give the address like `youtube.com` or `https://example.org`.") from error
    if re.match(r"^[a-z][a-z0-9+.-]*:", x, re.IGNORECASE) and not re.match(r"^https?:", x, re.IGNORECASE):
        raise Limit("I only open http and https web addresses.", "Give the address like `example.org`.")
    site = WEBSITE_WORDS.match(x)
    name = site.group("x").lower() if site else x.lower()
    navigation = bool(match) and not re.match(r"^(?:open|launch|start|run|fire up|open up)\b", body, re.IGNORECASE)
    if (navigation or browser) and name in SITES:
        return Step("open_url", said=said, target=SITES[name], browser=browser)
    if navigation and not re.match(r"^(?:go to|goto)\b", body, re.IGNORECASE):
        return None  # "show me", "bring up": let the window or click rules read it
    if re.match(r"^(?:open|open up|launch|start|run|fire up)\b", body, re.IGNORECASE) and not NOT_AN_APP.search(x):
        if browser:
            return None
        names = [t.label for t in goal_candidates_rules(f"open {x}")]
        bare = re.sub(r"^(?:the|my|a)\s+", "", re.sub(r"\s+(?:app|application|program|icon|shortcut|folder)$", "",
                                                     x, flags=re.IGNORECASE), flags=re.IGNORECASE).strip()
        for extra in (bare, x):
            if extra and all(extra.lower() != n.lower() for n in names):
                names.append(extra)
        return Step("open_app", said=said, target=said, names=tuple(n for n in names if n))
    return None


def _parse_window(said: str, body: str) -> Step | None:
    if SHOW_DESKTOP.match(body):
        if sys.platform != "win32":
            raise Limit("I can only show the desktop on Windows.", "Minimise windows one at a time, like `minimise Chrome`.")
        return Step("window", said=said, text="show_desktop")
    for pattern, action in WINDOW_VERBS:
        match = pattern.match(body)
        if not match:
            continue
        name = _no_suffix(match.group("x").strip())
        if ALL_WINDOWS.match(name):
            raise Limit("I handle one window at a time.", "Name one, like `close Notepad`.")
        if action == "close" and re.search(r"\b(?:tab)$", name, re.IGNORECASE):
            return None  # "close this tab" is a shortcut
        if action == "focus" and re.match(r"^(?:the\s+)?(?:previous|last|other)\s+(?:window|app)$", name, re.IGNORECASE):
            return Step("key", said=said, text=check_keys("alt+tab"))
        return Step("window", said=said, target=re.sub(r"^the\s+", "", name, flags=re.IGNORECASE), text=action,
                    sensitive=sensitive_reason(name))
    return None


def _parse_scroll(said: str, body: str) -> Step | None:
    match = SCROLL_START.match(body)
    if match and (match.group("dir") or "").lower() in ("left", "right"):
        raise Limit("I can only scroll up or down.", "Say `scroll down` or `scroll up`.")
    if match:
        amount_text = (match.group("amt") or "").lower()
        times = re.search(r"(\d+)\s+times", amount_text)
        amount = min(MAX_SCROLLS, int(times.group(1))) if times else (3 if re.search(r"lot|page|more", amount_text) else 1)
        return Step("scroll", said=said, text=(match.group("dir") or "down").lower(), amount=amount,
                    window=_no_suffix(match.group("win") or ""))
    if SCROLL_OTHER.match(body):
        raise Limit("I can't scroll until something appears yet.",
                    "Say `scroll down` (or `scroll down a lot`), then tell me what to click.")
    return None


def parse_step(step: str) -> Step | None:
    """One step as Capri will run it. None if the rules can't read it. Raises Limit for things Capri won't do."""
    said = step.strip().strip(" .!?")
    body = _clean(step)
    if not body:
        return None
    low = _no_suffix(body).lower()
    for pattern, keys in SHORTCUTS:
        if pattern.match(low):
            return Step("key", said=said, text=check_keys(keys))
    typed = _parse_type(said, body)
    if typed is not None:
        return typed
    key_match = KEY_START.match(_no_suffix(body))
    if key_match:
        keys = parse_keys(key_match.group("keys"))
        spec = key_match.group("keys").lower()
        clear = keys is not None and ("+" in keys or keys in CLEAR_KEYS or keys in BLOCKED_KEY_REASON
                                      or re.search(r"\b(?:key|arrow)s?\b", spec))
        if keys is not None and clear:
            return Step("key", said=said, text=check_keys(keys))
    if DRAG_START.match(body):
        raise Limit("I can't drag things yet.", "I can click, double-click or right-click the item instead.")
    if POWER_START.match(body):
        raise Limit("I can't shut down, restart or lock the computer.",
                    "Try `Click Start`, then choose the power option yourself.")
    scrolled = _parse_scroll(said, body)
    if scrolled is not None:
        return scrolled
    if ZOOM_OTHER.match(body):
        raise Limit("I can only zoom with `zoom in` or `zoom out`.", "Say `zoom in` or `zoom out`.")
    searched = _parse_search(said, body)
    if searched is not None:
        return searched
    play = PLAY_START.match(_no_suffix(body))
    if play and not GENERIC_MEDIA.match(play.group("q")):
        return Step("search", said=said, target=(play.group("site") or "youtube").lower(), text=play.group("q").strip())
    gone = _parse_go(said, body)
    if gone is not None:
        return gone
    window = _parse_window(said, body)
    if window is not None:
        return window
    low = body.lower()
    if any(low == p or low.startswith(p + " ") for p, _ in VERB_PHRASES) or (play and GENERIC_MEDIA.match(play.group("q"))):
        goal = said if not play else "click Play"
        if goal_candidates_rules(goal):
            return Step("click", said=said, target=goal, sensitive=sensitive_reason(goal))
        raise Limit("I couldn't tell what to click.",
                    "Name the text shown on or under the item, for example `Click Submit`.")
    words = low.split()
    if words[0] in BUTTON_WORDS and (len(words) <= 3 or " for " in f" {low} ") and goal_candidates_rules(said):
        return Step("click", said=said, target=said, sensitive=sensitive_reason(said))  # "Approve invoice INV-7 for Acme"
    return None


def optimize(steps: list[Step]) -> list[Step]:
    """Fewer, surer steps: 'click the search box, type cats' -> one typing step; 'open Chrome, go to x.com' -> one."""
    out: list[Step] = []
    for step in steps:
        prev = out[-1] if out else None
        if prev is not None:
            if step.kind == "key" and step.text == "enter" and prev.kind == "type" and not prev.enter:
                out[-1] = replace(prev, enter=True, said=prev.said if prev.secret else f"{prev.said}, then press Enter")
                if prev.secret:
                    out[-1] = replace(out[-1], said=out[-1].describe())
                continue
            if step.kind == "type" and not step.target and not step.window and not step.focus_key and prev.kind == "click":
                label = goal_candidates_rules(prev.target)
                if label and label[0].action == "click" and (_is_field(label[0].label) or FIELD_NAMES.match(label[0].label)):
                    field_ = label[0].label
                    secret = step.secret or is_secret_field(field_)
                    merged = replace(step, target=field_, secret=secret,
                                     sensitive=step.sensitive or prev.sensitive or ("a sign-in or password step" if secret else ""))
                    out[-1] = replace(merged, said=merged.describe() if secret else f"{prev.said}, then {step.said}")
                    continue
            if step.kind in ("open_url", "search") and prev.kind == "open_app" and not step.browser:
                browser = next((n.lower() for n in prev.names if n.lower() in BROWSERS), "")
                if browser:
                    out[-1] = replace(step, browser=browser, said=f"{prev.said}, then {step.said}")
                    continue
            if step.kind == "search" and not step.target and prev.kind == "open_app" and len(prev.names) == 1 \
                    and prev.names[0].lower() in SEARCH_URLS:
                out[-1] = replace(step, target=prev.names[0].lower(), said=f"{prev.said}, then {step.said}")
                continue
            if step.kind == "search" and not step.target and prev.kind == "open_url":
                site = search_site_of(prev.target)
                if site:
                    out[-1] = replace(step, target=site, browser=prev.browser, said=f"{prev.said}, then {step.said}")
                    continue
        out.append(step)
    return out


def _with_request_sensitivity(goal: str, steps: list[Step]) -> list[Step]:
    """A sensitive request ("log in to my bank") makes every click, typing and key step in it ask first, and a
    request that mentions a password hides everything it types."""
    reason = sensitive_reason(goal)
    if not reason:
        return steps
    out = []
    for step in steps:
        if step.kind in ("click", "type", "key"):
            step = replace(step, sensitive=step.sensitive or reason)
        if step.kind == "type" and not step.secret and is_secret_field(goal):
            step = replace(step, secret=True)
            step = replace(step, said=step.describe())
        out.append(step)
    return out


def _question(cleaned: str) -> Assessment | None:
    how = HOW_DO_I.match(cleaned)
    if how or (QUESTION_START.search(cleaned) and not COMMAND_START.match(cleaned)):
        hint = "Turn off agent mode (the agent button at the top) and ask me there."
        if how:
            try:
                if parse_step(how.group(1)) is not None:
                    hint += f" Or say `{how.group(1).strip(' ?')}` and I'll do it."
            except Limit:
                pass
        return Assessment(False, message="That sounds like a question.", suggestion=hint)
    return None


def assess(goal: str) -> Assessment:
    text = goal.strip()
    cleaned = _clean(text)
    if not cleaned:
        return Assessment(False, message="Tell me what to do.", suggestion="For example: `Open Word`.")
    question = _question(cleaned)
    if question is not None:
        return question
    return assess_steps(text, split_steps(text))


def assess_steps(goal: str, parts: list[str], from_model: bool = False) -> Assessment:
    """Check each part. Used for the user's own steps and for steps the planner model proposes."""
    done: list[Step] = []
    for part in parts:
        try:
            step = parse_step(part)
        except Limit as limit:
            suggestion = limit.suggestion
            if done:
                suggestion = "I can do this part: " + ", then ".join(f"`{s.said}`" for s in done) + ". " + suggestion
            return Assessment(False, message=limit.message, suggestion=suggestion)
        if step is None:
            if from_model:
                return Assessment(False, message="I couldn't work out steps for that.", suggestion=EXAMPLES)
            return Assessment(False, message="I couldn't tell what to do.", suggestion=EXAMPLES, needs_model=True)
        done.append(step)
    steps = _with_request_sensitivity(goal, optimize(done))
    if not steps:
        return Assessment(False, message="I couldn't tell what to do.", suggestion=EXAMPLES)
    if len(steps) > MAX_PLAN_STEPS:
        first = ", then ".join(f"`{s.said}`" for s in steps[:MAX_PLAN_STEPS])
        return Assessment(False, message=f"That's more than {MAX_PLAN_STEPS} steps for one request.",
                          suggestion=f"Start with: {first}.")
    return Assessment(True, steps=steps)
