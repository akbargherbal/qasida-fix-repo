#!/usr/bin/env python3
"""Advisory prosodic measurements the generic corpus bands cannot see.

The corpus has no lyrics, so it cannot tell whether a tune follows the words.
The checks here measure breath after a hemistich, long-note share, line/bayt
shape and verse register.  They are advisory: 0.2.18 keeps every number in the
JSON and under ``--verbose`` but prints none of them on the default card.

Thresholds are provisional and live in ``assets/craft_thresholds.json``; the
target bands come from ``assets/target_profile.json`` (the LoRA transcriptions,
not the corpus).
"""

from __future__ import annotations

import os
import statistics


DEFAULTS = {
    "long_note_seconds": 1.0,
    "long_note_share_max": 0.10,
    "long_note_share_max_melismatic": 0.10,
    "line_bars_allowed": [2, 4, 5],
    "bayt_bars": [8, 10],
    "breath_rest_min": 0.5,
    "phrase_break_beats": 1.5,
    "min_phrase_notes": 2,
    "verse_register_range_min": 12,
    "rhythm_variety_min": 0.28,
    "contour_overlap_max": 0.80,
    "very_short_note_seconds": 0.15,
    "phrasing": 1,
    "tessitura_chorus": 3.0,
    "tessitura_outer": 2.0,
    "variation_bars": 0.75,
    "variation_cadences": 3,
    "counterpoint_pitches": 3,
    "climax_margin": 2.0,
}


def load_thresholds(path: str | None = None) -> dict:
    out = dict(DEFAULTS)
    if path and os.path.exists(path):
        try:
            import json
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for key, value in (data.get("thresholds", data) or {}).items():
                if key in out:
                    out[key] = value
        except Exception:
            pass
    return out


def _lead_rest(events) -> float:
    total = 0.0
    for ev in events:
        if ev["type"] == "note":
            break
        total += float(ev["dur"])
    return total


def _trail_rest(events) -> float:
    total = 0.0
    for ev in reversed(events):
        if ev["type"] == "note":
            break
        total += float(ev["dur"])
    return total


def verse_phrase_medians(v_bars: list[dict], break_beats: float = 1.5,
                         min_notes: int = 2) -> list[float]:
    """Median pitch of each sung verse phrase, split at rests >= break_beats."""
    phrases: list[tuple[str, list[int]]] = []
    current: list[int] = []
    section = None
    rest = 0.0

    def flush():
        nonlocal current
        if len(current) >= min_notes:
            phrases.append((section or "", current))
        current = []

    for bar in v_bars:
        if not current:
            section = bar.get("section")
        for ev in bar["events"]:
            if ev["type"] == "note":
                if rest >= break_beats and current:
                    flush()
                rest = 0.0
                current.append(ev["midi"])
            else:
                rest += float(ev["dur"])
                if rest >= break_beats and current:
                    flush()
    flush()
    return [statistics.median(notes) for label, notes in phrases
            if label.lower().startswith("verse")]


def derive_line_map(v_bars: list[dict]) -> list[dict]:
    """Recover per-source-line stats for an ABC with no compiler report."""
    groups: dict[tuple, list[tuple[int, dict]]] = {}
    for bi, bar in enumerate(v_bars):
        groups.setdefault((bar.get("section"), bar.get("line")), []).append((bi, bar))
    out = []
    for (section, line), hits in groups.items():
        bars = [bar for _, bar in hits]
        notes = [ev for bar in bars for ev in bar["events"] if ev["type"] == "note"]
        if not notes:
            continue
        label = (section or "").lower()
        kind = next((k for k in ("verse", "chorus", "intro", "outro")
                     if label.startswith(k)), "other")
        out.append({
            "line": f"line_{line}",
            "section": section,
            "kind": kind,
            "role": None,
            "bars": len({bi for bi, _ in hits}),
            "notes": len(notes),
            "median": statistics.median(ev["midi"] for ev in notes),
            "lead_rest": _lead_rest(bars[0]["events"]),
            "end_rest": _trail_rest(bars[-1]["events"]),
        })
    out.sort(key=lambda r: r.get("start_bar", 0))
    return out


