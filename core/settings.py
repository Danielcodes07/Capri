"""User settings in config/settings.json (standard library only; setup.py uses it too)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SETTINGS_PATH = Path(__file__).resolve().parent.parent / "config" / "settings.json"

DEFAULTS: dict[str, Any] = {
    "hotkey": "<ctrl>+<shift>+<space>",
    "stop_hotkey": "<ctrl>+<alt>+<esc>",
    "edge_pulse": True,
    "liquid_glass": True,
    "voice_language": "en",  # the language you speak to the mic in (e.g. "fr"), or "auto" to detect it each time
    "popup_position": None,
    "agent_confirm": "every_step",
    "agent_save_screenshots": True,
    "agent_approval_timeout_s": 30,
    "send_full_screen_with_selection": True,
    "voice_model": "base",
    "live_mode": False,  # read the screen to answer questions (circled areas and files work either way)
    "web_search_fallback": True,  # search the web when a question needs facts the screen doesn't show
    "shortcut_asked": False,
    "shortcut_created": False,
}

ALLOWED_CONFIRM = ("every_step", "full_control")  # full control still asks for sign-ins, payments, sending, deleting
OLD_CONFIRM_NAMES = {"risky_only": "full_control"}


def load() -> dict[str, Any]:
    data = dict(DEFAULTS)
    try:
        stored = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        stored = {}
    if isinstance(stored, dict):
        for key, value in stored.items():
            if key in DEFAULTS:
                data[key] = value
    data["agent_confirm"] = OLD_CONFIRM_NAMES.get(data["agent_confirm"], data["agent_confirm"])
    if data["agent_confirm"] not in ALLOWED_CONFIRM:
        data["agent_confirm"] = DEFAULTS["agent_confirm"]
    return data


def save(updates: dict[str, Any]) -> dict[str, Any]:
    data = load()
    data.update({k: v for k, v in updates.items() if k in DEFAULTS})
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)
    return data
