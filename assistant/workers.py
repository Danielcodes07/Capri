"""Background threads: model start-up and streamed VisionPsy2 answers. The UI thread never waits."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from PIL import Image
from PySide6.QtCore import QThread, Signal

from agent.runner import Models
from core.errors import CapriError, Code
from core.vision_client import Cancel, VisionClient
from core.web_lookup import TERM_PROMPT, clean_term, needs_web, points_at_screen, search_query

log = logging.getLogger("capri.assistant")

ANSWER_RULES = (
    "\nRules:\n"
    "- Answer only what was asked, first, in one or two sentences. Add detail only if asked.\n"
    "- Quote names, labels and numbers exactly as written.\n"
    "{where}"
    "- For how-to questions, give short numbered steps.\n"
    "- If the answer is not {source_short}, say so. Never guess."
)
ASSISTANT_INSTRUCTIONS = (
    "You are Capri, a helpful assistant that can see what the user sees. Answer the user's question from the "
    "image{plural}." + ANSWER_RULES.format(
        where="- If asked where something is, say where on the screen it is.\n",
        source_short="visible or the text is too small to read")
)
DOCUMENT_INSTRUCTIONS = (
    "You are Capri, a helpful assistant. Answer the user's question from the document text below."
    + ANSWER_RULES.format(where="", source_short="in the document")
)
HISTORY_NOTE = ("Use the earlier questions and answers for context. If they disagree with what is shown now, "
                "trust what is shown now.\n")
PREREAD_WAIT_S = 300
MEMORY_TURNS = 4
MEMORY_ANSWER_CHARS = 800
MEMORY_IDLE_S = 600
TERM_MAX_TOKENS = 24


@dataclass
class AskContext:
    kind: str
    label: str
    images: list[Image.Image] = field(default_factory=list)
    note: str = ""
    text: str = ""  # a document's own text, sent instead of page images


class Conversation:
    """The last few questions and answers, so follow-ups like "and the second one?" work. Kept in memory only."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._turns: list[tuple[str, str]] = []
        self._about: tuple[str, ...] | None = None
        self._last = 0.0

    @staticmethod
    def _key(context: AskContext | None) -> tuple[str, ...]:
        if context is None or context.kind == "screen":
            return ("screen",)  # a new screenshot of the same screen keeps the conversation
        return (context.kind, context.label)

    def fresh_for(self, context: AskContext | None) -> None:
        """Forget earlier turns if something new is attached or nothing was asked for a while."""
        key = self._key(context)
        if key != self._about or self.clock() - self._last > MEMORY_IDLE_S:
            self._turns.clear()
        self._about = key

    def add(self, question: str, answer: str) -> None:
        answer = answer.strip()
        if not answer:
            return
        if len(answer) > MEMORY_ANSWER_CHARS:
            answer = answer[:MEMORY_ANSWER_CHARS].rstrip() + "…"
        self._turns = (self._turns + [(question.strip(), answer)])[-MEMORY_TURNS:]
        self._last = self.clock()

    def turns(self) -> list[tuple[str, str]]:
        return list(self._turns)

    def clear(self) -> None:
        self._turns.clear()


def question_message(question: str, has_history: bool) -> str:
    return (HISTORY_NOTE if has_history else "") + f"Question: {question}"


def context_prompt(context: AskContext) -> str:
    """The first message: what to look at. The question follows as its own message, so this part can be pre-read."""
    if context.text:
        prompt = DOCUMENT_INSTRUCTIONS
    else:
        prompt = ASSISTANT_INSTRUCTIONS.format(plural="s" if len(context.images) > 1 else "")
    if context.note:
        prompt += " " + context.note
    if context.text:
        prompt += "\n\nDocument text:\n" + context.text
    return prompt


