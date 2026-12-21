#!/usr/bin/env python3
"""Validate one two-voice ABC file and print a compact musical inspection.

This is the single source of truth: it runs abc2midi, parses every error and
warning from stdout/stderr, re-checks bar sums and voice alignment, and
measures the musical result.  It never edits the score.

Usage:
    python3 scripts/validate_and_inspect.py song.abc \
        --report song.report.json --validation song.validation.abc \
        --profile assets/corpus_profile.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from statistics import mean, median

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from abc_common import (  # noqa: E402
    bar_has_notes, bar_rest_beats, bar_total_beats, dump_json, load_json,
    degree_to_midi, midi_to_name, native_format_errors, pace_fix, parse_abc,
    scan_unrepresentable, targets_edited, waivers_edited,
)
from craft_checks import (  # noqa: E402
    analyse_craft, analyse_variety, glossary_tests, load_thresholds,
    read_back_metrics, summarise,
)
from score_metrics import (  # noqa: E402
    call_response, leap_report, observation_rows, repeated_line_similarity,
)


# Pitch classes relative to the tonic for a 12-tone approximation of each maqam.
MAQAM_DEGREES = {
    "kurd": {0, 1, 3, 5, 7, 8, 10},
    "nahawand": {0, 2, 3, 5, 7, 8, 10},
    "hijaz": {0, 1, 4, 5, 7, 8, 10},
    "bayati": {0, 1, 3, 5, 7, 8, 10},
    "rast": {0, 2, 4, 5, 7, 9, 10},
    "saba": {0, 1, 3, 6, 7, 8, 10},
    "huzam": {0, 1, 4, 5, 7, 8, 11},
    "ajam": {0, 2, 4, 5, 7, 9, 11},
}


def find_abc2midi(explicit: str | None = None) -> str | None:
    if str(explicit or "").strip().lower() == "none":
        return None
    candidates = [
        explicit,
        os.environ.get("ABC2MIDI"),
        shutil.which("abc2midi"),
        os.path.expanduser("~/.local/bin/abc2midi"),
        "/usr/bin/abc2midi",
        "/usr/local/bin/abc2midi",
    ]
    for c in candidates:
        if c and os.path.exists(c) and os.access(c, os.X_OK):
            return c
    return None


def run_abc2midi(binary: str, path: str) -> dict:
    try:
        p = subprocess.run(
            [binary, path, "-o", os.devnull],
            capture_output=True, text=True, timeout=60,
        )
    except Exception as exc:
        return {"available": True, "error": str(exc), "errors": [], "warnings": [],
                "exit": None}
    out = (p.stdout or "") + "\n" + (p.stderr or "")
    errs, warns = [], []
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.search(r"\berror\b", s, re.I):
            errs.append(s)
        elif re.search(r"\bwarning\b", s, re.I):
            warns.append(s)
    version = next((l.strip() for l in out.splitlines() if re.search(r"abc2midi", l, re.I)), "")
    return {
        "available": True,
        "version": version,
        "exit": p.returncode,
        "errors": errs,
        "warnings": warns,
        "stdout": out.strip(),
    }


def longest_vocal_run(bars: list[dict], tempo: int) -> dict:
    """Longest run of vocal notes without a rest of at least 0.5 beat."""
    run = 0.0
    best = 0.0
    notes = 0
    for bar in bars:
        for ev in bar["events"]:
            if ev["type"] == "note":
                run += float(ev["dur"])
                notes += 1
                best = max(best, run)
            else:
                if float(ev["dur"]) >= 0.5:
                    run = 0.0
                    notes = 0
                else:
                    run += float(ev["dur"])
    seconds = best * 60.0 / max(1, tempo)
    return {"beats": round(best, 2), "seconds": round(seconds, 2), "notes": notes}


def sung_span_seconds(bars: list[dict], tempo: int) -> float:
    """First vocal note onset to last vocal note end, in seconds."""
    position = 0.0
    first = None
    last = None
    for bar in bars:
        for ev in bar["events"]:
            dur = float(ev["dur"])
            if ev["type"] == "note":
                if first is None:
                    first = position
                last = position + dur
            position += dur
    if first is None or last is None:
        return 0.0
    return (last - first) * 60.0 / max(1, tempo)


def parse_w_melisma(path: str) -> dict | None:
    """Fallback melisma count from a validation ABC with w: lines."""
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except Exception:
        return None
    notes = 0
    syl = 0
    saw = False
    pending_notes = 0
    for line in lines:
        s = line.strip()
        if not s or s.startswith(("%", "X:", "T:", "M:", "L:", "Q:", "V:", "K:")):
            if s.startswith("V:"):
                pending_notes = 0
            continue
        if s.startswith("w:"):
            toks = s[2:].split()
            syl += sum(1 for t in toks if t not in ("*", "_"))
            notes += pending_notes
            saw = True
            pending_notes = 0
            continue
        # A music line.  Strip chords and count note letters, not rests.
        music = re.sub(r'"[^"]*"', "", s)
        # A tied continuation (`F8-F2`) is the same sung note, not a new onset.
        n = 0
        tied = False
        for m in re.finditer(r"(?:\^\^|\^|__|_|=)?[A-Ga-g][,']*\d*(?:/\d+)?(-)?", music):
            if not tied:
                n += 1
            tied = bool(m.group(1))
        pending_notes += n
    if not saw or not syl:
        return None
    return {"notes": notes, "syllables": syl, "rate": notes / syl, "source": "w:"}


def source_match_report(abc_path: str, bank_path: str | None = None) -> dict | None:
    """Neutral source-match receipt, or None.

    This is reviewer context, not a composer warning.  It has no status, pass/
    fail or action field.  A missing asset, a corrupt bank or any exception
    means skip with no error and no extra output.
    """
    try:
        import novelty_check
        if bank_path is None:
            bank_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "..", "assets",
                "corpus_fingerprints.bin")
        got = novelty_check.match(abc_path, bank_path)
        if got.get("too_short"):
            return {"line": "SOURCE MATCH too-short-to-fingerprint",
                    "too_short": True, "closest": None,
                    "containment": 0.0, "matched_beats": 0.0}
        closest = got.get("closest")
        line = ("SOURCE MATCH closest=none containment=0.000 matched=0.0 beats"
                if closest is None else
                "SOURCE MATCH closest=%s containment=%.3f matched=%.1f beats"
                % (closest, got["containment"], got["matched_beats"]))
        return {"line": line, "too_short": False, "closest": closest,
                "containment": got["containment"],
                "matched_beats": got["matched_beats"]}
    except Exception:
        return None


def format_comparison(value, edge) -> tuple[str, str]:
    """Format a target comparison so equal 2-decimal strings never mislead.

    ``rest 0.23 < 0.23`` happened because 0.2296 and 0.2300 both round to
    ``0.23``.  Pass/fail still uses the full floats; only the display gains
    decimals until the two strings differ.
    """
    if isinstance(value, float) or isinstance(edge, float):
        v, e = float(value), float(edge)
        for places in (2, 3, 4, 6):
            value_txt, edge_txt = f"{v:.{places}f}", f"{e:.{places}f}"
            if value_txt != edge_txt:
                return value_txt, edge_txt
        return f"{v:.6f}", f"{e:.6f}"
    return str(value), str(edge)


def compact_bars(nums: list[int], cap: int = 6) -> str:
    """One-word bar list for a compact flag: `bars=3,7,11,+4`."""
    text = ",".join(str(n) for n in nums[:cap])
    if len(nums) > cap:
        text += f",+{len(nums) - cap}"
    return f"bars={text}"


def format_bars(nums: list[int], cap: int = 6) -> str:
    """Short bar list for a flag: `3, 7, 11` (+ `, +4 more`)."""
    shown = ", ".join(str(n) for n in nums[:cap])
    if len(nums) > cap:
        shown += f", +{len(nums) - cap} more"
    return shown


def motion_locations(v_bars: list[dict]) -> dict:
    """Per-bar counts of step/leap/repeat moves for flag locations.

    Moves are counted across bar and section boundaries, matching the global
    step/repeat/rest ratios; each move is charged to the bar holding its
    second note.  Bars with no repeated pitch and bars with no rest are also
    returned, because those are the bars to patch when repeat/rest flags fire.
    """
    seq = []
    for bi, bar in enumerate(v_bars):
        for ev in bar["events"]:
            if ev["type"] == "note":
                seq.append((bi + 1, int(ev["midi"])))
    counts = {"step": {}, "leap": {}, "repeat": {}}
    for (_, a), (bar_no, b) in zip(seq, seq[1:]):
        d = abs(b - a)
        key = "repeat" if d == 0 else "step" if d <= 2 else "leap"
        counts[key][bar_no] = counts.get(key, {}).get(bar_no, 0) + 1
    has_repeat = set(counts["repeat"])
    no_repeat = [bi + 1 for bi, bar in enumerate(v_bars)
                 if any(ev["type"] == "note" for ev in bar["events"])
                 and bi + 1 not in has_repeat]
    no_rest = [bi + 1 for bi, bar in enumerate(v_bars)
               if any(ev["type"] == "note" for ev in bar["events"])
               and all(ev["type"] != "rest" for ev in bar["events"])]
    return {"counts": counts, "no_repeat": no_repeat, "no_rest": no_rest}


def top_bars(counts: dict[int, int], cap: int = 6) -> list[int]:
    return [bar for bar, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            if bar][:cap]


def line_plan_ranges() -> dict:
    """The favourites' measured line-shape numbers (info, not targets)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                        "assets", "line_plan_profile.json")
    try:
        return (load_json(path) or {}).get("measured") or {}
    except Exception:
        return {}


def line_shape(v_bars: list[dict], comp_report: dict | None,
               breath_min: float, repeat: float, leap: float) -> dict | None:
    """Measure starts, inner breaths and endings of the reported lines."""
    line_map = (comp_report or {}).get("line_map")
    if not isinstance(line_map, list) or not line_map:
        return None
    total = starts = inner = ends = 0
    for rec in line_map:
        try:
            first = int(rec.get("start_bar") or 0) - 1
            last = int(rec.get("end_bar") or 0)
        except (TypeError, ValueError):
            continue
        events = [ev for bar in v_bars[first:last]
                  for ev in (bar.get("events") or [])]
        notes = [i for i, ev in enumerate(events) if ev.get("type") == "note"]
        if not notes:
            continue
        total += 1
        head, tail = notes[0], notes[-1]

        def breath(seq) -> bool:
            return any(ev.get("type") == "rest"
                       and float(ev.get("dur") or 0) >= breath_min
                       for ev in seq)

        starts += breath(events[:head])
        inner += breath(events[head + 1:tail])
        ends += breath(events[tail + 1:])
    if not total:
        return None
    return {
        "lines": total,
        "start_with_rest": round(starts / total, 3),
        "inner_rest": round(inner / total, 3),
        "end_with_rest": round(ends / total, 3),
        "repeat": round(float(repeat), 3),
        "leap": round(float(leap), 3),
    }


def _bar_rhythm(bar: dict) -> tuple:
    return tuple((ev.get("type"), round(float(ev.get("dur") or 0), 3))
                 for ev in bar.get("events") or [])


def _section_slice(v_bars: list[dict], report: dict | None, sid: str):
    """The bars a report section id owns, or the bars carrying that label."""
    for row in (report or {}).get("sections") or []:
        if row.get("id") == sid:
            start = int(row.get("start_bar") or 1) - 1
            return v_bars[start:start + int(row.get("bars") or 0)]
    return [bar for bar in v_bars if bar.get("section") == sid]


def _mean_pitch(bars: list[dict]):
    """Arithmetic mean of the vocal-note MIDI values in these bars.

    The plan check uses this mean.  The chorus-lift check uses section medians
    in `craft_checks.py`; they are two different statistics.
    """
    values = [ev["midi"] for bar in bars for ev in bar.get("events") or []
              if ev.get("type") == "note"]
    return round(mean(values), 1) if values else None


# The report names its target numbers one way and its ok-flags another.  A
# waiver is written in the brief with the target key, so this map keeps the
# strict gate able to find the flag a waiver lifts.
_TARGET_FLAG = {"max_phrase_seconds": "max_phrase_ok"}


def _target_flag(key: str) -> str:
    return _TARGET_FLAG.get(key, f"{key}_ok")


def _has_contour(bars: list[dict], need: int = 3) -> bool:
    run: list[int] = []
    for bar in bars:
        for ev in bar.get("events") or []:
            if ev.get("type") == "note":
                run.append(int(ev["midi"]))
            else:
                if len(set(run)) >= need:
                    return True
                run = []
    return len(set(run)) >= need


