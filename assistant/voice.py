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


class SpeechGate:
    """Decides speech vs silence per block against the room's own noise floor.

    A fixed threshold fails on laptop microphones: measured room noise here was 0.012 to 0.027 RMS,
    above a typical fixed 0.015, so silence was never detected. The floor is a low percentile of
    every block heard so far, so loud speech blocks barely move it.
    """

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


class Recorder(QThread):
    transcript = Signal(str)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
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
        try:
            segments, _info = whisper_model().transcribe(audio, language=None, vad_filter=True, beam_size=1)
            text = " ".join(s.text.strip() for s in segments).strip()
        except Exception as error:
            log.exception("transcription failed")
            self.failed.emit(f"Speech-to-text failed ({error}).")
            return
        self.transcript.emit(text)


class VoiceController:
    def __init__(self, popup):
        self.popup = popup
        self.recorder: Recorder | None = None

    def toggle(self) -> None:
        if self.recorder is not None and self.recorder.isRunning():
            self.recorder.stop()
            return
        self.recorder = Recorder()
        self.recorder.transcript.connect(self._on_text)
        self.recorder.failed.connect(self._on_fail)
        self.recorder.finished.connect(lambda: self.popup.mic_btn.set_active(False))
        self.popup.mic_btn.set_active(True)
        self.popup.set_status("Listening… (stops when you pause)")
        self.recorder.start()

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
