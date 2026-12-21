#!/usr/bin/env python3
"""Lyric-driven duration ceiling, ported from the arabmaqamrock project.

The score length is bounded by the words, not by a fixed form.  `N` is the
number of Arabic letters in the lyrics: consonants and long vowels, excluding
diacritics, punctuation, spaces, section headers and Latin text.

Two limits come from the maqamrock work:

* **Natural cap** -- ``0.371 s`` of sung vocal per Arabic letter.  This is the
  pace of the control take whose score matched its lyrics.  It is the legacy
  path, kept byte-identical outside the measured letter range.
* **p95 window** -- from 0.2.15 the p95 fit ``111.1 + 0.3126 * N`` rounded to
  ten seconds is the cap; the accepted score sits between 85% of the cap
  (rounded down to ten seconds) and five seconds under it.

The bar ceiling converts a duration at the score's tempo and meter, rounded to
a four-bar phrase.  `arabmaqamrock` states the 4/4 form as
``bars = seconds * BPM / 240``; the beat form below is the same rule for any
meter.
"""
from __future__ import annotations

import re
import unicodedata

# Maximum sung seconds per Arabic letter (arabmaqamrock control take, 0.371).
NATURAL_SECONDS_PER_LETTER = 0.371

# p95 fit from arabmaqamrock/duration_cap.py: seconds = a + b * N_letters.
CAP_COEFFS = {
    0.90: (105.1, 0.3059),
    0.95: (111.1, 0.3126),
    0.975: (122.9, 0.3081),
}
DEFAULT_CAP_QUANTILE = 0.95
BARS_PER_PHRASE = 4

# 0.2.20 line grid (user decision).  A hemistich is four bars, and two when it
# is very short.  A bayt whose two lines average WIDE_LINE_SYLLABLES or more
# takes five bars per line instead: with 14 syllables in four bars every
# syllable lands on an eighth note, which is the measured cause of the
# mechanical, one-template melody.  The extra bar lengthens the notes and makes
# room for an inner breath without touching the tempo.
SHORT_LINE_BARS = 2
SHORT_LINE_SYLLABLES = 8
WIDE_LINE_BARS = 5
WIDE_LINE_SYLLABLES = 13

# 0.2.20 instrumental furniture.  A lead-in and a tail are what the form needs,
# not a duration target: the window only decides whether *more* non-vocal bars
# are required.  See ``instrumental_bars_for``.
MIN_INTRO_BARS = 4
MIN_OUTRO_BARS = 4

# 0.2.15 duration window (reference, not a gate).  The cap is the p95 fit
# rounded to ten seconds; the composer may sit five seconds below it and no
# lower than 85% of it.  Nothing is rejected for missing the window.
CAP_ROUND_SECONDS = 10
WINDOW_MARGIN_SECONDS = 5
WINDOW_FLOOR_FRACTION = 0.20
WINDOW_LETTERS = (400, 800)          # full-confidence range
WINDOW_NOTICE_LETTERS = (328, 829)   # window applies, with a notice

# A neutral starting point for the form estimate.  It is not a target and is
# not enforced: the composer sets meta.tempo.
PLACEHOLDER_TEMPO = 80


def window_status(n_letters: int) -> str:
    """`window`, `few` (window with a thin-data notice) or `legacy`."""
    n = int(n_letters)
    lo, hi = WINDOW_LETTERS
    if lo <= n <= hi:
        return "window"
    nlo, nhi = WINDOW_NOTICE_LETTERS
    if nlo <= n <= nhi:
        return "few"
    return "legacy"