def compare_plan(plan_path: str, abc_path: str,
                 comp_report: dict | None) -> dict:
    """Compare the committed plan with the score, and name every delta."""
    plan = load_json(plan_path)
    parsed = parse_abc(abc_path)
    v_bars = parsed["voices"].get("Vocal") or []
    i_bars = parsed["voices"].get("Ins") or []
    key_info = (parsed.get("header") or {}).get("key") or {}
    rows: list[dict] = []

    def add(test: str, ok: bool, detail: str, **extra) -> None:
        row = {"test": test, "status": "pass" if ok else "fail",
               "detail": detail}
        row.update({k: v for k, v in extra.items() if v is not None})
        rows.append(row)

    # Section mean pitch, within two semitones; a claimed order keeps its sign.
    measured: dict[str, float | None] = {}
    for sec in plan.get("sections") or []:
        sid = sec.get("id")
        bars = _section_slice(v_bars, comp_report, sid)
        actual = _mean_pitch(bars)
        measured[sid] = actual
        wanted = sec.get("mean_pitch")
        if wanted is None:
            continue
        if actual is None:
            add(f"mean_pitch:{sid}", False,
                f"plan {wanted} but the section has no vocal notes",
                plan=wanted)
            continue
        delta = float(actual) - float(wanted)
        ok = abs(delta) <= 2.0
        add(f"mean_pitch:{sid}", ok,
            f"plan {wanted} vs measured {actual} ({delta:+.1f} st)",
            plan=wanted, measured=actual, delta=round(delta, 1))

    verses = [s.get("id") for s in plan.get("sections") or []
              if s.get("mean_pitch") is not None]
    for a, b in zip(verses, verses[1:]):
        pa = float(next(s["mean_pitch"] for s in plan["sections"]
                        if s.get("id") == a))
        pb = float(next(s["mean_pitch"] for s in plan["sections"]
                        if s.get("id") == b))
        ma, mb = measured.get(a), measured.get(b)
        if ma is None or mb is None or pb == pa:
            continue
        if (pb - pa) * (mb - ma) < 0:
            add(f"order:{a}:{b}", False,
                f"plan says {b} is {'higher' if pb > pa else 'lower'}, "
                f"but measured {mb} vs {ma} is the other way")

    # Each line ends on the degree the plan promised.
    line_map = (comp_report or {}).get("line_map") or []
    by_line = {}
    for row in line_map:
        lid = row.get("line")
        sec = row.get("section")
        if lid:
            by_line[(sec, lid)] = row
            by_line.setdefault(lid, row)
    for row in plan.get("lines") or []:
        lid = str(row.get("id") or "")
        degree = str(row.get("end_degree") or "")
        sec, _, line = lid.rpartition(".")
        target = (by_line.get(lid)
                  or by_line.get((sec, line))
                  or by_line.get(line))
        if not target or target.get("end_pitch") is None:
            add(f"line:{lid}", False, "no line end in the report")
            continue
        try:
            midi, _letter, _norm = degree_to_midi(degree, key_info)
        except ValueError:
            add(f"line:{lid}", False, f"plan degree {degree!r} is not a degree")
            continue
        tonic = int(key_info.get("tonic_midi") or 0)
        wanted_pc = (midi - tonic) % 12
        actual_pc = (int(target["end_pitch"]) - tonic) % 12
        ok = wanted_pc == actual_pc
        add(f"line:{lid}", ok,
            f"plan degree {degree} = {midi}, measured end "
            f"{target['end_pitch']}", measured=target["end_pitch"])

    # The climax is the highest vocal bar, within one bar.
    peaks = []
    for index, bar in enumerate(v_bars):
        notes = [ev["midi"] for ev in bar.get("events") or []
                 if ev.get("type") == "note"]
        if notes:
            peaks.append((index + 1, max(notes)))
    climax = plan.get("climax") or {}
    wanted_bar = climax.get("bar")
    if peaks and isinstance(wanted_bar, int):
        top = max(p for _bar, p in peaks)
        top_bars = [bar for bar, pitch in peaks if pitch == top]
        ok = any(abs(wanted_bar - bar) <= 1 for bar in top_bars)
        add("climax", ok,
            f"plan bar {wanted_bar}; highest vocal bar "
            f"{top_bars[0]} ({top} MIDI)", measured=top_bars[0])
    else:
        add("climax", False, "plan has no climax bar")

    # Hook statements start at distinct bars, and at least one changes its tail.
    hook = plan.get("hook") or {}
    hook_bars = hook.get("bars") or []
    statements = hook.get("statements") or []
    if not hook_bars or len(statements) < 2:
        add("hook", False, "a hook needs bars and at least two statements")
    else:
        starts = [row.get("bar") for row in statements]
        distinct = len(starts) == len(set(starts))
        tails = []
        for start in starts:
            if not isinstance(start, int):
                tails.append(None)
                continue
            last = start + len(hook_bars) - 1
            if start < 1 or last > len(v_bars):
                tails.append(None)
                continue
            tails.append(tuple(_bar_rhythm(bar)
                               for bar in v_bars[last - 2:last]))
        changed = bool(tails) and any(tail != tails[0] for tail in tails[1:])
        add("hook", distinct and changed,
            f"{len(statements)} statements at bars {starts}; "
            f"{'a' if changed else 'no'} changed tail", measured=changed)

    # The second voice does what the plan says it does.
    for sec in plan.get("sections") or []:
        sid = sec.get("id")
        mode = sec.get("second_voice")
        bars = _section_slice(i_bars, comp_report, sid)
        notes = [ev for bar in bars for ev in bar.get("events") or []
                 if ev.get("type") == "note"]
        if mode == "answer":
            ok = _has_contour(bars)
            add(f"second_voice:{sid}", ok,
                "answer " + ("has a 3-pitch phrase" if ok
                             else "has no 3-pitch phrase"))
        elif mode == "silent":
            ok = not notes
            add(f"second_voice:{sid}", ok,
                f"silent, {len(notes)} instrument note(s)")
        elif mode == "pedal":
            held = [ev for ev in notes if float(ev.get("dur") or 0) >= 4.0]
            add(f"second_voice:{sid}", bool(held),
                f"pedal, {len(held)} held note(s)")

    ok = all(row["status"] == "pass" for row in rows)
    return {"schema": "plan_check/1", "ok": ok, "rows": rows,
            "failures": [row for row in rows if row["status"] == "fail"]}


