#!/usr/bin/env python3
"""Plan the FORM of a sung Arabic song before a single note is written.

The score engine builds its form from the lyric's own tags, so a lyric tagged
intro / verse / verse / verse / outro becomes a song that is sung wall to
wall.  This script is the arrangement step: it decides, from the brief and the
time limit, which lines are intro, verse and chorus, where the instrumental
blocks go, how many bars each line gets, and what tempo fits.  It then writes
everything the engine needs.

  arrange.py options --song-dir D --tempo-min 90 --tempo-max 110 --max-seconds 299
        -> D/arrangement_options.json   (computed fit table and option list;
                                         this script chooses no default)
  # the model writes D/arrangement.json from the table or edits a section map
  arrange.py apply   --song-dir D --engine ENGINE_DIR
        -> D/lyrics_working.txt (re-tagged, words untouched), lyrics_scan.json,
           budget.json, brief.json trade, form_plan.json, intake.json,
           blueprint_skeleton.json

Lines are numbered 1..N in the order they appear in lyrics.txt.  The option
list is arithmetic only; the form and tempo choice belongs in the model's
arrangement.json.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from statistics import median

CUES = {
    "intro": "single clean oud | close-mic'd, plate reverb, short decay",
    "verse": "deep baritone vocals | clean electric guitar",
    "chorus": "belted vocals, massive choir answer | distorted guitars, electric oud",
    "interlude": "electric oud run | guitar answers",
    "outro": "clean electric guitar, oud tail",
}
NAMES = {"intro": "Intro", "verse": "Verse", "chorus": "Chorus",
         "interlude": "Interlude", "outro": "Outro"}
EPIC_WORDS = (
    "epic", "symphonic", "metal", "choir", "backing vocal", "belting",
    "belted", "call and response", "electric oud", "guitar", "anthem",
    "soaring", "lift", "massive",
)


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def lyric_lines(path):
    """Sung lines of lyrics.txt in order: tag lines and blanks are not lines."""
    out = []
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if "\n---" in text:
        text = text.split("\n---", 1)[1]
    for raw in text.splitlines():
        s = raw.strip()
        if not s or (s.startswith("[") and s.endswith("]")):
            continue
        out.append(s)
    return out


def beats_per_bar(meter):
    a, b = str(meter).split("/")
    return int(a) * 4 / int(b)


def wants_epic(song_dir):
    """True when the brief asks for a lifted, layered, instrumental song."""
    brief = load_json(os.path.join(song_dir, "brief.json"), {})
    if not isinstance(brief, dict):
        return False
    targets = brief.get("targets") or {}
    if any(k in targets for k in ("chorus_lift", "call_response")):
        return True
    terms = []
    for row in brief.get("style_terms") or []:
        if not isinstance(row, dict):
            continue
        for name in (row.get("terms") or [row.get("term")]):
            if isinstance(name, str):
                terms.append(name)
        for key in ("why", "where"):
            if isinstance(row.get(key), str):
                terms.append(row[key])
    for row in brief.get("style_decisions") or []:
        if isinstance(row, dict):
            for key in ("kept", "dropped", "why"):
                if isinstance(row.get(key), str):
                    terms.append(row[key])
    text = " ".join(terms).lower()
    return any(word in text for word in EPIC_WORDS)


def total_bars(blocks):
    n = 0
    for b in blocks:
        n += int(b.get("lead_bars") or 0) + int(b.get("tail_bars") or 0)
        if b.get("lines"):
            lb = b.get("line_bars")
            if isinstance(lb, dict):
                n += sum(int(v) for v in lb.values())
            else:
                a, z = b["lines"]
                n += (int(z) - int(a) + 1) * int(lb or 3)
            ab = b.get("answer_bars")
            if isinstance(ab, dict):
                n += sum(int(v) for v in ab.values())
        else:
            n += int(b.get("bars") or 0)
    return n


def _with_answer_bars(blocks, policy):
    """Return a copy with answer_bars maps for every sung section."""
    if policy not in ("couplet", "line"):
        return blocks
    out = []
    for blk in blocks:
        item = json.loads(json.dumps(blk))
        if item.get("lines"):
            lids = list((item.get("line_bars") or {}).keys())
            answers = {}
            for idx, lid in enumerate(lids, 1):
                if policy == "line" or idx % 2 == 0 or idx == len(lids):
                    answers[lid] = 1
            if answers:
                item["answer_bars"] = answers
        out.append(item)
    return out


def _section_kind(sec_id: str, sec_name: str) -> str:
    """Map a lyric tag to a section kind without inventing a new poem shape."""
    low = f"{sec_id} {sec_name}".lower()
    if "intro" in low:
        return "intro"
    if "outro" in low or "coda" in low:
        return "outro"
    if any(word in low for word in ("chorus", "refrain", "hook")):
        return "chorus"
    if "bridge" in low:
        return "bridge"
    if any(word in low for word in ("interlude", "instrumental")):
        return "interlude"
    return "verse"


def _poem_blocks(scan_lines: list[dict]) -> list[dict]:
    """Build sung sections from the scan's own section and line map."""
    groups: list[dict] = []
    for index, line in enumerate(scan_lines, 1):
        sec_id = str(line.get("section") or "section")
        sec_name = str(line.get("section_name") or sec_id)
        if not groups or groups[-1]["id"] != sec_id:
            groups.append({
                "id": sec_id,
                "name": sec_name,
                "kind": _section_kind(sec_id, sec_name),
                "lines": [index, index],
                "cue": CUES.get(_section_kind(sec_id, sec_name), ""),
            })
        else:
            groups[-1]["lines"][1] = index
    return groups


