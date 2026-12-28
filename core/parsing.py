"""Strict parsers for VisionPsy2 answers. Refuse rather than repair.

Each parser returns a parsed value or None. None means the format was wrong;
the caller re-asks once with a stricter prompt and logs that as a correction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

_NUMBER = re.compile(r"^\s*(\d{1,3})\s*\.?\s*$")
_YES_NO = re.compile(r"^\s*(yes|no)\s*[.!]?\s*$", re.IGNORECASE)
_CLICK = re.compile(r"^\s*CLICK\s+(\d{1,3})\s*\.?\s*$", re.IGNORECASE)
_STOP = re.compile(r"^\s*STOP\s*:\s*(not_found|ambiguous)\s*\.?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Pick:
    kind: Literal["click", "stop"]
    target: int | None = None
    reason: Literal["not_found", "ambiguous"] | None = None


def parse_number(text: str) -> int | None:
    match = _NUMBER.match(text)
    return int(match.group(1)) if match else None


def parse_yes_no(text: str) -> bool | None:
    match = _YES_NO.match(text)
    return None if match is None else match.group(1).lower() == "yes"


_NUMBER_LIST = re.compile(r"^\s*(\d{1,2}(?:[\s,]+\d{1,2})*)\s*\.?\s*$")


def parse_number_list(text: str, count: int) -> list[int] | None:
    """'none' -> [], '1 4 7' -> [1, 4, 7]. Refuses numbers outside 1..count."""
    if text.strip().strip(".").lower() == "none":
        return []
    match = _NUMBER_LIST.match(text)
    if match is None:
        return None
    numbers = [int(n) for n in re.split(r"[\s,]+", match.group(1))]
    if any(n < 1 or n > count for n in numbers):
        return None
    return sorted(set(numbers))


def parse_pick(text: str) -> Pick | None:
    click = _CLICK.match(text)
    if click:
        return Pick(kind="click", target=int(click.group(1)))
    stop = _STOP.match(text)
    if stop:
        return Pick(kind="stop", reason=stop.group(1).lower())  # type: ignore[arg-type]
    return None
