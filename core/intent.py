"""Can agent mode do this request? Split it into click steps, or say plainly why not and what to try instead.

Agent mode can click, double-click and right-click things that are visible on screen, one step after another.
It cannot type, press keys, scroll, drag, answer questions or change system power state; requests that need
those get a short explanation and a suggestion it can actually run.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.planner import POLITE_PREFIXES, VERB_PHRASES, _strip_phrases, goal_candidates_rules

MAX_PLAN_STEPS = 4
CAPABILITY = "In agent mode I can click, double-click or right-click things you can see, one step at a time."

QUESTION_START = re.compile(
    r"^(?:what|what's|whats|where|which|who|why|how|when|is|are|does|do|did|was|were|tell me|explain|describe|"
    r"summari[sz]e|read|translate|show me what)\b", re.IGNORECASE)
HOW_DO_I = re.compile(r"^how (?:do|can|could|should) i\s+(.+?)\??$", re.IGNORECASE)
TYPE_START = re.compile(r"^(?:type|write|enter|fill in|fill out|input|search for|search|google|look up|compose|"
                        r"reply|respond|rename|send (?:a |an )?(?:message|email|e-mail|text)|email|text|message|"
                        r"translate|paste|copy|cut|undo|redo|save as)\b", re.IGNORECASE)
SCROLL_START = re.compile(r"^(?:scroll|swipe|zoom)\b", re.IGNORECASE)
DRAG_START = re.compile(r"^(?:drag|drop|resize)\b|^move\b.+\b(?:to|into|onto)\b", re.IGNORECASE)
KEY_NAMES = (r"enter|return|escape|esc|tab|space|spacebar|backspace|delete key|ctrl|control|alt|shift|win|"
             r"windows key|cmd|command|f\d{1,2}|arrow|up|down|left|right|home|end|page up|page down")
KEY_START = re.compile(rf"^(?:press|hit|push|use)\s+(?:the\s+)?(?:{KEY_NAMES})\b|"
                       r"\b(?:ctrl|alt|cmd|shift)\s*\+|keyboard shortcut|\bhotkey\b", re.IGNORECASE)
POWER_START = re.compile(r"^(?:shut ?down|restart|reboot|log ?off|log ?out|sign ?out|lock|sleep|hibernate|"
                         r"turn (?:off|on) (?:the |my )?(?:computer|pc|laptop|wifi|wi-fi|bluetooth))\b", re.IGNORECASE)
URL = re.compile(r"\bhttps?://|\bwww\.|\b[\w-]+\.(?:com|org|net|io|ai|dev|edu|gov|co)\b", re.IGNORECASE)
CLOSE_START = re.compile(r"^(?:close|quit|exit|minimi[sz]e|maximi[sz]e)\b", re.IGNORECASE)
STEP_BREAK = re.compile(r"\s*(?:,|;)?\s*\b(?:and then|then|after that|afterwards|and|next|finally)\b\s+|\s*[,;]\s+",
                        re.IGNORECASE)


@dataclass(frozen=True)
class Assessment:
    supported: bool
    steps: list[str] = field(default_factory=list)  # click steps to run in order
    message: str = ""                                # why not, in one short sentence
    suggestion: str = ""                             # what to try instead

    def text(self) -> str:
        """The reply shown in the pop-up when the request can't be run."""
        parts = [f"**{self.message}** {CAPABILITY}"]
        if self.suggestion:
            parts.append(self.suggestion)
        return "\n\n".join(parts)


def _clean(text: str) -> str:
    return _strip_phrases(text.strip().strip(" .!?"), POLITE_PREFIXES, at_start=True).strip(" .!?,")


def _starts_with_verb(text: str) -> bool:
    low = _clean(text).lower()
    if any(low == phrase or low.startswith(phrase + " ") for phrase, _ in VERB_PHRASES):
        return True
    return any(p.search(low) for p in (TYPE_START, SCROLL_START, DRAG_START, KEY_START, POWER_START, CLOSE_START))


def split_steps(goal: str) -> list[str]:
    """'Open File Explorer and then click Downloads' -> two steps. 'Click Terms and Conditions' stays one."""
    steps, start = [], 0
    for match in STEP_BREAK.finditer(goal):
        following = goal[match.end():]
        if following and _starts_with_verb(following):
            steps.append(goal[start:match.start()])
            start = match.end()
    steps.append(goal[start:])
    return [s.strip(" ,;.") for s in steps if s.strip(" ,;.")]


def _limitation(step: str) -> tuple[str, str] | None:
    """(why not, what to try) for a step agent mode can't do, or None if it can."""
    low = _clean(step).lower()
    if URL.search(low):
        return ("I can't type web addresses yet.",
                "Try `Open Google Chrome` (or your browser), then type the address yourself.")
    if KEY_START.search(low):
        return "I can't press keyboard keys yet.", "Press the keys yourself, or tell me a button to click."
    if TYPE_START.search(low):
        return ("I can't type text yet.",
                "I can click the box or app for you, for example `Click the search box`, then you type.")
    if SCROLL_START.search(low):
        return "I can't scroll yet.", "Scroll until the item is visible, then tell me what to click."
    if DRAG_START.search(low):
        return "I can't drag things yet.", "I can click, double-click or right-click the item instead."
    if POWER_START.search(low):
        return ("I can't shut down, restart or lock the computer.",
                "Try `Click Start`, then choose the power option yourself.")
    if CLOSE_START.search(low):
        return ("I can't close or resize windows by name yet.",
                "Bring that window to the front and say `Click Close` (the X button).")
    return None


def assess(goal: str) -> Assessment:
    text = goal.strip()
    if not _clean(text):
        return Assessment(False, message="Tell me what to click.", suggestion="For example: `Open Word`.")
    cleaned = _clean(text)
    how = HOW_DO_I.match(cleaned)
    if how or (QUESTION_START.search(cleaned) and not _starts_with_verb(cleaned)):
        hint = "Turn off agent mode (the agent button at the top) and ask me there."
        if how and _limitation(how.group(1)) is None and goal_candidates_rules(how.group(1)):
            hint += f" Or say `{how.group(1).strip(' ?')}` and I'll do it."
        return Assessment(False, message="That sounds like a question.", suggestion=hint)
    steps = split_steps(text)
    doable: list[str] = []
    for step in steps:
        limit = _limitation(step)
        if limit is not None:
            message, suggestion = limit
            if doable:
                suggestion = "I can do this part: " + ", then ".join(f"`{s}`" for s in doable) + ". " + suggestion
            return Assessment(False, message=message, suggestion=suggestion)
        if not goal_candidates_rules(step):
            return Assessment(False, message="I couldn't tell what to click.",
                              suggestion="Name the text shown on or under the item, for example `Open Word` "
                                         "or `Click Submit`.")
        doable.append(step)
    if len(doable) > MAX_PLAN_STEPS:
        first = ", then ".join(f"`{s}`" for s in doable[:MAX_PLAN_STEPS])
        return Assessment(False, message=f"That's more than {MAX_PLAN_STEPS} steps for one request.",
                          suggestion=f"Start with: {first}.")
    return Assessment(True, steps=doable)
