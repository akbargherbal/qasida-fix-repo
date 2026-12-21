#!/usr/bin/env python3
"""Print the melody options card for ``melody/2``; write no melody file.

The model owns both the pitches and the rhythm.  This card shows the maqam
degrees, each line's syllable count and bar boxes, the line-plan breath
opportunities (word boundary and beats that fit), the named rhythm-cell
format (one duration per sung pitch group, explicit ``r:<beats>`` for rests
and breaths), and a few register/cadence choices to use or ignore.  It does
not pre-fill ``melody.json`` and chooses no contour.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

MAQAM = {
    "kurd": ["1", "b2", "b3", "4", "5", "b6", "b7"],
    "bayati": ["1", "b2", "b3", "4", "5", "b6", "b7"],
    "nahawand": ["1", "2", "b3", "4", "5", "b6", "b7"],
    "hijaz": ["1", "b2", "3", "4", "5", "b6", "b7"],
    "rast": ["1", "2", "3", "4", "5", "6", "b7"],
    "ajam": ["1", "2", "3", "4", "5", "6", "7"],
    "saba": ["1", "b2", "b3", "b5", "5", "b6", "b7"],
    "huzam": ["1", "b2", "3", "4", "5", "b6", "7"],
}
OPEN = {"kurd": [1, 2, 4], "bayati": [1, 2, 4], "nahawand": [2, 4],
        "hijaz": [1, 4], "rast": [2, 4], "ajam": [2, 4], "saba": [1, 4],
        "huzam": [1, 4]}

LINE_RE = re.compile(r"@([^:\s]+):(\d+)-(\d+)")


def line_boxes(skeleton):
    """Map line id to (section id, [syllable counts per bar], section kind)."""
    kinds = {s.get("id"): s.get("kind") for s in skeleton.get("sections") or []}
    boxes = {}
    for sec in skeleton.get("sections") or []:
        if sec.get("same_as"):
            continue
        for bi, bar in enumerate(sec.get("bars") or []):
            text = str(bar.get("syl") or "")
            hits = LINE_RE.findall(text)
            if not hits:
                continue
            lid = hits[0][0]
            count = sum(int(b) - int(a) + 1 for _, a, b in hits
                        if _ == lid)
            boxes.setdefault(lid, {"section": sec.get("id"),
                                   "kind": kinds.get(sec.get("id")),
                                   "bars": []})
            boxes[lid]["bars"].append(count)
    return boxes


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--song-dir", required=True)
    ap.add_argument("--maqam", default=None)
    ap.add_argument("--seeds", action="store_true",
                    help="print up to two labeled major-like phrase seeds")
    a = ap.parse_args()
    sd = a.song_dir
    paths = {name: os.path.join(sd, name) for name in (
        "brief.json", "lyrics_scan.json", "blueprint_skeleton.json",
        "form_plan.json")}
    try:
        brief = json.load(open(paths["brief.json"], encoding="utf-8"))
        scan = json.load(open(paths["lyrics_scan.json"], encoding="utf-8"))
        skeleton = json.load(open(paths["blueprint_skeleton.json"],
                                  encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit("[melody] cannot read the song inputs: %s" % exc)
    raw_maqam = a.maqam or (brief.get("parameters") or {}).get("maqam")
    if not isinstance(raw_maqam, str) or not raw_maqam.strip():
        sys.exit("[missing_maqam] brief.json parameters.maqam is missing; "
                 "set it in brief.json before sketch_melody.py")
    maqam = raw_maqam.strip().lower()
    if maqam not in MAQAM:
        sys.exit("[melody] unknown maqam %s; options: %s"
                 % (maqam, ", ".join(sorted(MAQAM))))
    boxes = line_boxes(skeleton)
    print("[melody] options only: no melody.json written. Write schema "
          "melody/2 yourself.")
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import craft_cards
        by_id = {c["id"]: c for c in craft_cards.load_cards()["cards"]}
        for cid in ("bar_rhythm", "changed_return",
                    "short_syllabic_values", "pitch_motion"):
            if cid in by_id:
                print(craft_cards.render(by_id[cid]))
        print("Craft cards are expected standards; write answers or one "
              "departure reason in 16_work/craft_decisions.json.")
    except Exception as exc:
        print(f"[melody] craft cards unavailable: {exc}")
    print("maqam %s: degrees %s (use + or - for higher/lower octave)"
          % (maqam, " ".join(MAQAM[maqam])))
    print("rhythm cell: durations for each sung pitch group, "
          "'|' between bars, r:<beats> for an explicit rest/breath; "
          "each bar makes its own rhythm where the words allow; a returned "
          "line changes something (a repeat needs a written reason)")
    print('shape: {"schema":"melody/2","rhythm_cells":{'
          '"my_cell":"1 1/2 r:1/2 1 | 1 1/2 1/2 1"},'
          '"lines":{"line_id":{"rhythm":"my_cell","pitches":["1","b3"]}}}')
    print("cell example: one current melody/2 cell with an explicit rest "
          "(r:<beats>); the model decides whether a rest belongs there")
    print("phrase reminder: write a short hook first; let some lines start "
          "with a rest/pickup; repeat a pitch then leap; keep a returning "
          "hook's head and vary its tail/cadence (report only, not a target)")
    print("register/cadence options: verse can sit low, chorus can lift; "
          "sadr lines may end open (%s), ajuz lines may close on 1; "
          "your ear decides"
          % ", ".join(str(x) for x in OPEN.get(maqam, [1, 4])))
    # Line-plan breath advice: visible by default, never inserted by code.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    plan_lines = {}
    meter = (brief.get("parameters") or {}).get("meter") or "4/4"
    intake = None
    intake_path = os.path.join(sd, "intake.json")
    if os.path.isfile(intake_path):
        try:
            intake = json.load(open(intake_path, encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            intake = None
    if isinstance(intake, dict):
        plan_lines = (((intake.get("line_plan") or {}).get("lines")) or {})
        meter = ((intake.get("prosody") or {}).get("meter_guess")
                 or meter)
    if not plan_lines:
        try:
            from line_plan import build_plan, load_profile
            recs = []
            for line in scan.get("lines") or []:
                rec = dict(line)
                rec.setdefault("role", "sadr")
                rec.setdefault("bayt", 1)
                if isinstance(rec.get("syllables"), list) and rec["syllables"]:
                    rec.setdefault("count", len(rec["syllables"]))
                recs.append(rec)
            built = build_plan(recs, str(meter), load_profile())
            plan_lines = built.get("lines") or {}
        except Exception:
            plan_lines = {}
    print("line boxes and breath opportunities (advice only; write rests "
          "explicitly with r:<beats> where the words need them):")
    seen_text = {}
    for line in scan.get("lines") or []:
        lid = line.get("id")
        info = boxes.get(lid) or {"section": line.get("section"),
                                  "kind": None, "bars": []}
        n = len(line.get("syllables") or [])
        counts = info["bars"]
        text = str(line.get("text") or "")
        norm = re.sub(r"\s+", " ", text).strip()
        if norm:
            seen_text.setdefault(norm, []).append(lid)
        print("  %-14s %-5s %3d syllables  %d bar(s)  boxes: %s"
              % (lid, info.get("kind") or "-", n, len(counts),
                 " | ".join(str(x) for x in counts) if counts else "-"))
        prosody = line.get("prosody") if isinstance(line.get("prosody"), dict) else {}
        weights = str(prosody.get("weights") or "")
        if len(weights) != n:
            weights = ""
            text_for_weights = str(line.get("text") or "")
            if text_for_weights:
                try:
                    from prosody_weight import weights as syllable_weights
                    toks, heavy = syllable_weights(text_for_weights)
                    if len(toks) == n:
                        weights = "".join("H" if x else "L" for x in heavy)
                except Exception:
                    weights = ""
        if weights and counts and sum(int(x) for x in counts) == n:
            chunks, pos = [], 0
            for count in counts:
                chunks.append(weights[pos:pos + int(count)])
                pos += int(count)
            print("      weights: %s  (memory only; not a target)"
                  % " | ".join(chunks))
        try:
            from mirror import word_final_flags
            flags = word_final_flags(text, list(line.get("syllables") or []))
        except Exception:
            flags = None
        if flags and any(flags[:-1]):
            ends = [str(i + 1) for i, f in enumerate(flags[:-1]) if f]
            print("      word ends after syllable: %s  (a held note or a rest "
                  "can sit there; memory only, not a target)" % ", ".join(ends))
        item = plan_lines.get(lid) or {}
        breaths = item.get("inner_breaths") or []
        words = item.get("words") or []
        word_text = text.split()
        for breath in breaths:
            after = int(breath.get("after_syl") or 0)
            max_beats = breath.get("max_beats", 0)
            boundary = f"after syllable {after}"
            if 0 < after < len(words):
                w0, w1 = words[after - 1], words[after]
                if w0 != w1 and w0 < len(word_text) and w1 < len(word_text):
                    boundary = (f'after word "{word_text[w0]}" / before '
                                f'"{word_text[w1]}" (after syllable {after})')
            bar_no = 1
            cum = 0
            for bi, count in enumerate(counts or []):
                cum += int(count)
                if cum >= after:
                    bar_no = bi + 1
                    break
            print("      breath: %s; bar %d has %s box; up to %s beat(s) fit"
                  % (boundary, bar_no, str(counts[bar_no - 1])
                     if counts and bar_no <= len(counts) else "-",
                     max_beats))
        if not breaths:
            print("      breath: none advised")
    repeated = [(norm, ids) for norm, ids in seen_text.items()
                if len(ids) > 1]
    if repeated:
        for _norm, ids in repeated:
            print("  returned line: %s - keep the head/hook recognizable; "
                  "vary its tail, ornament, cadence or second-voice answer"
                  % ", ".join(ids))
    else:
        print("  returned lines: when a lyric line returns, keep its head/hook "
              "recognizable and vary the tail, ornament, cadence or answer")
    if a.seeds:
        bank_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets", "phrase_bank.json")
        try:
            bank = json.load(open(bank_path, encoding="utf-8"))
            seeds = [p for p in (bank.get("phrases") or [])
                     if p.get("mode_hint") == "major-like"][:2]
        except (OSError, json.JSONDecodeError):
            seeds = []
        if not seeds:
            print("[seeds] no major-like phrase in the bank; ignore this line")
        else:
            print("[seeds] seed material; transcription-level, maqam unverified; "
                  "adapt or ignore; not a template")
            for row in seeds:
                print("  seed %s (%s, source %s): %s"
                      % (row.get("id", "?"), row.get("mode_hint", "?"),
                         row.get("source_id", "?"), row.get("phrase", "")))
    print("Write melody.json with one pitch per syllable and one named rhythm "
          "cell per line; missing choices stop author_fill.py with a named "
          "fix.")


if __name__ == "__main__":
    main()
