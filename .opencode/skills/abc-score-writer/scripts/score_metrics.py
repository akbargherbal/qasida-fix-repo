#!/usr/bin/env python3
"""Honest shared measurements for audit, inspector, craft and targets.

These helpers measure real vocal rest spans, instrument onsets and vocal leaps.
They are observations only; no caller turns them into a gate.
"""
from __future__ import annotations

from itertools import combinations
import re

from abc_common import midi_to_name


def _dur(ev) -> float:
    try:
        return float(ev.get("dur") or 0)
    except (TypeError, ValueError):
        return 0.0


def _is_note(ev) -> bool:
    return ev.get("type") == "note" and ev.get("midi") is not None


def bar_has_notes(bar: dict) -> bool:
    return any(_is_note(ev) for ev in bar.get("events") or [])


def vocal_gap_spans(v_bars: list[dict]) -> list[dict]:
    """Explicit rest spans inside sung vocal bars (bar has at least one note)."""
    spans = []
    for bi, bar in enumerate(v_bars):
        if not bar_has_notes(bar):
            continue
        pos = 0.0
        for ev in bar.get("events") or []:
            dur = _dur(ev)
            if ev.get("type") == "rest" and dur > 0:
                spans.append({
                    "bar": bi + 1,
                    "start": round(pos, 4),
                    "beats": round(dur, 4),
                })
            pos += dur
    return spans


def instrument_onsets(i_bars: list[dict]) -> dict[int, list[float]]:
    """Note onset offsets inside each bar, keyed by 1-based bar number."""
    out: dict[int, list[float]] = {}
    for bi, bar in enumerate(i_bars):
        pos = 0.0
        for ev in bar.get("events") or []:
            dur = _dur(ev)
            if _is_note(ev):
                out.setdefault(bi + 1, []).append(round(pos, 4))
            pos += dur
    return out


def call_response(v_bars: list[dict], i_bars: list[dict]) -> dict:
    """Report full-bar breath answers and in-bar gap answers separately.

    A gap is answered when an instrument onset falls inside the rest span.
    Full-bar rest answers count bars where the singer is silent for the whole
    bar and the instrument plays. Ratios are ``None`` when the count is zero;
    no single ratio hides the other kind.
    """
    spans = vocal_gap_spans(v_bars)
    onsets = instrument_onsets(i_bars)
    answered = 0
    for span in spans:
        start = float(span["start"])
        end = start + float(span["beats"])
        hits = onsets.get(int(span["bar"])) or []
        ok = any(start - 1e-6 <= onset < end - 1e-6 for onset in hits)
        span["answered"] = bool(ok)
        if ok:
            answered += 1
    total = len(spans)
    full_bars = 0
    full_answered = 0
    for bv, bi in zip(v_bars, i_bars):
        if not bar_has_notes(bv):
            full_bars += 1
            if bar_has_notes(bi):
                full_answered += 1
    return {
        "spans": spans,
        "in_bar_gap_count": total,
        "in_bar_gap_answered": answered,
        "in_bar_gap_answer_ratio": (round(answered / total, 4)
                                    if total else None),
        "full_bar_rest_count": full_bars,
        "full_bar_rest_answered": full_answered,
        "full_bar_answer_ratio": (round(full_answered / full_bars, 4)
                                  if full_bars else None),
    }


def bars_from_simple_events(events: list[tuple]) -> list[dict]:
    """Turn audit tuples ``(section, bar_index, midi_or_None, dur)`` into bars."""
    grouped: dict[int, list[dict]] = {}
    for _sec, bar_index, midi, dur in events or []:
        item = {
            "type": "note" if midi is not None else "rest",
            "midi": midi,
            "dur": float(dur or 0),
        }
        grouped.setdefault(int(bar_index), []).append(item)
    return [{"events": grouped[key]} for key in sorted(grouped)]


