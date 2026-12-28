"""Background threads: model start-up and streamed VisionPsy2 answers. The UI thread never waits."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from PIL import Image
from PySide6.QtCore import QThread, Signal

from agent.runner import Models
from core.errors import CapriError, Code
from core.vision_client import Cancel, VisionClient

log = logging.getLogger("capri.assistant")

ASSISTANT_INSTRUCTIONS = (
    "You are Capri, a helpful assistant that can see what the user sees. "
    "Answer the user's question from the image{plural}. Be concise and specific, and say so if the answer is not visible."
)
DOCUMENT_INSTRUCTIONS = (
    "You are Capri, a helpful assistant. Answer the user's question from the document text below. "
    "Be concise and specific, and say so if the answer is not in it."
)
PREREAD_WAIT_S = 300


@dataclass
class AskContext:
    kind: str
    label: str
    images: list[Image.Image] = field(default_factory=list)
    note: str = ""
    text: str = ""  # a document's own text, sent instead of page images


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
    chunk = Signal(str)
    done = Signal()
    failed = Signal(str)

    def __init__(self, starter: ModelStarter, context: AskContext, question: str, max_wait_s: float = 600):
        super().__init__()
        self.starter = starter
        self.context = context
        self.question = question
        self.max_wait_s = max_wait_s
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
            for piece in VisionClient(cancel=self._token).stream(self.context.images, context_prompt(self.context),
                                                                 follow_up=f"Question: {self.question}"):
                if self._token.is_set():
                    return
                self.chunk.emit(piece)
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
