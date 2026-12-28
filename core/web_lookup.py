"""When an answer needs the internet: VisionPsy2 couldn't answer a question about meanings, apps, people or
facts, so Capri opens a web search instead. Pure: no model calls, no browser."""
from __future__ import annotations

import re

# Questions whose answer is general knowledge rather than something written on screen.
KNOWLEDGE = re.compile(
    r"\b(?:mean|means|meaning|definition|define|stand for|stands for|acronym|abbreviation|translate|translation|"
    r"pronounce|synonym|used for|for what|history of|how does .+ work|how do .+ work|"
    r"what (?!(?:do |does )?(?:i|we|you|should)\b).+ (?:does|do)(?: \w+)?$|"
    r"what (?:is|are|was|were) (?:a|an|the purpose of)\b|what kind of|what type of|who (?:is|was|are|were|made|"
    r"created|founded|owns|invented|wrote|developed)|when (?:was|were|did)|where (?:is|was) .+ (?:from|based|made)|"
    r"tell me (?:more )?about|learn more about|is (?:it|this|that)(?: \w+)? (?:safe|legit|free|a virus|real)|"
    r"what (?:is|are) (?:this|that|these|those) (?:app|application|program|software|website|site|tool|game|logo|"
    r"icon|thing|word|term|company|brand|file type|extension)s?)\b", re.IGNORECASE)
# How VisionPsy2 says it couldn't answer.
UNSURE = re.compile(
    r"\b(?:not visible|isn't visible|not shown|isn't shown|not (?:stated|mentioned|specified|provided|explained|"
    r"given|included|available|clear)|cannot (?:be )?(?:see|seen|determine|determined|tell|answer|find|know|say|"
    r"identify)|can't (?:see|determine|tell|answer|find|know|say|identify)|unable to|don't know|do not know|"
    r"not sure|no information|doesn't (?:show|say|explain|provide|mention|indicate)|does not (?:show|say|explain|"
    r"provide|mention|indicate)|unclear|not enough information)\b", re.IGNORECASE)
# "this word", "that app": the question points at something on screen without naming it.
POINTER = re.compile(
    r"\b(?:this|that|these|those|the highlighted|the selected|the circled)\s+(?:word|term|phrase|name|app|"
    r"application|program|software|website|site|tool|game|logo|icon|thing|acronym|abbreviation|symbol|company|"
    r"brand|button|error|message|file type|extension)s?\b", re.IGNORECASE)
POLITE = re.compile(r"^(?:please,?\s+|(?:can|could|would) you (?:please\s+)?(?:tell me\s+)?|do you know\s+|"
                    r"i (?:want|need) to know\s+|tell me\s+)+", re.IGNORECASE)
NO_TERM = re.compile(r"^(?:none|no|nothing|n/?a|unknown|not visible)$", re.IGNORECASE)
MAX_TERM_WORDS = 6
MAX_QUERY_CHARS = 120
TERM_PROMPT = ("Which word, name or app does my question point at? Reply with only that, exactly as written on "
               "screen, or 'none'.")


def needs_web(question: str, answer: str) -> bool:
    """A knowledge question that VisionPsy2 said it couldn't answer from the screen."""
    return bool(KNOWLEDGE.search(question.strip().rstrip(" ?.!"))) and bool(UNSURE.search(answer))


def points_at_screen(question: str) -> bool:
    """True if a search needs VisionPsy2 to name the thing first ("what does this word mean?")."""
    return bool(POINTER.search(question))


def clean_term(raw: str) -> str | None:
    """VisionPsy2's reply to TERM_PROMPT, or None if it didn't name one thing."""
    term = raw.strip().splitlines()[0].strip(" \"'“”‘’`.,;:!?*") if raw.strip() else ""
    if not term or NO_TERM.match(term) or UNSURE.search(term) or len(term.split()) > MAX_TERM_WORDS:
        return None
    return term


def search_query(question: str, term: str = "") -> str:
    """The question as a search, with "this word" swapped for the word VisionPsy2 named."""
    query = POLITE.sub("", question.strip()).strip(" ?.!")
    if term:
        query, swapped = POINTER.subn(term, query, count=1)
        if not swapped:
            query = f"{term} {query}"
    return query[:MAX_QUERY_CHARS].strip()
