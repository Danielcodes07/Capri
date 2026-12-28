"""When an answer needs the internet: VisionPsy2 couldn't answer a question that isn't about the screen, or the
user circled something and asked what it is. Capri then opens a web search. Pure: no model calls, no browser."""
from __future__ import annotations

import re

# How VisionPsy2 says it couldn't answer.
UNSURE = re.compile(
    r"\b(?:not visible|isn't visible|not shown|isn't shown|not (?:stated|mentioned|specified|provided|explained|"
    r"given|included|available|clear|related)|not (?:in|on) the (?:image|screen|page|document|text)|"
    r"cannot (?:be )?(?:see|seen|determine|determined|tell|answer|find|know|say|identify)|"
    r"can't (?:see|determine|tell|answer|find|know|say|identify)|unable to|don't know|do not know|not sure|"
    r"no information|(?:doesn't|does not) (?:show|say|explain|provide|mention|indicate|relate)|unclear|"
    r"not enough information)\b", re.IGNORECASE)
# Clues that a question is about the screen, so the web can't help.
ABOUT_SCREEN = re.compile(
    r"\b(?:screen|screenshot|page|window|tab|image|picture|photo|here|visible|shown|show|shows|showing|display|"
    r"displayed|written|says|appear|appears|listed|list|table|column|row|highlighted|selected|circled|above|"
    r"below|my|mine|the user'?s?|this|these|those|summari[sz]e|sum up|proofread)\b|\b[A-Za-z]{2,}-\d+\b",
    re.IGNORECASE)
# "this word", "that app": points at something on screen without naming it.
POINTER = re.compile(
    r"\b(?:this|that|these|those|the highlighted|the selected|the circled)\s+(?:word|term|phrase|name|app|"
    r"application|program|software|website|site|tool|game|logo|icon|thing|acronym|abbreviation|symbol|company|"
    r"brand|button|error|message|file type|extension|person|place|item|product)s?\b", re.IGNORECASE)
# "what does this mean?", "what is that?", "explain this".
BARE_POINTER = re.compile(
    r"(?:(?:so|and|ok|okay),?\s+)?(?:(?:what|who)(?:'s|’s|\s+is|\s+are|\s+was|\s+were|\s+does|\s+do)\s+"
    r"(?:this|that|these|those|it)(?:\s+(?:mean|means|do|does|stand for|stands for|say|says|for|used for|"
    r"called))?|(?:explain|define|translate)\s+(?:this|that|it)|tell me (?:more )?about (?:this|that|it))",
    re.IGNORECASE)
# Facts that change or that a small model often gets wrong: checked on the web even when answered.
FRESH = re.compile(
    r"\b(?:who won|winner|won the|latest|newest|current|currently|today|tonight|tomorrow|yesterday|this (?:week|"
    r"month|year)|news|price|prices|cost|stock|weather|forecast|score|results?|exchange rate|population|"
    r"(?:19|20)\d\d)\b", re.IGNORECASE)
POINTER_WORD = re.compile(r"\b(?:this|that|these|those|it)\b", re.IGNORECASE)
POLITE = re.compile(r"^(?:please,?\s+|(?:can|could|would) you (?:please\s+)?(?:tell me\s+)?|do you know\s+|"
                    r"i (?:want|need) to know\s+|tell me\s+(?=what|who|when|where|why|how))+", re.IGNORECASE)
NO_TERM = re.compile(r"^(?:none|no|nothing|n/?a|unknown|not visible)$", re.IGNORECASE)
MAX_TERM_WORDS = 6
MAX_QUERY_CHARS = 120
TERM_PROMPT = ("Which word, name or thing does my question point at? Reply with only that, exactly as written on "
               "screen, or 'none'.")
# Asked without the screenshot: with it, VisionPsy2 calls every question a screen question.
SCREEN_CHECK_PROMPT = ("A user asked a screen assistant: {question!r}\n"
                       "Does answering need to look at the user's screen? Answer yes or no.")
SCREEN_CHECK_GRAMMAR = 'root ::= "yes" | "no"'


def _clean(question: str) -> str:
    return POLITE.sub("", question.strip()).strip(" ?.!")


def could_not_answer(answer: str) -> bool:
    return not answer.strip() or bool(UNSURE.search(answer))


def needs_fresh(question: str) -> bool:
    return bool(FRESH.search(question))


def about_screen(question: str) -> bool:
    """Clearly about the screen ("what is the amount for INV-1038?"), so no search."""
    return bool(ABOUT_SCREEN.search(question))


def points_at_screen(question: str) -> bool:
    """Asks what something on screen is without naming it, so VisionPsy2 names it before a search."""
    return bool(POINTER.search(question)) or bool(BARE_POINTER.fullmatch(_clean(question)))


def clean_term(raw: str) -> str | None:
    """VisionPsy2's reply to TERM_PROMPT, or None if it didn't name one thing."""
    term = raw.strip().splitlines()[0].strip(" \"'“”‘’`.,;:!?*") if raw.strip() else ""
    if not term or NO_TERM.match(term) or UNSURE.search(term) or len(term.split()) > MAX_TERM_WORDS:
        return None
    return term


def search_query(question: str, term: str = "") -> str:
    """The question as a search, with "this word" or "this" swapped for what VisionPsy2 named."""
    query = _clean(question)
    if term:
        query, swapped = POINTER.subn(term, query, count=1)
        if not swapped:
            query, swapped = POINTER_WORD.subn(term, query, count=1)
        if not swapped:
            query = f"{term} {query}"
    return query[:MAX_QUERY_CHARS].strip()
