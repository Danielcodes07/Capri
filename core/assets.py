"""Pinned downloadable assets: model files and the llama.cpp server build.

Pure data plus path helpers. Standard library only, because scripts/setup.py
imports this before the virtual environment exists.
"""
from __future__ import annotations

import platform
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
VENDOR_DIR = PROJECT_ROOT / "vendor"
LLAMA_DIR = VENDOR_DIR / "llama.cpp"

LLAMA_CPP_TAG = "b11938"
LLAMA_RELEASE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_TAG}"

HF = "https://huggingface.co"


@dataclass(frozen=True)
class ModelAsset:
    key: str
    filename: str
    url: str
    size: int
    sha256: str
    required: bool

    @property
    def path(self) -> Path:
        return MODELS_DIR / self.filename


VISION_MODEL = ModelAsset(
    key="vision_lm",
    filename="VisionPsy2-850M-q4_k_m-imat.gguf",
    url=f"{HF}/qvac/VisionPsy2-850M-GGUF/resolve/b5bc085688ccfa7000829ebfdc23dee970940b05/VisionPsy2-850M-q4_k_m-imat.gguf",
    size=463741120,
    sha256="099b4eb34a15721bcc30f0213b8e46de86b2a7a4408b9d3c27cb1770233b4c46",
    required=True,
)

VISION_MMPROJ = ModelAsset(
    key="vision_mmproj",
    filename="mmproj-VisionPsy2-850M-q8.gguf",
    url=f"{HF}/qvac/VisionPsy2-850M-GGUF/resolve/b5bc085688ccfa7000829ebfdc23dee970940b05/mmproj-VisionPsy2-850M-q8.gguf",
    size=113564288,
    sha256="fb80f1cd24bc14b359cc19e5507bcd27b002b52bf82efe9e2810fed435cbc5d8",
    required=True,
)

PLANNER_MODEL = ModelAsset(
    key="planner_lm",
    filename="Qwen3.5-2B-Q4_K_M.gguf",
    url=f"{HF}/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf",
    size=1280835840,
    sha256="aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
    required=False,
)

WHISPER_DIR = MODELS_DIR / "faster-whisper-base"
WHISPER_FILES: tuple[tuple[str, int | None, str | None], ...] = (
    ("model.bin", 145217532, "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
    ("config.json", None, None),
    ("tokenizer.json", None, None),
    ("vocabulary.txt", None, None),
)
WHISPER_URL = f"{HF}/Systran/faster-whisper-base/resolve/main"

ALL_MODELS: tuple[ModelAsset, ...] = (VISION_MODEL, VISION_MMPROJ, PLANNER_MODEL)


def llama_archive_name() -> str | None:
    machine = platform.machine().lower()
    is_arm = machine in ("arm64", "aarch64")
    if sys.platform == "win32":
        return f"llama-{LLAMA_CPP_TAG}-bin-win-cpu-{'arm64' if is_arm else 'x64'}.zip"
    if sys.platform == "darwin":
        return f"llama-{LLAMA_CPP_TAG}-bin-macos-{'arm64' if is_arm else 'x64'}.tar.gz"
    if sys.platform.startswith("linux"):
        return f"llama-{LLAMA_CPP_TAG}-bin-ubuntu-{'arm64' if is_arm else 'x64'}.tar.gz"
    return None


def llama_server_executable() -> Path | None:
    name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    if not LLAMA_DIR.exists():
        return None
    for candidate in sorted(LLAMA_DIR.rglob(name)):
        if candidate.is_file():
            return candidate
    return None