def build_report(abc_path: str, validation: str | None, report_path: str | None,
                 profile_path: str | None, abc2midi_path: str | None,
                 strict: bool = False, craft_thresholds_path: str | None = None,
                 source_bank: str | None = None, sources: bool = False,
                 target_profile_path: str | None = None,
                 plan_path: str | None = None) -> dict:
    parsed = parse_abc(abc_path)
    hdr = parsed["header"]
    try:
        with open(abc_path, encoding="utf-8", errors="replace") as fh:
            native_text = fh.read()
    except OSError:
        native_text = ""
    native_errors = native_format_errors(native_text) if native_text else []
    v_bars = parsed["voices"].get("Vocal", [])
    i_bars = parsed["voices"].get("Ins", [])
    if not v_bars:
        # Some external files may use another voice name; take the first two.
        names = list(parsed["voices"].keys())
        if len(names) >= 2:
            v_bars, i_bars = parsed["voices"][names[0]], parsed["voices"][names[1]]

    # A trailing full-bar rest in both voices is the native stop bar, not
    # music.  Trim it before any section or metric computation so the tail
    # does not inflate bars, rest_ratio, or craft counts.
    native_stop_bar = False
    if v_bars and i_bars:
        def _full_rest(bar: dict) -> bool:
            total = bar_total_beats(bar)
            return (total > 0 and not bar_has_notes(bar)
                    and bar_rest_beats(bar) == total)
        if _full_rest(v_bars[-1]) and _full_rest(i_bars[-1]):
            v_bars = v_bars[:-1]
            i_bars = i_bars[:-1]
            native_stop_bar = True

    errors: list[str] = []
    warnings: list[str] = []
    report_present = bool(report_path and os.path.exists(report_path))
    if report_present:
        # The compiler owns this file; a native-format failure is a bug.
        errors.extend(native_errors)
    native_notes = [] if report_present else native_errors
    if not v_bars or not i_bars:
        errors.append("[voice] expected two voices (Vocal and Ins)")
    if len(v_bars) != len(i_bars):
        errors.append(
            f"[bar_count] voice bar counts differ: {len(v_bars)} vocal vs "
            f"{len(i_bars)} ins")

    total_bars = min(len(v_bars), len(i_bars))
    for idx, (bv, bi) in enumerate(zip(v_bars, i_bars)):
        if not bv.get("sum_ok", True):
            errors.append(
                f"[bar_sum] bar {idx+1}: vocal sums to {bv.get('sum')} "
                f"(needs {bv['beats']})")
        if not bi.get("sum_ok", True):
            errors.append(
                f"[bar_sum] bar {idx+1}: instrument sums to {bi.get('sum')} "
                f"(needs {bi['beats']})")

    v_notes = [ev for b in v_bars for ev in b["events"] if ev["type"] == "note"]
    i_notes = [ev for b in i_bars for ev in b["events"] if ev["type"] == "note"]
    pitches = [ev["midi"] for ev in v_notes]
    low = min(pitches) if pitches else None
    high = max(pitches) if pitches else None
    span = (high - low) if pitches else 0

    steps = leaps = reps = 0
    for a, b in zip(pitches, pitches[1:]):
        d = abs(b - a)
        if d == 0:
            reps += 1
        elif d <= 2:
            steps += 1
        else:
            leaps += 1
    moves = max(1, steps + leaps + reps)

    total_beats = sum((bar_total_beats(b) for b in v_bars), 0)
    rest_beats = sum((bar_rest_beats(b) for b in v_bars), 0)
    total_beats = float(total_beats) or 1.0
    rest_ratio = float(rest_beats) / total_beats
    # The same ratio over bars that actually carry a vocal note.  rest_ratio
    # includes whole-bar rests in instrumental sections, so it doubles as a
    # form signal; this number is the breath signal.
    sung_bars = [b for b in v_bars if bar_has_notes(b)]
    sung_beats = sum((bar_total_beats(b) for b in sung_bars), 0)
    sung_rest_beats = sum((bar_rest_beats(b) for b in sung_bars), 0)
    rest_ratio_sung = (
        float(sung_rest_beats) / float(sung_beats) if sung_beats else None)
    onset = len(v_notes) / total_beats

    bars_with_vocal = sum(1 for b in v_bars if bar_has_notes(b))
    bars_with_ins = sum(1 for b in i_bars if bar_has_notes(b))
    cr = call_response(v_bars, i_bars)
    gap_answer_ratio = cr["in_bar_gap_answer_ratio"]
    full_bar_answer_ratio = cr["full_bar_answer_ratio"]
    under_vocal = sum(1 for bv, bi in zip(v_bars, i_bars)
                      if bar_has_notes(bv) and bar_has_notes(bi))
    under_ratio = under_vocal / bars_with_vocal if bars_with_vocal else None

    # Sections by contiguous label.
    sec_bars = []
    last = object()
    for i, b in enumerate(v_bars):
        label = b.get("section") or "unlabelled"
        if label != last:
            sec_bars.append({"label": label, "start": i, "bars": []})
            last = label
        sec_bars[-1]["bars"].append(b)
    sections = []
    for sb in sec_bars:
        notes = [ev for b in sb["bars"] for ev in b["events"] if ev["type"] == "note"]
        ps = [ev["midi"] for ev in notes]
        ins = [ev for b in i_bars[sb["start"]:sb["start"] + len(sb["bars"])]
               for ev in b["events"] if ev["type"] == "note"]
        sections.append({
            "label": sb["label"],
            "start_bar": sb["start"] + 1,
            "bars": len(sb["bars"]),
            "vocal_notes": len(notes),
            "median": round(median(ps), 2) if ps else None,
            "low": min(ps) if ps else None,
            "high": max(ps) if ps else None,
            "ins_notes": len(ins),
            "bars_with_vocal": sum(1 for b in sb["bars"] if bar_has_notes(b)),
        })

    def median_for(label: str):
        vals = []
        for s in sections:
            lab = s["label"].lower()
            if not (lab == label or lab.startswith(label + "_") or lab.startswith(label + " ")):
                continue
            for b in v_bars[s["start_bar"] - 1:s["start_bar"] - 1 + s["bars"]]:
                vals.extend(ev["midi"] for ev in b["events"] if ev["type"] == "note")
        return median(vals) if vals else None

    verse_med = median_for("verse")
    chorus_med = median_for("chorus")
    lift = (chorus_med - verse_med) if verse_med is not None and chorus_med is not None else None

    def peak_for(label: str):
        vals = []
        for s in sections:
            lab = s["label"].lower()
            if not (lab == label or lab.startswith(label + "_") or lab.startswith(label + " ")):
                continue
            for b in v_bars[s["start_bar"] - 1:s["start_bar"] - 1 + s["bars"]]:
                vals.extend(ev["midi"] for ev in b["events"] if ev["type"] == "note")
        return max(vals) if vals else None

    def density_for(label: str):
        notes = beats = 0
        for s in sections:
            lab = s["label"].lower()
            if not (lab == label or lab.startswith(label + "_") or lab.startswith(label + " ")):
                continue
            for b in v_bars[s["start_bar"] - 1:s["start_bar"] - 1 + s["bars"]]:
                beats += float(b.get("beats", 0))
                notes += sum(1 for ev in b["events"] if ev["type"] == "note")
        return (notes / beats) if beats else None

    verse_peak = peak_for("verse")
    chorus_peak = peak_for("chorus")
    verse_density = density_for("verse")
    chorus_density = density_for("chorus")

    # Chord changes per bar (first chord in each bar).
    chord_seq = [b["chords"][0] for b in v_bars if b["chords"]]
    changes = sum(1 for a, b in zip(chord_seq, chord_seq[1:]) if a != b)
    chord_changes = changes / total_bars if total_bars else None
    qualities = Counter()
    for ch in chord_seq:
        m = re.match(r"^[A-G][#b]?([^/]*)", ch)
        qualities[(m.group(1) if m else ch) or "maj"] += 1

    # Rhythm variety.
    dur_counts = Counter()
    for ev in v_notes:
        dur_counts[float(ev["dur"])] += 1
    dominant_dur = (max(dur_counts.values()) / len(v_notes)) if v_notes else None

    run = longest_vocal_run(v_bars, hdr["Q"])

    # Melisma from the compiler report first, then from w:.
    melisma = None
    alignment = None
    targets = {}
    intake_targets = {}
    waivers = []
    intake_waivers = []
    target_waived = {}
    auto_breath = []
    breath_beats = None
    maqam = None
    comp_report = None
    accepted_flags = []
    if report_path and os.path.exists(report_path):
        try:
            comp_report = load_json(report_path)
        except Exception:
            comp_report = None
    if comp_report:
        melisma = comp_report.get("melisma_rate")
        alignment = comp_report.get("alignment")
        by_start = {int(s["start_bar"]): s for s in (comp_report.get("sections") or [])
                    if s.get("start_bar") is not None}
        for sec in sections:
            rs = by_start.get(sec["start_bar"])
            if rs:
                sec["id"] = rs.get("id")
                sec["same_as"] = rs.get("same_as")
        targets = (comp_report.get("meta") or {}).get("targets") or {}
        intake_targets = (comp_report.get("meta") or {}).get("intake_targets") or {}
        waivers = (comp_report.get("meta") or {}).get("waivers") or []
        intake_waivers = ((comp_report.get("meta") or {}).get("intake_waivers")
                          or [])
        target_waived = {
            str(row.get("name")): str(row.get("why") or "")
            for row in waivers
            if isinstance(row, dict)
            and str(row.get("kind") or "test") == "target"
            and row.get("name")
        }
        maqam = (comp_report.get("meta") or {}).get("maqam")
        accepted_flags = (comp_report.get("meta") or {}).get("flag_exceptions") or []
        auto_breath = comp_report.get("auto_breath") or []
        breath_beats = (comp_report.get("meta") or {}).get("breath_beats")
        if melisma is not None:
            melisma = {"rate": melisma, "notes": comp_report.get("vocal_notes"),
                       "syllables": comp_report.get("syllables"), "source": "report"}
    if melisma is None and validation and os.path.exists(validation):
        melisma = parse_w_melisma(validation)

    # Prosodic craft checks.  The compiler report supplies the lyric-line map
    # when the score came from a Blueprint; an external ABC falls back to its
    # own source-line breaks.
    craft_path = craft_thresholds_path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "assets", "craft_thresholds.json")
    craft_th = load_thresholds(craft_path)
    # The LoRA profile is an opt-in reference for the reviewer, not a default
    # target.  Without --target-profile the inspector measures the score and
    # prints no profile comparison at all.  Regenerating target_profile.json
    # updates the reference without editing this file.
    target_path = target_profile_path
    target = None
    if target_path and os.path.exists(target_path):
        try:
            target = load_json(target_path)
        except Exception:
            target = None
    if target:
        bands = target.get("bands") or {}
        if (bands.get("long_note_share_max") or {}).get("max") is not None:
            craft_th["long_note_share_max"] = bands["long_note_share_max"]["max"]
        if (bands.get("rhythm_variety_min") or {}).get("min") is not None:
            craft_th["rhythm_variety_min"] = bands["rhythm_variety_min"]["min"]
    # External ABCs have no report meta; the header tempo still drives the
    # very-short-note count.  Passed as a separate arg so the presence of a
    # report does not change any other craft decision.
    craft = analyse_craft(v_bars, sections, hdr["key"], comp_report,
                          craft_th, target, tempo=hdr.get("Q"))
    # Variety signals: flags only, never part of ok/hard_fail or the craft gate.
    variety = analyse_variety(v_bars, i_bars, sections, hdr["key"], comp_report, craft_th)
    glossary = []
    if report_present:
        glossary = glossary_tests(v_bars, i_bars, sections, hdr["key"],
                                  comp_report, targets, waivers, craft_th)
    craft["checked"] = report_present
    craft["tests"] = glossary
    craft["summary"] = summarise(glossary)
    craft["waivers_edited"] = waivers_edited(waivers, intake_waivers)
    craft["read_back"] = read_back_metrics(v_bars, i_bars, sections,
                                           comp_report, craft_th)

    def is_accepted(text: str) -> bool:
        for item in accepted_flags:
            key = str((item or {}).get("flag") or "")
            if key and key.lower() in text.lower():
                return True
        return False

    if craft.get("flags"):
        craft["flags"] = [f for f in craft["flags"] if not is_accepted(f)]
    variety["flags"] = [f for f in variety.get("flags", []) if not is_accepted(f)]

    # Pace: sung seconds per lyric line and syllables per second of the sung
    # span.  A compiled score carries the syllable count.  An external ABC can
    # carry w: lines.  Failing both, estimate syllables from the note count
    # and the target's most melismatic notes-per-syllable ratio, and estimate
    # lines from the target's average syllables per line.  Mark it "estimated" so a
    # reader knows it is a shape check, not a count of the words in front of it.
    span_seconds = sung_span_seconds(v_bars, hdr["Q"])
    total_minutes = float(total_beats) * 60.0 / max(1, hdr["Q"]) / 60.0
    syllable_count = None
    lyric_lines = None
    pace_source = None
    if comp_report:
        if comp_report.get("syllables"):
            syllable_count = int(comp_report["syllables"])
            pace_source = "report"
        lm = comp_report.get("line_map")
        if isinstance(lm, list) and lm:
            lyric_lines = len(lm)
    if syllable_count is None and melisma and melisma.get("syllables"):
        syllable_count = int(melisma["syllables"])
        pace_source = "w:"
    if syllable_count is None and target and v_notes:
        # Use the most melismatic target ratio, so a bare ABC with a few extra
        # notes per syllable is not falsely reported as too fast.
        nps = ((target.get("metrics") or {}).get("notes_per_syllable") or {}).get("max")
        if not nps:
            nps = ((target.get("metrics") or {}).get("notes_per_syllable") or {}).get("median")
        lyrics = target.get("lyrics") or {}
        if nps:
            syllable_count = max(1, round(len(v_notes) / float(nps)))
            pace_source = "estimated"
            if lyrics.get("lines") and lyrics.get("syllables"):
                per_line = float(lyrics["syllables"]) / float(lyrics["lines"])
                if per_line:
                    lyric_lines = max(1, round(syllable_count / per_line))
    pace = {
        "sung_seconds": round(span_seconds, 2),
        "total_minutes": round(total_minutes, 2),
        "syllables": syllable_count,
        "lyric_lines": lyric_lines,
        "seconds_per_line": (round(span_seconds / lyric_lines, 2)
                             if lyric_lines and span_seconds else None),
        "syllables_per_second": (round(syllable_count / span_seconds, 2)
                                 if syllable_count and span_seconds else None),
        "source": pace_source,
        "band": (target or {}).get("bands", {}).get("syllables_per_second"),
        "line_band": (target or {}).get("bands", {}).get("seconds_per_lyric_line"),
    }
    pace_flags: list[str] = []
    pace_band = pace["band"] or {}
    # syl/s uses a syllable count that is only estimated when there are no
    # lyrics, so an estimate never raises a pace flag.  The value stays in the
    # JSON and under --verbose.
    if (pace.get("source") != "estimated"
            and pace["syllables_per_second"] is not None
            and pace_band.get("min") is not None
            and not (pace_band["min"] <= pace["syllables_per_second"] <= pace_band["max"])):
        pace_flags.append(
            f"{pace['syllables_per_second']:.2f} syl/s is outside "
            f"{pace_band['min']}-{pace_band['max']}; {pace['seconds_per_line']} s/line, "
            f"{pace['total_minutes']} min"
        )
    # seconds_per_lyric_line is a hard gate only when the line count is known
    # from the compiler report or a w: line.  For a bare-ABC estimate it is
    # context: a short excerpt or an instrumental intro changes the ratio.
    line_band = pace.get("line_band") or {}
    if (pace["seconds_per_line"] is not None
            and pace.get("source") in ("report", "w:")
            and line_band.get("min") is not None
            and not (line_band["min"] <= pace["seconds_per_line"] <= line_band["max"])):
        advice = ""
        if line_band.get("min") is not None and pace["seconds_per_line"] < line_band["min"]:
            fix = pace_fix(pace["seconds_per_line"], hdr["Q"], hdr["M"],
                           line_band["min"])
            if fix:
                advice = f"; {fix}"
        pace_flags.append(
            f"{pace['seconds_per_line']} s/line is outside "
            f"{line_band['min']}-{line_band['max']} ({pace['source']} lyric lines)"
            + advice
        )

    # The owner maximum (ceiling_seconds) is the one hard clock ceiling.
    # The lyric-derived window is an informational reference only.
    duration = None
    duration_flags: list[str] = []
    if comp_report and comp_report.get("duration"):
        duration = dict(comp_report["duration"])
        actual_s = float(total_beats) * 60.0 / max(1, hdr["Q"])
        cap_s = float(duration.get("cap_seconds") or 0)
        ceiling = duration.get("ceiling_seconds")
        ref = duration.get("reference_window")
        if not isinstance(ref, dict):
            win = duration.get("window")
            if isinstance(win, dict) and win:
                ref = {
                    "min_seconds": win.get("min_s", duration.get("min_seconds")),
                    "max_seconds": win.get("max_s", duration.get("max_seconds")),
                    "role": "informational_reference",
                }
            elif (duration.get("min_seconds") is not None
                  and duration.get("max_seconds") is not None):
                ref = {
                    "min_seconds": duration.get("min_seconds"),
                    "max_seconds": duration.get("max_seconds"),
                    "role": "informational_reference",
                }
        if ref:
            ref.setdefault("role", "informational_reference")
            ref.setdefault("note", "lyric-derived reference only, not a ceiling")
        deviation = (actual_s / cap_s - 1.0) if cap_s > 0 else 0.0
        update = {
            "actual_seconds": round(actual_s, 2),
            "actual_minutes": round(actual_s / 60.0, 2),
            "deviation": round(deviation, 3),
            "ok": True,
        }
        if ref:
            update["reference_window"] = ref
        if isinstance(ceiling, int) and not isinstance(ceiling, bool):
            reason = str(duration.get("allow_long") or "").strip()
            trade = duration.get("trade")
            if (not reason and isinstance(trade, dict)
                    and trade.get("kind") == "longer_ceiling"):
                reason = str(trade.get("reason") or "").strip()
            # The clock is the serialized score length (compile file_seconds,
            # including the final stop bar), not the trimmed musical length.
            clock_s = float(duration.get("file_seconds") or actual_s)
            over = clock_s > ceiling + 1e-9
            update.update({
                "ceiling_seconds": ceiling,
                "window": False,
                "ok": (not over) or bool(reason),
            })
            if over and not reason:
                duration_flags.append(
                    f"{clock_s:.0f} s ({clock_s / 60.0:.1f} min) is above "
                    f"the owner ceiling {ceiling} s")
        duration.update(update)
    # If the file has no compiler report, a modal key still tells us the
    # intended family.  Dphr is the ABC spelling of the Kurd/Phrygian scale.
    if not maqam:
        kraw = hdr["K"].lower()
        if "phr" in kraw:
            maqam = "kurd"
        elif "hij" in kraw:
            maqam = "hijaz"
        elif "sab" in kraw:
            maqam = "saba"

    maqam_fit = None
    maqam_expected = None
    if maqam and pitches:
        key = re.sub(r"[^a-z]", "", str(maqam).lower())
        expected = MAQAM_DEGREES.get(key)
        if expected:
            tonic = hdr["key"]["tonic_pc"]
            pcs = [(p - tonic) % 12 for p in pitches]
            maqam_fit = sum(1 for pc in pcs if pc in expected) / len(pcs)
            maqam_expected = sorted(expected)

    profile = None
    if profile_path and os.path.exists(profile_path):
        try:
            profile = load_json(profile_path)
        except Exception:
            profile = None

    def band(key):
        return ((profile or {}).get("percentiles") or {}).get(key)

    def outside(value, b):
        if value is None or not b:
            return None
        if b.get("p10") is not None and value < b["p10"]:
            return "low"
        if b.get("p90") is not None and value > b["p90"]:
            return "high"
        return None

    # Honest observation rows: report-only, never thresholds or gates.
    song_dir = os.path.dirname(os.path.abspath(abc_path))
    scan_doc = {}
    scan_path = os.path.join(song_dir, "lyrics_scan.json")
    if os.path.isfile(scan_path):
        try:
            scan_doc = load_json(scan_path) or {}
        except Exception:
            scan_doc = {}
    fill_doc = {}
    fill_path = os.path.join(song_dir, "fill.json")
    if os.path.isfile(fill_path):
        try:
            fill_doc = load_json(fill_path) or {}
        except Exception:
            fill_doc = {}
    ins_cells = set()
    for rows in (fill_doc.get("fill") or {}).values():
        for row in rows or []:
            if isinstance(row, list) and len(row) > 1:
                cell = str(row[1] or "").strip()
                if cell and cell != "rest":
                    ins_cells.add(cell)
    inter_blocks = []
    for sec in sections:
        label = str(sec.get("label") or sec.get("id") or "").lower()
        if not label.startswith("interlude"):
            continue
        start = int(sec.get("start_bar") or 1) - 1
        seq = tuple(
            tuple((ev.get("type"), float(ev.get("dur") or 0))
                  for ev in (bar.get("events") or []))
            for bar in i_bars[start:start + int(sec.get("bars") or 0)])
        if seq:
            inter_blocks.append(seq)
    scan_lines = scan_doc.get("lines") if isinstance(scan_doc.get("lines"), list) else []
    line_map_for_obs = ((comp_report or {}).get("line_map")
                        if isinstance((comp_report or {}).get("line_map"), list)
                        else [])
    rep_pairs = repeated_line_similarity(v_bars, line_map_for_obs, scan_lines)
    leap_doc = leap_report(v_bars, tonic_pc=hdr["key"].get("tonic_pc"),
                           line_map=line_map_for_obs)
    obs = observation_rows(
        v_bars, i_bars, under_vocal_ratio=under_ratio,
        repeated_line_pairs=rep_pairs,
        second_voice_cells_used=len(ins_cells),
        distinct_interlude_blocks=len(set(inter_blocks)))
    note_durs = [float(ev.get("dur") or 0) for ev in v_notes]
    median_note_beats = (round(median(note_durs), 3) if note_durs else None)
    median_note_seconds = (round(median(note_durs) * 60.0 / max(1, hdr["Q"]), 3)
                           if note_durs else None)
    behavior = {
        "repeat_ratio": round(reps / moves, 3),
        "step_ratio": round(steps / moves, 3),
        "leap_ratio": round(leaps / moves, 3),
        "onsets_per_beat": round(onset, 3),
        "median_vocal_note_beats": median_note_beats,
        "median_vocal_note_seconds": median_note_seconds,
        "full_bar_vocal_rest_count": obs["full_bar_vocal_rest_count"],
        "inner_rest_beats": obs["inner_rest_beats"],
        "instrument_under_vocal_share": (round(under_ratio, 3)
                                         if under_ratio is not None else None),
        "instrument_active_share": (round(bars_with_ins / total_bars, 3)
                                    if total_bars else None),
        "distinct_bar_rhythms": obs["distinct_bar_rhythms"],
        "longest_vocal_run_seconds": run["seconds"],
        "verse_median": round(verse_med, 2) if verse_med is not None else None,
        "chorus_median": round(chorus_med, 2) if chorus_med is not None else None,
        "chorus_lift": lift,
        "verse_density": (round(verse_density, 3)
                          if verse_density is not None else None),
        "chorus_density": (round(chorus_density, 3)
                           if chorus_density is not None else None),
        "full_bar_rest_count": cr["full_bar_rest_count"],
        "full_bar_rest_answered": cr["full_bar_rest_answered"],
        "full_bar_answer_ratio": cr["full_bar_answer_ratio"],
        "in_bar_gap_count": cr["in_bar_gap_count"],
        "in_bar_gap_answered": cr["in_bar_gap_answered"],
        "in_bar_gap_answer_ratio": cr["in_bar_gap_answer_ratio"],
    }
    metrics = {
        "behavior": behavior,
        "bars": total_bars,
        "file_bars": total_bars + (1 if native_stop_bar else 0),
        "tempo": hdr["Q"],
        "meter": f"{hdr['M'][0]}/{hdr['M'][1]}",
        "key": hdr["K"].split()[0],
        "vocal_notes": len(v_notes),
        "ins_notes": len(i_notes),
        "range": {"low": low, "high": high, "span": span,
                  "low_name": midi_to_name(low) if low is not None else None,
                  "high_name": midi_to_name(high) if high is not None else None},
        "step_ratio": steps / moves,
        "leap_ratio": leaps / moves,
        "repeat_ratio": reps / moves,
        "onsets_per_beat": onset,
        "rest_ratio": rest_ratio,
        "rest_ratio_sung": rest_ratio_sung,
        "bars_with_vocal": bars_with_vocal,
        "bars_with_ins": bars_with_ins,
        "vocal_active_ratio": bars_with_vocal / total_bars if total_bars else None,
        "ins_active_ratio": bars_with_ins / total_bars if total_bars else None,
        "call_response_breakdown": cr,
        "in_bar_gap_count": cr["in_bar_gap_count"],
        "in_bar_gap_answered": cr["in_bar_gap_answered"],
        "in_bar_gap_answer_ratio": gap_answer_ratio,
        "full_bar_rest_count": cr["full_bar_rest_count"],
        "full_bar_rest_answered": cr["full_bar_rest_answered"],
        "full_bar_answer_ratio": full_bar_answer_ratio,
        "call_response_spans": cr["spans"],
        "leap_report": leap_doc,
        "observations": obs,
        "inner_rest_beats": obs["inner_rest_beats"],
        "inner_rest_share": obs["inner_rest_share"],
        "full_bar_vocal_rest_count": obs["full_bar_vocal_rest_count"],
        "distinct_bar_rhythms": obs["distinct_bar_rhythms"],
        "repeated_line_pairs": obs["repeated_line_pairs"],
        "second_voice_cells_used": obs["second_voice_cells_used"],
        "distinct_interlude_blocks": obs["distinct_interlude_blocks"],
        "under_vocal_share": obs["under_vocal_share"],
        "ins_under_vocal": under_ratio,
        "chorus_lift": lift,
        "verse_median": round(verse_med, 2) if verse_med is not None else None,
        "chorus_median": round(chorus_med, 2) if chorus_med is not None else None,
        "verse_peak": verse_peak,
        "chorus_peak": chorus_peak,
        "verse_density": round(verse_density, 3) if verse_density is not None else None,
        "chorus_density": round(chorus_density, 3) if chorus_density is not None else None,
        "chord_changes_per_bar": chord_changes,
        "chord_distinct": len(set(chord_seq)),
        "dominant_duration_share": dominant_dur,
        "longest_vocal_run": run,
        "melisma": melisma,
        "alignment": alignment,
        "maqam": maqam,
        "maqam_fit": maqam_fit,
        "maqam_expected": maqam_expected,
        "targets": targets,
        "targets_waived": [],
        "sections": sections,
        "craft": craft,
        "pace": pace,
        "pace_flags": pace_flags,
        "duration": duration,
        "duration_flags": duration_flags,
        "chord_qualities": dict(qualities.most_common(10)),
    }

    # Band notes and diagnostics.  Corpus bands are all-style and do not
    # describe the LoRA target; they are information, printed only with
    # --verbose, never listed among things to fix.
    flags = []
    band_flags = []
    diags = []
    bands = {
        "vocal_span": band("vocal_span"),
        "step_ratio": band("step_ratio"),
        "leap_ratio": band("leap_ratio"),
        "repeat_ratio": band("repeat_ratio"),
        "onsets_per_beat": band("onsets_per_beat"),
        "rest_ratio": band("rest_ratio"),
        "vocal_active_ratio": band("vocal_active_bars"),
        "ins_active_ratio": band("ins_active_bars"),
        "chorus_lift": band("chorus_lift_semitones"),
        "chord_changes_per_bar": band("chord_changes_per_bar"),
    }
    metrics["bands"] = bands
    for key, value in (
        ("vocal_span", span), ("step_ratio", metrics["step_ratio"]),
        ("leap_ratio", metrics["leap_ratio"]), ("repeat_ratio", metrics["repeat_ratio"]),
        ("onsets_per_beat", onset), ("rest_ratio", rest_ratio),
        ("vocal_active_ratio", metrics["vocal_active_ratio"]),
        ("ins_active_ratio", metrics["ins_active_ratio"]),
        ("chorus_lift", lift),
        ("chord_changes_per_bar", chord_changes),
    ):
        side = outside(value, bands.get(key))
        if side:
            word = "below" if side == "low" else "above"
            if isinstance(value, float):
                band_flags.append(f"{key} {value:.2f} is {word} the corpus p10-p90 band")
            else:
                band_flags.append(f"{key} {value} is {word} the corpus band")
    metrics["band_flags"] = band_flags

    # Reference comparison.  The LoRA profile is advisory context for the
    # reviewer, not a target list.  Nothing here can fail a build; owner
    # targets in meta.targets are handled separately below.  Corpus BAND
    # notes stay verbose-only.
    target_compare: list[dict] = []
    flag_locations: dict = {}
    if target:
        tbands = target.get("bands") or {}
        motion = motion_locations(v_bars)

        def compare(label: str, value, band: dict | None, *,
                    actionable: bool = False, where: str = "") -> None:
            if value is None or not band:
                return
            lo, hi = band.get("min"), band.get("max")
            side = None
            edge = None
            if lo is not None and value < lo:
                side, edge = "below", lo
            elif hi is not None and value > hi:
                side, edge = "above", hi
            if side is None:
                return
            value_txt, edge_txt = format_comparison(value, edge)
            target_compare.append({
                "metric": label,
                "value": round(value, 3) if isinstance(value, float) else value,
                "side": side,
                "edge": edge,
                "band": band,
                "actionable": False,
                "text": (f"{label} {value_txt} "
                         f"{'<' if side == 'below' else '>'} {edge_txt}"
                         + (f"; {where}" if where else "")),
            })

        def motion_where(key: str) -> str:
            return compact_bars(top_bars(motion["counts"].get(key, {})))

        # All rows are measurements against the n=4 reference.  They are shown
        # under --verbose and in target_compare, never on the default card and
        # never in target_deltas.
        compare("range", span, tbands.get("vocal_span_max"))
        compare("step", metrics["step_ratio"], tbands.get("step_ratio_max"),
                where=motion_where("step"))
        compare("leap", metrics["leap_ratio"], tbands.get("leap_ratio_max"),
                where=motion_where("leap"))
        compare("repeat", metrics["repeat_ratio"], tbands.get("repeat_ratio_min"),
                where=compact_bars(motion["no_repeat"]))
        compare("rest", metrics["rest_ratio"], tbands.get("rest_ratio_min"),
                where=compact_bars(motion["no_rest"]))
        compare("onsets", onset, tbands.get("onsets_per_beat_max"))
        compare("ins_active", metrics["ins_active_ratio"],
                tbands.get("ins_active_max"))
        compare("ins_under_vocal", metrics["ins_under_vocal"],
                tbands.get("ins_under_vocal_max"))
        compare("chords", metrics["chord_distinct"],
                tbands.get("chord_distinct_min"))
        whole = ((variety.get("metrics") or {})
                 .get("rhythm_variety_whole") or {})
        whole_ratio = whole.get("ratio")
        flag_locations = {
            "step": top_bars(motion["counts"].get("step", {}), 1000),
            "leap": top_bars(motion["counts"].get("leap", {}), 1000),
            "repeat": motion["no_repeat"],
            "rest": motion["no_rest"],
            "long_note": (craft.get("metrics") or {}).get("long_note_bars", []),
            "rhythm_variety": whole.get("shared_bars_all", []),
            "very_short_notes": (craft.get("metrics") or {}).get("very_short_bars", []),
        }
        where = compact_bars(whole.get("shared_bars", []))
        compare("rhythm_variety", whole_ratio, tbands.get("rhythm_variety_min"),
                where=where)
        compare("syl/s", pace.get("syllables_per_second"),
                tbands.get("syllables_per_second"))
        compare("s/line", pace.get("seconds_per_line"),
                tbands.get("seconds_per_lyric_line"))
    metrics["target_compare"] = target_compare
    metrics["flag_locations"] = flag_locations
    metrics["target_loaded"] = bool(target)
    metrics["reference_deltas"] = [
        d["text"] for d in target_compare if not is_accepted(d["text"])]
    metrics["target_deltas"] = []
    metrics["accepted_flags"] = accepted_flags
    metrics["auto_breath"] = auto_breath
    if breath_beats is not None:
        metrics["breath_beats"] = breath_beats
    if accepted_flags:
        flags.append("ACCEPTED " + ", ".join(str((x or {}).get("flag")) for x in accepted_flags))

    # Tamper evidence: a target that differs from the values intake wrote (or
    # from DEFAULT_TARGETS when intake recorded none), or was added/deleted, is
    # named.  Edited targets are still honoured below.
    edited = targets_edited(targets, intake_targets)
    metrics["targets_edited"] = edited
    for item in edited:
        old_v = "none" if item["default"] is None else item["default"]
        flags.append(f"TARGET edited: {item['key']} {old_v} -> {item['value']}")

    def record_target(key: str, msg: str, value: str | None = None,
                      goal: str | None = None) -> None:
        """An owner-declared target failure: a real, actionable delta.

        A waived target is still measured and printed.  It is not a delta and
        it does not close the strict gate.
        """
        if key in target_waived:
            detail = f"{value} vs {goal}" if value is not None else msg
            why = target_waived[key]
            flags.append(f"WAIVED {key}: {detail} — {why}")
            metrics["targets_waived"].append(
                {"key": key, "detail": detail, "why": why})
            return
        flags.append(msg)
        if not is_accepted(msg):
            metrics["target_deltas"].append(msg)

    if targets:
        if "vocal_span" in targets:
            ok = span <= targets["vocal_span"]
            metrics["targets"]["vocal_span_ok"] = ok
            if not ok:
                record_target(
                    "vocal_span",
                    f"vocal span {span} > target {targets['vocal_span']}",
                    value=f"{span} st",
                    goal=f"<= {targets['vocal_span']:g} st")
        if "max_phrase_seconds" in targets:
            ok = run["seconds"] <= targets["max_phrase_seconds"]
            metrics["targets"]["max_phrase_ok"] = ok
            if not ok:
                record_target(
                    "max_phrase_seconds",
                    f"longest vocal run {run['seconds']}s > target "
                    f"{targets['max_phrase_seconds']}s",
                    value=f"{run['seconds']}s",
                    goal=f"<= {targets['max_phrase_seconds']:g}s")
        if "dominant_duration" in targets and dominant_dur is not None:
            ok = dominant_dur <= targets["dominant_duration"]
            metrics["targets"]["dominant_duration_ok"] = ok
            if not ok:
                record_target(
                    "dominant_duration",
                    f"dominant duration share {dominant_dur:.2f} > target "
                    f"{targets['dominant_duration']}",
                    value=f"{dominant_dur:.2f}",
                    goal=f"<= {targets['dominant_duration']:g}")
        if "maqam_fit" in targets and maqam_fit is not None:
            ok = maqam_fit >= targets["maqam_fit"]
            metrics["targets"]["maqam_fit_ok"] = ok
            if not ok:
                record_target(
                    "maqam_fit",
                    f"maqam fit {maqam_fit:.2f} < target {targets['maqam_fit']}",
                    value=f"{maqam_fit:.2f}",
                    goal=f"{targets['maqam_fit']:g}")

    if span > 24:
        diags.append(f"vocal span {span} st is wide; bring the extreme into the same singer's range")
    if run["seconds"] > 12:
        diags.append(f"longest vocal run {run['seconds']}s (information)")
    if maqam_fit is not None and maqam_fit < 0.8:
        diags.append(f"maqam fit {maqam_fit:.0%} for {maqam}; expected pitch classes "
                     f"{maqam_expected} from the tonic (0-11)")

    diags = [d for d in diags if not is_accepted(d)]

    # Representability guard: durations abcjs cannot draw.  The compiler splits
    # them, so this should never fire; it protects against regressions and
    # against hand-edited ABC.
    try:
        with open(abc_path, encoding="utf-8", errors="replace") as fh:
            unrep = scan_unrepresentable(fh.read())
    except OSError:
        unrep = []
    metrics["unrepresentable"] = unrep
    seen_tokens: set = set()
    for item in unrep:
        if item["token"] not in seen_tokens:
            seen_tokens.add(item["token"])
            errors.append(
                f"[duration] DURATION unrepresentable: {item['token']}")

    # abc2midi.
    binary = find_abc2midi(abc2midi_path)
    if binary:
        midi = run_abc2midi(binary, abc_path)
        metrics["abc2midi"] = midi
        if midi.get("errors") or midi.get("warnings"):
            errors.extend(f"[abc2midi] {item}" for item in midi.get("errors", []))
            warnings.extend(midi.get("warnings", []))
    else:
        # Optional at runtime: the card says the notation was not checked, so
        # a clean score still passes. A textbook run on a host without the
        # binary must not fail for its absence.
        metrics["abc2midi"] = {"available": False}

    # abc2midi exits 0 even on errors, and a track-length warning is a real
    # voice-alignment problem. Treat both as hard failures.
    # Mechanical validity is the only gate.  Craft tests, style targets and
    # edited-waiver notices are measurements and reports; they never change
    # ok/hard_fail, even under --strict.
    hard_fail = bool(errors) or bool(warnings)

    metrics["variety"] = variety["metrics"]
    metrics["variety_flags"] = variety["flags"]
    # The ABC section marker carries the kind, not the section id, so two
    # choruses look like one long section to the parser.  When a compile report
    # is available, identify bar-for-bar copies from its section ids.
    if comp_report and comp_report.get("sections"):
        seen_sigs: dict[tuple, str] = {}
        reported_repeats: list[dict] = []
        for rs in comp_report["sections"]:
            start = int(rs.get("start_bar") or 0) - 1
            bars = v_bars[start:start + int(rs.get("bars") or 0)]
            if not bars:
                continue
            sig = tuple(tuple((e["type"], e.get("midi"), float(e["dur"]))
                              for e in b["events"]) for b in bars)
            sid = rs.get("id") or rs.get("kind")
            if sig in seen_sigs:
                reported_repeats.append({
                    "section": sid, "source": seen_sigs[sig],
                    "id": sid, "source_id": seen_sigs[sig],
                    "bars": len(bars),
                })
            else:
                seen_sigs[sig] = sid
        metrics["variety"]["verbatim_repeats"] = reported_repeats
    metrics["line_shape"] = line_shape(
        v_bars, comp_report,
        (craft.get("thresholds") or {}).get("breath_rest_min", 0.5),
        metrics["repeat_ratio"], metrics["leap_ratio"])
    line_map_review = ((comp_report or {}).get("line_map")
                       if isinstance((comp_report or {}).get("line_map"), list)
                       else [])
    review = {
        "melodic": melodic_review(v_bars, line_map_review),
        "instrument": instrument_review(i_bars),
        "air": air_review(line_map_review, hdr, total_bars),
        "final": final_line_review(v_bars, line_map_review, hdr, total_bars),
    }
    metrics["review"] = review
    metrics["review_questions"] = feel_review_questions(
        review, obs["repeated_line_pairs"], metrics.get("duration"))
    metrics["errors"] = errors
    metrics["warnings"] = warnings
    metrics["flags"] = flags
    metrics["diagnostics"] = diags
    metrics["native"] = {
        "layout": "native" if not native_errors else "other",
        "stop_bar_trimmed": native_stop_bar,
        "format_notes": native_notes,
    }
    if plan_path:
        metrics["plan"] = compare_plan(plan_path, abc_path, comp_report)
        if strict and not metrics["plan"]["ok"]:
            hard_fail = True
    metrics["ok"] = not hard_fail
    # Reviewer-only receipt: never changes ok/hard_fail and never raises.
    # It is absent from the composer's card and JSON unless --sources is used.
    if sources:
        matched = source_match_report(abc_path, source_bank)
        if matched:
            metrics["source_match"] = matched
    return metrics


