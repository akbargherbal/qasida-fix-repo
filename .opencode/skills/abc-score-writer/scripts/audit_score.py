#!/usr/bin/env python3
"""Audit one or more two-voice ABC scores against the arrangement standard.

  audit_score.py song.abc [other.abc ...] [--max-seconds 299] [--maqam kurd]
                 [--brief brief.json] [--profile PATH] [--json]

Prints one column per score so a new score can be set beside a reference.
HARD rows (duration within the owner limit with a named 1.0 s margin, maqam
fit, tonic) describe the brief's core promises.  The OBSERVATIONS (not targets)
block prints plain numbers only: bars, notes/beat, instrumental share,
under-vocal share, full-bar answer ratio, in-bar gap answer ratio and chorus
lift.  There is no pass certificate and no reference-band verdict.  The audit
is a report tool; package_out.py does not read it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from statistics import median

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from abc_common import parse_abc  # noqa: E402
from score_metrics import (  # noqa: E402
    bars_from_simple_events, call_response as measure_call_response,
)

SETS = {  # pitch classes above the tonic
    "kurd": {0, 1, 3, 5, 7, 8, 10}, "bayati": {0, 1, 3, 5, 7, 8, 10},
    "nahawand": {0, 2, 3, 5, 7, 8, 10}, "hijaz": {0, 1, 4, 5, 7, 8, 10},
    "rast": {0, 2, 4, 5, 7, 9, 10}, "ajam": {0, 2, 4, 5, 7, 9, 11},
    "saba": {0, 1, 3, 4, 6, 8, 10}, "huzam": {0, 1, 4, 5, 7, 8, 11}}

DEFAULT_PROFILE = {
    "schema": "benchmark_profile/1",
    "hard": {
        "duration_margin": 1.0,
        "maqam_min_pct": 98.0,
        "flat2_min_pct": 4.0,
        "natural2_max_pct": 2.0,
    },
}


def load_profile(path=None):
    """Load the benchmark profile; fall back to the documented defaults."""
    candidate = path or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets", "benchmark_profile.json")
    profile = {}
    if os.path.isfile(candidate):
        with open(candidate, encoding="utf-8") as f:
            profile = json.load(f)
    elif path:
        raise SystemExit(f"[audit] missing profile {path}")
    out = {"schema": DEFAULT_PROFILE["schema"],
           "hard": dict(DEFAULT_PROFILE["hard"])}
    out["hard"].update(profile.get("hard") or {})
    return out


def parse(path):
    """Use the shared parser; chords never become vocal notes."""
    parsed = parse_abc(path)
    hdr = parsed["header"]
    voices = parsed.get("voices") or {}
    order = parsed.get("order") or list(voices)
    vocal_name = "Vocal" if "Vocal" in voices else (order[0] if order else None)
    ins_name = "Ins" if "Ins" in voices else (order[1] if len(order) > 1 else None)
    vnotes = {"Vocal": [], "Ins": []}
    bars = {"Vocal": 0, "Ins": 0}
    bar_streams = {"Vocal": [], "Ins": []}
    for role, name in (("Vocal", vocal_name), ("Ins", ins_name)):
        vb = voices.get(name, []) if name else []
        bars[role] = len(vb)
        bar_streams[role] = vb
        for bi, bar in enumerate(vb):
            section = bar.get("section") or "?"
            for ev in bar.get("events") or []:
                if ev.get("type") == "note":
                    vnotes[role].append(
                        (section, bi, ev.get("midi"), float(ev.get("dur") or 0)))
                elif ev.get("type") == "rest":
                    vnotes[role].append(
                        (section, bi, None, float(ev.get("dur") or 0)))
    m_num, m_den = hdr.get("M") or (4, 4)
    meter_beats = float(m_num) * 4.0 / float(m_den)
    return {
        "tempo": hdr.get("Q") or 90,
        "key": str(hdr.get("K") or "Dm").split()[0],
        "key_info": hdr.get("key") or {},
        "notes": vnotes,
        "bars": bars,
        "bar_streams": bar_streams,
        "meter_beats": meter_beats,
    }


def _full_rest_stream(bar_stream):
    if not bar_stream:
        return False
    last = bar_stream[-1]
    events = last.get("events") or []
    if not events or any(ev.get("type") == "note" for ev in events):
        return False
    total = sum(float(ev.get("dur") or 0) for ev in events)
    beats = float(last.get("beats") or 0)
    return beats > 0 and abs(total - beats) < 1e-6


def stats(path, maqam, max_s):
    p = parse(path)
    tonic = int(p["key_info"].get("tonic_pc", 0))
    voc_all, ins_all = p["notes"]["Vocal"], p["notes"]["Ins"]
    # Duration is the serialized file length, including the native stop bar.
    beats = sum(d for *_, d in voc_all) or sum(d for *_, d in ins_all)
    secs = beats * 60.0 / max(1, p["tempo"])
    vb_streams = p.get("bar_streams") or {"Vocal": [], "Ins": []}
    total_bars = max(p["bars"]["Vocal"], p["bars"]["Ins"])
    file_bars = total_bars
    if (_full_rest_stream(vb_streams.get("Vocal"))
            and _full_rest_stream(vb_streams.get("Ins"))):
        total_bars = max(0, total_bars - 1)
    voc = [e for e in voc_all if e[1] < total_bars]
    ins = [e for e in ins_all if e[1] < total_bars]
    sung = [(s, b, m, d) for s, b, m, d in voc if m is not None]
    pcs = [(m - tonic) % 12 for _, _, m, _ in sung]
    if maqam not in SETS:
        raise ValueError(f"unknown maqam {maqam!r}")
    allowed = SETS[maqam]
    in_set = sum(1 for x in pcs if x in allowed) / max(1, len(pcs))
    flat2 = sum(1 for x in pcs if x == 1) / max(1, len(pcs))
    nat2 = sum(1 for x in pcs if x == 2) / max(1, len(pcs))

    def kind_of(name):
        low = str(name or "").lower()
        for kind in ("verse", "chorus", "intro", "outro", "interlude",
                     "bridge", "pre-chorus"):
            if low == kind or low.startswith(kind + "_") or low.startswith(kind + " "):
                return kind
        return low

    def median_of(kind):
        vals = [m for s, _b, m, _d in sung if kind_of(s) == kind]
        return median(vals) if vals else None

    mv, mc = median_of("verse"), median_of("chorus")
    vb = {b for _, b, m, _ in sung}
    insb = {b for _, b, m, _ in ins if m is not None}
    sung_bars = len(vb)
    under = len(vb & insb) / max(1, sung_bars)
    cr = measure_call_response(bars_from_simple_events(voc),
                               bars_from_simple_events(ins))
    ipc = {(m - tonic) % 12 for _, _, m, _ in ins if m is not None}
    imidi = [m for _, _, m, _ in ins if m is not None]
    inter_ins = sum(1 for s, _b, m, _d in ins
                    if kind_of(s) == "interlude" and m is not None)
    nsec = {k: 0 for k in ("chorus", "interlude", "verse")}
    order = []
    for s, *_ in voc:
        if not order or order[-1] != s:
            order.append(s)
    for s in order:
        kind = kind_of(s)
        if kind in nsec:
            nsec[kind] += 1
    last = sung[-1][2] if sung else None
    return {
        "file": os.path.basename(path), "tempo": p["tempo"],
        "seconds": round(secs), "bars": total_bars,
        "file_bars": file_bars, "max_seconds": float(max_s),
        "vocal_notes": len(sung),
        "avg_note_beats": round(
            sum(d for *_, d in sung) / max(1, len(sung)), 2),
        "vocal_range": ((min(m for _, _, m, _ in sung),
                         max(m for _, _, m, _ in sung)) if sung else None),
        "in_maqam": round(in_set * 100, 1),
        "flat2_pct": round(flat2 * 100, 1),
        "natural2_pct": round(nat2 * 100, 1),
        "instr_bar_share": round(100 * (1 - sung_bars / max(1, total_bars)), 1),
        "chorus_lift": (None if (mv is None or mc is None)
                        else round(mc - mv, 1)),
        "n_chorus": nsec["chorus"], "n_interlude": nsec["interlude"],
        "ins_range": (min(imidi), max(imidi)) if imidi else None,
        "ins_pcs": len(ipc), "ins_under_vocal": round(under, 2),
        "interlude_ins_notes": inter_ins,
        "ends_on_tonic": last is not None and (last - tonic) % 12 == 0,
        "in_bar_gap_count": cr["in_bar_gap_count"],
        "in_bar_gap_answered": cr["in_bar_gap_answered"],
        "in_bar_gap_answer_ratio": cr["in_bar_gap_answer_ratio"],
        "full_bar_rest_count": cr["full_bar_rest_count"],
        "full_bar_rest_answered": cr["full_bar_rest_answered"],
        "full_bar_answer_ratio": cr["full_bar_answer_ratio"],
        "_maqam": maqam,
    }


def rows(s, max_s, profile):
    hard = profile["hard"]
    R = []
    R.append(("HARD", "duration <= owner limit",
              s["seconds"] <= max_s * float(hard["duration_margin"]),
              "%d s of %s s" % (s["seconds"], max_s)))
    maqam = s["_maqam"]
    ok_mode = s["in_maqam"] >= float(hard["maqam_min_pct"])
    if maqam in ("kurd", "bayati", "hijaz", "saba", "huzam"):
        ok_mode = ok_mode and s["flat2_pct"] >= float(hard["flat2_min_pct"])
    if maqam in ("kurd", "bayati"):
        ok_mode = ok_mode and s["natural2_pct"] <= float(hard["natural2_max_pct"])
    R.append(("HARD",
              "vocal stays in %s (flat 2nd present, no natural 2nd)" % maqam,
              ok_mode, "%.1f%% in set, b2 %.1f%%, nat2 %.1f%%"
              % (s["in_maqam"], s["flat2_pct"], s["natural2_pct"])))
    R.append(("HARD", "ends on the tonic", s["ends_on_tonic"], ""))
    return R


def review_questions(s: dict) -> list[str]:
    """Plain questions from the audit numbers; report only, never a gate."""
    out = []
    ceiling = s.get("max_seconds")
    if ceiling and s.get("seconds") is not None:
        pct = 100.0 * float(s["seconds"]) / float(ceiling)
        if pct < 85.0:
            out.append(
                "Ceiling use is %.0f%% (%s s of %s s); where could more air, "
                "intro/interlude or a longer final line go?"
                % (pct, s["seconds"], ceiling))
    lift = s.get("chorus_lift")
    if lift is not None and abs(float(lift)) > 7.0:
        out.append(
            "Chorus lift is %+.1f st; is that a small register lift or a jump "
            "to another tune?" % float(lift))
    share = s.get("instr_bar_share")
    if share is not None and float(share) < 15.0:
        out.append(
            "Instrument-only bars are %.1f%% of the score; does the second "
            "voice have enough space and a composed feature?" % float(share))
    if (s.get("full_bar_answer_ratio") or 0) >= 0.95 and \
            (s.get("in_bar_gap_answer_ratio") or 0) >= 0.8:
        out.append(
            "Every gap is answered (full-bar %s, in-bar %s); is the instrument "
            "varied or just filling every gap?"
            % (s.get("full_bar_answer_ratio"),
               s.get("in_bar_gap_answer_ratio")))
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("abc", nargs="+")
    ap.add_argument("--max-seconds", type=float, default=300)
    ap.add_argument("--maqam", default="kurd")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", default=None)
    ap.add_argument("--profile", default=None)
    a = ap.parse_args()
    profile = load_profile(a.profile)
    maqam = a.maqam.lower()
    if maqam not in SETS:
        print(f"[audit] unknown maqam {a.maqam!r}; known: "
              + ", ".join(sorted(SETS)), file=sys.stderr)
        return 2
    S = [stats(f, maqam, a.max_seconds) for f in a.abc]
    for s in S:
        s["review_questions"] = review_questions(s)
    if a.json:
        print(json.dumps(S, indent=1, default=str))
        return 0
    R = [rows(s, a.max_seconds, profile) for s in S]
    w = 26
    print("%-52s" % "" + "".join("%-*s" % (w, s["file"][:w - 2]) for s in S))
    for i in range(len(R[0])):
        kind = R[0][i][0]
        label = "REF" if kind == "FEEL" else kind
        line = "%-5s %-46s" % (label, R[0][i][1][:46])
        for r in R:
            line += "%-*s" % (
                w, ("PASS " if r[i][2] else "FAIL ") + r[i][3][:w - 7])
        print(line)
    hard_fail = any(not r[2] for rr in R for r in rr if r[0] == "HARD")
    print("\nOBSERVATIONS (not targets):")
    for k, s in enumerate(S):
        bars_txt = f"{s['bars']} bars"
        if s.get("file_bars") is not None and s["file_bars"] != s["bars"]:
            bars_txt += f" ({s['file_bars']} written)"
        print(f"  {s['file']}: {s['seconds']}s {bars_txt}  "
              f"note/beats {s['avg_note_beats']}  "
              f"in-str {s['instr_bar_share']}%  "
              f"under-vocal {s['ins_under_vocal']}  "
              f"full-bar-answer {s['full_bar_answer_ratio']}  "
              f"gap-answer {s['in_bar_gap_answer_ratio']}  "
              f"chorus-lift {s['chorus_lift']} st")
    print("These numbers are observations, not laws or a quality verdict.")
    if any(s.get("review_questions") for s in S):
        print("\nREVIEW (questions, not gates):")
        for s in S:
            for question in s.get("review_questions") or []:
                prefix = f"{s['file']}: " if len(S) > 1 else ""
                print(f"  {prefix}{question}")
    if a.brief and os.path.exists(a.brief):
        try:
            with open(a.brief, encoding="utf-8") as f:
                b = json.load(f)
        except (OSError, json.JSONDecodeError):
            b = {}
        weak = []
        for t in b.get("style_terms", []):
            if not isinstance(t, dict):
                continue
            names = t.get("terms") or [t.get("term")]
            names = [str(n) for n in names if n]
            status = t.get("status")
            if status == "dropped":
                tail = t.get("replaced_by") or "no replacement"
                weak.append("%s (dropped; replaced by %s)"
                            % (", ".join(names), tail))
            elif status in ("adapted", "scheduled") and not t.get("why"):
                weak.append("%s (%s; no reason)" % (", ".join(names), status))
        if weak:
            print("STYLE words with no recorded delivery: " + "; ".join(weak))
    return 1 if hard_fail else 0


if __name__ == "__main__":
    sys.exit(main())
