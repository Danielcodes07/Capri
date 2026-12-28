"""Speech-to-text for the mic button: sounddevice capture, silence detection, faster-whisper (offline)."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np
from PySide6.QtCore import QThread, Signal

from core import assets

log = logging.getLogger("capri.voice")

SAMPLE_RATE = 16000
BLOCK_SECONDS = 0.1
MIN_SPEECH_RMS = 0.015
NOISE_FACTOR = 3.0
NOISE_PERCENTILE = 10
SILENCE_TO_STOP_S = 1.2
NO_SPEECH_TIMEOUT_S = 6.0
MAX_RECORDING_S = 20.0
TARGET_PEAK = 0.9
BEAM_SIZE = 5
# Tells Whisper what kind of speech to expect.
CONTEXT_PROMPT = ("Questions and commands for a computer assistant, such as: What is the main heading on this screen? "
                  "Open Word. Click Downloads. Close Notepad. Search YouTube for music.")


class SpeechGate:
    """Decides speech vs silence per block against the room's noise floor (a low percentile of all blocks)."""

    def __init__(self):
        self.levels: list[float] = []

    def threshold(self) -> float:
        if len(self.levels) < 3:
            return max(MIN_SPEECH_RMS, NOISE_FACTOR * min(self.levels, default=MIN_SPEECH_RMS))
        floor = float(np.percentile(self.levels, NOISE_PERCENTILE))
        return max(MIN_SPEECH_RMS, NOISE_FACTOR * floor)

    def is_speech(self, rms: float) -> bool:
        self.levels.append(rms)
        return rms > self.threshold()

_model = None
_model_lock = threading.Lock()


def whisper_model():
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            if not (assets.WHISPER_DIR / "model.bin").is_file():
                raise RuntimeError("The speech model is not downloaded. Run `python scripts/setup.py`.")
            _model = WhisperModel(str(assets.WHISPER_DIR), device="cpu", compute_type="int8")
        return _model


def transcribe(audio: np.ndarray, language: str = "en") -> str:
    """Speech to text. A fixed language, beam search and a context prompt keep short commands accurate."""
    audio = np.asarray(audio, dtype=np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if 0.0 < peak < TARGET_PEAK:
        audio = audio * (TARGET_PEAK / peak)  # a quiet mic otherwise loses words to the speech detector
    segments, _info = whisper_model().transcribe(
        audio,
        language=None if language in ("", "auto") else language,
        beam_size=BEAM_SIZE,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300},
        condition_on_previous_text=False,
        initial_prompt=CONTEXT_PROMPT,
    )
    return " ".join(s.text.strip() for s in segments).strip()


class Recorder(QThread):
    transcript = Signal(str)
    failed = Signal(str)
    recorded = Signal()  # recording stopped; transcribing now

    def __init__(self, language: str = "en"):
        super().__init__()
        self.language = language
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def _record(self) -> np.ndarray:
        import sounddevice

        chunks: list[np.ndarray] = []
        heard_speech = False
        last_speech = time.monotonic()
        started = time.monotonic()
        gate = SpeechGate()
        with sounddevice.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                     blocksize=int(SAMPLE_RATE * BLOCK_SECONDS)) as stream:
            while not self._stop.is_set():
                block, _ = stream.read(int(SAMPLE_RATE * BLOCK_SECONDS))
                chunks.append(block[:, 0].copy())
                now = time.monotonic()
                if gate.is_speech(float(np.sqrt(np.mean(block ** 2)))):
                    heard_speech, last_speech = True, now
                if heard_speech and now - last_speech > SILENCE_TO_STOP_S:
                    break
                if not heard_speech and now - started > NO_SPEECH_TIMEOUT_S:
                    break
                if now - started > MAX_RECORDING_S:
                    break
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    def run(self) -> None:
        try:
            audio = self._record()
        except Exception as error:
            self.failed.emit(f"The microphone could not be used ({error}). Check that one is connected and "
                             "allowed in your privacy settings. Typing still works.")
            return
        self.recorded.emit()
        try:
            text = transcribe(audio, self.language)
        except Exception as error:
            log.exception("transcription failed")
            self.failed.emit(f"Speech-to-text failed ({error}).")
            return
        self.transcript.emit(text)


class VoiceController:
    def __init__(self, popup, language: str = "en"):
        self.popup = popup
        self.language = language
        self.recorder: Recorder | None = None
        self.recording = False

    def toggle(self) -> None:
        """Start recording, or stop it at once if it is recording (what was said is still turned into text)."""
        if self.recorder is not None and self.recorder.isRunning():
            if self.recording:
                self.recorder.stop()
                self._recorded()
            return
        self.recorder = Recorder(self.language)
        self.recorder.transcript.connect(self._on_text)
        self.recorder.failed.connect(self._on_fail)
        self.recorder.recorded.connect(self._recorded)
        self.recorder.finished.connect(self._finished)
        self.recording = True
        self.popup.mic_btn.set_active(True)
        self.popup.mic_btn.set_hint("Stop recording")
        self.popup.set_status("Listening… (stops when you pause, or click the mic)")
        self.recorder.start()

    def _recorded(self) -> None:
        if not self.recording:
            return
        self._finished()
        self.popup.set_status("Turning your speech into text…")

    def _finished(self) -> None:
        self.recording = False
        self.popup.mic_btn.set_active(False)
        self.popup.mic_btn.set_hint("Speak your question")

    def _on_text(self, text: str) -> None:
        self.popup.set_status("" if text else "I didn't catch that. Try again or type your question.")
        if text:
            existing = self.popup.input.toPlainText().strip()
            self.popup.input.setPlainText((existing + " " + text).strip())
            self.popup.input.setFocus()
            cursor = self.popup.input.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.popup.input.setTextCursor(cursor)

    def _on_fail(self, message: str) -> None:
        self.popup.set_status("Microphone problem", error=True)
        self.popup.show_message(message)