class Prereader:
    """Reads the current screenshot or file while the user is still typing; the latest request wins."""

    def __init__(self, starter: "ModelStarter"):
        self.starter = starter
        self._token = Cancel()
        self._lock = threading.Lock()

    def start(self, context: AskContext) -> None:
        with self._lock:
            self._token.cancel()
            self._token = token = Cancel()
        threading.Thread(target=self._run, args=(token, context), daemon=True).start()

    def cancel(self) -> bool:
        """Drop the pre-read. True if the server was still reading the screenshot."""
        with self._lock:
            return self._token.cancel()

    def _run(self, token: Cancel, context: AskContext) -> None:
        if not self.starter.is_ready.wait(PREREAD_WAIT_S) or token.is_set():
            return
        try:
            seconds = VisionClient(cancel=token).prepare(context.images, context_prompt(context))
            log.info("pre-read %s in %.1fs", context.kind, seconds)
        except CapriError as error:
            log.info("pre-read skipped: %s", error)


class ModelStarter(QThread):
    ready = Signal()
    failed = Signal(str)

    def __init__(self, models: Models):
        super().__init__()
        self.models = models
        self.is_ready = threading.Event()

    def run(self) -> None:
        try:
            self.models.start()
            self.is_ready.set()
            self.ready.emit()
        except CapriError as error:
            self.failed.emit(error.user_message)
        except Exception as error:
            log.exception("model start failed")
            self.failed.emit(f"The model server could not start: {error}. Run `python scripts/doctor.py`.")


class AnswerWorker(QThread):
    """Streams the answer. If VisionPsy2 couldn't answer a question the internet can, it also works out what to
    search for (`search`), asking VisionPsy2 to name the word or app first when the question only points at it."""
    chunk = Signal(str)
    searching = Signal()
    done = Signal()
    failed = Signal(str)

    def __init__(self, starter: ModelStarter, context: AskContext, question: str, max_wait_s: float = 600,
                 history: list[tuple[str, str]] | None = None, web_fallback: bool = False):
        super().__init__()
        self.starter = starter
        self.context = context
        self.question = question
        self.max_wait_s = max_wait_s
        self.history = history or []
        self.pieces: list[str] = []  # the whole answer, for the conversation memory
        self.web_fallback = web_fallback
        self.search: str | None = None  # what to search the web for, if the answer needs the internet
        self.search_unclear = False  # it does, but VisionPsy2 couldn't say which word or app was meant
        self._token = Cancel()

    def cancel(self) -> bool:
        """Stop answering at once; no signal follows. True if the server was still reading the screenshot."""
        return self._token.cancel()

    def run(self) -> None:
        if not self.starter.is_ready.wait(self.max_wait_s):
            if not self._token.is_set():
                self.failed.emit("The model is still loading. Try again in a moment.")
            return
        try:
            history = [(question_message(q, False), a) for q, a in self.history]
            for piece in VisionClient(cancel=self._token).stream(
                    self.context.images, context_prompt(self.context), history=history,
                    follow_up=question_message(self.question, bool(history))):
                if self._token.is_set():
                    return
                self.pieces.append(piece)
                self.chunk.emit(piece)
            if self.web_fallback and not self._token.is_set():
                self._plan_search(history)
            if not self._token.is_set():
                self.done.emit()
        except CapriError as error:
            if error.code != Code.INTERRUPTED and not self._token.is_set():
                self.failed.emit(error.user_message)
        except Exception as error:
            if self._token.is_set():
                return
            log.exception("answer failed")
            self.failed.emit(f"Something went wrong while answering ({error}). Nothing was changed.")

    def _plan_search(self, history: list[tuple[str, str]]) -> None:
        answer = "".join(self.pieces)
        if not needs_web(self.question, answer):
            return
        if not points_at_screen(self.question):
            self.search = search_query(self.question)
            return
        self.searching.emit()
        turns = history + [(question_message(self.question, bool(history)), answer)]
        raw = "".join(VisionClient(cancel=self._token).stream(
            self.context.images, context_prompt(self.context), max_tokens=TERM_MAX_TOKENS, history=turns,
            follow_up=TERM_PROMPT))
        term = clean_term(raw)
        if term:
            self.search = search_query(self.question, term)
        else:
            self.search_unclear = True