def analyse_craft(v_bars: list[dict], sections: list[dict], key_info: dict,
                  compiler_report: dict | None = None,
                  thresholds: dict | None = None,
                  target: dict | None = None,
                  tempo: float | None = None) -> dict:
    th = dict(DEFAULTS)
    if thresholds:
        th.update({k: v for k, v in thresholds.items() if k in th})
    target_metrics = (target or {}).get("metrics") or {}
    target_span_min = (target_metrics.get("vocal_span") or {}).get("min")

    flags: list[str] = []

    def flag(msg: str) -> None:
        if msg not in flags:
            flags.append(msg)

    # A beat is whatever the transcriber's tempo says: one beat is 0.5 s at
    # 120 BPM but 0.75 s at 80 BPM, so a beat count is not comparable across
    # files.  Convert every note to seconds at the score tempo first.
    tempo = float(tempo or ((compiler_report or {}).get("meta") or {}).get("tempo") or 90)
    long_limit = float(th["long_note_seconds"])

    def is_long(ev: dict) -> bool:
        return (ev["type"] == "note"
                and float(ev["dur"]) * 60.0 / tempo >= long_limit)

    note_count = sum(1 for bar in v_bars for ev in bar["events"] if ev["type"] == "note")
    long_count = sum(1 for bar in v_bars for ev in bar["events"] if is_long(ev))
    long_share = long_count / note_count if note_count else None
    long_bars = [bi + 1 for bi, bar in enumerate(v_bars)
                 if any(is_long(ev) for ev in bar["events"])]
    hold_band = str(((compiler_report or {}).get("meta") or {})
                    .get("hold_band") or "").lower()
    ceiling = float(th["long_note_share_max_melismatic"]
                    if hold_band == "melismatic"
                    else th["long_note_share_max"])
    if long_share is not None and long_share > ceiling:
        where = f"; {_compact_bars(long_bars)}" if long_bars else ""
        flag(f"{long_share:.0%} of vocal notes are held for "
             f"{long_limit:.1f} s or more; "
             f"the active ceiling is {ceiling:.0%}"
             + (" (melismatic)" if hold_band == "melismatic" else "")
             + "; keep long notes for phrase ends"
             + f"{where}")

    # A rest that fills half a 2/4 bar is a real breath even though it is only
    # one beat.  Scale the phrase break to the bar; 4/4 stays at 1.5 beats.
    bar_beats = float(v_bars[0]["beats"]) if v_bars else 4.0
    break_beats = max(0.5, min(float(th["phrase_break_beats"]), bar_beats * 0.5))
    verse_medians = verse_phrase_medians(v_bars, break_beats,
                                         int(th["min_phrase_notes"]))
    register_range = (max(verse_medians) - min(verse_medians)
                      if len(verse_medians) >= 2 else None)
    # The target's high, narrow-median verse is valid.  Only flag a verse whose
    # actual range is narrower than the target's observed minimum.  Without a
    # profile, fall back to the old phrase-median heuristic.
    verse_bars = []
    for sec in sections:
        lab = str(sec.get("label") or "").lower()
        if lab.startswith("verse"):
            start = int(sec.get("start_bar", 1)) - 1
            verse_bars.extend(v_bars[start:start + int(sec.get("bars", 0))])
    verse_pitches = [ev["midi"] for b in verse_bars for ev in b["events"]
                     if ev["type"] == "note"]
    verse_actual_range = (max(verse_pitches) - min(verse_pitches)
                          if verse_pitches else None)
    if target_span_min is not None and verse_actual_range is not None:
        if verse_actual_range < target_span_min:
            flag(f"register flat: verse range {verse_actual_range:.0f} st is below "
                 f"the target's {target_span_min:.0f} st; widen the verse")
    elif (register_range is not None
          and register_range < th["verse_register_range_min"]):
        flag(f"register flat: verse line medians span {register_range:.0f} st; "
             f"lift the ajuz 4-7 semitones")

    line_map = None
    craft_sections = sections
    if compiler_report and isinstance(compiler_report.get("line_map"), list):
        line_map = compiler_report["line_map"]
        secs = compiler_report.get("sections")
        if isinstance(secs, list) and secs:
            craft_sections = [{"id": s.get("id"),
                               "label": s.get("kind") or s.get("id"),
                               "bars": s.get("bars", 0),
                               "start_bar": s.get("start_bar")} for s in secs]
    if not line_map:
        line_map = derive_line_map(v_bars)
    lyric_lines = [r for r in line_map if r.get("notes")]

    allowed = [int(x) for x in th["line_bars_allowed"]]
    bad_lengths = sorted({int(r["bars"]) for r in lyric_lines
                          if str(r.get("kind") or "").lower() in ("verse", "chorus")
                          and int(r["bars"]) not in allowed})
    # Source-line breaks in an external ABC are a transcription artefact; they
    # do not tell us how many bars a hemistich was meant to take.  Only judge
    # them when the compiler report carries the real line map.  The measured
    # lengths stay in metrics["line_lengths"] for every score.
    if bad_lengths and compiler_report:
        flag(f"lyric line lengths {bad_lengths} bars are outside {allowed}; "
             f"a hemistich should be 2, 4 or 5 bars")

    breath_misses = 0
    role_entries = [r for r in lyric_lines if r.get("role")]
    by_section: dict[str, list[dict]] = {}
    for r in role_entries:
        by_section.setdefault(r["section"], []).append(r)
    for entries in by_section.values():
        for i, r in enumerate(entries):
            nxt = entries[i + 1] if i + 1 < len(entries) else None
            gap = max(float(r.get("end_rest") or 0),
                      float(nxt.get("lead_rest") or 0) if nxt else 0)
            if gap < float(th["breath_rest_min"]):
                breath_misses += 1
                flag(f"no breath after {r['line']} (optional; add r: only where the phrase needs air)")

    # Pair lines into bayts and check the 8-bar budget.  A bridge or a section
    # with a metric break is not an 8-bar bayt, and an external ABC's source
    # line breaks are not a reliable line map.
    if compiler_report:
        for sec in craft_sections:
            sec_id = sec.get("id") or sec.get("label")
            label = str(sec.get("label") or "").lower()
            if label.startswith(("intro", "outro", "interlude", "bridge")):
                continue
            if (sec.get("meter_changes") or sec.get("metric_break")
                    or sec.get("meter") not in (None, "", compiler_report.get("meta", {}).get("meter"))):
                continue
            entries = [r for r in lyric_lines if r.get("section") == sec_id]
            bayt_bars = th["bayt_bars"]
            bayt_bars = ([int(x) for x in bayt_bars]
                         if isinstance(bayt_bars, (list, tuple))
                         else [int(bayt_bars)])
            for i in range(0, len(entries) - 1, 2):
                total = int(entries[i]["bars"]) + int(entries[i + 1]["bars"])
                if total not in bayt_bars:
                    flag(f"bayt {i // 2 + 1} in {sec['label']} spans {total} bars; "
                         f"sadr {entries[i]['bars']} + ajuz {entries[i + 1]['bars']} "
                         f"should be {' or '.join(str(x) for x in bayt_bars)}")

    # 0.2.12: informational end-hold and very-short-note counts.  These are
    # measurements only: no threshold, no flag and no effect on ok/--strict.
    def last_note_dur(bar: dict) -> float | None:
        last = None
        for ev in bar.get("events") or []:
            if ev["type"] == "note":
                last = float(ev["dur"])
        return last

    lines_for_holds = _lines_for(v_bars, sections, compiler_report)
    line_ends_not_held = 0
    for line in lines_for_holds:
        if not line["bars"]:
            continue
        dur = last_note_dur(line["bars"][-1])
        if dur is not None and dur * 60.0 / tempo < long_limit:
            line_ends_not_held += 1
    section_end_not_held = 0
    for sec in craft_sections:
        start = int(sec.get("start_bar") or 0) - 1
        count = int(sec.get("bars") or 0)
        if start < 0 or count <= 0:
            continue
        last_bar = v_bars[start + count - 1] if start + count <= len(v_bars) else None
        if last_bar is None:
            continue
        dur = last_note_dur(last_bar)
        if dur is not None and dur * 60.0 / tempo < long_limit:
            section_end_not_held += 1
    short_limit = float(th["very_short_note_seconds"])
    very_short_bars = sorted({bi + 1 for bi, bar in enumerate(v_bars)
                              for ev in bar.get("events") or []
                              if ev["type"] == "note"
                              and float(ev["dur"]) * 60.0 / tempo < short_limit})
    very_short_notes = sum(1 for bar in v_bars
                           for ev in bar.get("events") or []
                           if ev["type"] == "note"
                           and float(ev["dur"]) * 60.0 / tempo < short_limit)

    metrics = {
        "line_ends_not_held": line_ends_not_held,
        "section_end_not_held": section_end_not_held,
        "very_short_notes": very_short_notes,
        "very_short_bars": very_short_bars,
        "long_note_share": round(long_share, 2) if long_share is not None else None,
        "long_note_bars": long_bars,
        "verse_register_range": (round(register_range, 1)
                                  if register_range is not None else None),
        "verse_actual_range": (round(verse_actual_range, 1)
                               if verse_actual_range is not None else None),
        "line_lengths": [int(r["bars"]) for r in lyric_lines
                         if str(r.get("kind") or "").lower() in ("verse", "chorus")],
        "breath_misses": breath_misses,
        "lines": len(lyric_lines),
    }
    return {"status": "provisional", "thresholds": th,
            "metrics": metrics, "flags": flags}