def _with_interludes(sections: list[dict], bars: int) -> list[dict]:
    """Keep every poem section in order and add priced instrumental gaps."""
    out: list[dict] = []
    used = {str(sec.get("id")) for sec in sections}
    counter = 0

    def add_interlude() -> None:
        nonlocal counter
        counter += 1
        while f"interlude_{counter}" in used:
            counter += 1
        sid = f"interlude_{counter}"
        used.add(sid)
        name = "Interlude" if len(sections) <= 1 else f"Interlude {counter}"
        out.append({"id": sid, "name": name, "kind": "interlude",
                    "bars": int(bars), "cue": CUES["interlude"]})

    if len(sections) == 1:
        add_interlude()
    for i, sec in enumerate(sections):
        out.append(json.loads(json.dumps(sec)))
        if i < len(sections) - 1:
            add_interlude()
    return out


def _option_scan(sd):
    """Read (or compute) the scan line floors without changing the song files."""
    scan_path = os.path.join(sd, "lyrics_scan.json")
    scan = load_json(scan_path)
    if not isinstance(scan, dict) or not isinstance(scan.get("lines"), list):
        src = os.path.join(sd, "lyrics_working.txt")
        if not os.path.isfile(src):
            src = os.path.join(sd, "lyrics.txt")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "scan.json")
            rc, msg = run([sys.executable,
                           os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "intake_lyrics.py"),
                           "--scan", src, "-o", out])
            if rc:
                sys.exit("[arrange] scan failed while building options: " + msg)
            scan = load_json(out, {})
    return scan


def _blocks_with_line_bars(blocks, scan_lines, desired_by_kind, mode):
    """Return a copy of the blocks with a per-line line_bars map.

    mode ``no_trade`` keeps every line at or above its scan floor by taking
    max(desired, floor).  mode ``trade`` uses the desired count, so any line
    with floor > desired is an explicit shorter_line cut.
    """
    floors = {l["id"]: int(l.get("est_bars") or 0) for l in scan_lines}
    out = []
    for blk in blocks:
        item = json.loads(json.dumps(blk))
        if item.get("lines"):
            a, z = item["lines"]
            desired = int(desired_by_kind.get(
                item.get("kind"), desired_by_kind.get("verse", 4)))
            line_bars = {}
            for idx in range(int(a) - 1, int(z)):
                row = scan_lines[idx]
                lid = row["id"]
                floor = floors.get(lid, 0)
                line_bars[lid] = (max(desired, floor)
                                  if mode == "no_trade" else desired)
            item["line_bars"] = line_bars
            item["_syllables"] = {
                row["id"]: len(row.get("syllables") or [])
                for row in scan_lines[int(a) - 1:int(z)]
            }
            item["_floors"] = {
                row["id"]: floors.get(row["id"], 0)
                for row in scan_lines[int(a) - 1:int(z)]
            }
        out.append(item)
    return out


def _strip_internal(sections):
    clean = []
    for sec in sections:
        item = {k: v for k, v in sec.items() if not k.startswith("_")}
        clean.append(item)
    return clean


def _tempo_rows(total, beats, tempo_min, tempo_max, step, max_seconds,
                margin=1.0):
    rows = []
    for tempo in range(int(tempo_min), int(tempo_max) + 1, int(step)):
        seconds = total * beats * 60.0 / tempo
        rows.append({
            "tempo": tempo,
            "seconds": round(seconds, 1),
            "fits": seconds <= float(max_seconds) * margin + 1e-9,
            "ceiling_use_pct": round(100.0 * seconds / max(1e-9, float(max_seconds)), 1),
        })
    return rows


