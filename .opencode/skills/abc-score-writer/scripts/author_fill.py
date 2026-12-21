#!/usr/bin/env python3
"""Turn lyric pitches or degree strings into a Fill JSON skeleton.

Default input is ``melody.json`` (``schema: melody/2``): one pitch per scanned
syllable, a nested list for a melisma on one syllable, named rhythm cells, and
a line map.  A rhythm cell is a bar-separated list of durations, one per sung
pitch group, with explicit ``r:<beats>`` rests/breaths::

    {"schema": "melody/2",
     "rhythm_cells": {
       "verse_a": "1 1/2 1/2 1 | 1/2 1/2 1 1 | 1 1 1/2 1/2 | 1/2 1/2 1 1"},
     "lines": {
       "verse_1.L1": {"rhythm": "verse_a",
                      "pitches": ["1", "2", "b3", ["4", "3"]]}}}

The helper reads the skeleton's per-line bars and ``@line:a-b`` ranges, checks
the pitch count against ``intake.json`` and the cell's duration count/bar sums,
and writes the ``@line`` ranges into every row.  It inserts no breath, ending
rest or note length of its own.  It never chooses pitches.

Usage::

    python3 scripts/author_fill.py --skeleton blueprint_skeleton.json \
        --melody melody.json --intake intake.json --out fill.json \
        [--merge old_fill.json]

Legacy override: ``--legacy-lines lines.json`` (alias ``--lines``) takes one
``degree:beats`` string per line (``{"verse_1.L1": "1:.5 b2:.5 1:1"}``).
``--merge`` keeps the existing ``ins``/``ch``/``syl`` and meta, replacing only
the ``voc`` cells for the supplied lines.  ``--derive-syl`` counts the sung
groups the agent actually wrote in each bar and rewrites the bar's ``syl``
range from them; the line's total must equal the intake syllable count, so the
compiler's ``syl_mismatch`` gate still has the last word.  When ``--intake``
only with legacy ``--legacy-lines``: when ``--intake`` carries a
``line_plan``, that legacy path consumes it (an inner breath becomes a rest at
the planned syllable boundary, keeping a written rest there, otherwise
inserting up to ``max_beats``; a ``rest:<b>`` ending reserves trailing rest
beats).  The default ``--melody`` path ignores the line plan and never inserts
a rest, breath or ending: only explicit ``r:<beats>`` cells become rests.
``--breath`` is legacy for ``--legacy-lines`` only.  A planned rest with no
room in legacy mode is an error naming the line and bar.  A note that crosses
a bar line is an error naming the bar; a bar that carries two lyric lines is
out of scope for v1 and points to hand-written rows.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from fractions import Fraction
from itertools import combinations

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from abc_common import degree_to_midi, parse_key  # noqa: E402
from compile_abc import bar_beats, parse_meter  # noqa: E402

LINE_RE = re.compile(r"@([^:\s]+):")
RANGE_RE = re.compile(r"@([^:\s]+):(\d+)-(\d+)")


class FillError(Exception):
    pass


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dur_of(token: str) -> Fraction:
    text = token.strip()
    if text.startswith("r:"):
        text = text[2:]
    elif text.startswith("(") and text.endswith(")"):
        parts = text[1:-1].split()
        return sum((dur_of(p) for p in parts), Fraction(0))
    else:
        text = text.rsplit(":", 1)[-1]
    text = text.rstrip("~")
    if "/" in text:
        a, b = text.split("/", 1)
        return Fraction(int(a), int(b))
    return Fraction(text).limit_denominator(64)


def split_units(text: str) -> list[str]:
    """Split on spaces outside parentheses; keep groups as one unit."""
    units: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text or "":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch.isspace() and depth == 0:
            if buf:
                units.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        units.append("".join(buf))
    return units


def fmt_beats(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def line_bars(skeleton: dict) -> dict[str, list[tuple[str, int, int]]]:
    """Map line id to (section id, bar index, bar beats), in skeleton order."""
    out: dict[str, list[tuple[str, int, int]]] = {}
    for sec in skeleton.get("sections") or []:
        sec_meter = parse_meter(sec.get("meter") or skeleton["meta"].get("meter", "4/4"))
        for bi, bar in enumerate(sec.get("bars") or []):
            syl = bar.get("syl")
            if not syl:
                continue
            refs = LINE_RE.findall(str(syl))
            if not refs:
                raise FillError(
                    f"{sec['id']} bar {bi + 1} has literal syl; accepted: "
                    f"@line references from intake, not literal syllables")
            ids = list(dict.fromkeys(refs))
            if len(ids) > 1:
                raise FillError(
                    f"{sec['id']} bar {bi + 1} carries lines {', '.join(ids)}; "
                    f"hand-write this row")
            meter = parse_meter(bar["meter"]) if bar.get("meter") else sec_meter
            out.setdefault(ids[0], []).append(
                (sec["id"], bi, int(bar_beats(meter))))
    return out


def _cut_line_plain(text: str, bars: list[tuple[str, int, int]],
                   breath: int = 0) -> list[str]:
    units = split_units(text)
    if not units:
        raise FillError("empty voc line")
    out = [[] for _ in bars]
    bi = 0
    pos = Fraction(0)
    for unit in units:
        dur = dur_of(unit)
        if dur <= 0:
            out[bi].append(unit)
            continue
        while dur > 0:
            if bi >= len(bars):
                raise FillError(
                    f"line needs more than {len(bars)} bars; the last note "
                    f"falls after {bars[-1][0]} bar {bars[-1][1] + 1}")
            cap = Fraction(bars[bi][2])
            room = cap - pos
            if dur <= room:
                out[bi].append(unit)
                pos += dur
                dur = Fraction(0)
                if pos == cap:
                    bi += 1
                    pos = Fraction(0)
                break
            if unit.startswith("r:"):
                # Rests are safe to split at a bar line.
                out[bi].append("r:" + fmt_beats(room))
                dur -= room
                bi += 1
                pos = Fraction(0)
                continue
            raise FillError(
                f"note crosses {bars[bi][0]} bar {bars[bi][1] + 1}; "
                f"accepted: shorten it or split it with ~")
    if bi < len(bars) and pos:
        raise FillError(
            f"{bars[bi][0]} bar {bars[bi][1] + 1} is short by "
            f"{fmt_beats(Fraction(bars[bi][2]) - pos)} beats")
    if bi < len(bars):
        raise FillError(
            f"line stops before {bars[bi][0]} bar {bars[bi][1] + 1}")
    if breath:
        last = len(out) - 1
        cap = Fraction(bars[last][2])
        required = min(Fraction(breath), cap / 2)
        trailing = Fraction(0)
        for unit in reversed(out[last]):
            if unit.startswith("r:"):
                trailing += dur_of(unit)
            else:
                break
        if trailing < required:
            need = required - trailing
            missing = need
            # Shorten a trailing simple note to make room.
            for i in range(len(out[last]) - 1, -1, -1):
                unit = out[last][i]
                if unit.startswith("r:"):
                    continue
                if unit.startswith("("):
                    raise FillError(
                        f"{bars[last][0]} bar {bars[last][1] + 1} ends in a "
                        f"group; split the last note or drop --breath")
                token, dur_text = unit.rsplit(":", 1)
                have = dur_of(unit)
                room = dur_of(unit) - Fraction(1, 4)
                take = min(need, room)
                if take <= 0:
                    continue
                new = have - take
                out[last][i] = f"{token}:{fmt_beats(new)}"
                need -= take
                if need <= 0:
                    break
            if need > 0:
                raise FillError(
                    f"{bars[last][0]} bar {bars[last][1] + 1} has no room for "
                    f"a {fmt_beats(required)}-beat breath")
            out[last].append("r:" + fmt_beats(missing if trailing else required))
        total = sum((dur_of(u) for u in out[last]), Fraction(0))
        if total < cap:
            out[last].append("r:" + fmt_beats(cap - total))
    return [" ".join(units) if units else "rest" for units in out]


def cut_bar_groups(text: str, bars: list[tuple[str, int, int]],
                   breath: int = 0) -> list[str]:
    """Cut a ``|``-delimited line into exactly one cell per skeleton bar.

    The delimiter is a bar boundary, not a note.  Every group must fill its
    own bar; a missing, empty or extra group is an error naming the bar.
    """
    parts = [part.strip() for part in text.split("|")]
    if len(parts) != len(bars):
        raise FillError(
            f"bar groups: {len(parts)} group(s) for {len(bars)} bars; "
            f"put one | between bars and fill every bar")
    out: list[str] = []
    for i, part in enumerate(parts):
        sec, bi, _beats = bars[i]
        if not part:
            raise FillError(f"bar group {i + 1} ({sec} bar {bi + 1}) is empty")
        try:
            cell = _cut_line_plain(
                part, [bars[i]], breath if i == len(parts) - 1 else 0)
        except FillError as exc:
            raise FillError(
                f"bar group {i + 1} ({sec} bar {bi + 1}): {exc}") from exc
        out.extend(cell)
    return out


def cut_line(text: str, bars: list[tuple[str, int, int]],
             breath: int = 0) -> list[str]:
    """Cut one line into bar cells, with optional ``|`` bar boundaries."""
    if "|" in text:
        return cut_bar_groups(text, bars, breath)
    return _cut_line_plain(text, bars, breath)


def sung_groups(cell: str) -> int:
    """Count the syllable groups a bar's voc string actually sings."""
    return sum(1 for unit in split_units(cell)
               if unit != "rest" and not unit.startswith("r:")
               and unit != "|")