def fmt_band(value: float, b: dict | None, nd: int = 0) -> str:
    if b is None:
        return f"{value:.{nd}f}" if isinstance(value, float) else str(value)
    return (f"{value:.{nd}f} (p50 {b['p50']:.{nd}f}, p90 {b['p90']:.{nd}f})"
            if isinstance(value, float) else f"{value} (p50 {b['p50']}, p90 {b['p90']})")


def _num(value, fmt="{:.2f}") -> str:
    if value is None:
        return "n/a"
    return fmt.format(value) if isinstance(value, float) else str(value)


def print_repeats(m: dict) -> None:
    """Name repeated sections by id, with the legal way to vary the copy."""
    for item in (m.get("variety") or {}).get("verbatim_repeats") or []:
        section = item.get("id") or item["section"]
        source = item.get("source_id") or item["source"]
        print(f"INFO {section} is bar-for-bar identical to {source} "
              f"({item['bars']} bars); --recompose {section} at intake gives "
              f"it its own bars and syl, then write different voc/ins rows "
              f"for them")


def print_info_counts(m: dict) -> None:
    """0.2.12 measured counts only; never flags and never a gate."""
    craft = m.get("craft") or {}
    cm = craft.get("metrics") or {}
    for key, text in (("line_ends_not_held", "line ends not held"),
                      ("section_end_not_held", "section ends not held")):
        if cm.get(key):
            print(f"INFO {text}: {cm[key]}")
    short = cm.get("very_short_notes") or 0
    if short:
        limit = (craft.get("thresholds") or {}).get(
            "very_short_note_seconds", 0.15)
        print(f"INFO very short notes (<{limit} s): {short}")