def leap_report(v_bars: list[dict], *, tonic_pc: int | None = None,
                line_map: list[dict] | None = None) -> dict:
    """Vocal intervals with locations and suspected octave-marker slips."""
    seq = []
    for bi, bar in enumerate(v_bars):
        notes_in_bar = 0
        for ev in bar.get("events") or []:
            if not _is_note(ev):
                continue
            notes_in_bar += 1
            seq.append((bi + 1, notes_in_bar, int(ev.get("midi"))))
    bar_line: dict[int, str] = {}
    for row in line_map or []:
        if not isinstance(row, dict):
            continue
        lid = row.get("line") or row.get("id")
        try:
            start = int(row.get("start_bar") or 0)
            end = int(row.get("end_bar") or start)
        except (TypeError, ValueError):
            continue
        if not lid or start <= 0:
            continue
        for bar_no in range(start, end + 1):
            bar_line.setdefault(bar_no, str(lid))
    locations = []
    largest_leap = 0
    leaps_ge_8 = 0
    suspected_count = 0
    for (bar_a, _na, a), (bar_b, _nb, b) in zip(seq, seq[1:]):
        interval = abs(b - a)
        if interval <= 2:
            continue
        if interval > largest_leap:
            largest_leap = interval
        if interval < 8:
            continue
        leaps_ge_8 += 1
        line_a = bar_line.get(bar_a)
        line_b = bar_line.get(bar_b)
        cross_line = bool(line_a and line_b and line_a != line_b)
        marker = None
        if tonic_pc is not None:
            pc_a = (a - int(tonic_pc)) % 12
            pc_b = (b - int(tonic_pc)) % 12
            pair = {pc_a, pc_b}
            if interval == 10 and pair == {0, 10}:
                marker = "b7<->1 octave marker"
            elif interval == 11 and pair == {0, 1}:
                marker = "b2- -> 1 octave marker"
        if marker:
            suspected_count += 1
        locations.append({
            "line": line_b or line_a,
            "from_line": line_a,
            "to_line": line_b,
            "bar": bar_b,
            "from": midi_to_name(a),
            "to": midi_to_name(b),
            "from_midi": a,
            "to_midi": b,
            "interval": interval,
            "direction": "up" if b > a else "down",
            "cross_line": cross_line,
            "suspected_marker": marker,
        })
    return {
        "largest_leap_semitones": largest_leap,
        "leaps_ge_8_count": leaps_ge_8,
        "suspected_octave_count": suspected_count,
        "locations": locations,
    }


def observation_rows(v_bars: list[dict], i_bars: list[dict], *,
                     under_vocal_ratio: float | None = None,
                     repeated_line_pairs: list[dict] | None = None,
                     second_voice_cells_used: int | None = None,
                     distinct_interlude_blocks: int | None = None) -> dict:
    """Report-only observations; never thresholds or gates."""
    sung = [b for b in v_bars if bar_has_notes(b)]
    sung_beats = sum((_dur_total(b) for b in sung), 0.0)
    rest_beats = sum(
        sum(_dur(ev) for ev in b.get("events") or []
            if ev.get("type") == "rest")
        for b in sung)
    share = (rest_beats / sung_beats) if sung_beats else None
    patterns = set()
    for b in sung:
        patterns.add(tuple(
            (ev.get("type"), round(_dur(ev), 4))
            for ev in b.get("events") or []))
    return {
        "inner_rest_beats": round(rest_beats, 3),
        "inner_rest_share": round(share, 4) if share is not None else None,
        "full_bar_vocal_rest_count": sum(1 for b in v_bars
                                         if not bar_has_notes(b)),
        "distinct_bar_rhythms": len(patterns),
        "repeated_line_pairs": repeated_line_pairs or [],
        "second_voice_cells_used": second_voice_cells_used,
        "distinct_interlude_blocks": distinct_interlude_blocks,
        "under_vocal_share": (round(under_vocal_ratio, 4)
                              if under_vocal_ratio is not None else None),
    }


def _dur_total(bar: dict) -> float:
    return sum(_dur(ev) for ev in bar.get("events") or [])


def repeated_line_similarity(v_bars: list[dict], line_map: list[dict] | None,
                             scan_lines: list[dict] | None) -> list[dict]:
    """Pitch-pair similarity between lyric lines whose text repeats."""
    if not line_map or not scan_lines:
        return []
    text_by_id = {}
    for row in scan_lines:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        text = re.sub(r"\s+", " ", str(row.get("text") or "")).strip()
        if text:
            text_by_id[str(row["id"])] = text
    notes_by_line: dict[str, list[int]] = {}
    for row in line_map:
        if not isinstance(row, dict):
            continue
        lid = row.get("line") or row.get("id")
        try:
            start = int(row.get("start_bar") or 1) - 1
            end = int(row.get("end_bar") or start + 1)
        except (TypeError, ValueError):
            continue
        notes = []
        for bar in v_bars[start:end]:
            for ev in bar.get("events") or []:
                if _is_note(ev):
                    notes.append(int(ev["midi"]))
        if lid:
            notes_by_line[str(lid)] = notes
    groups: dict[str, list[str]] = {}
    for lid, text in text_by_id.items():
        groups.setdefault(text, []).append(lid)
    pairs = []
    for text, ids in groups.items():
        if len(ids) < 2:
            continue
        for a, b in combinations(ids, 2):
            na, nb = notes_by_line.get(a) or [], notes_by_line.get(b) or []
            if not na and not nb:
                sim = None
            else:
                same = sum(1 for x, y in zip(na, nb) if x == y)
                sim = round(same / max(1, max(len(na), len(nb))), 3)
            pairs.append({
                "lines": [a, b],
                "notes": [len(na), len(nb)],
                "similarity": sim,
            })
    return pairs