def set_row_syl(row, syl: str) -> None:
    """Write a syl override into a fill row without dropping its other cells."""
    if isinstance(row, dict):
        row["syl"] = syl
        return
    voc = row[0] if row else "rest"
    ins = row[1] if len(row) > 1 else "rest"
    ch = row[2] if len(row) >= 4 else None
    row[:] = [voc, ins, ch, syl]


def derive_line_syl(line_id: str, cells: list[str], expected: int) -> list[str]:
    """Turn per-bar group counts into ``@line:a-b`` ranges for one line."""
    counts = [sung_groups(cell) for cell in cells]
    total = sum(counts)
    if total != expected:
        raise FillError(
            f"{line_id} has {total} sung groups but the intake line has "
            f"{expected} syllables")
    ranges = []
    position = 1
    for count in counts:
        if count:
            ranges.append(f"@{line_id}:{position}-{position + count - 1}")
            position += count
        else:
            ranges.append("")
    return ranges


def line_boxes(skeleton: dict) -> dict[str, list[dict]]:
    """Map line id to its skeleton bars with exact syllable ranges.

    Each box is ``{"section", "bar", "beats", "indices", "syl_ref"}``.
    ``bar`` is zero-based for row addressing.  Unlike ``line_bars`` this keeps
    the fractional beat count and the ``@line:a-b`` range needed by melody
    mode.
    """
    out: dict[str, list[dict]] = {}
    for sec in skeleton.get("sections") or []:
        if sec.get("same_as"):
            continue
        sec_meter = parse_meter(sec.get("meter") or skeleton["meta"].get("meter", "4/4"))
        for bi, bar in enumerate(sec.get("bars") or []):
            syl = bar.get("syl")
            if not syl:
                continue
            text = " ".join(str(x) for x in syl) if isinstance(syl, list) else str(syl)
            tokens = text.split()
            refs = LINE_RE.findall(text)
            if not refs or any(not token.startswith("@") for token in tokens):
                raise FillError(
                    f"{sec['id']} bar {bi + 1} has literal syl; accepted: "
                    f"@line references from intake, not literal syllables")
            ids = list(dict.fromkeys(refs))
            if len(ids) > 1:
                raise FillError(
                    f"{sec['id']} bar {bi + 1} carries lines {', '.join(ids)}; "
                    f"hand-write this row")
            lid = ids[0]
            ranges = [(int(a), int(b)) for name, a, b in RANGE_RE.findall(text)
                      if name == lid]
            if not ranges:
                raise FillError(
                    f"{sec['id']} bar {bi + 1} names {lid} without a range; "
                    f"accepted: @{lid}:a-b")
            indices: list[int] = []
            for a, b in ranges:
                if a < 1 or b < a:
                    raise FillError(
                        f"{sec['id']} bar {bi + 1} has bad range @{lid}:{a}-{b}")
                indices.extend(range(a, b + 1))
            meter = parse_meter(bar["meter"]) if bar.get("meter") else sec_meter
            out.setdefault(lid, []).append({
                "section": sec["id"],
                "bar": bi,
                "beats": Fraction(bar_beats(meter)),
                "indices": indices,
                "syl_ref": text.strip(),
            })
    return out