def print_line_shape(m: dict) -> None:
    """One info card: measured line shape next to the favourites' numbers."""
    shape = m.get("line_shape")
    if not shape:
        return
    fav = line_plan_ranges()
    print("LINE SHAPE (info; favourites' range)")
    rows = (
        ("starts with rest", "start_with_rest", "start_with_rest_share"),
        ("inner rest", "inner_rest", "inner_rest_share"),
        ("ends with rest", "end_with_rest", "end_with_rest_share"),
    )
    for label, key, ref_key in rows:
        value = shape.get(key)
        shown = f"{value:.0%}" if value is not None else "n/a"
        ref = fav.get(ref_key)
        if isinstance(ref, list) and len(ref) == 2:
            shown += f" (fav {ref[0]:.0%}-{ref[1]:.0%})"
        print(f"  {label:<17}{shown}")
    for label, key, ref_key in (("repeat", "repeat", "repeat_share"),
                                ("leap", "leap", "leap_share")):
        value = shape.get(key)
        shown = f"{value:.2f}" if value is not None else "n/a"
        ref = fav.get(ref_key)
        if isinstance(ref, (int, float)):
            shown += f" (fav {ref:g})"
        print(f"  {label:<17}{shown}")


def print_auto_breath(m: dict) -> None:
    """Show every bar where the compiler shortened notes to make a breath."""
    bb = m.get("breath_beats")
    if bb is not None:
        try:
            shown = f"{float(bb):g}"
        except (TypeError, ValueError):
            shown = str(bb)
        print(f"INFO breath {shown} beats (meta.breath_beats)")
    items = m.get("auto_breath") or []
    for item in items[:6]:
        required = item.get("required", item.get("beats"))
        print(f"INFO compiler shortened {item['section']} bar {item['bar']} by "
              f"{item['beats']:g} beats to fit a {required:g}-beat breath")
    if len(items) > 6:
        print(f"INFO ... {len(items) - 6} more auto-breath bars")


def range_line(m: dict) -> str | None:
    """The measured vocal range, always on the default card."""
    rng = m.get("range") or {}
    if rng.get("low") is None:
        return None
    return (f"VOCAL range {rng['low_name']}-{rng['high_name']} "
            f"({rng['span']} st)")


def duration_line(m: dict) -> str | None:
    """The duration result, always on the default card when known."""
    flags = m.get("duration_flags") or []
    if flags:
        return ("DURATION note: " + "; ".join(flags[:2]))
    duration = m.get("duration") or {}
    if duration.get("actual_seconds") is None:
        return None
    actual = duration["actual_seconds"]
    ref = duration.get("reference_window") or {}
    ref_txt = ""
    if (ref.get("min_seconds") is not None
            and ref.get("max_seconds") is not None):
        ref_txt = (f" (lyric reference window "
                   f"{ref.get('min_seconds')}-{ref.get('max_seconds')} s, "
                   "informational)")
    ceiling = duration.get("ceiling_seconds")
    if isinstance(ceiling, int) and not isinstance(ceiling, bool):
        return f"DURATION {actual} s vs owner ceiling {ceiling} s OK{ref_txt}"
    if duration.get("cap_seconds") is not None:
        return (f"DURATION {actual} s vs lyric cap "
                f"{duration.get('cap_seconds')} s OK{ref_txt}")
    return f"DURATION {actual} s OK{ref_txt}"


