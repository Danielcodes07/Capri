"""Background threads: model start-up and streamed VisionPsy2 answers. The UI thread never waits."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from PIL import Image
from PySide6.QtCore import QThread, Signal

from agent.runner import Models
from core.errors import CapriError
from core.vision_client import VisionClient

log = logging.getLogger("capri.assistant")

ASSISTANT_INSTRUCTIONS = (
    "You are Capri, a helpful assistant that can see what the user sees. "
    "Answer the user's question from the image{plural}. Be concise and specific, and say so if the answer is not visible."
)


@dataclass
class AskContext:
    kind: str
    label: str
    images: list[Image.Image] = field(default_factory=list)
    note: str = ""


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
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        if not self.starter.is_ready.wait(self.max_wait_s):
            self.failed.emit("The model is still loading. Try again in a moment.")
            return
        plural = "s" if len(self.context.images) > 1 else ""
        prompt = ASSISTANT_INSTRUCTIONS.format(plural=plural)
        if self.context.note:
            prompt += " " + self.context.note
        prompt += f"\n\nQuestion: {self.question}"
        try:
            for piece in VisionClient().stream(self.context.images, prompt):
                if self._cancel.is_set():
                    return
                self.chunk.emit(piece)
            self.done.emit()
        except CapriError as error:
            self.failed.emit(error.user_message)
        except Exception as error:
            log.exception("answer failed")
            self.failed.emit(f"Something went wrong while answering ({error}). Nothing was changed.")