def _cell_bars(value, name):
    if isinstance(value, str):
        bars = [part.strip() for part in value.split("|")]
    elif isinstance(value, list) and value and all(isinstance(x, str) for x in value):
        bars = []
        for item in value:
            bars.extend(part.strip() for part in item.split("|"))
    else:
        raise FillError(
            f"rhythm cell {name!r} must be a bar string or a list of bar strings")
    if not bars or any(not b for b in bars):
        raise FillError(f"rhythm cell {name!r} has an empty bar")
    for bi, text in enumerate(bars, 1):
        for token in text.split():
            if token.startswith("r:"):
                try:
                    dur = Fraction(token[2:])
                except (ValueError, ZeroDivisionError):
                    raise FillError(
                        f"rhythm cell {name!r} bar {bi}: bad rest token {token!r}")
                if dur <= 0:
                    raise FillError(
                        f"rhythm cell {name!r} bar {bi}: rest must be positive")
                continue
            try:
                dur = Fraction(token)
            except (ValueError, ZeroDivisionError):
                raise FillError(
                    f"rhythm cell {name!r} bar {bi}: token {token!r} must be a "
                    "duration (e.g. 1, 1/2, .5) or r:<beats>; pitches belong in "
                    "the line's pitches list")
            if dur <= 0:
                raise FillError(
                    f"rhythm cell {name!r} bar {bi}: duration must be positive")
    return bars


