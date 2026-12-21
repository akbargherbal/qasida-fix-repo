#!/usr/bin/env python3
"""The one table of style words and their checkable targets.

`references/style_targets.md` prints this table for the reader; this module is
the source the validator and the intake copy use.  These four behavior keys
are observation-only: no default number is given and no met/below verdict is
produced.  A style word is kept by naming its behavior key; it is never a
reason to add notes or raise a number.  Policy: `references/gates.md`.
"""

from __future__ import annotations

TESTS = ("phrasing", "tessitura", "variation", "counterpoint", "climax")

TARGETS = {
    "melisma": {
        "default": None,
        "direction": "observation",
        "low": 1.0,
        "high": 6.0,
        "measures": "vocal notes per syllable over the whole song",
    },
    "chorus_lift": {
        "default": None,
        "direction": "observation",
        "low": 0.0,
        "high": 12.0,
        "measures": "chorus mean minus verse mean, in semitones",
    },
    "call_response": {
        "default": None,
        "direction": "observation",
        "low": 0.0,
        "high": 1.0,
        "measures": "share of vocal gaps the instrument answers",
    },
    "ins_under_vocal": {
        "default": None,
        "direction": "observation",
        "low": 0.0,
        "high": 1.0,
        "measures": "share of sung bars where the instrument also plays",
    },
}

STATUSES = ("kept", "adapted", "scheduled", "dropped")


def direction(key: str) -> str | None:
    return (TARGETS.get(key) or {}).get("direction")


def default(key: str) -> float | None:
    return (TARGETS.get(key) or {}).get("default")


def in_range(key: str, value: float) -> bool:
    row = TARGETS.get(key)
    if row is None:
        return False
    return row["low"] <= float(value) <= row["high"]
