"""Text-only planner. It never receives pixels and can never override a STOP.

Two implementations share one interface:
  RuleBasedPlanner  reads the goal with rules and decides each step from VisionPsy2's report
  LlmPlanner        the same, plus a small local text model for goals the rules can't read
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import requests

from core import config

log = logging.getLogger("capri.planner")

ActionName = Literal["click", "double_click", "right_click", "type", "key", "scroll", "done", "stop"]
MAX_LABEL_CANDIDATES = 3

# Everyday phrasing around the on-screen label ("Can you click on the Word desktop icon for me?").
POLITE_PREFIXES = ("please", "kindly", "can you", "could you", "would you", "will you", "i want you to",
                   "i'd like you to", "i would like you to", "help me", "go ahead and", "just", "now", "and", "then")
POLITE_SUFFIXES = ("please", "for me", "right now", "now", "thanks", "thank you", "quickly")
VERB_PHRASES: tuple[tuple[str, ActionName], ...] = (
    ("double-click", "double_click"), ("double click", "double_click"), ("doubleclick", "double_click"),
    ("right-click", "right_click"), ("right click", "right_click"), ("rightclick", "right_click"),
    ("open up", "double_click"), ("open", "double_click"), ("launch", "double_click"), ("start", "double_click"),
    ("run", "double_click"), ("click", "click"), ("press", "click"), ("tap", "click"), ("select", "click"),
    ("choose", "click"), ("pick", "click"), ("hit", "click"), ("push", "click"), ("go to", "click"),
)
LEADING_FILLER = ("on", "onto", "at", "the", "a", "an", "my", "your")
ITEM_WORDS = ("desktop icon", "desktop shortcut", "icon", "shortcut", "button", "application", "app", "program")
GENERIC_WORDS = set(LEADING_FILLER) | {"desktop", "icon", "shortcut", "button", "application", "app", "program",
                                       "taskbar", "screen", "item", "thing", "it", "this", "that", "me"}
PRONOUNS = {"it", "this", "that", "them", "here", "there", "me"}
OPENS_ITEM = re.compile(r"\b(?:desktop|app|application|program)\b", re.IGNORECASE)  # "click the Word desktop icon"
PLACE_PHRASE = re.compile(r"\s+(?:on|in|from|at)\s+(?:the\s+|my\s+)?(?:desktop|taskbar|task bar|screen|dock|"
                          r"start menu|toolbar|menu bar|sidebar|page|window)$", re.IGNORECASE)
NAMED_ITEM = re.compile(r"^(?:desktop\s+)?(?:icon|shortcut|button|app|application|program|link|tab|item|option)\s+"
                        r"(?:for|of|labell?ed|called|named|that says|saying)\s+(.+)$", re.IGNORECASE)
QUOTED = re.compile(r"(?:^|\s)[\"“'‘]([^\"”'’]{1,60})[\"”'’](?=$|\s|[.,!?])")
# Described items ("open my browser") -> names usually shown on screen.
SCREEN_NAMES: dict[str, tuple[str, ...]] = {
    "browser": ("Google Chrome", "Microsoft Edge", "Firefox"),
    "web browser": ("Google Chrome", "Microsoft Edge", "Firefox"),
    "internet": ("Google Chrome", "Microsoft Edge", "Firefox"),
    "file explorer": ("File Explorer", "This PC"),
    "files": ("File Explorer", "This PC"),
    "file manager": ("File Explorer", "Finder"),
    "explorer": ("File Explorer",),
    "trash": ("Recycle Bin", "Trash"),
    "bin": ("Recycle Bin", "Trash"),
    "rubbish bin": ("Recycle Bin", "Trash"),
    "spreadsheet": ("Excel",),
    "word processor": ("Word",),
    "presentation": ("PowerPoint",),
    "slides": ("PowerPoint",),
    "email": ("Outlook", "Mail"),
    "mail": ("Outlook", "Mail"),
    "text editor": ("Notepad", "TextEdit"),
    "notes": ("Notepad", "Notes"),
    "terminal": ("Terminal", "Command Prompt"),
    "command prompt": ("Command Prompt", "Terminal"),
    "app store": ("Microsoft Store", "App Store"),
    "store": ("Microsoft Store", "App Store"),
}


@dataclass(frozen=True)
class Target:
    label: str
    context: str
    action: ActionName = "click"

    def describe(self) -> str:
        return f"the '{self.label}' element" + (f" for {self.context}" if self.context else "")


@dataclass(frozen=True)
class PlannedAction:
    action: ActionName
    target: int | None = None
    text: str = ""
    reason: str = ""
    source: str = "rules"


@dataclass
class PlannerState:
    goal: str
    target: Target
    history: list[dict] = field(default_factory=list)
    vision: dict = field(default_factory=dict)


def _strip_phrases(text: str, phrases: tuple[str, ...], at_start: bool) -> str:
    changed = True
    while changed and text:
        changed = False
        low = text.lower()
        for phrase in phrases:
            if low == phrase:
                return ""
            if at_start and low.startswith(phrase + " "):
                text, changed = text[len(phrase):].lstrip(" ,"), True
                break
            if not at_start and low.endswith(" " + phrase):
                text, changed = text[: len(text) - len(phrase)].rstrip(" ,"), True
                break
    return text


def _is_generic(label: str) -> bool:
    return all(word in GENERIC_WORDS for word in label.lower().split())


def _starts_with_verb(text: str) -> bool:
    low = text.lower()
    return any(low == phrase or low.startswith(phrase + " ") for phrase, _ in VERB_PHRASES)


def _as_label(text: str) -> str:
    text = text.strip(" ,.!?\"'“”‘’")
    return text[:1].upper() + text[1:] if text.islower() else text


def goal_candidates_rules(goal: str) -> list[Target]:
    """Readings of the goal, most likely first: the on-screen label, then less-cleaned wording as a backup.

    'Approve invoice INV-7 for Acme' -> label 'Approve', context 'invoice INV-7 for Acme'.
    'Can you click on the Word desktop icon for me?' -> 'Word', then 'Word desktop icon'.
    """
    text = goal.strip().strip(" .!?")
    quoted = QUOTED.search(text)
    text = _strip_phrases(text, POLITE_PREFIXES, at_start=True).strip(" .!?,")
    if not text:
        return []
    low = text.lower()
    verb = next(((phrase, action) for phrase, action in VERB_PHRASES if low == phrase or low.startswith(phrase + " ")),
                None)
    if verb is None:
        text = _strip_phrases(text, POLITE_SUFFIXES, at_start=False) or text
        words = text.split(maxsplit=1)
        return [Target(label=words[0][:1].upper() + words[0][1:].lower(), context=words[1] if len(words) > 1 else "")]
    phrase, action = verb
    after_verb = text[len(phrase):].strip(" ,")
    rest = _strip_phrases(_strip_phrases(after_verb, POLITE_SUFFIXES, at_start=False), LEADING_FILLER, at_start=True)
    if not rest:
        rest = _strip_phrases(after_verb, LEADING_FILLER, at_start=True)  # the label itself was e.g. "Now"
    if not rest or rest.lower() in PRONOUNS:
        return []
    cleaned = _strip_phrases(PLACE_PHRASE.sub("", rest), ITEM_WORDS, at_start=False)
    cleaned = _strip_phrases(cleaned, LEADING_FILLER, at_start=True)
    if action == "click" and cleaned.lower() != rest.lower() and OPENS_ITEM.search(rest):
        action = "double_click"  # "the Word desktop icon", "the Word app": opened, not just selected
    labels: list[tuple[str, str]] = []
    if quoted:
        labels.append((quoted.group(1).strip(), ""))
    labels.extend((name, "") for name in SCREEN_NAMES.get(cleaned.lower(), ()))
    named = NAMED_ITEM.match(rest)
    if named:
        labels.append((named.group(1), ""))
    for label in (cleaned, rest):
        if not label:
            continue
        labels.append((label, ""))
        head, sep, tail = label.partition(" for ")
        if sep and head and tail and not _is_generic(head):
            labels.append((head, tail))  # 'Approve for INV-7' -> label 'Approve', context 'INV-7'
    targets: list[Target] = []
    for label, context in labels:
        label = _as_label(label)
        if not label or _is_generic(label) or any(t.label.lower() == label.lower() and t.context == context
                                                  for t in targets):
            continue
        targets.append(Target(label=label, context=context, action=action))
    if not targets:  # the label really is a generic word, e.g. a button called "Desktop"
        targets.append(Target(label=_as_label(rest), context="", action=action))
    return targets[:MAX_LABEL_CANDIDATES]


def parse_goal_rules(goal: str) -> Target:
    candidates = goal_candidates_rules(goal)
    return candidates[0] if candidates else Target(label="", context="")


DESCRIPTIVE_WORDS = {"i", "my", "me", "that", "which", "who", "where", "thing", "something", "for", "use", "used",
                     "using", "whatever"}
MAX_CONFIDENT_LABEL_WORDS = 3


def rules_can_read(candidates: list[Target]) -> bool:
    """True when the rules found a plain label; descriptions ("the program I use for budgets") need the model."""
    if not candidates:
        return False
    if candidates[0].context:
        return True  # task-style goal: "Approve invoice INV-7 for Acme"
    for target in candidates:
        words = target.label.lower().split()
        if len(words) > MAX_CONFIDENT_LABEL_WORDS or DESCRIPTIVE_WORDS.intersection(words):
            return False
    return True


class RuleBasedPlanner:
    name = "rules"

    def parse_goal(self, goal: str) -> Target:
        return parse_goal_rules(goal)

    def goal_candidates(self, goal: str) -> list[Target]:
        return goal_candidates_rules(goal)

    def next_action(self, state: PlannerState) -> PlannedAction:
        vision = state.vision
        acted = any(h.get("action") in ("click", "double_click", "right_click") for h in state.history)
        if vision.get("decision") == "stop":
            return PlannedAction("stop", reason=f"VisionPsy2 reported {vision.get('reason')}")
        if acted:
            if vision.get("effect_confirmed") is True:
                return PlannedAction("done", reason="VisionPsy2 confirmed the screen shows the expected result")
            return PlannedAction("stop", reason="the action was performed but its effect could not be confirmed; not retrying")
        if vision.get("decision") == "found" and vision.get("verified") is True:
            return PlannedAction(state.target.action, target=vision.get("chosen_mark"),
                                 reason="exactly one element matched and the zoomed check confirmed its label")
        return PlannedAction("stop", reason="no verified target")


SYSTEM_PROMPT = (
    "You read a computer task and name the element on screen to click. You never see the screen. Answer as JSON."
)

GOAL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["label", "context", "action", "screen_name"],
    "properties": {
        "label": {"type": "string"},
        "context": {"type": "string"},
        "action": {"type": "string", "enum": ["click", "double_click", "right_click"]},
        "screen_name": {"type": "string"},
    },
}
MAX_SCREEN_NAME_WORDS = 4


class LlmPlanner:
    """Rules first; the text model is started and asked only when the rules can't read the goal.

    Each step's action comes from the rules: VisionPsy2's report fully decides it.
    """
    name = "llm"

    def __init__(self, base_url: str | None = None, timeout: float = config.PLANNER_REQUEST_TIMEOUT_S,
                 ensure_server: Callable[[], bool] = lambda: True):
        self.base_url = base_url or f"http://{config.HOST}:{config.PLANNER_PORT}"
        self.timeout = timeout
        self.ensure_server = ensure_server
        self.fallback = RuleBasedPlanner()
        self.fallbacks_used: list[str] = []
        self.model_used = False

    def _complete(self, user: str, schema: dict, max_tokens: int = 200, system: str = SYSTEM_PROMPT) -> object:
        response = requests.post(
            f"{self.base_url}/v1/chat/completions",
            json={
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": config.TEMPERATURE,
                "seed": config.SEED,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}},
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        return json.loads(response.json()["choices"][0]["message"]["content"])

    def _parse_raw(self, goal: str) -> dict | None:
        prompt = (
            "Split this computer task into the visible label of the element to click (label), the item it belongs to "
            f"(context, empty if none) and the click type. Task: {goal!r}. "
            "Example: 'Approve invoice INV-7 for Acme' -> label 'Approve', context 'invoice INV-7 for Acme'. "
            "If the task describes the item instead of naming it, put the name most likely written on screen in "
            "screen_name (example: 'open the spreadsheet program' -> screen_name 'Excel'); otherwise leave it empty."
        )
        try:
            raw = self._complete(prompt, GOAL_SCHEMA)
            return raw if isinstance(raw, dict) else None
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            log.warning("planner goal parse failed: %s", error)
            return None

    def _target_from(self, raw: dict | None, goal: str) -> Target:
        label = raw.get("label") if raw else None
        if isinstance(label, str) and label.strip() and label.lower() in goal.lower() \
                and raw.get("action") in ("click", "double_click", "right_click"):
            return Target(label=label.strip(), context=str(raw.get("context", "")).strip(), action=raw["action"])
        self.fallbacks_used.append("parse_goal")
        return self.fallback.parse_goal(goal)

    def parse_goal(self, goal: str) -> Target:
        return self._target_from(self._parse_raw(goal), goal)

    def goal_candidates(self, goal: str) -> list[Target]:
        """Rules first, then the model's label, then its guess at the on-screen name; each tried only if earlier ones fail."""
        candidates = goal_candidates_rules(goal)
        if rules_can_read(candidates):
            return candidates
        if not self.ensure_server():
            self.fallbacks_used.append("planner_unavailable")
            return candidates
        self.model_used = True
        raw = self._parse_raw(goal)
        model = self._target_from(raw, goal)
        label = _as_label(_strip_phrases(PLACE_PHRASE.sub("", model.label), ITEM_WORDS, at_start=False))
        if _starts_with_verb(label) or label.lower() == goal.strip(" .!?").lower():
            label = ""  # the model returned the instruction, not the label
        context = model.context
        context_low = context.lower()
        if (label.lower() in context_low or context_low not in goal.lower()
                or any(context_low == p or context_low.startswith(p + " ") for p, _ in VERB_PHRASES)):
            context = ""  # the model restated the task instead of naming the item the label belongs to
        action = candidates[0].action if candidates else model.action
        if label and not _is_generic(label) and all(label.lower() != c.label.lower() for c in candidates):
            candidates.append(Target(label=label, context=context, action=action))
        candidates = candidates[:MAX_LABEL_CANDIDATES + 1]
        guess = raw.get("screen_name") if raw else None
        names_an_item = bool(candidates) and not candidates[0].context  # not "Approve X for Y"
        if isinstance(guess, str) and names_an_item:
            guess = _as_label(_strip_phrases(guess.strip(" .!?"), ITEM_WORDS, at_start=False))
            if (guess and len(guess.split()) <= MAX_SCREEN_NAME_WORDS and not _is_generic(guess)
                    and not _starts_with_verb(guess)
                    and all(guess.lower() != c.label.lower() for c in candidates)):
                candidates.append(Target(label=guess, context="", action=action))
        return candidates

    def next_action(self, state: PlannerState) -> PlannedAction:
        return self.fallback.next_action(state)

    def plan_steps(self, request: str) -> list[str] | None:
        """Split a request the rules can't read into plain commands ('open Outlook'). The caller checks every
        command with the same rules as the user's own words, so the model can't add new kinds of action."""
        if not self.ensure_server():
            return None
        self.model_used = True
        try:
            raw = self._complete(PLAN_PROMPT.format(request=request), PLAN_SCHEMA, max_tokens=PLAN_MAX_TOKENS,
                                 system=PLAN_SYSTEM)
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            log.warning("planner could not split the request: %s", error)
            return None
        items = raw.get("steps") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return None
        commands = [command_from_plan(item) for item in items[:MAX_PLAN_ITEMS] if isinstance(item, dict)]
        return [c for c in commands if c]