def normalize_melody(data: dict, owners: dict, intake_lines: dict) -> tuple[dict, dict, list[str]]:
    """Validate melody/2 and return ``(lines, rhythm_cells, ordered_ids)``."""
    if not isinstance(data, dict):
        raise FillError("melody JSON must be an object with schema 'melody/2'")
    if data.get("schema") == "melody/1":
        raise FillError(
            "melody/1 is no longer accepted: its A/B/C rhythm labels are "
            "replaced by model-written named cells. Use schema 'melody/2' with "
            "'rhythm_cells' and a 'rhythm' cell name per line")
    if data.get("schema") != "melody/2":
        raise FillError(
            "melody JSON must have schema 'melody/2'; got %r"
            % data.get("schema"))
    raw_cells = data.get("rhythm_cells")
    if not isinstance(raw_cells, dict) or not raw_cells:
        raise FillError(
            "melody/2 needs a non-empty 'rhythm_cells' object of named cells")
    cells = {}
    for name, value in raw_cells.items():
        if not isinstance(name, str) or not name.strip():
            raise FillError("rhythm_cells names must be non-empty strings")
        cells[name] = _cell_bars(value, name)
    lines = data.get("lines")
    if not isinstance(lines, dict) or not lines:
        raise FillError("melody JSON needs a non-empty 'lines' object")
    unknown = sorted(set(lines) - set(owners))
    if unknown:
        raise FillError(f"unknown line id(s): {', '.join(unknown)}")
    missing = sorted(set(owners) - set(lines))
    if missing:
        raise FillError(f"no melody line for {', '.join(missing)}")
    normalized = {}
    for lid in owners:
        entry = lines[lid]
        if not isinstance(entry, dict):
            raise FillError(f"{lid}: melody line must be an object with pitches")
        extra = sorted(set(entry) - {"rhythm", "pitches"})
        if extra:
            raise FillError(
                f"{lid}: unknown key(s): {', '.join(extra)}; accepted: "
                "rhythm, pitches")
        rhythm = entry.get("rhythm")
        if not isinstance(rhythm, str) or not rhythm.strip():
            raise FillError(
                f"{lid}: missing 'rhythm' cell name; name a cell from "
                "rhythm_cells")
        rhythm = rhythm.strip()
        if rhythm not in cells:
            raise FillError(
                f"{lid}: rhythm cell {rhythm!r} is not in rhythm_cells; "
                f"available: {', '.join(sorted(cells))}")
        raw_pitches = entry.get("pitches")
        if not isinstance(raw_pitches, list) or not raw_pitches:
            raise FillError(f"{lid}: pitches must be a non-empty list")
        pitches = []
        for item in raw_pitches:
            if isinstance(item, list):
                if not item or any(not isinstance(x, str) or not x.strip()
                                   for x in item):
                    raise FillError(
                        f"{lid}: a melisma needs a non-empty list of degrees")
                pitches.append([x.strip() for x in item])
            elif isinstance(item, str) and item.strip():
                pitches.append([item.strip()])
            else:
                raise FillError(
                    f"{lid}: each pitch is a degree string or a list of degrees")
        intake_line = intake_lines.get(lid)
        if intake_line is None:
            raise FillError(f"{lid}: not in --intake")
        expected = len(intake_line.get("syllables") or [])
        got = len(pitches)
        if got != expected:
            raise FillError(
                f"{lid}: expected {expected} pitches for {expected} syllables, "
                f"got {got}")
        normalized[lid] = {"rhythm": rhythm, "pitches": pitches}
    return normalized, cells, list(owners)


def line_weights(line_id: str, intake_line: dict, intake: dict,
                 expected: int) -> list[bool]:
    plan = ((intake.get("line_plan") or {}).get("lines") or {}).get(line_id) or {}
    weights = str(plan.get("weights") or "")
    if len(weights) == expected:
        return [ch == "H" for ch in weights]
    prosody = intake_line.get("prosody") if isinstance(
        intake_line.get("prosody"), dict) else {}
    weights = str(prosody.get("weights") or "")
    if len(weights) == expected:
        return [ch == "H" for ch in weights]
    text = str(intake_line.get("text") or "")
    if text:
        try:
            from prosody_weight import weights as syllable_weights
            tokens, heavy = syllable_weights(text)
            if len(tokens) == expected:
                return list(heavy)
        except Exception:
            pass
    return [False] * expected


def _line_midis(entry: dict, key_info: dict) -> list[int]:
    """Flatten one line's pitch groups to MIDI, or [] if a degree is bad."""
    out: list[int] = []
    for group in entry.get("pitches") or []:
        for degree in group:
            try:
                midi, _letter, _norm = degree_to_midi(degree, key_info)
            except Exception:
                return []
            out.append(int(midi))
    return out


def _line_intervals(midis: list[int]) -> dict:
    diffs = [abs(b - a) for a, b in zip(midis, midis[1:])]
    repeated = sum(1 for d in diffs if d == 0)
    steps = sum(1 for d in diffs if 0 < d <= 2)
    leaps = sum(1 for d in diffs if d > 2)
    big = sum(1 for d in diffs if d >= 5)
    return {
        "moves": len(diffs),
        "repeats": repeated,
        "steps": steps,
        "leaps": leaps,
        "big_leaps": big,
        "max_leap": max(diffs) if diffs else 0,
        "repeat_ratio": round(repeated / len(diffs), 3) if diffs else None,
        "step_ratio": round(steps / len(diffs), 3) if diffs else None,
        "leap_ratio": round(leaps / len(diffs), 3) if diffs else None,
    }


