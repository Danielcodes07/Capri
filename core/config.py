"""Tuning constants for the model servers and the agent, in one place."""
from __future__ import annotations

import os
from pathlib import Path

from core.assets import PROJECT_ROOT

LOGS_DIR = PROJECT_ROOT / "logs"
RUNS_DIR = PROJECT_ROOT / "runs"
SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.json"

HOST = "127.0.0.1"
VISION_PORT = int(os.environ.get("CAPRI_VISION_PORT", "8181"))
PLANNER_PORT = int(os.environ.get("CAPRI_PLANNER_PORT", "8182"))

VISION_CONTEXT = 16384
PLANNER_CONTEXT = 4096
IMAGE_MIN_TOKENS = 64
IMAGE_MAX_TOKENS = 4096

SEED = 1042
TEMPERATURE = 0.0

SERVER_START_TIMEOUT_S = float(os.environ.get("CAPRI_SERVER_TIMEOUT", "180"))
VISION_REQUEST_TIMEOUT_S = float(os.environ.get("CAPRI_VISION_TIMEOUT", "240"))
PLANNER_REQUEST_TIMEOUT_S = float(os.environ.get("CAPRI_PLANNER_TIMEOUT", "120"))

AGENT_MAX_STEPS = 8
AGENT_RUN_TIMEOUT_S = float(os.environ.get("CAPRI_RUN_TIMEOUT", "900"))

MAX_MODEL_IMAGE_SIDE = 1600
SERVER_PRIORITY = 1      # llama-server --prio: 1 = above normal, so other busy apps slow it down less
PROMPT_CACHE_MIB = 2048  # cap on remembered prompts (pre-read screenshots); the default is 8 GB


def cpu_threads() -> int:
    """All logical cores but one (capped at 8): measured fastest on a 4-core / 8-thread laptop."""
    count = os.cpu_count() or 4
    return max(1, min(8, count - 1 if count > 2 else count))


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