PLAN_SYSTEM = "You plan the steps a desktop agent takes for a request. You never see the screen. Answer as JSON."
PLAN_MAX_TOKENS = 400
MAX_PLAN_ITEMS = 6
PLAN_KINDS = ["open_app", "open_website", "web_search", "click", "double_click", "right_click", "type", "press_key",
              "scroll", "window"]
PLAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["steps"],
    "properties": {"steps": {"type": "array", "maxItems": MAX_PLAN_ITEMS, "items": {
        "type": "object", "additionalProperties": False, "required": ["do", "what", "text"],
        "properties": {"do": {"type": "string", "enum": PLAN_KINDS}, "what": {"type": "string"},
                       "text": {"type": "string"}}}}},
}
PLAN_PROMPT = (
    "Turn the request into steps for a desktop agent. Step types: "
    "open_app (what = app or folder name); open_website (what = web address); "
    "web_search (what = site such as youtube, amazon or wikipedia, or empty for Google; text = what to search for); "
    "click / double_click / right_click (what = the exact text written on the button, link or icon); "
    "type (what = the box to type in, or empty for where the cursor is; text = the exact words to type); "
    "press_key (what = enter, tab or a shortcut like ctrl+s); scroll (what = up or down); "
    "window (what = window name; text = close, minimize, maximize or switch to). "
    "Use as few steps as possible, at most 6, and prefer open_app, open_website and web_search over clicking. "
    "Never invent passwords, codes, card numbers or personal details. If the request needs something the user "
    "did not give, or can't be done with these steps, return no steps.\n"
    "Examples: 'find a cat video' -> web_search youtube 'cat video'. 'check my email' -> open_app 'Outlook'. "
    "'log in to gmail' -> open_website 'mail.google.com'. 'make a new document in Word' -> open_app 'Word', "
    "click 'Blank document'.\nRequest: {request!r}"
)