def phrase_review(normalized: dict, order: list[str], skeleton: dict,
                  intake_lines: dict) -> dict:
    """Within-line interval counts and repeated-text pitch similarity.

    Report only: the caller prints it for ``--check`` and never fails a
    mechanically valid melody because of it.
    """
    key_raw = str((skeleton.get("meta") or {}).get("key") or "Dm")
    try:
        key_info = parse_key(key_raw)
    except Exception:
        key_info = parse_key("Dm")
    rows = []
    totals = {"moves": 0, "repeats": 0, "steps": 0, "leaps": 0,
              "big_leaps": 0, "max_leap": 0}
    for lid in order:
        entry = normalized[lid]
        midis = _line_midis(entry, key_info)
        stats = _line_intervals(midis)
        rows.append({
            "line": lid,
            "notes": len(midis),
            "syllables": len(entry.get("pitches") or []),
            "melisma_notes": len(midis) - len(entry.get("pitches") or []),
            **stats,
        })
        for key in ("moves", "repeats", "steps", "leaps", "big_leaps"):
            totals[key] += stats[key]
        totals["max_leap"] = max(totals["max_leap"], stats["max_leap"])
    moves = totals["moves"]
    within = {
        "lines": len(rows),
        "moves": moves,
        "repeats": totals["repeats"],
        "steps": totals["steps"],
        "leaps": totals["leaps"],
        "big_leaps": totals["big_leaps"],
        "max_leap": totals["max_leap"],
        "repeat_ratio": round(totals["repeats"] / moves, 3) if moves else None,
        "step_ratio": round(totals["steps"] / moves, 3) if moves else None,
        "leap_ratio": round(totals["leaps"] / moves, 3) if moves else None,
    }
    walk = [row for row in rows
            if row["notes"] >= 5 and row["moves"] >= 4
            and row["repeats"] == 0 and row["big_leaps"] == 0
            and row["max_leap"] < 5]
    text_groups: dict[str, list[str]] = {}
    for lid in order:
        text = re.sub(r"\s+", " ", str(
            (intake_lines.get(lid) or {}).get("text") or "")).strip()
        if text:
            text_groups.setdefault(text, []).append(lid)
    pairs = []
    for _text, ids in text_groups.items():
        if len(ids) < 2:
            continue
        for a, b in combinations(ids, 2):
            ma = _line_midis(normalized[a], key_info)
            mb = _line_midis(normalized[b], key_info)
            same = sum(1 for x, y in zip(ma, mb) if x == y)
            sim = (round(same / max(1, max(len(ma), len(mb))), 3)
                   if (ma or mb) else None)
            pairs.append({
                "lines": [a, b],
                "notes": [len(ma), len(mb)],
                "similarity": sim,
                "low": sim is not None and sim < 0.35,
            })
    return {
        "within_line": within,
        "lines": rows,
        "step_walk_lines": [row["line"] for row in walk],
        "walk_details": walk,
        "return_pairs": pairs,
        "low_similarity_pairs": [p for p in pairs if p["low"]],
    }


def print_phrase_review(review: dict) -> None:
    """Print the report-only phrase mirror used by ``author_fill --check``."""
    w = review.get("within_line") or {}
    def pct(value):
        return "n/a" if value is None else f"{value * 100:.1f}%"
    print("[phrase review] %d line(s), %s within-line move(s): repeat %s  "
          "step %s  leap>2 %s  big>=5 %d  max %d st"
          % (w.get("lines", 0), w.get("moves", 0), pct(w.get("repeat_ratio")),
             pct(w.get("step_ratio")), pct(w.get("leap_ratio")),
             w.get("big_leaps", 0), w.get("max_leap", 0)))
    walks = review.get("walk_details") or []
    for row in walks[:10]:
        print("  step-walk %s: %d notes, repeat 0%%, max leap %d st - "
              "no repeated note or leap >=5 st (report only)"
              % (row["line"], row["notes"], row["max_leap"]))
    if len(walks) > 10:
        print("  step-walk ... %d more line(s)" % (len(walks) - 10))
    for pair in review.get("return_pairs") or []:
        sim = pair.get("similarity")
        tail = (" - return changed too far; keep the hook, vary the tail"
                if pair.get("low") else "")
        print("  return %s -> %s: similarity %s (notes %d/%d)%s"
              % (pair["lines"][0], pair["lines"][1],
                 "n/a" if sim is None else f"{sim:.2f}",
                 pair["notes"][0], pair["notes"][1], tail))


def _format_beats(value: Fraction) -> str:
    return fmt_beats(value)


def _degree_token_dur(degrees: list[str], dur: Fraction,
                      where: str = "") -> str:
    """Render one syllable's pitches with positive durations summing to ``dur``."""
    n = len(degrees)
    if n == 1:
        if dur <= 0:
            raise FillError(f"{where}: melisma duration must be positive")
        return f"{degrees[0]}:{_format_beats(dur)}"
    q = dur * 4
    if q.denominator == 1:
        units = int(q)
        if units < n:
            raise FillError(
                f"{where}: melisma has {n} pitches in {_format_beats(dur)} "
                f"beats; the grid holds {units} quarter-beat unit(s), so "
                "every pitch needs a positive duration. Lengthen the cell "
                "duration or reduce the pitches on this syllable")
        base, rem = divmod(units, n)
        parts = []
        for j, degree in enumerate(degrees):
            u = base + (1 if j < rem else 0)
            if u <= 0:
                raise FillError(
                    f"{where}: melisma pitch {j + 1} would get zero duration")
            parts.append(f"{degree}:{_format_beats(Fraction(u, 4))}")
        return "(" + " ".join(parts) + ")"
    chunk = (dur / n).limit_denominator(64)
    if chunk <= 0:
        raise FillError(
            f"{where}: melisma has {n} pitches in {_format_beats(dur)} "
            "beats; split duration is below the grid")
    parts = []
    left = dur
    for j, degree in enumerate(degrees):
        d = chunk if j < n - 1 else left
        if d <= 0:
            raise FillError(
                f"{where}: melisma pitch {j + 1} would get zero duration")
        left -= d
        parts.append(f"{degree}:{_format_beats(d)}")
    if left != 0:
        raise FillError(f"{where}: melisma duration split did not sum to the cell")
    return "(" + " ".join(parts) + ")"