def write_craft(path: str, m: dict) -> None:
    craft = m.get("craft") or {}
    data = {
        "schema": "craft/1",
        "checked": bool(craft.get("checked")),
        "tests": craft.get("tests") or [],
        "summary": craft.get("summary") or {"pass": 0, "fail": 0, "waived": 0},
        "targets_edited": m.get("targets_edited") or [],
        "targets_waived": m.get("targets_waived") or [],
        "waivers_edited": craft.get("waivers_edited") or [],
        "read_back": craft.get("read_back") or {},
        "readback_edited": craft.get("readback_edited") or [],
        "abc2midi": m.get("abc2midi") or {},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def craft_card_lines(m: dict, composer: bool = False) -> list[str]:
    """The craft block that follows the notation headline."""
    craft = m.get("craft") or {}
    if not craft.get("checked"):
        return ["CRAFT not checked (no report)"]
    out = []
    for row in craft.get("tests") or []:
        label = str(row.get("test"))
        status = str(row.get("status", "")).upper()
        detail = str(row.get("detail", ""))
        if composer:
            detail = re.sub(r"\s*\(target[^)]*\)", "", detail)
        out.append(f"CRAFT {label:<13} {status:<6} {detail}")
    summary = craft.get("summary") or {}
    out.append("CRAFT "
               f"{summary.get('pass', 0)} pass / "
               f"{summary.get('below', 0)} below / "
               f"{summary.get('waived', 0)} waived")
    for item in craft.get("waivers_edited") or []:
        out.append(f"CRAFT warrant edited: {item.get('name')} "
                   f"{item.get('default')} -> {item.get('value')}")
    return out


def waived_target_lines(m: dict) -> list[str]:
    """One visible line per waived target: measured value, promise, reason."""
    return [
        f"WAIVED {row.get('key')}: {row.get('detail')} — {row.get('why')}"
        for row in m.get("targets_waived") or []
    ]


def plan_card_lines(m: dict) -> list[str]:
    """Plan comparison: one line per failure, or one OK line."""
    plan = m.get("plan")
    if not plan:
        return []
    rows = plan.get("failures") or []
    if not rows:
        return ["PLAN OK"]
    return [f"PLAN {row.get('test')} {row.get('detail')}" for row in rows]


def review_card_lines(m: dict) -> list[str]:
    """Report-only questions from the review block; never a gate."""
    questions = [str(q) for q in (m.get("review_questions") or []) if str(q).strip()]
    if not questions:
        return []
    return ["REVIEW (questions, not gates)"] + [f"  {q}" for q in questions]


def _safe_json(path: str | None, default=None):
    if not path or not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def _sha256_file(path: str) -> str | None:
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _compact_skill_version() -> str:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                        "SKILL.md")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        fm = re.match(r"---\n(.*?)\n---", text, re.S)
        front = fm.group(1) if fm else ""
        in_meta = False
        for line in front.splitlines():
            if re.match(r"^metadata:\s*$", line):
                in_meta = True
                continue
            if in_meta:
                if line and not line[0].isspace():
                    in_meta = False
                else:
                    hit = re.match(r'\s+version:\s*"?([^"\s]+)', line)
                    if hit:
                        return hit.group(1)
        hit = re.search(r'^version:\s*"?([^"\s]+)', front, re.M)
        if hit:
            return hit.group(1)
    except OSError:
        pass
    return "unknown"


STYLE_NON_NOTATABLE = ("massive choir", "microtonal", "backing vocals",
                        "choir", "symphonic metal", "electric oud",
                        "rhythm guitar")


def _style_audit(brief: dict, metrics: dict, score_syllables) -> tuple[list, str]:
    """Put each style row beside the measured behavior fields (report only)."""
    mel = metrics.get("melisma") or {}
    if isinstance(mel, dict):
        rate = mel.get("rate")
        m_notes = mel.get("notes")
        m_syl = mel.get("syllables")
    else:
        rate, m_notes, m_syl = mel, None, None
    if rate is None and score_syllables:
        vnotes = metrics.get("vocal_notes")
        if vnotes is not None:
            rate = round(float(vnotes) / float(score_syllables), 3)
            m_notes, m_syl = vnotes, score_syllables
    cr = metrics.get("call_response_breakdown") or {}
    measured = {
        "melisma_rate": rate,
        "melisma_notes": m_notes,
        "melisma_syllables": m_syl,
        "chorus_lift": metrics.get("chorus_lift"),
        "call_response": {
            "full_bar_answer_ratio": cr.get("full_bar_answer_ratio",
                                            metrics.get("full_bar_answer_ratio")),
            "in_bar_gap_answer_ratio": cr.get("in_bar_gap_answer_ratio",
                                              metrics.get("in_bar_gap_answer_ratio")),
        },
        "ins_under_vocal": metrics.get("ins_under_vocal",
                                       metrics.get("under_vocal_share")),
    }
    declared = brief.get("targets") if isinstance(brief.get("targets"), dict) else {}
    out = []
    kept = notes = 0
    for row in brief.get("style_terms") or []:
        if not isinstance(row, dict):
            continue
        names = row.get("terms") if isinstance(row.get("terms"), list) else []
        if isinstance(row.get("term"), str):
            names = list(names) + [row.get("term")]
        names = [str(n) for n in names if isinstance(n, str) and n.strip()]
        status = str(row.get("status") or "")
        target = row.get("target")
        item = {
            "terms": names,
            "status": status,
            "declared_target": target,
            "declared_value": declared.get(target) if target else None,
            "measured": json.loads(json.dumps(measured)),
        }
        if status == "kept":
            kept += 1
            low = " ".join(names).lower()
            if any(word in low for word in STYLE_NON_NOTATABLE):
                item["claim_note"] = "kept_non_notatable"
                notes += 1
        out.append(item)
    summary = (f"{len(out)} style row(s); {kept} kept; "
               f"{notes} claim note(s)")
    return out, summary


def _bar_seconds(hdr: dict) -> float:
    num, den = hdr.get("M") or (4, 4)
    beats = float(num) * 4.0 / max(1, float(den))
    return beats * 60.0 / max(1.0, float(hdr.get("Q") or 90))


def _note_midis(bar: dict) -> list[int]:
    return [int(ev["midi"]) for ev in (bar.get("events") or [])
            if ev.get("type") == "note" and ev.get("midi") is not None]


def melodic_review(v_bars: list[dict], line_map: list[dict] | None) -> dict:
    """Within-line repeat/step/leap counts and step-walk lines (report only)."""
    rows = []
    totals = {"moves": 0, "repeats": 0, "steps": 0, "leaps": 0,
              "big_leaps": 0, "max_leap": 0}
    for rec in line_map or []:
        if not isinstance(rec, dict):
            continue
        try:
            start = int(rec.get("start_bar") or 1) - 1
            end = int(rec.get("end_bar") or start + 1)
        except (TypeError, ValueError):
            continue
        midis = [m for bar in v_bars[start:end] for m in _note_midis(bar)]
        diffs = [abs(b - a) for a, b in zip(midis, midis[1:])]
        repeated = sum(1 for d in diffs if d == 0)
        steps = sum(1 for d in diffs if 0 < d <= 2)
        leaps = sum(1 for d in diffs if d > 2)
        big = sum(1 for d in diffs if d >= 5)
        max_leap = max(diffs) if diffs else 0
        row = {
            "line": rec.get("line") or rec.get("id"),
            "notes": len(midis),
            "moves": len(diffs),
            "repeats": repeated,
            "steps": steps,
            "leaps": leaps,
            "big_leaps": big,
            "max_leap": max_leap,
            "repeat_ratio": round(repeated / len(diffs), 3) if diffs else None,
            "step_ratio": round(steps / len(diffs), 3) if diffs else None,
            "leap_ratio": round(leaps / len(diffs), 3) if diffs else None,
        }
        rows.append(row)
        for key in ("moves", "repeats", "steps", "leaps", "big_leaps"):
            totals[key] += row[key]
        totals["max_leap"] = max(totals["max_leap"], row["max_leap"])
    moves = totals["moves"]
    walk = [row["line"] for row in rows
            if row["notes"] >= 5 and row["moves"] >= 4
            and row["repeats"] == 0 and row["big_leaps"] == 0
            and row["max_leap"] < 5]
    return {
        "within_line": {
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
        },
        "lines": rows,
        "step_walk_lines": walk,
        "step_walk_count": len(walk),
    }


def instrument_review(i_bars: list[dict]) -> dict:
    """Active instrument bars, distinct bar strings and repetition share."""
    active = 0
    counts: Counter = Counter()
    longest = run = 0
    for bar in i_bars:
        notes = _note_midis(bar)
        if not notes:
            run = 0
            continue
        active += 1
        run += 1
        longest = max(longest, run)
        sig = tuple((int(ev["midi"]), round(float(ev.get("dur") or 0), 6))
                    for ev in (bar.get("events") or [])
                    if ev.get("type") == "note" and ev.get("midi") is not None)
        counts[sig] += 1
    top = max(counts.values()) if counts else 0
    return {
        "active_bars": active,
        "distinct_bars": len(counts),
        "most_repeated_count": top,
        "most_repeated_share": round(top / active, 3) if active else 0.0,
        "longest_active_run": longest,
    }


def air_review(line_map: list[dict] | None, hdr: dict, total_bars: int) -> dict:
    """Full-bar gaps between consecutive sung line boxes (report only)."""
    rows = []
    for rec in line_map or []:
        if not isinstance(rec, dict):
            continue
        try:
            rows.append((int(rec.get("start_bar") or 0),
                         int(rec.get("end_bar") or 0),
                         str(rec.get("line") or rec.get("id") or "")))
        except (TypeError, ValueError):
            continue
    rows.sort()
    gaps = [max(0, b[0] - a[1] - 1) for a, b in zip(rows, rows[1:])]
    bar_s = _bar_seconds(hdr)
    return {
        "line_count": len(rows),
        "gap_count": len(gaps),
        "gaps_bars": gaps,
        "median_line_gap_bars": (round(median(gaps), 2) if gaps else None),
        "max_line_gap_bars": max(gaps) if gaps else None,
        "median_line_gap_s": (round(median(gaps) * bar_s, 2) if gaps else None),
        "total_bars": int(total_bars),
    }


def final_line_review(v_bars: list[dict], line_map: list[dict] | None,
                      hdr: dict, total_bars: int) -> dict:
    """Where the last sung line sits, its span, and whether it holds the peak."""
    rows = [rec for rec in (line_map or []) if isinstance(rec, dict)]
    if not rows:
        return {}
    last = rows[-1]
    try:
        start = int(last.get("start_bar") or 1) - 1
        end = int(last.get("end_bar") or start + 1)
    except (TypeError, ValueError):
        return {}
    bar_s = _bar_seconds(hdr)
    peak_midi, peak_bar = None, None
    for bi, bar in enumerate(v_bars):
        for midi in _note_midis(bar):
            if peak_midi is None or midi > peak_midi:
                peak_midi, peak_bar = midi, bi + 1
    last_midis = [m for bar in v_bars[start:end] for m in _note_midis(bar)]
    in_last = (peak_bar is not None and start + 1 <= peak_bar <= end)
    return {
        "line": last.get("line") or last.get("id"),
        "start_bar": start + 1,
        "end_bar": end,
        "bars": max(0, end - start),
        "seconds": round(max(0, end - start) * bar_s, 2),
        "trailing_bars_after": max(0, int(total_bars) - end),
        "global_peak_bar": peak_bar,
        "global_peak_midi": peak_midi,
        "last_line_peak_midi": max(last_midis) if last_midis else None,
        "peak_in_last_line": in_last,
    }


def feel_review_questions(review: dict, repeated_pairs: list[dict] | None,
                          duration: dict | None, style_audit: list[dict] | None = None) -> list[str]:
    """Turn the review numbers into report-only questions for the composer."""
    out: list[str] = []
    dur = duration if isinstance(duration, dict) else {}
    actual = dur.get("actual_seconds")
    if actual is None:
        actual = dur.get("file_seconds")
    ceiling = dur.get("ceiling_seconds")
    if actual is not None and ceiling:
        pct = 100.0 * float(actual) / float(ceiling)
        review.setdefault("ceiling", {})
        review["ceiling"].update({
            "actual_seconds": round(float(actual), 2),
            "ceiling_seconds": ceiling,
            "ceiling_use_pct": round(pct, 1),
        })
        if pct < 85.0:
            out.append(
                "Ceiling use is %.0f%% (%.1f s of %s s); where could more air, "
                "intro/interlude or a longer final line go?"
                % (pct, float(actual), ceiling))
    air = review.get("air") or {}
    median_gap = air.get("median_line_gap_bars")
    if median_gap is not None and median_gap < 1:
        out.append(
            "Median full-bar gap between lyric lines is %s bar(s); is there "
            "a full-bar instrumental answer between lines?" % median_gap)
    low = [p for p in (repeated_pairs or [])
           if isinstance(p, dict) and p.get("similarity") is not None
           and p["similarity"] < 0.35]
    if low:
        sample = ", ".join("%s -> %s" % tuple(p.get("lines") or ["?", "?"])
                           for p in low[:3])
        out.append(
            "Returning line similarity is low (%s); keep the hook "
            "recognizable and vary the tail or ornament?" % sample)
    mel = review.get("melodic") or {}
    if mel.get("step_walk_count"):
        sample = ", ".join(mel.get("step_walk_lines")[:4])
        out.append(
            "%d line(s) have no repeated note or leap >=5 st (e.g. %s); is "
            "that a speech-like choice or a scale walk?"
            % (mel["step_walk_count"], sample))
    inst = review.get("instrument") or {}
    if inst.get("active_bars") and inst.get("most_repeated_share", 0) >= 0.4:
        out.append(
            "%.0f%% of active instrument bars repeat one bar; does the second "
            "voice have a motif that develops and a longer feature?"
            % (100.0 * inst["most_repeated_share"]))
    fin = review.get("final") or {}
    if fin and fin.get("peak_in_last_line") is False:
        out.append(
            "The highest vocal note is at bar %s, not in the last line %s "
            "(bars %s-%s); should the final vocal line carry the climax?"
            % (fin.get("global_peak_bar"), fin.get("line"),
               fin.get("start_bar"), fin.get("end_bar")))
    if style_audit:
        dropped = [row for row in style_audit
                   if row.get("status") == "dropped"]
        if dropped:
            out.append(
                "%d style row(s) are dropped from the score; what do the "
                "render or arrangement supply for them?" % len(dropped))
    return out