def _line_costs(sections, beats, syllable_map):
    costs = []
    for sec in sections:
        if not sec.get("lines"):
            continue
        for lid, bars in (sec.get("line_bars") or {}).items():
            floor = int((sec.get("_floors") or {}).get(lid, bars))
            syll = int((sec.get("_syllables") or {}).get(lid, 0) or 0)
            shorter = max(1, int(bars) - 1) if int(bars) > 1 else int(bars)
            per = (round(int(bars) * beats / syll, 2) if syll else None)
            cut_per = (round(shorter * beats / syll, 2) if syll else None)
            costs.append({
                "line": lid,
                "section": sec["id"],
                "floor_bars": floor,
                "line_bars": int(bars),
                "shorter_bars": shorter,
                "syllables": syll,
                "beats_per_syllable": per,
                "shorter_beats_per_syllable": cut_per,
            })
    return costs


def cmd_options(a):
    sd = a.song_dir
    lines = lyric_lines(os.path.join(sd, "lyrics.txt"))
    n = len(lines)
    if not n:
        sys.exit("[arrange] no sung lines in lyrics.txt")
    brief = load_json(os.path.join(sd, "brief.json"), {}) or {}
    params = brief.get("parameters") or {}
    duration = brief.get("duration") if isinstance(brief.get("duration"), dict) else {}
    meter = a.meter or params.get("meter")
    if not meter:
        sys.exit("[arrange] brief.json parameters.meter is missing; choose a "
                 "meter (for example 2/4 or 4/4) before running options")
    max_seconds = a.max_seconds
    if max_seconds is None:
        max_seconds = (duration.get("ceiling_seconds")
                       or duration.get("max_seconds") or 300)
    scan = _option_scan(sd)
    scan_lines = scan.get("lines") or []
    if len(scan_lines) != n:
        sys.exit("[arrange] scan has %d lines but lyrics has %d"
                 % (len(scan_lines), n))
    floors = {l["id"]: int(l.get("est_bars") or 0) for l in scan_lines}
    syl_total = sum(len(l.get("syllables") or []) for l in scan_lines)
    beats = beats_per_bar(meter)
    poem = _poem_blocks(scan_lines)
    forms = [("poem", poem)]
    if a.form in ("all", "poem_interludes"):
        forms.append(("poem_interludes", _with_interludes(poem, 4)))
    if a.form in ("all", "poem_breath"):
        forms.append(("poem_breath", json.loads(json.dumps(poem))))
    if a.form == "poem_interludes":
        forms = [("poem_interludes", _with_interludes(poem, 4))]
    if a.form == "poem_breath":
        forms = [("poem_breath", json.loads(json.dumps(poem)))]
    air_policy = getattr(a, "air_policy", "none") or "none"
    if air_policy not in ("none", "couplet", "line"):
        sys.exit("[arrange] --air-policy must be none, couplet or line")
    if air_policy != "none":
        forms = [(f"{name}_air_{air_policy}", blocks)
                 for name, blocks in forms]
    options = []
    seen = set()
    for form_name, base_blocks in forms:
        if not base_blocks:
            continue
        combos = [
            ("floor", "no_trade", {"verse": 4, "chorus": 4, "intro": 4,
                                   "outro": 4, "bridge": 4}),
            ("four", "trade", {"verse": 4, "chorus": 4, "intro": 4,
                                "outro": 4, "bridge": 4}),
            ("three", "trade", {"verse": 3, "chorus": 3, "intro": 3,
                                  "outro": 3, "bridge": 3}),
        ]
        for design, mode, desired in combos:
            sections = _blocks_with_line_bars(base_blocks, scan_lines,
                                              desired, mode)
            if air_policy != "none":
                sections = _with_answer_bars(sections, air_policy)
            breath_count = 0
            if form_name.startswith("poem_breath"):
                for sec in sections:
                    if (sec.get("lines")
                            and sec.get("kind") in ("verse", "chorus")):
                        sung = sum(int(v) for v in
                                   (sec.get("line_bars") or {}).values())
                        if sung >= 8:
                            sec["tail_bars"] = int(sec.get("tail_bars") or 0) + 1
                            breath_count += 1
            if mode == "trade":
                cut = any(
                    bars < int((sec.get("_floors") or {}).get(lid, bars))
                    for sec in sections if sec.get("lines")
                    for lid, bars in (sec.get("line_bars") or {}).items())
                if not cut:
                    continue
            key = json.dumps(_strip_internal(sections), sort_keys=True)
            if key in seen:
                continue
            bars = total_bars(sections)
            tempo_rows = _tempo_rows(bars, beats, a.tempo_min, a.tempo_max,
                                     a.step, max_seconds, a.margin)
            fitting = [r for r in tempo_rows if r["fits"]]
            if not fitting:
                continue
            seen.add(key)
            slowest = fitting[0]
            sung_bars = sum(
                sum(int(v) for v in (sec.get("line_bars") or {}).values())
                for sec in sections if sec.get("lines"))
            answer_values = [
                int(v) for sec in sections if sec.get("lines")
                for v in (sec.get("answer_bars") or {}).values()]
            answer_bar_count = sum(answer_values)
            instrument_bars = bars - sung_bars
            bar_seconds = beats * 60.0 / max(1, int(slowest["tempo"]))
            answer_gap_median_s = (round(median(answer_values) * bar_seconds, 2)
                                   if answer_values else 0.0)
            line_costs = _line_costs(sections, beats, {})
            if mode == "trade":
                cut_lines = [row for row in line_costs
                             if row["line_bars"] < row["floor_bars"]]
                trade_cost = (round(sung_bars * beats / max(1, syl_total), 2)
                              if syl_total else None)
                ready = {
                    "kind": "shorter_line",
                    "line_bars": {
                        lid: int(bars2)
                        for sec in sections if sec.get("lines")
                        for lid, bars2 in (sec.get("line_bars") or {}).items()
                    },
                    "cost": {"beats_per_syllable": trade_cost},
                    "line_costs": cut_lines,
                }
                shorter = {
                    "required": True,
                    "lines": cut_lines,
                    "sung_bars": sung_bars,
                    "scan_floor_bars": sum(floors.get(l["id"], 0)
                                           for l in scan_lines),
                    "cost": {"beats_per_syllable": trade_cost},
                    "trade": ready,
                }
            else:
                price_rows = []
                for row in line_costs:
                    floor = int(row["floor_bars"])
                    if floor <= 1:
                        continue
                    shorter_bars = floor - 1
                    syll = int(row.get("syllables") or 0)
                    price_rows.append({
                        "line": row["line"],
                        "section": row["section"],
                        "floor_bars": floor,
                        "shorter_bars": shorter_bars,
                        "syllables": syll,
                        "beats_per_syllable": (
                            round(shorter_bars * beats / syll, 2)
                            if syll else None),
                    })
                shorter = {"required": False, "line_costs": price_rows}
            options.append({
                "form": form_name,
                "design": design,
                "mode": mode,
                "requires_trade": mode == "trade",
                "total_bars": bars,
                "sung_bars": sung_bars,
                "answer_bars": answer_bar_count,
                "instrumental_bars": instrument_bars,
                "breath_bars": breath_count,
                "air_policy": air_policy,
                "answer_gap_median_s": answer_gap_median_s,
                "slowest_fit_bpm": int(slowest["tempo"]),
                "tempo_max_bpm": int(a.tempo_max),
                "seconds_at_slowest": round(float(slowest["seconds"]), 1),
                "ceiling_use_pct": slowest.get("ceiling_use_pct"),
                "tempo_table": tempo_rows,
                "sections": _strip_internal(sections),
                "line_floors": {
                    lid: int((sec.get("_floors") or {}).get(lid, 0))
                    for sec in sections if sec.get("lines")
                    for lid in (sec.get("line_bars") or {})
                },
                "shorter_line": shorter,
            })
    if not options:
        sys.exit("[arrange] nothing fits %s s at %s-%s BPM; widen the range, "
                 "raise the ceiling, or price shorter lines"
                 % (max_seconds, a.tempo_min, a.tempo_max))
    no_trade_fit = any(not o["requires_trade"] for o in options)
    spec = {
        "schema": "arrangement_options/1",
        "meter": meter,
        "tempo_min": int(a.tempo_min), "tempo_max": int(a.tempo_max),
        "step": int(a.step), "max_seconds": int(max_seconds),
        "margin": float(a.margin),
        "lines": n,
        "line_floors": floors,
        "poem_sections": [
            {"id": sec["id"], "name": sec["name"], "kind": sec["kind"],
             "lines": sec["lines"]} for sec in poem],
        "options": options,
        "note": "Computed fit table only; no choice is made here. Sections "
                "come from the poem's own tags and line map. Write "
                "arrangement.json with per-line line_bars maps (and optional "
                "answer_bars maps of full-bar instrumental answers after "
                "chosen lines) inside each sung section, meter, tempo, "
                "tempo_min, tempo_max, step and max_seconds. A line below its "
                "scan floor needs a recorded shorter_line trade naming the "
                "line and its cost.",
    }
    out = os.path.join(sd, "arrangement_options.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)
    print("[arrange] %d lines; %d fitting option(s) written to %s (no default "
          "choice; no-trade fit: %s)" % (n, len(options), out,
                                         "yes" if no_trade_fit else "no"))
    for opt in options:
        print("  %-22s %-5s %-9s tempo>=%d bars=%d sung=%d ans=%d inst=%d "
              "breaths=%d %.0fs use=%s%% trade=%s"
              % (opt["form"], opt["design"], opt["mode"],
                 opt["slowest_fit_bpm"], opt["total_bars"], opt["sung_bars"],
                 opt.get("answer_bars", 0), opt["instrumental_bars"],
                 opt.get("breath_bars", 0), opt["seconds_at_slowest"],
                 opt.get("ceiling_use_pct", "?"),
                 "yes" if opt["requires_trade"] else "no"))


def _record_tempo(brief, tempo, tempo_min, tempo_max, limit):
    """Keep the brief's assumption list honest after arrange changes tempo."""
    assumed = brief.get("assumed")
    if not isinstance(assumed, list):
        assumed = []
    assumptions = brief.get("assumptions")
    if not isinstance(assumptions, list):
        assumptions = []
    assumptions = [x for x in assumptions
                   if not (isinstance(x, dict) and x.get("field") == "tempo")]
    why = ("slowest tempo in the owner's %s-%s BPM range at which the arranged "
           "form fits under %s s" % (tempo_min, tempo_max, limit))
    assumptions.append({"field": "tempo", "value": int(tempo), "why": why})
    assumed = sorted(set(assumed) | {"tempo"})
    brief["assumed"] = assumed
    brief["assumptions"] = assumptions


def cmd_apply(a):
    sd, eng = a.song_dir, a.engine
    if not os.path.isfile(os.path.join(eng, "scripts", "check_lyrics.py")):
        sys.exit("[arrange] --engine must be the skill folder containing "
                 "scripts/check_lyrics.py (or . when already there); got %r"
                 % eng)
    spec = load_json(os.path.join(sd, "arrangement.json"))
    if not isinstance(spec, dict) or not spec.get("sections"):
        sys.exit("[arrange] missing or empty arrangement.json; write your "
                 "choice from arrangement_options.json, then rerun apply")
    for field in ("meter", "tempo", "tempo_min", "tempo_max",
                  "max_seconds"):
        if spec.get(field) is None:
            sys.exit("[arrange] arrangement.json is missing %r; copy the "
                     "bounds and meter from arrangement_options.json" % field)
    try:
        tempo = int(spec["tempo"])
        tempo_min = int(spec["tempo_min"])
        tempo_max = int(spec["tempo_max"])
        limit = int(spec["max_seconds"])
    except (TypeError, ValueError):
        sys.exit("[arrange] tempo, tempo_min, tempo_max and max_seconds must "
                 "be integers")
    if tempo_min > tempo_max or not (tempo_min <= tempo <= tempo_max):
        sys.exit("[arrange] tempo %s is outside the arrangement's own range "
                 "%s-%s BPM; choose a tempo inside the option table"
                 % (tempo, tempo_min, tempo_max))
    lines = lyric_lines(os.path.join(sd, "lyrics.txt"))
    blocks = spec["sections"]
    if not isinstance(blocks, list):
        sys.exit("[arrange] arrangement.json sections must be a list")
    if len(lines) == 0:
        sys.exit("[arrange] no sung lines in lyrics.txt")
    pre_seen = {}
    expected_line_bars = {}
    for i, b in enumerate(blocks):
        if not isinstance(b, dict):
            sys.exit("[arrange] section %d must be an object" % (i + 1))
        for field in ("id", "name", "kind"):
            if not str(b.get(field) or "").strip():
                sys.exit("[arrange] section %d is missing %r" % (i + 1, field))
        if "lines" in b:
            if not (isinstance(b["lines"], list) and len(b["lines"]) == 2):
                sys.exit("[arrange] section %r lines must be [first, last]"
                         % b["id"])
            lb = b.get("line_bars")
            if isinstance(lb, (int, float)) and not isinstance(lb, bool):
                sys.exit("[arrange] section %r line_bars must be an object "
                         "mapping each line id to its bar count, not one "
                         "integer per section" % b["id"])
            if not isinstance(lb, dict):
                sys.exit("[arrange] section %r is missing 'line_bars'; write "
                         "a map keyed by line id" % b["id"])
            a0, z0 = int(b["lines"][0]), int(b["lines"][1])
            count = z0 - a0 + 1
            want = {f"{b['id']}.L{k}": None for k in range(1, count + 1)}
            if set(lb) != set(want):
                missing = sorted(set(want) - set(lb))
                unknown = sorted(set(lb) - set(want))
                sys.exit("[arrange] section %r line_bars must name every "
                         "line in the section once; missing=%s unknown=%s"
                         % (b["id"], missing or "-", unknown or "-"))
            for lid, bars in lb.items():
                if (not isinstance(bars, int) or isinstance(bars, bool)
                        or bars <= 0):
                    sys.exit("[arrange] section %r line_bars[%s] must be a "
                             "positive integer" % (b["id"], lid))
                if lid in pre_seen:
                    sys.exit("[arrange] line id %r appears twice in line_bars"
                             % lid)
                pre_seen[lid] = int(bars)
            expected_line_bars.update({k: int(v) for k, v in lb.items()})
            ab = b.get("answer_bars")
            if ab is not None:
                if not isinstance(ab, dict):
                    sys.exit("[arrange] section %r answer_bars must be an "
                             "object mapping a line id to a positive integer"
                             % b["id"])
                unknown = sorted(set(ab) - set(want))
                if unknown:
                    sys.exit("[arrange] section %r answer_bars names unknown "
                             "line(s): %s" % (b["id"], ", ".join(unknown)))
                for lid, count in ab.items():
                    if (not isinstance(count, int) or isinstance(count, bool)
                            or count <= 0):
                        sys.exit("[arrange] section %r answer_bars[%s] must "
                                 "be a positive integer" % (b["id"], lid))
        elif b.get("bars") is None:
            sys.exit("[arrange] section %r is missing 'bars'" % b["id"])
        if b.get("cue") is None:
            sys.exit("[arrange] section %r is missing 'cue'" % b["id"])
    used = []
    for b in blocks:
        if b.get("lines"):
            used += list(range(int(b["lines"][0]), int(b["lines"][1]) + 1))
    if used != list(range(1, len(lines) + 1)):
        sys.exit("[arrange] the sections must use every lyric line once, in "
                 "order; got %s of %d" % (used[:6], len(lines)))
    # Preserve the previous generated versions before overwriting them.
    history_dir = os.path.join(sd, "16_work", "history", "before_arrange")
    os.makedirs(history_dir, exist_ok=True)
    for name in ("lyrics_working.txt", "lyrics_scan.json", "form_plan.json",
                 "budget.json", "intake.json", "blueprint_skeleton.json",
                 "brief.json"):
        src = os.path.join(sd, name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(history_dir, name))
    # 1. Re-tag the working copy: words, order and punctuation stay as saved.
    out = []
    for b in blocks:
        tag = b["name"] + (" | " + b["cue"] if b["cue"] else "")
        out.append("[%s]" % tag)
        if b.get("lines"):
            out += lines[int(b["lines"][0]) - 1:int(b["lines"][1])]
        out.append("")
    with open(os.path.join(sd, "lyrics_working.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    rc, msg = run([sys.executable, f"{eng}/scripts/check_lyrics.py", sd])
    print(msg.strip())
    if rc:
        sys.exit(rc)
    rc, msg = run([sys.executable, f"{eng}/scripts/intake_lyrics.py", "--scan",
                   f"{sd}/lyrics_working.txt", "-o", f"{sd}/lyrics_scan.json"])
    if rc:
        sys.exit(msg)
    scan = load_json(os.path.join(sd, "lyrics_scan.json"))
    ids = [l["id"] for l in scan["lines"]]
    bylines = {l["id"]: l for l in scan["lines"]}
    meter = str(spec["meter"])
    beats = beats_per_bar(meter)
    # 2. Per-line bars from the explicit maps; never clip silently.
    line_bars, answer_bars, k, sections, syl_total, sung_bars = {}, {}, 0, [], 0, 0
    answer_bar_total = 0
    for b in blocks:
        if b.get("lines"):
            n = int(b["lines"][1]) - int(b["lines"][0]) + 1
            mine = ids[k:k + n]
            k += n
            if not all(i.startswith(b["id"] + ".") for i in mine):
                sys.exit("[arrange] section %s does not match scan ids %s; "
                         "rename the section" % (b["id"], mine[:2]))
            lb_map = b["line_bars"]
            if set(lb_map) != set(mine):
                sys.exit("[arrange] section %r line_bars must name the "
                         "scanned line ids exactly: %s"
                         % (b["id"], sorted(mine)))
            ab_map = b.get("answer_bars") or {}
            for i in mine:
                lb = int(lb_map[i])
                line_bars[i] = lb
                syl_total += len(bylines[i]["syllables"])
                sung_bars += lb
                if i in ab_map:
                    answer_bars[i] = int(ab_map[i])
            vocal = sum(line_bars[i] for i in mine)
            answers_here = sum(int(ab_map[i]) for i in mine if i in ab_map)
            answer_bar_total += answers_here
            e = {"id": b["id"], "name": b["name"], "kind": b["kind"],
                 "source": b["id"],
                 "line_bars": {i: line_bars[i] for i in mine},
                 "bars": vocal + answers_here + int(b.get("lead_bars") or 0)
                 + int(b.get("tail_bars") or 0),
                 "vocal_bars": vocal}
            if answers_here:
                e["answer_bars"] = {i: int(ab_map[i]) for i in mine
                                    if i in ab_map}
            if b.get("lead_bars"):
                e["instrumental_before"] = int(b["lead_bars"])
            if b.get("tail_bars"):
                e["instrumental_after"] = int(b["tail_bars"])
        else:
            e = {"id": b["id"], "name": b["name"], "kind": b["kind"],
                 "source": b["id"], "bars": int(b["bars"])}
        sections.append(e)
    if k != len(ids):
        sys.exit("[arrange] %d scan lines but sections use %d" % (len(ids), k))
    bars = sum(s["bars"] for s in sections)
    secs = bars * beats * 60 / tempo
    if secs > limit + 1e-9:
        sys.exit("[arrange] %d bars = %.0f s at %d BPM, over the %s s limit"
                 % (bars, secs, tempo, limit))
    cut = {i: v for i, v in line_bars.items()
           if v < int(bylines[i]["est_bars"])}
    trade_spec = spec.get("trade")
    cost = (round(sung_bars * beats / max(1, syl_total), 2)
            if syl_total else None)
    if cut:
        if not (isinstance(trade_spec, dict)
                and trade_spec.get("kind") == "shorter_line"
                and str(trade_spec.get("reason") or "").strip()):
            sys.exit("[arrange] shorter line(s) %s are below the scan floor; "
                     "add \"trade\": {\"kind\": \"shorter_line\", "
                     "\"reason\": \"...\", \"line_bars\": {...}, "
                     "\"cost\": {\"beats_per_syllable\": ...}} to "
                     "arrangement.json or raise line_bars"
                     % ", ".join(sorted(cut)))
        tlb = trade_spec.get("line_bars")
        if not isinstance(tlb, dict):
            sys.exit("[arrange] the shorter_line trade must include "
                     "line_bars naming each cut line and its bar count")
        for lid, chosen in cut.items():
            if lid not in tlb or int(tlb.get(lid) or 0) != chosen:
                sys.exit("[arrange] the shorter_line trade must name line %s "
                         "with line_bars %s" % (lid, chosen))
        tcost = trade_spec.get("cost")
        given = (tcost.get("beats_per_syllable")
                 if isinstance(tcost, dict) else None)
        if (not isinstance(given, (int, float)) or isinstance(given, bool)
                or given <= 0):
            sys.exit("[arrange] the shorter_line trade needs "
                     "cost.beats_per_syllable")
        if cost is not None and abs(float(given) - cost) > 0.011:
            sys.exit("[arrange] shorter_line cost %.2f beats per syllable "
                     "does not match the line map cost %.2f"
                     % (float(given), cost))
    line_costs = []
    if cut:
        for lid in sorted(cut):
            syll = len(bylines[lid]["syllables"])
            line_costs.append({
                "line": lid,
                "floor_bars": int(bylines[lid]["est_bars"]),
                "line_bars": line_bars[lid],
                "syllables": syll,
                "cost": {"beats_per_syllable": (
                    round(line_bars[lid] * beats / syll, 2)
                    if syll else None)},
            })
    form_plan = {"schema": "form_plan/1", "sections": sections,
                 "line_bars": line_bars}
    if answer_bars:
        form_plan["answer_bars"] = answer_bars
    with open(os.path.join(sd, "form_plan.json"), "w", encoding="utf-8") as f:
        json.dump(form_plan, f, ensure_ascii=False, indent=1)
    # Carry the same per-line map into the scan record too.
    scan["line_bars"] = line_bars
    if answer_bars:
        scan["answer_bars"] = answer_bars
    with open(os.path.join(sd, "lyrics_scan.json"), "w", encoding="utf-8") as f:
        json.dump(scan, f, ensure_ascii=False, indent=1)
    # 3. Brief: tempo, limit, and the recorded shorter-line trade.
    bp = os.path.join(sd, "brief.json")
    brief = load_json(bp)
    if not isinstance(brief, dict):
        brief = {"schema": "brief/1", "parameters": {}, "duration": {},
                 "lines": [], "style_terms": []}
    old_tempo = (brief.get("parameters") or {}).get("tempo")
    brief.setdefault("parameters", {}).update(
        {"meter": meter, "tempo": tempo})
    if old_tempo != tempo:
        _record_tempo(brief, tempo, tempo_min, tempo_max, limit)
    d = brief.setdefault("duration", {})
    if not isinstance(d, dict):
        d = brief["duration"] = {}
    if not isinstance(d.get("natural_seconds"), int):
        d.pop("natural_seconds", None)
    d["max_seconds"] = d["ceiling_seconds"] = limit
    d["bar_budget"] = bars
    d.pop("allow_long", None)
    full = sum(int(l["est_bars"]) for l in scan["lines"])
    if cut:
        d["trade"] = {
            "kind": "shorter_line", "accepted_by": "assumption",
            "reason": str(trade_spec.get("reason")),
            "old": "%d bars" % full, "new": "%d sung bars" % sung_bars,
            "line_bars": line_bars,
            "line_costs": line_costs,
            "cost": {"beats_per_syllable": cost},
        }
    else:
        d.pop("trade", None)
    with open(bp, "w", encoding="utf-8") as f:
        json.dump(brief, f, ensure_ascii=False, indent=1)
    # 4. Keep the room-table record present even on a folder started after the
    # interpreter step.  The floor may conflict; the recorded shorter_line
    # trade is the choice, so exit 2 from song_budget is expected.
    budget_out = os.path.join(sd, "budget.json")
    bcmd = [sys.executable, f"{eng}/scripts/song_budget.py",
            "--lyrics", f"{sd}/lyrics.txt", "--scan", f"{sd}/lyrics_scan.json",
            "--tempo", str(tempo), "--meter", meter,
            "--tempo-min", str(tempo_min),
            "--tempo-max", str(tempo_max),
            "--step", str(int(spec.get("step") or 1)),
            "--max-seconds", str(limit), "--out", budget_out]
    brc, bmsg = run(bcmd)
    if brc not in (0, 2) or not os.path.isfile(budget_out):
        sys.exit("[arrange] song_budget failed: " + bmsg.strip()[-500:])
    budget = load_json(budget_out, {})
    if isinstance(budget, dict):
        budget["line_bars"] = line_bars
        if answer_bars:
            budget["answer_bars"] = answer_bars
        with open(budget_out, "w", encoding="utf-8") as f:
            json.dump(budget, f, ensure_ascii=False, indent=2)
            f.write("\n")
    if brc == 2:
        print("[arrange] budget card: the lyric floor does not fit the limit at "
              "%s BPM; the recorded shorter_line trade is the choice" % tempo)
    # 5. Build intake and skeleton from the plan.
    rc, msg = run([sys.executable, f"{eng}/scripts/intake_lyrics.py",
                   "--in", f"{sd}/lyrics_working.txt",
                   "-o", f"{sd}/intake.json",
                   "--skeleton", f"{sd}/blueprint_skeleton.json",
                   "--form-plan", f"{sd}/form_plan.json", "--brief", bp])
    print("\n".join(msg.splitlines()[:9]))
    if rc:
        sys.exit(rc)
    # Carry the same per-line map into the skeleton record.
    skel_path = os.path.join(sd, "blueprint_skeleton.json")
    skel = load_json(skel_path)
    if isinstance(skel, dict):
        skel["line_bars"] = line_bars
        if answer_bars:
            skel["answer_bars"] = answer_bars
        with open(skel_path, "w", encoding="utf-8") as f:
            json.dump(skel, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    other_inst = bars - sung_bars - answer_bar_total
    print("[arrange] %d bars, %.0f s at %d BPM; %d sung bars, %d answer bars, "
          "%d other instrumental bars (%.0f%% instrumental total)"
          % (bars, secs, tempo, sung_bars, answer_bar_total, other_inst,
             100 * (bars - sung_bars) / max(1, bars)))

def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("options")
    s.add_argument("--song-dir", required=True)
    s.add_argument("--tempo-min", type=int, default=90)
    s.add_argument("--tempo-max", type=int, default=110)
    s.add_argument("--step", type=int, default=1)
    s.add_argument("--max-seconds", type=int, default=None)
    s.add_argument("--meter", default=None)
    s.add_argument("--form", default="all",
                   choices=("all", "poem", "poem_interludes",
                            "poem_breath"))
    s.add_argument("--air-policy", default="none",
                   choices=("none", "couplet", "line"),
                   help="add one full-bar answer after every couplet or every "
                        "line in each sung section (default: none)")
    s.add_argument("--margin", type=float, default=1.0,
                   help="share of the hard ceiling the options may use "
                        "(default 1.0, the owner maximum)")
    s.set_defaults(fn=cmd_options)
    p = sub.add_parser("apply")
    p.add_argument("--song-dir", required=True)
    p.add_argument("--engine", required=True)
    p.set_defaults(fn=cmd_apply)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