def window(n_letters: int, quantile: float = DEFAULT_CAP_QUANTILE,
           margin_s: float = WINDOW_MARGIN_SECONDS,
           floor_frac: float = WINDOW_FLOOR_FRACTION) -> dict:
    """Return the 0.2.15 duration window for a lyric letter count.

    The coefficients are the existing p95 fit.  ``cap_s`` is that fit rounded
    to ten seconds, ``max_s`` is five seconds under it and ``min_s`` is 85% of
    the cap rounded down to ten seconds.  N=553 gives 283.97 -> 280 / 275 / 230.
    """
    n = max(0, int(n_letters))
    raw_s = p95_seconds(n, quantile)
    cap_s = int(round(raw_s / CAP_ROUND_SECONDS) * CAP_ROUND_SECONDS)
    max_s = cap_s - int(margin_s)
    min_s = int(((1.0 - float(floor_frac)) * cap_s
                 / CAP_ROUND_SECONDS) // 1) * CAP_ROUND_SECONDS
    return {
        "letters": n,
        "raw_s": round(raw_s, 2),
        "cap_s": cap_s,
        "max_s": max_s,
        "min_s": min_s,
        "quantile": float(quantile),
        "margin_s": int(margin_s),
        "floor_frac": float(floor_frac),
    }


def arabic_letters(text: str) -> int:
    """Count Arabic letters: Unicode category Lo in the Arabic block.

    Diacritics (Mn), Arabic-Indic digits (Nd), tatweel (Lm) and punctuation are
    not letters.  This is the same rule as arabmaqamrock/duration_cap.py.
    """
    return sum(
        1 for ch in text
        if 0x0600 <= ord(ch) <= 0x06FF
        and unicodedata.category(ch) == "Lo"
    )


def cap_seconds(n_letters: int) -> float:
    """Maximum song seconds at the maqamrock natural pace (0.371 s/letter)."""
    return NATURAL_SECONDS_PER_LETTER * max(0, int(n_letters))


def p95_seconds(n_letters: int,
                quantile: float = DEFAULT_CAP_QUANTILE) -> float:
    """Looser upper bound from the arabmaqamrock quantile fit."""
    a, b = CAP_COEFFS[float(quantile)]
    return a + b * max(0, int(n_letters))


def beats_per_bar(meter: str) -> float:
    """Quarter-note beats in one bar, e.g. 2/4 -> 2, 4/4 -> 4, 6/8 -> 3."""
    m = re.match(r"\s*(\d+)\s*/\s*(\d+)\s*$", str(meter or ""))
    if not m:
        return 4.0
    num, den = int(m.group(1)), int(m.group(2))
    return num * 4.0 / den if den else 4.0


def bars_for_seconds(seconds: float, tempo: float, meter: str,
                     round_to: int = BARS_PER_PHRASE) -> int:
    """Convert a duration to bars at a tempo/meter, rounded to a phrase."""
    bpb = beats_per_bar(meter)
    raw = max(0.0, float(seconds)) * max(1.0, float(tempo)) / 60.0 / bpb
    step = max(1, int(round_to))
    return max(step, int(round(raw / step)) * step)


def duration_budget(n_letters: int, tempo: float, meter: str,
                    quantile: float = DEFAULT_CAP_QUANTILE) -> dict:
    """Return the natural cap and the looser p95 bound for a lyric letter count."""
    n = max(0, int(n_letters))
    limit_s = cap_seconds(n)
    p95_s = p95_seconds(n, quantile)
    return {
        "letters": n,
        "cap_seconds": round(limit_s, 2),
        "cap_minutes": round(limit_s / 60.0, 2),
        "cap_bars": bars_for_seconds(limit_s, tempo, meter),
        "p95_seconds": round(p95_s, 2),
        "p95_minutes": round(p95_s / 60.0, 2),
        "p95_bars": bars_for_seconds(p95_s, tempo, meter),
        "p95_quantile": float(quantile),
        "tempo": int(tempo),
        "meter": str(meter),
        "seconds_per_letter": NATURAL_SECONDS_PER_LETTER,
        "source": (
            "arabmaqamrock: natural cap 0.371 s/letter (maximum); "
            "p95 upper bound 111.1 + 0.3126*N"
        ),
    }


# ---------------------------------------------------------------------------
# 0.3.11 length trades
# ---------------------------------------------------------------------------

TRADE_KINDS = ("widen_tempo", "longer_ceiling", "shorter_line")
TRADE_ACCEPTED_BY = ("owner", "assumption")


def scan_line_floors(scan: dict) -> dict[str, int]:
    """The per-line bar floors recorded by ``intake_lyrics.py --scan``."""
    floors: dict[str, int] = {}
    for row in (scan or {}).get("lines") or []:
        lid = row.get("id")
        if lid is None:
            continue
        floors[str(lid)] = int(row.get("est_bars") or 0)
    return floors


def scan_bars_needed(scan: dict) -> int:
    """The scan's total bar need: its sum of line floors."""
    floors = scan_line_floors(scan)
    if floors:
        return sum(floors.values())
    for holder in (scan or {}, (scan or {}).get("totals") or {}):
        raw = holder.get("bars_needed")
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
    return 0


def scan_syllable_total(scan: dict) -> int:
    """Total scanned syllables, from totals or the line rows."""
    totals = (scan or {}).get("totals") or {}
    raw = totals.get("syllables")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    total = 0
    for row in (scan or {}).get("lines") or []:
        value = row.get("syllables", row.get("syllable_count", 0))
        if isinstance(value, int) and not isinstance(value, bool):
            total += value
    return total


def trade_line_bars_for(trade: dict | None, scan: dict) -> dict[str, int]:
    """The line bars a trade accepts: exact cut map or the scan floors."""
    floors = scan_line_floors(scan)
    if not isinstance(trade, dict) or trade.get("kind") != "shorter_line":
        return floors
    raw = trade.get("line_bars")
    cut = {}
    if isinstance(raw, dict):
        for lid, bars in raw.items():
            if isinstance(bars, int) and not isinstance(bars, bool) and bars > 0:
                cut[str(lid)] = bars
    return {lid: cut.get(lid, floor) for lid, floor in floors.items()}


def trade_total_bars(trade: dict | None, scan: dict) -> int:
    """Total bars after applying a shorter_line trade, else the scan need."""
    if isinstance(trade, dict) and trade.get("kind") == "shorter_line":
        bars = trade_line_bars_for(trade, scan)
        if bars:
            return sum(bars.values())
    return scan_bars_needed(scan)


def validate_shorter_trade(trade: dict, scan: dict, meter: str) -> dict:
    """Check a shorter_line trade against the scan and return its price.

    Raises ValueError with one plain sentence when a line is unknown, a bar
    count is not a cut below the scan floor, or the recorded cost does not
    equal the beats-per-syllable price of the bars it accepts.
    """
    floors = scan_line_floors(scan)
    if not floors:
        raise ValueError("lyrics_scan.json has no lines to check the trade")
    raw = trade.get("line_bars")
    if not isinstance(raw, dict) or not raw:
        raise ValueError("a shorter_line trade needs duration.trade.line_bars")
    unknown = sorted(str(k) for k in raw if str(k) not in floors)
    if unknown:
        raise ValueError(
            "duration.trade.line_bars names a line not in the scan: "
            + ", ".join(unknown))
    shortened = False
    for lid, bars in raw.items():
        lid = str(lid)
        if not isinstance(bars, int) or isinstance(bars, bool) or bars <= 0:
            raise ValueError(
                f"duration.trade.line_bars[{lid}] must be a positive integer")
        if bars > floors[lid]:
            raise ValueError(
                f"duration.trade.line_bars[{lid}]={bars} is above the scan "
                f"floor {floors[lid]}; a shorter_line trade may only shorten")
        if bars < floors[lid]:
            shortened = True
    if not shortened:
        raise ValueError(
            "duration.trade.line_bars does not shorten any scanned line")
    total = trade_total_bars(trade, scan)
    syllables = scan_syllable_total(scan)
    cost = trade.get("cost")
    if not isinstance(cost, dict) or "beats_per_syllable" not in cost:
        raise ValueError(
            "a shorter_line trade needs cost.beats_per_syllable")
    given = cost.get("beats_per_syllable")
    if (not isinstance(given, (int, float)) or isinstance(given, bool)
            or given <= 0):
        raise ValueError(
            "duration.trade.cost.beats_per_syllable must be a positive number")
    return {
        "bars": total,
        "beats_per_syllable": round(float(given), 3),
        "line_bars": trade_line_bars_for(trade, scan),
    }
