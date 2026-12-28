"""Capri's answer to "what can you do?". Pure: no model calls."""
from __future__ import annotations

import re

_NAME = r"(?:(?:hey|hi|hello|ok|okay|so)\s*,?\s*)?(?:capri\s*,?\s*)?"
_YOU = r"(?:you|capri)"
ABOUT_QUESTION = re.compile(
    _NAME + r"(?:"
    rf"what (?:else |all |exactly )?(?:can|could) {_YOU} (?:do|help (?:me )?with)(?: for me| here)?"
    rf"|what (?:are|is) {_YOU} (?:capable of|able to do|good at|for)"
    rf"|what (?:are )?(?:your|capri'?s) (?:capabilities|features|abilities|skills|limits|limitations|commands)"
    rf"|what (?:capabilities|features|abilities|skills|commands) (?:do|does) {_YOU} have"
    rf"|what (?:do|does) {_YOU} do"
    rf"|how (?:can|could|do) {_YOU} help(?: me)?"
    rf"|(?:can|could) {_YOU} do anything else"
    rf"|what (?:can|could|should) i (?:ask|say to|tell|do with) {_YOU}"
    rf"|what (?:are|is) {_YOU}|who are you"
    rf"|tell me (?:about yourself|about capri|what {_YOU} can do)"
    rf"|(?:show|list|tell) (?:me )?(?:your |capri'?s |all )?(?:capabilities|features|commands)"
    r"|help|capabilities|features|commands"
    r")",
    re.IGNORECASE,
)

ABOUT_CAPRI = """**Here's what I can do:**

**Answer questions**
- Ask me anything; I answer from what I know.
- Turn on **Live** (next to the circle button) and I read your screen to answer: "what does this error mean?", \
"summarise this page".
- Ask follow-ups like "and the second one?". I remember your last few questions for 10 minutes.
- Click the circle button and draw around something to ask about just that part (works with Live off too).
- Attach an image or PDF with **+**, by dragging it onto me, or with Ctrl+V.
- If I can't answer, or you circle something and ask what it is, I search the web in your browser.

**Do things on your computer**
- Open apps, folders, desktop files and websites: "open Word", "open Downloads", "go to youtube.com"
- Search sites: "search YouTube for lo-fi music", "search Amazon for headphones"
- Click things on screen: "click Submit"
- Press keys and shortcuts, and scroll: "press ctrl+s", "scroll down"
- Switch, minimise, maximise or close windows: "switch to Chrome", "close Notepad"

**Good to know**
- Click the mic to speak instead of typing.
- Press Esc or the stop button to stop me at any time.
- I ask before each step. With **Full control** on I don't, but I still ask before sign-ins, passwords, payments, \
sending or deleting.
- Your screen is read on this computer and never uploaded; only web searches go online.

**What I can't do:** type text for you, remember things after 10 minutes or once you close me, or click in apps \
running as administrator."""


def is_about_question(text: str) -> bool:
    return bool(ABOUT_QUESTION.fullmatch(text.strip().strip(" .!?")))
