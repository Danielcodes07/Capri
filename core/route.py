"""What to do with one message from the pop-up: answer it from the screen (or an attached file), act on the
computer, let the planner model split it into steps, or explain why it can't be done. Pure: no model calls."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from core.intent import NO_TYPING_MESSAGE, QUESTION_MESSAGE, Assessment, assess

RouteKind = Literal["answer", "act", "plan", "limit"]

# Requests for words rather than actions: summaries, explanations, drafts, opinions.
ANSWER_REQUEST = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would|will) you\s+)?(?:give me|summar|sum up|list|compare|proofread|"
    r"correct|check (?:the|this|my) (?:grammar|spelling|maths?|math|answer|work)|fix the (?:grammar|spelling)|"
    r"help me (?:understand|with|read|figure|decide|choose)|explain|translate|define|rewrite|rephrase|count|"
    r"analy[sz]e|review|critique|suggest|recommend|tell me|teach|walk me through|show me (?:how|what|where|why)|"
    r"what|why|how|who|where|when|which|is|are|does|do i|should|can i)\b", re.IGNORECASE)
GREETING = re.compile(r"^(?:hi|hello|hey|thanks|thank you|cheers|good (?:morning|afternoon|evening)|ok|okay)\b",
                      re.IGNORECASE)
# "write a caption", "draft a reply": Capri writes the text in its answer (it just can't type it anywhere).
DRAFT_REQUEST = re.compile(r"^(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:write|compose|draft|rewrite|rephrase)\b",
                           re.IGNORECASE)
TYPE_PLACE = re.compile(r"\b(?:in|into|inside)\s+(?:the\s+|my\s+|this\s+)?[\w ]*?(?:box|field|bar|input|form|"
                        r"notepad|word|document|doc|app|window|chat|tab)\b", re.IGNORECASE)
# with a file or circled area attached, these are about it rather than about the computer
ABOUT_ATTACHMENT_KINDS = ("search", "click")


@dataclass(frozen=True)
class Route:
    kind: RouteKind
    assessment: Assessment | None = None


def route(text: str, attached: bool = False, can_plan: bool = True) -> Route:
    """`attached`: an image, PDF or circled area is attached. `can_plan`: the planner model is installed."""
    message = text.strip().strip(" .!?")
    assessment = assess(text)
    if assessment.supported:
        if attached and all(step.kind in ABOUT_ATTACHMENT_KINDS for step in assessment.steps):
            return Route("answer")
        return Route("act", assessment)
    if assessment.message == QUESTION_MESSAGE:
        return Route("answer")
    if assessment.message == NO_TYPING_MESSAGE and DRAFT_REQUEST.match(message) and not TYPE_PLACE.search(message):
        return Route("answer")
    if assessment.needs_model:
        if (attached or not can_plan or ANSWER_REQUEST.match(message) or GREETING.match(message)
                or DRAFT_REQUEST.match(message)):
            return Route("answer")
        return Route("plan", assessment)
    return Route("limit", assessment)