# ---------------------------------------------------------------------------
# Template and sameness signals (0.2.4).  Instrumentation, not a quality claim:
# these measure variety, they do not prove excellence, and they never gate a
# build.  Only rhythm_variety and contour_overlap produce flags, and the
# thresholds are provisional.
# ---------------------------------------------------------------------------

VARIETY_KINDS = ("verse", "chorus")


def _kind_of(label: str) -> str | None:
    low = (label or "").lower()
    for kind in ("verse", "chorus", "intro", "outro", "interlude", "bridge",
                 "pre-chorus"):
        if low == kind or low.startswith(kind + "_") or low.startswith(kind + " "):
            return kind
    return low or None


def _rhythm(bar: dict) -> tuple:
    """Pitch-free bar pattern: the sequence of note and rest durations."""
    return tuple((ev["type"][0], float(ev["dur"])) for ev in bar["events"])


def rhythm_variety_ratio(bars: list[dict]) -> float | None:
    """Distinct sung-bar rhythms divided by sung bars.

    A bar is "sung" when it contains a note.  The denominator is sung bars,
    not beats, so a 2/4 song and a 4/4 song with the same amount of variety
    produce comparable ratios; the pattern itself is in quarter-note beats and
    therefore still reflects the meter (a 2/4 bar has fewer slots than 4/4).
    """
    sung = [b for b in bars if any(ev["type"] == "note" for ev in b["events"])]
    if not sung:
        return None
    return round(len({_rhythm(b) for b in sung}) / len(sung), 3)


def _full(bar: dict) -> tuple:
    return tuple((ev["type"][0], float(ev["dur"]), ev.get("midi")) for ev in bar["events"])


def _contour_grams(bars: list[dict]) -> set:
    pitches = [ev["midi"] for bar in bars for ev in bar["events"] if ev["type"] == "note"]
    signs = []
    for a, b in zip(pitches, pitches[1:]):
        signs.append("u" if b > a else "d" if b < a else "s")
    return {tuple(signs[i:i + 3]) for i in range(len(signs) - 2)}


def _compact_bars(nums: list[int], cap: int = 6) -> str:
    text = ",".join(str(n) for n in nums[:cap])
    if len(nums) > cap:
        text += f",+{len(nums) - cap}"
    return f"bars={text}"


def _line_name_list(names: list[str], cap: int = 4) -> str:
    if len(names) <= cap:
        return ", ".join(names)
    return f"{names[0]}..{names[-1]} ({len(names)} lines)"


def _lines_for(v_bars: list[dict], sections: list[dict],
               compiler_report: dict | None) -> list[dict]:
    """[{name, kind, section, bars:[bar,...]}] for verse/chorus lines.

    With a compiler report the lines are the lyric lines (`verse_1.L1`).
    Without one, each verse/chorus section is cut into four-bar chunks.
    """
    lines: list[dict] = []
    lm = (compiler_report or {}).get("line_map")
    if isinstance(lm, list) and lm:
        for r in lm:
            kind = _kind_of(str(r.get("kind") or ""))
            if kind not in VARIETY_KINDS or not r.get("start_bar") or not r.get("end_bar"):
                continue
            lines.append({"name": r["line"], "kind": kind, "section": r.get("section"),
                          "start": int(r["start_bar"]) - 1,
                          "bars": v_bars[int(r["start_bar"]) - 1:int(r["end_bar"])]})
        if lines:
            return lines
    for sec in sections:
        kind = _kind_of(sec["label"])
        if kind not in VARIETY_KINDS:
            continue
        start = int(sec["start_bar"]) - 1
        count = int(sec["bars"])
        for off in range(0, count, 4):
            chunk = v_bars[start + off:start + min(count, off + 4)]
            lines.append({"name": f"{sec['label']}@bar{start + off + 1}", "kind": kind,
                          "section": sec["label"], "start": start + off, "bars": chunk})
    return lines


