"""Per-run evidence: screenshots, every VisionPsy2 prompt and raw answer, actions, corrections.

Layout of one run folder:
  steps.jsonl        one JSON object per event, in order
  step_NN_raw.png    screenshot as captured
  step_NN_marked.png the same with numbered boxes (what VisionPsy2 was shown)
  crop_*.png         zoomed crops sent to VisionPsy2
  corrections.json   every re-ask or override, with who/what corrected it and why
  outcome.json       final status, reason and timing
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from core import config

APP_LOG_BYTES = 1_000_000
APP_LOG_BACKUPS = 3


def setup_app_logging(level: int = logging.INFO) -> None:
    config.ensure_dir(config.LOGS_DIR)
    root = logging.getLogger()
    if any(getattr(h, "_capri", False) for h in root.handlers):
        return
    file_handler = logging.handlers.RotatingFileHandler(
        config.LOGS_DIR / "app.log", maxBytes=APP_LOG_BYTES, backupCount=APP_LOG_BACKUPS, encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    file_handler._capri = True  # type: ignore[attr-defined]
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    console._capri = True  # type: ignore[attr-defined]
    root.addHandler(file_handler)
    root.addHandler(console)
    root.setLevel(level)


@dataclass
class RunLogger:
    folder: Path
    save_images: bool = True
    started: float = field(default_factory=time.monotonic)
    corrections: list[dict] = field(default_factory=list)
    _crop_counter: int = 0

    def __post_init__(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._events = (self.folder / "steps.jsonl").open("a", encoding="utf-8")

    def elapsed(self) -> float:
        return round(time.monotonic() - self.started, 2)

    def event(self, kind: str, **data: Any) -> None:
        record = {"t": self.elapsed(), "wall": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": kind, **data}
        self._events.write(json.dumps(record, default=str) + "\n")
        self._events.flush()

    def image(self, name: str, image: Image.Image) -> str | None:
        if not self.save_images:
            return None
        path = self.folder / name
        image.save(path)
        return path.name

    def crop_image(self, label: str, image: Image.Image) -> str | None:
        self._crop_counter += 1
        return self.image(f"crop_{self._crop_counter:03d}_{label}.png", image)

    def correction(self, original: str, corrected: str, by: str, why: str, step: int | None = None) -> None:
        entry = {"step": step, "original_answer": original, "corrected_answer": corrected, "corrected_by": by, "why": why}
        self.corrections.append(entry)
        self.event("correction", **entry)
        (self.folder / "corrections.json").write_text(json.dumps(self.corrections, indent=2), encoding="utf-8")

    def finish(self, status: str, reason: str, **extra: Any) -> dict:
        outcome = {"status": status, "reason": reason, "seconds": self.elapsed(), "corrections": len(self.corrections), **extra}
        (self.folder / "outcome.json").write_text(json.dumps(outcome, indent=2, default=str), encoding="utf-8")
        if not self.corrections:
            (self.folder / "corrections.json").write_text("[]", encoding="utf-8")
        self.event("finish", **outcome)
        self._events.close()
        return outcome