def build_compact_report(m: dict, abc_path: str,
                         report_path: str | None = None) -> dict:
    """The one-page delivery report: mechanical facts, totals and reports."""
    song_dir = os.path.dirname(os.path.abspath(abc_path))
    comp = _safe_json(report_path, {}) or {}
    scan = _safe_json(os.path.join(song_dir, "lyrics_scan.json"), {}) or {}
    intake = _safe_json(os.path.join(song_dir, "intake.json"), {}) or {}
    source = _safe_json(os.path.join(song_dir, "source.json"), {}) or {}
    brief = _safe_json(os.path.join(song_dir, "brief.json"), {}) or {}

    source_sha = None
    if isinstance(source, dict):
        source_sha = source.get("sha256")
    if not source_sha:
        source_sha = _sha256_file(os.path.join(song_dir, "lyrics.txt"))

    metrics = m.get("metrics") if isinstance(m.get("metrics"), dict) else m
    craft = m.get("craft") or {}
    all_rows = craft.get("tests") or []
    tests = ("phrasing", "tessitura", "variation", "counterpoint", "climax")
    craft_rows = []
    target_rows = []
    for row in all_rows:
        name = str(row.get("test") or "")
        item = {
            "test": name,
            "status": str(row.get("status") or "below"),
            "value": row.get("value"),
            "target": row.get("target"),
            "detail": row.get("detail", ""),
        }
        if row.get("bars"):
            item["bars"] = row.get("bars")
        if row.get("why"):
            item["why"] = row.get("why")
        if name in tests:
            craft_rows.append(item)
        else:
            status = item["status"]
            if status == "pass":
                status = "met"
            target_rows.append({
                "name": name, "key": name, "target_key": name,
                "status": status, "value": item["value"],
                "target": item.get("target"),
                "detail": item.get("detail", ""),
            })

    line_map = comp.get("line_map")
    alignment = (comp.get("alignment")
                 or metrics.get("alignment") or {})
    word_table = comp.get("word_table") if isinstance(
        comp.get("word_table"), list) else []
    score_lines = (len(line_map) if isinstance(line_map, list)
                   else alignment.get("lines_total"))
    if score_lines is None:
        score_lines = len({row.get("line") for row in word_table
                           if row.get("line")})
    score_syllables = (comp.get("syllables") if comp.get("syllables")
                       is not None else alignment.get("syllables_used"))
    if score_syllables is None:
        score_syllables = len(word_table)
    scan_lines = scan.get("lines") if isinstance(scan.get("lines"), list) else []
    scan_totals = scan.get("totals") if isinstance(scan.get("totals"), dict) else {}
    scan_lines_total = scan_totals.get("lines", len(scan_lines))
    scan_syllables_total = scan_totals.get("syllables")
    if scan_syllables_total is None and scan_lines:
        scan_syllables_total = sum(
            len(row.get("syllables") or []) for row in scan_lines)

    style_audit, style_audit_summary = _style_audit(
        brief, metrics, score_syllables)
    review = json.loads(json.dumps(m.get("review") or {}))
    review_questions = feel_review_questions(
        review, (m.get("observations") or {}).get("repeated_line_pairs"),
        m.get("duration"), style_audit) if review else []
    prosody = scan.get("prosody") or intake.get("prosody") or {}
    comp_meta = comp.get("meta") if isinstance(comp.get("meta"), dict) else {}
    waivers = []
    for key in ("waivers", "intake_waivers"):
        value = comp_meta.get(key)
        if isinstance(value, list):
            waivers.extend(value)
    for row in craft.get("waivers_edited") or []:
        if row not in waivers:
            waivers.append(row)
    notes = []
    for key in ("warnings", "diagnostics", "duration_flags", "pace_flags"):
        value = m.get(key)
        if isinstance(value, list):
            notes.extend(str(item) for item in value)
    for item in comp.get("warnings") or []:
        text = str(item)
        if text not in notes:
            notes.append(text)

    try:
        import package_out
        mode = package_out.mode_of(song_dir)
        package_slots = package_out.required_archive_names(mode)
    except Exception:
        package_slots = []

    mode = brief.get("mode")
    if mode not in ("delivery", "full_review"):
        mode = "delivery"
    return {
        "schema": "report/1",
        "mode": mode,
        "skill_version": _compact_skill_version(),
        "source": {
            "file": "source.json" if source else "lyrics.txt",
            "sha256": source_sha,
            "bytes": source.get("bytes") if isinstance(source, dict) else None,
        },
        "source_sha256": source_sha,
        "ok": bool(m.get("ok")),
        "errors": list(m.get("errors") or []),
        "warnings": list(m.get("warnings") or []),
        "duration": metrics.get("duration") or m.get("duration") or {},
        "tempo": metrics.get("tempo"),
        "meter": metrics.get("meter"),
        "bars": metrics.get("bars"),
        "file_bars": metrics.get("file_bars"),
        "bar_count": metrics.get("bars"),
        "lines": {
            "score": score_lines,
            "scan": scan_lines_total,
            "matched": score_lines == scan_lines_total,
        },
        "syllables": {
            "score": score_syllables,
            "scan": scan_syllables_total,
            "matched": score_syllables == scan_syllables_total,
        },
        "line_totals": {
            "lines": score_lines,
            "scan_lines": scan_lines_total,
            "syllables": score_syllables,
            "scan_syllables": scan_syllables_total,
        },
        "word_table": word_table,
        "word_table_summary": {
            "rows": len(word_table),
            "lines": len({row.get("line") for row in word_table
                          if row.get("line")}),
            "melisma_rows": sum(1 for row in word_table
                                if int(row.get("notes") or 1) > 1),
            "texts": [row.get("text") for row in word_table[:8]],
        },
        "craft": craft_rows,
        "craft_summary": summarise(craft_rows) if craft_rows else {
            "pass": 0, "below": 0, "waived": 0},
        "targets": target_rows,
        "style_audit": style_audit,
        "style_audit_summary": style_audit_summary,
        "prosody": prosody,
        "waivers": waivers,
        "notes": notes,
        "leap_report": metrics.get("leap_report"),
        "observations": metrics.get("observations"),
        "behavior": metrics.get("behavior"),
        "call_response_breakdown": metrics.get("call_response_breakdown"),
        "review": review or None,
        "review_questions": review_questions,
        "full_bar_rest_count": metrics.get("full_bar_rest_count"),
        "full_bar_rest_answered": metrics.get("full_bar_rest_answered"),
        "full_bar_answer_ratio": metrics.get("full_bar_answer_ratio"),
        "in_bar_gap_count": metrics.get("in_bar_gap_count"),
        "in_bar_gap_answered": metrics.get("in_bar_gap_answered"),
        "in_bar_gap_answer_ratio": metrics.get("in_bar_gap_answer_ratio"),
        "package_slots": package_slots,
    }


def write_compact_report(path: str, data: dict) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def print_compact(m: dict, path: str) -> None:
    """Default card: hard gates, the lyric DURATION window and the range.

    0.2.18 removes every taste measurement from this card.  CRAFT, TARGET
    deltas, VARIETY, PACE and BAND stay in the JSON and under ``--verbose``.
    The source match is reviewer-only and needs ``--sources``.
    """
    errors = m.get("errors") or []
    warnings = m.get("warnings") or []
    target_flags = [f for f in (m.get("flags") or []) if "corpus" not in f]
    proven = [f for f in target_flags if f.startswith("TARGET edited")]
    dflags = m.get("duration_flags") or []
    am = m.get("abc2midi") or {}
    ok = bool(m.get("ok")) and not proven
    rng = range_line(m)
    dur = duration_line(m)
    if ok:
        if am.get("available"):
            midi = ("abc2midi OK" if not errors and not warnings
                    else f"abc2midi {len(errors)} errors, "
                         f"{len(warnings)} warnings")
        else:
            midi = "abc2midi not checked"
        print(f"NOTATION OK {m['bars']} bars {m['meter']} {m['key']} "
              f"{m['tempo']} BPM | {midi}")
        if not am.get("available"):
            print("NOTATION not checked (abc2midi missing)")
        if rng:
            print(rng)
        if dur:
            print(dur)
        for item in proven:
            print(item)
        for line in craft_card_lines(m, composer=True):
            print(line)
        for line in waived_target_lines(m):
            print(line)
        for line in plan_card_lines(m):
            print(line)
        for line in review_card_lines(m):
            print(line)
        return
    print(f"FILE {path}")
    if am.get("available") and (am.get("errors") or am.get("warnings")):
        print(f"abc2midi {len(am.get('errors', []))} errors, "
              f"{len(am.get('warnings', []))} warnings")
    if errors:
        print("ERRORS")
        for e in errors[:10]:
            print("  " + e)
    if warnings:
        print("WARNINGS")
        for w in warnings[:8]:
            print("  " + w)
    if dur:
        print(dur)
    if rng:
        print(rng)
    for item in proven:
        print(item)
    for line in craft_card_lines(m, composer=True):
        print(line)
    for line in waived_target_lines(m):
        print(line)
    for line in plan_card_lines(m):
        print(line)
    for line in review_card_lines(m):
        print(line)