def analyse_variety(v_bars: list[dict], i_bars: list[dict], sections: list[dict],
                    key_info: dict, compiler_report: dict | None = None,
                    thresholds: dict | None = None) -> dict:
    th = dict(DEFAULTS)
    if thresholds:
        th.update({k: v for k, v in thresholds.items() if k in th})
    flags: list[str] = []

    lines = _lines_for(v_bars, sections, compiler_report)

    # Exact repeats (a repeated chorus) are one piece of music, counted once.
    seen_secs: set = set()
    seen_any: dict[tuple, tuple[str | None, str | None]] = {}
    verbatim_repeats: list[dict] = []
    dup_ranges: list[tuple[int, int]] = []
    rhythm_by_kind: dict[str, dict] = {}
    for sec in sections:
        kind = _kind_of(sec["label"])
        start = int(sec["start_bar"]) - 1
        bars = v_bars[start:start + int(sec["bars"])]
        full_sig = tuple(_full(b) for b in bars)
        if bars:
            if full_sig in seen_any:
                verbatim_repeats.append({
                    "section": sec["label"],
                    "source": seen_any[full_sig][0],
                    "id": sec.get("id"),
                    "source_id": seen_any[full_sig][1],
                    "bars": len(bars),
                })
            else:
                seen_any[full_sig] = (sec["label"], sec.get("id"))
        sig = (kind, full_sig)
        if kind not in VARIETY_KINDS:
            continue
        if sig in seen_secs:
            dup_ranges.append((start, start + len(bars)))
            continue
        seen_secs.add(sig)
        sung = [b for b in bars if any(ev["type"] == "note" for ev in b["events"])]
        slot = rhythm_by_kind.setdefault(kind, {"patterns": set(), "bars": 0})
        slot["bars"] += len(sung)
        slot["patterns"].update(_rhythm(b) for b in sung)
    rhythm_variety = {k: {"distinct": len(v["patterns"]), "bars": v["bars"],
                          "ratio": round(len(v["patterns"]) / v["bars"], 3)}
                      for k, v in rhythm_by_kind.items() if v["bars"]}

    # Whole-song ratio: repeated sections are counted once, like the per-kind
    # ratios above, so a copied chorus is not rewarded for adding variety.
    keep = [i for i in range(len(v_bars))
            if not any(lo <= i < hi for lo, hi in dup_ranges)]
    sung_all = [v_bars[i] for i in keep
                if any(ev["type"] == "note" for ev in v_bars[i]["events"])]
    whole_ratio = (round(len({_rhythm(b) for b in sung_all}) / len(sung_all), 3)
                   if sung_all else None)
    pattern_counts: dict[tuple, int] = {}
    for bar in sung_all:
        pat = _rhythm(bar)
        pattern_counts[pat] = pattern_counts.get(pat, 0) + 1
    shared_patterns = {p for p, count in pattern_counts.items() if count > 1}
    shared_bars = [i + 1 for i in keep
                   if any(ev["type"] == "note" for ev in v_bars[i]["events"])
                   and _rhythm(v_bars[i]) in shared_patterns]
    rhythm_whole = {"distinct": len({_rhythm(b) for b in sung_all}),
                    "bars": len(sung_all), "ratio": whole_ratio,
                    "shared_bars": shared_bars[:6],
                    "shared_bars_all": shared_bars,
                    "shared_bars_total": len(shared_bars)}

    # Lines inside a repeated section are the same music; keep the first copy.
    # Identical lines inside one section are NOT merged: that is the template.
    uniq = [ln for ln in lines
            if not any(lo <= ln["start"] < hi for lo, hi in dup_ranges)]

    for kind, info in rhythm_variety.items():
        if info["ratio"] < float(th["rhythm_variety_min"]):
            owners: dict[tuple, list[str]] = {}
            for ln in uniq:
                if ln["kind"] != kind:
                    continue
                for pat in {_rhythm(b) for b in ln["bars"]}:
                    owners.setdefault(pat, []).append(ln["name"])
            shared = []
            for names in owners.values():
                if len(names) > 1:
                    for n in names:
                        if n not in shared:
                            shared.append(n)
            order = [ln["name"] for ln in uniq if ln["name"] in shared]
            who = _line_name_list(order) if order else kind
            flags.append(f"{kind} rhythm variety {info['ratio']:.2f} < "
                         f"{th['rhythm_variety_min']}: {who} share rhythm patterns "
                         f"({info['distinct']} patterns in {info['bars']} bars; "
                         f"distinct (type, duration) bar patterns / sung bars, "
                         f"pitch ignored)")

    if (whole_ratio is not None
            and whole_ratio < float(th["rhythm_variety_min"])):
        where = f"; {_compact_bars(rhythm_whole['shared_bars'])}" \
            if rhythm_whole["shared_bars"] else ""
        flags.append(f"whole-song rhythm variety {whole_ratio:.2f} < "
                     f"{th['rhythm_variety_min']}: the song shares rhythm patterns"
                     f"{where} ({rhythm_whole['distinct']} patterns in "
                     f"{rhythm_whole['bars']} sung bars; distinct (type, duration) "
                     f"bar patterns / sung bars, pitch ignored)")

    contour_overlap: dict[str, dict] = {}
    for kind in VARIETY_KINDS:
        grams = [(ln["name"], _contour_grams(ln["bars"])) for ln in uniq if ln["kind"] == kind]
        grams = [(n, g) for n, g in grams if g]
        pairs = []
        for i in range(len(grams)):
            for j in range(i + 1, len(grams)):
                union = grams[i][1] | grams[j][1]
                pairs.append((len(grams[i][1] & grams[j][1]) / len(union),
                              grams[i][0], grams[j][0]))
        if not pairs:
            continue
        mean = sum(p[0] for p in pairs) / len(pairs)
        contour_overlap[kind] = {"mean": round(mean, 3), "lines": len(grams)}
        if mean > float(th["contour_overlap_max"]):
            involved = []
            for score, a, b in pairs:
                if score > float(th["contour_overlap_max"]):
                    for n in (a, b):
                        if n not in involved:
                            involved.append(n)
            order = [n for n, _ in grams if n in involved] or [n for n, _ in grams]
            flags.append(f"{kind} contour overlap {mean:.2f} > {th['contour_overlap_max']}: "
                         f"{_line_name_list(order)} repeat one contour")

    # Information only: no flags below this line.
    tonic = key_info["tonic_pc"]
    finals = []
    for ln in uniq:
        if ln["kind"] != "verse":
            continue
        notes = [ev for b in ln["bars"] for ev in b["events"] if ev["type"] == "note"]
        if notes:
            finals.append((notes[-1]["midi"] - tonic) % 12)
    cadence_variety = None
    if finals:
        top = max(set(finals), key=finals.count)
        cadence_variety = {"distinct": len(set(finals)), "lines": len(finals),
                           "top_degree_pc": top,
                           "top_share": round(finals.count(top) / len(finals), 3)}

    ins_by_kind: dict[str, set] = {}
    seen_ins: set = set()
    for sec in sections:
        kind = _kind_of(sec["label"])
        start = int(sec["start_bar"]) - 1
        bars = i_bars[start:start + int(sec["bars"])]
        sig = (kind, tuple(_full(b) for b in bars))
        if sig in seen_ins:
            continue
        seen_ins.add(sig)
        ins_by_kind.setdefault(kind, set()).update(_full(b) for b in bars if any(
            ev["type"] == "note" for ev in b["events"]))
    ins_variety = {k: len(v) for k, v in ins_by_kind.items() if v}

    chord_seq = [b["chords"][0] for b in v_bars if b.get("chords")]
    changes = sum(1 for a, b in zip(chord_seq, chord_seq[1:]) if a != b)
    chord_variety = {"distinct": len(set(chord_seq)),
                     "changes_per_bar": round(changes / len(v_bars), 3) if v_bars else None}

    returns = _find_returning_cells(v_bars, sections, compiler_report)

    return {
        "status": "provisional",
        "metrics": {
            "rhythm_variety": rhythm_variety,
            "rhythm_variety_whole": rhythm_whole,
            "verbatim_repeats": verbatim_repeats,
            "contour_overlap": contour_overlap,
            "cadence_variety": cadence_variety,
            "ins_variety": ins_variety,
            "chord_variety": chord_variety,
            "returns": returns,
        },
        "flags": flags,
    }


