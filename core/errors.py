"""Closed set of user-facing error codes: what went wrong and how to fix it."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Code(str, Enum):
    MODEL_FILES_MISSING = "model_files_missing"
    SERVER_BINARY_MISSING = "server_binary_missing"
    PORT_TAKEN = "port_taken"
    SERVER_FAILED_TO_START = "server_failed_to_start"
    SERVER_START_TIMEOUT = "server_start_timeout"
    SERVER_CRASHED = "server_crashed"
    MODEL_TIMEOUT = "model_timeout"
    MODEL_OUT_OF_MEMORY = "model_out_of_memory"
    MODEL_BAD_RESPONSE = "model_bad_response"
    SCREEN_CAPTURE_BLANK = "screen_capture_blank"
    SCREEN_CAPTURE_FAILED = "screen_capture_failed"
    ACTION_FAILED = "action_failed"
    INTERRUPTED = "interrupted"


GUIDANCE: dict[Code, tuple[str, str]] = {
    Code.MODEL_FILES_MISSING: ("The model files are missing or incomplete.", "Run `python scripts/setup.py`."),
    Code.SERVER_BINARY_MISSING: ("The llama.cpp server program is not installed.", "Run `python scripts/setup.py`."),
    Code.PORT_TAKEN: (
        "The model server port is used by another program.",
        "Close that program, or set CAPRI_VISION_PORT / CAPRI_PLANNER_PORT to a free port.",
    ),
    Code.SERVER_FAILED_TO_START: (
        "The model server stopped while starting.",
        "See logs/ for its output, then run `python scripts/doctor.py`.",
    ),
    Code.SERVER_START_TIMEOUT: (
        "The model server took too long to load.",
        "Close other heavy apps, or raise CAPRI_SERVER_TIMEOUT (seconds).",
    ),
    Code.SERVER_CRASHED: ("The model server stopped unexpectedly.", "It is restarted once automatically; see logs/ if it keeps failing."),
    Code.MODEL_TIMEOUT: ("The model took too long to answer.", "Try again, or raise CAPRI_VISION_TIMEOUT (seconds)."),
    Code.MODEL_OUT_OF_MEMORY: (
        "The model ran out of memory.",
        "Close other apps, send fewer PDF pages at once, or use a smaller image.",
    ),
    Code.MODEL_BAD_RESPONSE: ("The model returned an answer that could not be used.", "Nothing was clicked. Try again."),
    Code.SCREEN_CAPTURE_BLANK: (
        "The screenshot came back blank.",
        "A protected window (such as a video player or a sign-in prompt) may be hiding the screen. Try again, or run "
        "`python scripts/doctor.py`.",
    ),
    Code.SCREEN_CAPTURE_FAILED: ("The screen could not be captured.", "Run `python scripts/doctor.py`."),
    Code.ACTION_FAILED: ("The click or key press could not be performed.", "If the window in front is an administrator app, run Capri as administrator too."),
    Code.INTERRUPTED: ("The run was stopped by the user or the failsafe.", "Nothing else will be clicked."),
}


@dataclass
class CapriError(Exception):
    code: Code
    detail: str = ""

    def __str__(self) -> str:
        message, fix = GUIDANCE[self.code]
        extra = f" ({self.detail})" if self.detail else ""
        return f"{message}{extra} Fix: {fix}"

    @property
    def user_message(self) -> str:
        return str(self)