def print_verbose(m: dict, path: str, reviewer: bool = False) -> None:
    """Technical card; ``reviewer`` adds bands, p50s and target comparison.

    The composer needs the error list, the section table and the shape
    evidence.  The corpus bands and the owner's target numbers are a second
    reader's material, so they stay behind ``--reviewer`` even in verbose.
    """
    print(f"FILE {path}")
    am = m.get("abc2midi", {})
    if am.get("available"):
        print(f"abc2midi {am.get('version','')}: {len(am.get('errors', []))} errors, "
              f"{len(am.get('warnings', []))} warnings")
    else:
        print("abc2midi: NOT FOUND")
    bars_txt = f"{m['bars']} bars"
    if m.get("file_bars") is not None and m["file_bars"] != m["bars"]:
        bars_txt += f" ({m['file_bars']} written)"
    print(f"FORM {bars_txt}  {m['meter']}  {m['key']}  {m['tempo']} BPM  "
          f"| " + " ".join(f"{s['label']} {s['bars']}" for s in m["sections"]))
    pace = m.get("pace") or {}
    if reviewer and pace.get("syllables_per_second") is not None:
        band = pace.get("band") or {}
        band_text = (f"  band {band.get('min')}-{band.get('max')}"
                     if band.get("min") is not None else "")
        print(f"PACE {pace['seconds_per_line']} s/line  "
              f"{pace['syllables_per_second']} syl/s  "
              f"{pace['total_minutes']} min  "
              f"(syllables from {pace['source']}){band_text}")
    duration = m.get("duration") or {}
    if duration.get("actual_seconds") is not None:
        ref = duration.get("reference_window") or {}
        ref_txt = ""
        if (ref.get("min_seconds") is not None
                and ref.get("max_seconds") is not None):
            ref_txt = (f"; lyric reference window "
                       f"{ref.get('min_seconds')}-{ref.get('max_seconds')} s "
                       "(informational, not a ceiling)")
        ceiling = duration.get("ceiling_seconds")
        if isinstance(ceiling, int) and not isinstance(ceiling, bool):
            print(f"DURATION {duration['actual_seconds']} s "
                  f"({duration['actual_minutes']} min) vs owner ceiling "
                  f"{ceiling} s{ref_txt}")
        else:
            print(f"DURATION {duration['actual_seconds']} s "
                  f"({duration['actual_minutes']} min) "
                  f"(cap {duration.get('cap_seconds')} s){ref_txt}")
    rng = m["range"]
    rest_sung = m.get("rest_ratio_sung")
    rest_sung_txt = f"{rest_sung:.2f}" if rest_sung is not None else "n/a"
    band_text = ""
    if reviewer and m["bands"].get("vocal_span"):
        vs = m["bands"]["vocal_span"]
        band_text = f"; p50 {vs.get('p50', '?')}, p90 {vs.get('p90', '?')}"
    print(f"VOCAL range {rng['low_name']}-{rng['high_name']} ({rng['span']} st"
          f"{band_text})  onsets {m['onsets_per_beat']:.2f}/beat  "
          f"rest {m['rest_ratio']:.2f} (all) / {rest_sung_txt} (sung)")
    if reviewer and m.get("maqam_fit") is not None:
        print(f"MAQAM {m.get('maqam')} fit {m['maqam_fit']:.0%}  "
              f"expected pc {m.get('maqam_expected')}")
    if reviewer:
        print(f"MOTION step {m['step_ratio']:.2f}  leap {m['leap_ratio']:.2f}  "
              f"repeat {m['repeat_ratio']:.2f}  dominant dur {m['dominant_duration_share']:.2f}"
              if m['dominant_duration_share'] is not None else
              f"MOTION step {m['step_ratio']:.2f}  leap {m['leap_ratio']:.2f}  repeat {m['repeat_ratio']:.2f}")
        if m.get("chorus_lift") is not None:
            cb = m["bands"].get("chorus_lift") or {}
            print(f"REGISTER verse {m.get('verse_median')}  chorus {m.get('chorus_median')}  "
                  f"lift {m['chorus_lift']:+.0f} st  "
                  f"(p50 {cb.get('p50', '?')}, p90 {cb.get('p90', '?')})")
        bd = m.get("call_response_breakdown") or {}
        print(f"INS active {m['bars_with_ins']}/{m['bars']} bars  "
              f"under-vocal {(m.get('ins_under_vocal') or 0):.2f}  "
              f"full-bar-answer {bd.get('full_bar_answer_ratio')}  "
              f"gap-answer {bd.get('in_bar_gap_answer_ratio')}")
        mel = m.get("melisma")
        if mel:
            print(f"MELISMA {mel['rate']:.2f} notes/syl ({mel.get('notes')} notes / "
                  f"{mel.get('syllables')} syl) [observation]")
        if m["sections"]:
            print("SECTIONS " + " | ".join(
                f"{s['label']} {s['bars']}b med {s['median']} ({s['vocal_notes']}n, ins {s['ins_notes']})"
                for s in m["sections"]))
        craft = m.get("craft") or {}
        cm = craft.get("metrics") or {}
        if cm:
            print(f"CRAFT long-notes {_num(cm.get('long_note_share'))}  "
                  f"register-range {_num(cm.get('verse_register_range'), '{:.0f}')}  "
                  f"line-lengths {cm.get('line_lengths')}  "
                  f"breath-misses {cm.get('breath_misses')}")
            print("CRAFT FLAGS " + "; ".join(craft["flags"][:8]) if craft.get("flags") else "CRAFT OK")
        for line in craft_card_lines(m, composer=True):
            print(line)
        var = m.get("variety") or {}
        if var:
            rv = " ".join(f"{k} {v['ratio']:.2f}" for k, v in (var.get("rhythm_variety") or {}).items())
            co = " ".join(f"{k} {v['mean']:.2f}" for k, v in (var.get("contour_overlap") or {}).items())
            cv = var.get("cadence_variety") or {}
            print(f"VARIETY rhythm {rv or 'n/a'}  contour-overlap {co or 'n/a'}  "
                  f"final degrees {cv.get('distinct', 'n/a')} distinct (top share {cv.get('top_share', 'n/a')})  "
                  f"ins {var.get('ins_variety')}  chords {var.get('chord_variety')}")
        if m.get("variety_flags"):
            print("VARIETY FLAGS " + "; ".join(m["variety_flags"][:6]))
        if m.get("reference_deltas"):
            print("REFERENCE (profile, n = 4; context only) " + "; ".join(
                m["reference_deltas"][:14]))
        if m.get("target_deltas"):
            print("TARGET (owner) " + "; ".join(m["target_deltas"][:14]))
        if m.get("band_flags"):
            print("BAND (info) " + "; ".join(m["band_flags"][:10]))
    else:
        bd = m.get("call_response_breakdown") or {}
        print(f"INS active {m['bars_with_ins']}/{m['bars']} bars  "
              f"full-bar-answer {bd.get('full_bar_answer_ratio')}  "
              f"gap-answer {bd.get('in_bar_gap_answer_ratio')}")
        if m["sections"]:
            print("SECTIONS " + " | ".join(
                f"{s['label']} {s['bars']}b ({s['vocal_notes']}n, ins {s['ins_notes']})"
                for s in m["sections"]))
    leap = m.get("leap_report") or {}
    if leap:
        print(f"LEAPS largest {leap.get('largest_leap_semitones', 0)} st  "
              f">=8 st {leap.get('leaps_ge_8_count', 0)}  "
              f"suspected octave markers {leap.get('suspected_octave_count', 0)}")
        for loc in (leap.get("locations") or [])[:6]:
            print(f"  LEAP line {loc.get('line') or '-'} bar {loc.get('bar')} "
                  f"{loc.get('from')} -> {loc.get('to')} "
                  f"({loc.get('interval')} st"
                  + (f", {loc.get('suspected_marker')}" if loc.get("suspected_marker") else "")
                  + (" , cross-line" if loc.get("cross_line") else "") + ")")
    obs = m.get("observations") or {}
    if obs:
        print("OBSERVATIONS inner-rest "
              f"{obs.get('inner_rest_beats')} beats / "
              f"{obs.get('inner_rest_share')} share  full-bar-rests "
              f"{obs.get('full_bar_vocal_rest_count')}  bar-rhythms "
              f"{obs.get('distinct_bar_rhythms')}  repeated-lines "
              f"{len(obs.get('repeated_line_pairs') or [])}  ins-cells "
              f"{obs.get('second_voice_cells_used')}  interlude-blocks "
              f"{obs.get('distinct_interlude_blocks')}  under-vocal "
              f"{obs.get('under_vocal_share')}")
    beh = m.get("behavior") or {}
    if beh:
        print("BEHAVIOR repeat {repeat_ratio} step {step_ratio} leap {leap_ratio} "
              "onsets/beat {onsets_per_beat} median-note {median_vocal_note_beats}b/"
              "{median_vocal_note_seconds}s rests {full_bar_vocal_rest_count} "
              "bar-rhythms {distinct_bar_rhythms} under-vocal "
              "{instrument_under_vocal_share} chorus-lift {chorus_lift}".format(
                  **{k: beh.get(k) for k in (
                      "repeat_ratio", "step_ratio", "leap_ratio",
                      "onsets_per_beat", "median_vocal_note_beats",
                      "median_vocal_note_seconds", "full_bar_vocal_rest_count",
                      "distinct_bar_rhythms", "instrument_under_vocal_share",
                      "chorus_lift")}))
    print(f"PHRASE longest {m['longest_vocal_run']['seconds']}s")
    if m.get("flag_locations"):
        print("LOCATIONS (full) " + " | ".join(
            f"{k}: {format_bars(v, 1000) or 'none'}"
            for k, v in m["flag_locations"].items()))
    if m["flags"]:
        print("FLAGS " + "; ".join(m["flags"][:10]))
    if m["diagnostics"]:
        print("DIAGS " + "; ".join(m["diagnostics"][:8]))
    if m["errors"]:
        print("ERRORS")
        for e in m["errors"][:10]:
            print("  " + e)
    if m["warnings"]:
        print("WARNINGS")
        for w in m["warnings"][:8]:
            print("  " + w)
    print_repeats(m)
    print_auto_breath(m)
    print_info_counts(m)
    print_line_shape(m)
    sm = m.get("source_match") or {}
    if sm.get("line"):
        print(sm["line"])


def _section_blocks(abc_path: str):
    parsed = parse_abc(abc_path)
    v_bars = parsed["voices"].get("Vocal") or []
    blocks = []
    for bar in v_bars:
        label = bar.get("section") or "unlabelled"
        if not blocks or blocks[-1][0] != label:
            blocks.append((label, []))
        blocks[-1][1].append(bar)
    return v_bars, blocks


def print_contour(abc_path: str) -> None:
    """One line per section: one L/M/H character per bar."""
    v_bars, blocks = _section_blocks(abc_path)
    pitches = [ev["midi"] for bar in v_bars for ev in bar.get("events") or []
               if ev.get("type") == "note"]
    if not pitches:
        print("CONTOUR no vocal notes")
        return
    low, high = min(pitches), max(pitches)
    span = max(1, high - low)
    for label, bars in blocks:
        chars = []
        for bar in bars:
            values = [ev["midi"] for ev in bar.get("events") or []
                      if ev.get("type") == "note"]
            if not values:
                chars.append("-")
                continue
            level = (mean(values) - low) / span
            chars.append("L" if level < 1 / 3 else "H" if level >= 2 / 3
                         else "M")
        print(f"CONTOUR {label:<12} {''.join(chars)}")


def _matrix_signature(bar: dict) -> tuple:
    notes = [ev for ev in bar.get("events") or [] if ev.get("type") == "note"]
    if not notes:
        return ("rest",)
    durations = tuple(round(float(ev.get("dur") or 0), 3) for ev in notes)
    pitches = [int(ev["midi"]) for ev in notes]
    contour = tuple("u" if b > a else "d" if b < a else "s"
                    for a, b in zip(pitches, pitches[1:]))
    return durations, contour


def print_matrix(abc_path: str, cap: int = 16) -> None:
    """A compact self-similarity block per section (reviewer only)."""
    _v_bars, blocks = _section_blocks(abc_path)
    for label, bars in blocks:
        shown = bars[:cap]
        sigs = [_matrix_signature(bar) for bar in shown]
        print(f"MATRIX {label} ({len(bars)} bars)")
        print("      " + "".join(str((i // 10) % 10) for i in range(1, len(shown) + 1)))
        print("      " + "".join(str(i % 10) for i in range(1, len(shown) + 1)))
        for i, sig in enumerate(sigs):
            row = "".join("=" if sig == other else "." for other in sigs)
            print(f"{i + 1:>4}  {row}")
        if len(bars) > cap:
            print(f"      ... {len(bars) - cap} more bars")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("abc")
    ap.add_argument("--report", default=None)
    ap.add_argument("--validation", default=None)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--abc2midi", default=None,
                    help="path to abc2midi; 'none' treats it as absent "
                         "(for tests and diagnosis)")
    ap.add_argument("--craft-thresholds", default=None,
                    help="craft_thresholds.json (default: ../assets/craft_thresholds.json)")
    ap.add_argument("--target-profile", default=None,
                    help="optional reference profile (target_profile.json); "
                         "not loaded unless passed")
    ap.add_argument("--source-bank", "--novelty-bank", dest="source_bank",
                    default=None,
                    help="corpus_fingerprints.bin (default: "
                         "../assets/corpus_fingerprints.bin)")
    ap.add_argument("--craft-out", default=None,
                    help="write the craft report to this JSON file")
    ap.add_argument("--compact-out", default=None,
                    help="write the compact delivery report to this JSON file "
                         "(default: report.json beside a song folder's report)")
    ap.add_argument("--plan", default=None,
                    help="plan.json; compare the score to its committed numbers")
    ap.add_argument("--sources", action="store_true",
                    help="reviewer view: add the neutral source match to the "
                         "card and JSON (never a gate)")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 when a declared target fails")
    ap.add_argument("--verbose", action="store_true",
                    help="print the technical card: sections and the shape "
                         "evidence")
    ap.add_argument("--reviewer", action="store_true",
                    help="reviewer view: add corpus bands, p50s and the "
                         "target comparison (implies --verbose)")
    ap.add_argument("--contour", action="store_true",
                    help="reviewer view: per-section pitch sparkline")
    ap.add_argument("--matrix", action="store_true",
                    help="reviewer view: per-section self-similarity block")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pretty", action="store_true")
    args = ap.parse_args()

    profile = args.profile or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "assets", "corpus_profile.json")
    try:
        r = build_report(args.abc, args.validation, args.report, profile,
                         args.abc2midi, strict=args.strict,
                         craft_thresholds_path=args.craft_thresholds,
                         source_bank=args.source_bank, sources=args.sources,
                         target_profile_path=args.target_profile,
                         plan_path=args.plan)
    except Exception as exc:
        print(json.dumps({"ok": False, "errors": [f"[parse] parse: {exc}"]}))
        return 2

    if args.craft_out:
        write_craft(args.craft_out, r)
    compact_path = args.compact_out
    if compact_path is None and args.report:
        folder = os.path.dirname(os.path.abspath(args.report))
        if (os.path.isfile(os.path.join(folder, "brief.json"))
                and os.path.isfile(os.path.join(folder, "intake.json"))):
            compact_path = os.path.join(folder, "report.json")
    if compact_path:
        write_compact_report(
            compact_path, build_compact_report(r, args.abc, args.report))
    if args.json:
        print(dump_json(r, None, pretty=args.pretty))
    elif args.verbose or args.reviewer:
        print_verbose(r, args.abc, reviewer=args.reviewer)
    else:
        print_compact(r, args.abc)
    if args.contour:
        print_contour(args.abc)
    if args.matrix:
        print_matrix(args.abc)
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