def _find_returning_cells(v_bars: list[dict], sections: list[dict],
                          compiler_report: dict | None = None) -> list[dict]:
    """
    Find returning cells: a later cell (2 sung bars) in a different section
    whose first bar has the same rhythm pattern (type, duration; pitch ignored)
    and whose second bar either:
    - keeps that rhythm except for its last event (changed tail), OR
    - repeats it with a different pitch sequence (changed pitch).

    The repeated first bar must have at least two events.
    The two cells must start at least four bars apart.
    Returns a list of dicts with section, source, bar, source_bar, tail_changed, pitch_changed.
    """
    # Build cells: each cell is two consecutive sung bars
    cells = []
    for sec in sections:
        kind = _kind_of(sec["label"])
        start = int(sec["start_bar"]) - 1
        count = int(sec["bars"] or 0)
        bars = v_bars[start:start + count]
        for bi in range(len(bars) - 1):
            b1, b2 = bars[bi], bars[bi + 1]
            if not (_bar_has_notes(b1) and _bar_has_notes(b2)):
                continue
            # First bar must have at least 2 events
            if len([e for e in b1["events"] if e["type"] == "note"]) < 2:
                continue
            cells.append({
                "section": sec.get("id") or sec.get("label"),
                "kind": kind,
                "bar": start + bi + 1,  # 1-based
                "bars": [b1, b2],
            })
    if len(cells) < 2:
        return []

    # Compare cells across sections
    returns = []
    for i, cell in enumerate(cells):
        for j in range(i + 1, len(cells)):
            other = cells[j]
            if cell["section"] == other["section"]:
                continue
            if abs(cell["bar"] - other["bar"]) < 4:
                continue
            # Compare rhythm of first bar (type, duration)
            pat1 = _pattern_tuple([cell["bars"][0]])
            pat2 = _pattern_tuple([other["bars"][0]])
            if pat1 != pat2:
                continue
            # Compare second bar: tail changed or pitch changed
            pat1_tail = _pattern_tuple([cell["bars"][1]])
            pat2_tail = _pattern_tuple([other["bars"][1]])
            pitch1 = tuple(e["midi"] for e in cell["bars"][1]["events"] if e["type"] == "note")
            pitch2 = tuple(e["midi"] for e in other["bars"][1]["events"] if e["type"] == "note")
            tail_changed = pat1_tail != pat2_tail
            pitch_changed = pitch1 != pitch2
            if tail_changed or pitch_changed:
                returns.append({
                    "section": cell.get("section"),
                    "source": other.get("section"),
                    "bar": cell["bar"],
                    "source_bar": other["bar"],
                    "tail_changed": tail_changed,
                    "pitch_changed": pitch_changed,
                })
    return returns


# ---------------------------------------------------------------------------
# 0.3.5 W3: the five ear tests and the declared style targets.
#
# These are the closed list that can block a delivery.  A test is hard by
# default; the interpreter may waive one in the brief, with a reason.  A
# declared target is hard too; it is not a taste band.
# ---------------------------------------------------------------------------

GLOSSARY_DEFAULTS = {
    "phrasing": 1,
    "tessitura_chorus": 3.0,
    "tessitura_outer": 2.0,
    "variation_bars": 0.28,
    "variation_cadences": 3,
    "counterpoint_pitches": 3,
    "climax_margin": 2.0,
}


def _notes(bar: dict) -> list[dict]:
    return [ev for ev in bar.get("events") or [] if ev["type"] == "note"]


def _bar_has_notes(bar: dict) -> bool:
    return bool(_notes(bar))


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _section_mean(v_bars: list[dict], sec: dict) -> float | None:
    start = int(sec.get("start_bar") or 1) - 1
    count = int(sec.get("bars") or 0)
    vals = [ev["midi"] for b in v_bars[start:start + count] for ev in _notes(b)]
    return _median(vals)


def _sung_sections(v_bars: list[dict], sections: list[dict],
                   minimum: int = 8) -> list[dict]:
    out = []
    for sec in sections:
        start = int(sec.get("start_bar") or 1) - 1
        count = int(sec.get("bars") or 0)
        bars = v_bars[start:start + count]
        sung = sum(1 for b in bars if _bar_has_notes(b))
        if sung >= minimum:
            out.append({**sec, "_sung": sung, "_bars": bars})
    return out