def _cell_bar_tokens(text: str) -> list[tuple[str, Fraction]]:
    out = []
    for token in text.split():
        if token.startswith("r:"):
            out.append(("rest", Fraction(token[2:])))
        else:
            out.append(("note", Fraction(token)))
    return out


def melody_cells(line_id: str, entry: dict, cells: dict,
                 boxes: list[dict]) -> list[str]:
    """Expand one line's named rhythm cell into exact bar cells."""
    pitches = entry["pitches"]
    cell_name = entry["rhythm"]
    raw_bars = cells[cell_name]
    expected = len(pitches)
    box_of: dict[int, int] = {}
    for box_pos, box in enumerate(boxes):
        for idx in box["indices"]:
            if idx < 1 or idx > expected:
                raise FillError(
                    f"{line_id}: skeleton index {idx} is outside 1-{expected}")
            if idx in box_of:
                raise FillError(
                    f"{line_id}: skeleton repeats syllable {idx}")
            box_of[idx] = box_pos
    missing = [i for i in range(1, expected + 1) if i not in box_of]
    if missing:
        raise FillError(
            f"{line_id}: skeleton boxes cover {len(box_of)} of {expected} "
            f"syllables; missing {missing[:6]}")
    if len(raw_bars) > len(boxes) or len(boxes) % len(raw_bars) != 0:
        raise FillError(
            f"{line_id}: rhythm cell {cell_name!r} has {len(raw_bars)} bar(s) "
            f"for {len(boxes)} bar(s); write {len(boxes)} bar groups or a "
            "divisor of them (for example 1 bar repeated)")
    out_cells = []
    for box_pos, box in enumerate(boxes):
        text = raw_bars[box_pos % len(raw_bars)]
        tokens = _cell_bar_tokens(text)
        duration_tokens = [d for kind, d in tokens if kind == "note"]
        indices = sorted(box["indices"])
        where = f"{line_id}: {box['section']} bar {box['bar'] + 1}"
        if len(duration_tokens) != len(indices):
            raise FillError(
                f"{where}: rhythm cell {cell_name!r} bar {box_pos % len(raw_bars) + 1} "
                f"has {len(duration_tokens)} duration unit(s) for "
                f"{len(indices)} syllable group(s); add or remove durations "
                "for this line's bar")
        total = sum((d for _, d in tokens), Fraction(0))
        if total != box["beats"]:
            rest_note = ("; a written rest does not fit in this bar"
                         if total > box["beats"]
                         and any(k == "rest" for k, _d in tokens) else "")
            raise FillError(
                f"{where}: rhythm cell {cell_name!r} sums to "
                f"{_format_beats(total)} beats, bar needs "
                f"{_format_beats(box['beats'])}{rest_note}")
        pieces = []
        pitch_pos = 0
        for kind, dur in tokens:
            if kind == "rest":
                pieces.append("r:" + _format_beats(dur))
            else:
                idx = indices[pitch_pos]
                pitch_pos += 1
                pieces.append(_degree_token_dur(pitches[idx - 1], dur, where))
        out_cells.append(" ".join(pieces) if pieces else "rest")
    return out_cells


def _is_rest(unit: str) -> bool:
    return unit == "rest" or unit.startswith("r:")


def _shorten_note(unit: str, take: Fraction) -> str:
    tie = unit.endswith("~")
    body = unit[:-1] if tie else unit
    if ":" in body:
        head, _ = body.rsplit(":", 1)
    else:
        head = body
    return f"{head}:{fmt_beats(dur_of(unit) - take)}{'~' if tie else ''}"


def _trim_notes(units: list[str], order: list[int], need: Fraction) -> Fraction:
    """Shorten simple notes at ``order`` to free at most ``need`` beats.

    Each shortened note keeps at least 1/4 beat.  Groups are one syllable and
    cannot be shortened.  Returns the beats actually freed.
    """
    taken = Fraction(0)
    for i in order:
        if need <= 0:
            break
        if i < 0 or i >= len(units):
            continue
        unit = units[i]
        if _is_rest(unit) or unit.startswith("("):
            continue
        dur = dur_of(unit)
        room = dur - Fraction(1, 4)
        if room <= 0:
            continue
        take = min(need, room)
        units[i] = _shorten_note(unit, take)
        taken += take
        need -= take
    return taken


def _syllable_positions(units_by_bar: list[list[str]]) -> list[tuple[int, int]]:
    positions: list[tuple[int, int]] = []
    for bi, units in enumerate(units_by_bar):
        for ui, unit in enumerate(units):
            if not _is_rest(unit):
                positions.append((bi, ui))
    return positions