def _quote(text: str) -> str:
    text = text.strip()
    return f"'{text}'" if '"' in text else f'"{text}"'


def command_from_plan(item: dict) -> str:
    """One model step as the words a user would type, for the rules to check."""
    kind, what, text = item.get("do"), str(item.get("what", "")).strip(), str(item.get("text", "")).strip()
    if kind == "open_app" and what:
        return f"open {what}"
    if kind == "open_website" and what:
        return f"go to {what}"
    if kind == "web_search" and text:
        return f"search {what} for {_quote(text)}" if what else f"search the web for {_quote(text)}"
    if kind in ("click", "double_click", "right_click") and what:
        verb = {"click": "click", "double_click": "double-click", "right_click": "right-click"}[kind]
        return f"{verb} {_quote(what)}"
    if kind == "type" and text:
        if not what:
            return f"type {_quote(text)}"
        box = what if re.search(r"\b(?:box|field|bar|input|area)$", what, re.IGNORECASE) else f"{what} box"
        return f"type {_quote(text)} in the {box}"
    if kind == "press_key" and what:
        return f"press {what}"
    if kind == "scroll":
        return f"scroll {what.lower() if what.lower() in ('up', 'down') else 'down'}"
    if kind == "window" and what:
        action = text.lower() if text.lower() in ("close", "minimize", "maximize", "switch to") else "switch to"
        return f"{action} {what}"
    return ""


def enforce_stop(vision: dict, planned: PlannedAction) -> PlannedAction:
    """A VisionPsy2 STOP always wins over the planner."""
    if vision.get("decision") == "stop" and planned.action != "stop":
        return PlannedAction("stop", reason=f"VisionPsy2 STOP ({vision.get('reason')}) overrides planner '{planned.action}'",
                             source=planned.source + "+stop_enforced")
    return planned