def _cadence_pairs(v_bars: list[dict], key_info: dict,
                   compiler_report: dict | None = None) -> set:
    tonic = int(key_info.get("tonic_pc") or 0)
    pairs = set()
    line_map = (compiler_report or {}).get("line_map")
    if isinstance(line_map, list) and line_map:
        for row in line_map:
            pitch = row.get("end_pitch")
            if pitch is None:
                continue
            pairs.add(((int(pitch) - tonic) % 12,
                       round(float(row.get("end_rest") or 0), 3)))
        if pairs:
            return pairs
    order: list[tuple] = []
    for bar in v_bars:
        ident = (bar.get("section"), bar.get("line"))
        if not order or order[-1][0] != ident:
            order.append((ident, []))
        order[-1][1].append(bar)
    for _ident, bars in order:
        notes = [ev for b in bars for ev in _notes(b)]
        if not notes:
            continue
        last = notes[-1]
        degree = (int(last["midi"]) - tonic) % 12
        # The end rhythm is the last sounding duration plus whether the voice
        # rests after it.  Same held note plus same rest is one cadence.
        trailing = sum(float(ev["dur"]) for b in bars[-1:]
                       for ev in (b.get("events") or [])
                       if ev["type"] == "rest")
        rest = 1 if trailing >= 1.0 else 0
        pairs.add((degree, round(float(last["dur"]), 3), rest))
    return pairs


def _instrument_run_has_phrase(i_bars: list[dict], sec: dict,
                               need: int = 3) -> bool:
    start = int(sec.get("start_bar") or 1) - 1
    count = int(sec.get("bars") or 0)
    run: list[int] = []
    for bar in i_bars[start:start + count]:
        for ev in bar.get("events") or []:
            if ev["type"] == "note":
                run.append(int(ev["midi"]))
            else:
                if len(set(run)) >= need:
                    return True
                run = []
    return len(set(run)) >= need


def _climax(v_bars: list[dict]) -> dict:
    peaks = []
    for index, bar in enumerate(v_bars):
        notes = _notes(bar)
        peaks.append(max((ev["midi"] for ev in notes), default=None))
    values = [(i + 1, p) for i, p in enumerate(peaks) if p is not None]
    if not values:
        return {"bar": None, "peak": None, "margin": None,
                "prepared": False}
    top = max(p for _bar, p in values)
    top_bars = [bar for bar, p in values if p == top]
    others = [p for _bar, p in values if p != top]
    margin = top - max(others) if others else top
    bar = top_bars[0]
    before = [p for b, p in values if bar - 2 <= b < bar]
    prepared = bool(before) and (max(before) <= top - 2 or
                                 statistics.mean(before) <= top - 2)
    return {"bar": bar, "peak": top, "margin": margin,
            "unique": len(top_bars) == 1, "prepared": prepared,
            "peak_bars": top_bars}


def _readback_sections(v_bars: list[dict], i_bars: list[dict],
                       sections: list[dict], compiler_report: dict | None):
    rows = (compiler_report or {}).get("sections")
    if isinstance(rows, list) and rows:
        out = []
        for row in rows:
            start = int(row.get("start_bar") or 1) - 1
            count = int(row.get("bars") or 0)
            out.append({"id": row.get("id") or row.get("kind"),
                        "kind": row.get("kind") or row.get("id"),
                        "bars": v_bars[start:start + count],
                        "ins": i_bars[start:start + count]})
        return out
    return [{"id": sec.get("id") or sec.get("label"),
             "kind": sec.get("kind") or sec.get("label"),
             "bars": v_bars[int(sec.get("start_bar") or 1) - 1:
                           int(sec.get("start_bar") or 1) - 1
                           + int(sec.get("bars") or 0)],
             "ins": i_bars[int(sec.get("start_bar") or 1) - 1:
                          int(sec.get("start_bar") or 1) - 1
                          + int(sec.get("bars") or 0)]}
            for sec in sections or []]


def _line_accounting(line_map: list[dict], v_bars: list[dict]) -> list[dict]:
    """Per-line syllables, sung beats, box beats and leftover beats.

    The compiler report carries the four fields.  Older reports fall back to
    the line's bar span and event durations; these numbers are a mirror only.
    """
    rows = []
    for row in line_map:
        if all(key in row for key in
               ("syllables", "sung_beats", "box_beats", "leftover_beats")):
            syllables = int(row["syllables"])
            sung = float(row["sung_beats"])
            box = float(row["box_beats"])
            leftover = float(row["leftover_beats"])
        else:
            start = row.get("start_bar")
            count = int(row.get("bars") or 0)
            bars = []
            if isinstance(start, int) and start > 0 and count > 0:
                bars = v_bars[start - 1:start - 1 + count]
            elif isinstance(start, int) and isinstance(row.get("end_bar"), int):
                if 0 < start <= row["end_bar"]:
                    bars = v_bars[start - 1:row["end_bar"]]
            box = sum(float(bar.get("beats") or 0) for bar in bars)
            sung = sum(float(ev.get("dur") or 0) for bar in bars
                       for ev in bar.get("events") or []
                       if ev.get("type") == "note")
            syllables = row.get("syllables",
                                row.get("lyric_count",
                                        row.get("notes", 0)))
            leftover = box - sung
        rows.append({
            "line": row.get("line"),
            "section": row.get("section"),
            "syllables": int(syllables),
            "sung_beats": round(sung, 4),
            "box_beats": round(box, 4),
            "leftover_beats": round(leftover, 4),
        })
    return rows