def apply_line_plan(line_id: str, cells: list[str],
                    bars: list[tuple[str, int, int]],
                    plan: dict) -> list[str]:
    """Consume one line's plan without changing the line's own bar box."""
    units_by_bar = [split_units(cell) for cell in cells]
    breaths = sorted(plan.get("inner_breaths") or [],
                     key=lambda item: int(item.get("after_syl") or 0),
                     reverse=True)
    for breath in breaths:
        after = int(breath.get("after_syl") or 0)
        positions = _syllable_positions(units_by_bar)
        if after < 1 or after > len(positions):
            raise FillError(
                f"line plan asks for a breath after syllable {after}; the "
                f"line has {len(positions)} syllables")
        bi, ui = positions[after - 1]
        units = units_by_bar[bi]
        # A written rest at the planned boundary is kept as written.
        if ui + 1 < len(units) and _is_rest(units[ui + 1]):
            continue
        if ui + 1 == len(units) and bi + 1 < len(units_by_bar):
            nxt = units_by_bar[bi + 1]
            if nxt and _is_rest(nxt[0]):
                continue
        want = Fraction(str(breath.get("max_beats", 1.0))).limit_denominator(64)
        order = [ui] + [i for i in range(len(units) - 1, -1, -1) if i != ui]
        taken = _trim_notes(units, order, want)
        if taken <= 0:
            raise FillError(
                f"{bars[bi][0]} bar {bars[bi][1] + 1} has no room for the "
                f"planned breath after syllable {after}")
        units.insert(ui + 1, "r:" + fmt_beats(taken))

    ending = str(plan.get("ending") or "run")
    if ending.startswith("rest:"):
        try:
            required = Fraction(ending.split(":", 1)[1]).limit_denominator(64)
        except ValueError:
            required = Fraction(1, 2)
        if units_by_bar:
            last = units_by_bar[-1]
            cap = Fraction(bars[-1][2])
            trailing = Fraction(0)
            for unit in reversed(last):
                if not _is_rest(unit):
                    break
                trailing += cap if unit == "rest" else dur_of(unit)
            if trailing < required:
                need = required - trailing
                order = list(range(len(last) - 1, -1, -1))
                taken = _trim_notes(last, order, need)
                if taken < need:
                    raise FillError(
                        f"{bars[-1][0]} bar {bars[-1][1] + 1} has no room for "
                        f"the planned ending {ending}")
                last.append("r:" + fmt_beats(need))
    return [" ".join(units) if units else "rest" for units in units_by_bar]


def load_merge(path: str | None) -> dict:
    if not path:
        return {"meta": {}, "motifs": {}, "fill": {}}
    data = load_json(path)
    out = copy.deepcopy(data)
    out.setdefault("meta", {})
    out.setdefault("motifs", {})
    out.setdefault("fill", {})
    return out