def read_back_metrics(v_bars: list[dict], i_bars: list[dict],
                      sections: list[dict], compiler_report: dict | None = None,
                      thresholds: dict | None = None) -> dict:
    """The five measured answers, before any sentence is written."""
    th = dict(DEFAULTS)
    th.update({k: v for k, v in (thresholds or {}).items() if k in th})
    secs = _readback_sections(v_bars, i_bars, sections, compiler_report)

    def notes(bars):
        return [ev for bar in bars for ev in bar.get("events") or []
                if ev.get("type") == "note"]

    def bar_notes(bar):
        return [ev for ev in bar.get("events") or [] if ev.get("type") == "note"]

    means = {}
    for sec in secs:
        vals = [ev["midi"] for ev in notes(sec["bars"])]
        means[sec["id"]] = round(statistics.mean(vals), 1) if vals else None

    verse = [means[s["id"]] for s in secs
             if str(s["kind"]).lower().startswith("verse")
             and means[s["id"]] is not None]
    chorus = [means[s["id"]] for s in secs
              if str(s["kind"]).lower().startswith("chorus")
              and means[s["id"]] is not None]
    vmean = statistics.mean(verse) if verse else None
    cmean = statistics.mean(chorus) if chorus else None
    lift = round(cmean - vmean, 1) if vmean is not None and cmean is not None else None
    known = [(s["id"], means[s["id"]]) for s in secs if means[s["id"]] is not None]
    outer = (round(known[-1][1] - known[0][1], 1)
             if len(known) >= 2 else None)

    first_vocal = next((i for i, bar in enumerate(v_bars)
                        if bar_notes(bar)), 0)
    first_rest = next((i + 1 for i, bar in enumerate(v_bars[first_vocal:],
                                                      first_vocal)
                       if not bar_notes(bar)), None)
    line_map = (compiler_report or {}).get("line_map") or []
    accounting = _line_accounting(line_map, v_bars)

    # A return is a later cell in a different section with the same head
    # rhythm and a changed tail or a different pitch sequence.
    returns = _find_returning_cells(v_bars, sections, compiler_report)

    def contour(bars):
        run, best = set(), 0
        for bar in bars:
            for ev in bar.get("events") or []:
                if ev.get("type") == "note":
                    run.add(int(ev["midi"]))
                else:
                    best = max(best, len(run))
                    run = set()
        return max(best, len(run))

    contour_sections = [s["id"] for s in secs
                        if notes(s["bars"]) and contour(s["ins"]) >= 3]
    ins_sections = [s["id"] for s in secs if notes(s["ins"])]
    ins_bars = sum(1 for bar in i_bars if bar_notes(bar))

    peaks = [(i + 1, max((ev["midi"] for ev in bar_notes(bar)), default=None))
             for i, bar in enumerate(v_bars)]
    peaks = [(bar, pitch) for bar, pitch in peaks if pitch is not None]
    peak = {"bar": None, "pitch": None, "margin": None, "unique": False}
    if peaks:
        top = max(pitch for _bar, pitch in peaks)
        top_bars = [bar for bar, pitch in peaks if pitch == top]
        others = [pitch for _bar, pitch in peaks if pitch != top]
        peak = {"bar": top_bars[0], "pitch": top, "unique": len(top_bars) == 1,
                "margin": top - max(others) if others else top}

    return {
        "stop": {"first_full_rest": first_rest,
                 "line_accounting": accounting,
                 "lines": len(accounting)},
        "height": {"means": means, "verse_mean": vmean, "chorus_mean": cmean,
                   "chorus_lift": lift, "first_to_last": outer},
        "return": {"returns": returns},
        "second_line": {"instrument_bars": ins_bars,
                        "sections_with_instrument": ins_sections,
                        "contour_sections": contour_sections},
        "peak": peak,
    }


def _rhythm_tuple(bars):
    return tuple(tuple((ev.get("type"), round(float(ev.get("dur") or 0), 3),
                        ev.get("midi"))
                       for ev in bar.get("events") or [])
                 for bar in bars)


def _pattern_tuple(bars):
    return tuple(tuple((ev.get("type"), round(float(ev.get("dur") or 0), 3))
                       for ev in bar.get("events") or [])
                 for bar in bars)


def glossary_tests(v_bars: list[dict], i_bars: list[dict],
                   sections: list[dict], key_info: dict,
                   compiler_report: dict | None = None,
                   targets: dict | None = None,
                   waivers: list | None = None,
                   thresholds: dict | None = None) -> list[dict]:
    """Return the five ear tests plus one row per declared target."""
    th = dict(GLOSSARY_DEFAULTS)
    if thresholds:
        for key in th:
            if key in thresholds:
                th[key] = thresholds[key]
    waived = {}
    for row in waivers or []:
        if isinstance(row, dict) and row.get("name"):
            waived[str(row["name"])] = str(row.get("why") or "")
    rows: list[dict] = []

    def add(test: str, passed: bool, value, target, detail: str,
            bars: list[int] | None = None) -> None:
        status = "waived" if test in waived else ("pass" if passed else "below")
        row = {"test": test, "status": status, "value": value,
               "target": target, "detail": detail}
        if bars:
            row["bars"] = bars
        if status == "waived":
            row["why"] = waived[test]
            row["detail"] = (f"{detail}; waived: {waived[test]}"
                             if waived[test] else detail)
        rows.append(row)

    # 1. Phrasing: every sung verse/chorus of 8+ bars stops for a full bar.
    eligible, misses, rests = [], [], []
    for sec in _sung_sections(v_bars, sections):
        kind = _kind_of(str(sec.get("label") or ""))
        if kind not in VARIETY_KINDS:
            continue
        eligible.append(sec)
        full = [int(sec["start_bar"]) + i for i, b in enumerate(sec["_bars"])
                if not _bar_has_notes(b)]
        if full:
            rests.extend(full)
        else:
            misses.append(str(sec.get("id") or sec.get("label")))
    add("phrasing", not misses, len(rests), int(th["phrasing"]),
        ("no full-bar vocal rest in " + ", ".join(misses)) if misses
        else (f"{len(rests)} full-bar rest(s) in "
              f"{len(eligible)} sung section(s)"),
        rests)

    # 2. Tessitura: one clear height move.  The chorus lift or the outer-section
    # move may carry it; a climb at the end alone does not.
    verse = [s for s in sections if _kind_of(str(s.get("label") or "")) == "verse"]
    chorus = [s for s in sections if _kind_of(str(s.get("label") or "")) == "chorus"]
    vmean = _median([m for m in (_section_mean(v_bars, s) for s in verse)
                     if m is not None])
    cmean = _median([m for m in (_section_mean(v_bars, s) for s in chorus)
                     if m is not None])
    lift = (cmean - vmean) if vmean is not None and cmean is not None else None
    means = [(_section_mean(v_bars, s), s) for s in sections]
    means = [(m, s) for m, s in means if m is not None]
    outer = (means[-1][0] - means[0][0]) if len(means) >= 2 else None
    ok_lift = lift is not None and lift >= float(th["tessitura_chorus"])
    ok_outer = outer is not None and abs(outer) >= float(th["tessitura_outer"])
    detail = []
    if lift is not None:
        detail.append(f"chorus {lift:+.1f} st (target +{th['tessitura_chorus']:g})")
    if outer is not None:
        detail.append(f"first to last {outer:+.1f} st "
                      f"(target {th['tessitura_outer']:g} either way)")
    if not detail:
        detail.append("no sung section to compare")
    add("tessitura", bool(ok_lift or ok_outer),
        round(lift, 1) if lift is not None else None,
        float(th["tessitura_chorus"]), "; ".join(detail))

    # 3. Variation: distinct bar patterns, distinct cadences, and a returning cell.
    variety = analyse_variety(v_bars, i_bars, sections, key_info,
                              compiler_report, thresholds)
    whole = (variety.get("metrics") or {}).get("rhythm_variety_whole") or {}
    ratio = whole.get("ratio")
    returns = (variety.get("metrics") or {}).get("returns") or []
    pairs = _cadence_pairs(v_bars, key_info, compiler_report)
    ok_ratio = ratio is not None and ratio >= float(th["variation_bars"])
    ok_cadence = len(pairs) >= int(th["variation_cadences"])
    ok_return = len(returns) > 0
    # If the song has fewer than two sung sections of 8+ bars, the return is n/a
    sung_sections_8 = [s for s in _sung_sections(v_bars, sections, minimum=8)]
    if len(sung_sections_8) < 2:
        ok_return = True  # n/a, don't fail on it
        ret_detail = "n/a"
    else:
        ret_detail = (f"{len(returns)} returning cell(s)"
                      + (f", {sum(1 for r in returns if r['tail_changed'])} "
                         "with a changed tail" if returns else ""))
    ratio_txt = (f"{float(ratio):.2f}" if ratio is not None else "n/a")
    add("variation", bool(ok_ratio and ok_cadence and ok_return), ratio,
        float(th["variation_bars"]),
        f"{ratio_txt} distinct bars (target {th['variation_bars']:g}); "
        f"{len(pairs)} cadence types (target {int(th['variation_cadences'])}); "
        f"{ret_detail}",
        whole.get("shared_bars_all") or [])

    # 4. Counterpoint: the second voice has a phrase of three distinct pitches
    # in every non-final section where it has a written line.
    eligible_ins, no_phrase = [], []
    for index, sec in enumerate(sections):
        kind = _kind_of(str(sec.get("label") or ""))
        if index == len(sections) - 1:
            continue
        start = int(sec.get("start_bar") or 1) - 1
        bars = i_bars[start:start + int(sec.get("bars") or 0)]
        if not any(_bar_has_notes(b) for b in bars):
            continue
        sung = sum(1 for b in v_bars[start:start + int(sec.get("bars") or 0)]
                   if _bar_has_notes(b))
        if sung < 8:
            continue
        eligible_ins.append(sec)
        if not _instrument_run_has_phrase(i_bars, sec,
                                          int(th["counterpoint_pitches"])):
            no_phrase.append(str(sec.get("id") or sec.get("label") or kind))
    add("counterpoint", not no_phrase,
        len(eligible_ins) - len(no_phrase), len(eligible_ins),
        ("no 3-pitch instrument phrase in " + ", ".join(no_phrase))
        if no_phrase else
        (f"{len(eligible_ins)} eligible section(s) checked; all carry a "
         "3-pitch phrase"))

    # 5. Climax: the declared peak is the highest bar and it is prepared.
    peak = _climax(v_bars)
    ok_peak = (peak["bar"] is not None and peak["unique"]
               and (peak["margin"] >= float(th["climax_margin"])
                    or peak["prepared"]))
    add("climax", bool(ok_peak), peak["bar"], float(th["climax_margin"]),
        (f"bar {peak['bar']}, {peak['peak']} MIDI, "
         f"+{peak['margin']:g} st over the next bar"
         if peak["bar"] is not None else "no vocal note"),
        [peak["bar"]] if peak["bar"] else [])

    # Declared style targets: the interpreter's promise, measured.
    declared = targets or {}
    mel = ((compiler_report or {}).get("melisma_rate"))
    under = None
    sung = [b for b in v_bars if _bar_has_notes(b)]
    if sung:
        under = sum(1 for bv, bi in zip(v_bars, i_bars)
                    if _bar_has_notes(bv) and _bar_has_notes(bi)) / len(sung)
    measured = {
        "melisma": mel,
        "chorus_lift": lift,
        "ins_under_vocal": under,
    }
    directions = {
        "melisma": "min", "chorus_lift": "min", "ins_under_vocal": "max",
    }
    from style_targets import TARGETS as _STYLE_TARGETS
    for key, target in declared.items():
        if key not in measured:
            continue
        if (_STYLE_TARGETS.get(key) or {}).get("direction") == "observation":
            continue
        value = measured[key]
        if value is None:
            passed = False
        elif directions[key] == "min":
            passed = float(value) >= float(target)
        else:
            passed = float(value) <= float(target)
        if value is None:
            detail = f"{key} not measurable"
        elif key == "melisma":
            detail = (f"{float(value):.2f} notes per syllable "
                      f"(target {target:g})")
        elif key == "chorus_lift":
            detail = f"chorus {float(value):+.1f} st (target +{target:g})"
        elif key == "call_response":
            detail = (f"{float(value):.2f} of vocal gaps answered "
                      f"(target {target:g})")
        else:
            detail = (f"{float(value):.2f} of sung bars covered "
                      f"(target <= {target:g})")
        add(key, passed, round(float(value), 3) if value is not None else None,
            target, detail)
    return rows


def summarise(rows: list[dict]) -> dict:
    return {
        "pass": sum(1 for row in rows if row["status"] == "pass"),
        "below": sum(1 for row in rows if row["status"] == "below"),
        "waived": sum(1 for row in rows if row["status"] == "waived"),
    }