def put_row(fill: dict, sec_id: str, bi: int, voc: str,
            syl_ref: str | None = None) -> None:
    """Set one bar's voc (and optional syl range) without losing ins/ch."""
    rows = fill["fill"].setdefault(sec_id, [])
    while len(rows) <= bi:
        rows.append(["rest", "rest"])
    row = rows[bi]
    if isinstance(row, dict):
        row["voc"] = voc
    elif isinstance(row, list):
        if row:
            row[0] = voc
        else:
            row.extend([voc, "rest"])
    else:
        rows[bi] = [voc, "rest"]
    if syl_ref is not None:
        set_row_syl(rows[bi], syl_ref)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skeleton", required=True)
    ap.add_argument("--melody", default=None,
                    help="melody/2 JSON (default pitch and rhythm-cell input)")
    ap.add_argument("--legacy-lines", "--lines", dest="legacy_lines",
                    default=None,
                    help="legacy JSON {line id: degree string} (voc only)")
    ap.add_argument("--out", default=None,
                    help="fill.json output path (not needed with --check)")
    ap.add_argument("--check", action="store_true",
                    help="dry run for melody/2: validate counts, bar sums and "
                         "cells; write no file")
    ap.add_argument("--merge", default=None,
                    help="keep ins/ch/syl and meta from this Fill")
    ap.add_argument("--breath", action="store_true",
                    help="legacy for --legacy-lines only: reserve the "
                         "compiler's trailing breath per line")
    ap.add_argument("--derive-syl", action="store_true",
                    help="rewrite each supplied bar's syl range from the sung "
                         "groups actually written (needs --intake)")
    ap.add_argument("--intake", default=None,
                    help="intake.json, required with --melody or --derive-syl")
    args = ap.parse_args()
    if args.check and not args.melody:
        print("[bad_fill] --check is for the melody/2 path; pass --melody and "
              "--intake", file=sys.stderr)
        return 2
    if args.melody and args.legacy_lines:
        print("[bad_fill] pass either --melody or --legacy-lines, not both",
              file=sys.stderr)
        return 2
    if not args.melody and not args.legacy_lines:
        print("[bad_fill] pass --melody melody.json (or legacy "
              "--legacy-lines lines.json)", file=sys.stderr)
        return 2
    if not args.check and not args.out:
        print("[bad_fill] --out is required unless --check is used",
              file=sys.stderr)
        return 2
    if args.melody and args.breath:
        print("[bad_fill] --breath is legacy for --legacy-lines only; write "
              "explicit r:<beats> in the melody/2 cell", file=sys.stderr)
        return 2
    if args.melody and not args.intake:
        print("[bad_fill] --melody needs --intake", file=sys.stderr)
        return 2
    if args.derive_syl and not args.intake:
        ap.error("--derive-syl needs --intake")

    skeleton = load_json(args.skeleton)
    intake = load_json(args.intake) if args.intake else None
    intake_lines = ({line["id"]: line for line in (intake or {}).get("lines", [])}
                    if intake else {})
    plan_lines = (((intake or {}).get("line_plan") or {}).get("lines") or {})

    if args.melody:
        data = load_json(args.melody)
        try:
            owners = line_boxes(skeleton)
            normalized, rhythm_cells, order = normalize_melody(
                data, owners, intake_lines)
            prepared = []
            for line_id in order:
                boxes = owners[line_id]
                try:
                    cells = melody_cells(line_id, normalized[line_id],
                                         rhythm_cells, boxes)
                except FillError as exc:
                    print(f"[bad_fill] {exc}", file=sys.stderr)
                    return 2
                prepared.append((line_id, boxes, cells))
        except FillError as exc:
            print(f"[bad_fill] {exc}", file=sys.stderr)
            return 2
        if args.check:
            total_syllables = 0
            total_bars = 0
            print("[check] melody/2 valid (no file written)")
            print_phrase_review(phrase_review(
                normalized, order, skeleton, intake_lines))
            for line_id, boxes, cells in prepared:
                n_syl = len(normalized[line_id]["pitches"])
                total_syllables += n_syl
                total_bars += len(boxes)
                cell_name = normalized[line_id]["rhythm"]
                print(f"  {line_id}: {n_syl} syllable(s), {len(boxes)} bar(s), "
                      f"cell {cell_name!r}")
                for box, voc in zip(boxes, cells):
                    units = split_units(voc)
                    beats = sum((dur_of(unit) for unit in units), Fraction(0))
                    where = f"{box['section']} bar {box['bar'] + 1}"
                    print(f"    {where}: groups {len(box['indices'])} / "
                          f"{len(box['indices'])}; beats "
                          f"{fmt_beats(beats)} / {fmt_beats(box['beats'])}; "
                          f"{voc}")
            print(f"[check] {len(prepared)} line(s), {total_syllables} "
                  f"syllable(s), {total_bars} bar box(es) OK")
            try:  # report only: never changes the result of --check
                import mirror
                dry = load_merge(None)
                for line_id, boxes, cells in prepared:
                    for box, voc in zip(boxes, cells):
                        put_row(dry, box["section"], box["bar"], voc,
                                box["syl_ref"])
                mirror.print_mirror(mirror.observe(dry, intake or {}))
            except Exception as exc:
                print(f"[mirror] skipped ({exc})")
            return 0
        fill = load_merge(args.merge)
        for line_id, boxes, cells in prepared:
            for box, voc in zip(boxes, cells):
                put_row(fill, box["section"], box["bar"], voc,
                        box["syl_ref"])
        # Every skeleton bar needs a row so the compiler sees a complete Fill.
        for sec in skeleton.get("sections") or []:
            if sec.get("same_as"):
                continue
            rows = fill["fill"].get(sec["id"])
            if rows is None:
                rows = fill["fill"][sec["id"]] = []
            while len(rows) < len(sec.get("bars") or []):
                rows.append(["rest", "rest"])
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(fill, f, ensure_ascii=False, indent=1)
            f.write("\n")
        return 0

    lines = load_json(args.legacy_lines)
    if not isinstance(lines, dict):
        print("[bad_fill] lines JSON must be an object "
              "{line id: degree string}", file=sys.stderr)
        return 2
    owners_legacy = line_bars(skeleton)
    unknown = sorted(set(lines) - set(owners_legacy))
    if unknown:
        print(f"[bad_fill] unknown line id(s): {', '.join(unknown)}",
              file=sys.stderr)
        return 2
    fill = load_merge(args.merge)
    missing = sorted(set(owners_legacy) - set(lines))
    if missing and not args.merge:
        print(f"[bad_fill] no voc line for {', '.join(missing)}; pass "
              f"--merge or add the line", file=sys.stderr)
        return 2

    for line_id, text in lines.items():
        bars = owners_legacy[line_id]
        try:
            cells = cut_line(str(text), bars, 2 if args.breath else 0)
            plan = plan_lines.get(line_id)
            if plan:
                cells = apply_line_plan(line_id, cells, bars, plan)
        except FillError as exc:
            print(f"[bad_fill] {line_id}: {exc}", file=sys.stderr)
            return 2
        syl_ranges = None
        if args.derive_syl:
            intake_line = intake_lines.get(line_id)
            if intake_line is None:
                print(f"[bad_fill] {line_id}: not in --intake", file=sys.stderr)
                return 2
            try:
                syl_ranges = derive_line_syl(
                    line_id, cells, len(intake_line.get("syllables") or []))
            except FillError as exc:
                print(f"[bad_fill] {line_id}: {exc}", file=sys.stderr)
                return 2
        for index, ((sec_id, bi, _beats), voc) in enumerate(zip(bars, cells)):
            put_row(fill, sec_id, bi, voc,
                    syl_ranges[index] if syl_ranges is not None else None)

    # Every skeleton bar needs a row so the compiler sees a complete Fill.
    for sec in skeleton.get("sections") or []:
        if sec.get("same_as"):
            continue
        rows = fill["fill"].get(sec["id"])
        if rows is None:
            rows = fill["fill"][sec["id"]] = []
        while len(rows) < len(sec.get("bars") or []):
            rows.append(["rest", "rest"])

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(fill, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
