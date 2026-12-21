#!/usr/bin/env python3
"""mirror.py -- show the composer what its own choices did to the words.

Report only.  It always exits 0, changes no ``ok``, never fails ``--strict`` and
never blocks packaging.  It prints no total, no pass/fail count and no target
value, because a number the composer can see becomes a number the composer
raises.  It prints what the fill does, where (section and bar, line and
syllable), and one question the composer answers in ``16_work/revision.md`` by
changing the music or by giving a musical reason to keep it.

It compares the fill with the fill's OWN words (weights, word ends, breaths)
and with itself (repeated bars).  It uses no reference song and no corpus
number.  The few noticing triggers are named at the top of the code; they decide
only whether a line is printed, and they are meant to be changed.

Usage:
    python3 scripts/mirror.py --song-dir <song-dir> [--json mirror.json]
    python3 scripts/mirror.py --fill fill.json --intake intake.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics as st
import sys
import unicodedata
from collections import Counter
from fractions import Fraction

# Noticing triggers.  They choose what is printed, never what is "good".
RUN_BARS = 4            # identical-rhythm bars in a row worth mentioning
TEMPLATE_COUNT = 3      # this many rhythms ...
TEMPLATE_SHARE = 0.7    # ... covering this share of sung bars
LONG_LINE = 10          # syllables; a line this long with no breath is asked about
SECTION_SPAN = 1        # all section pitch medians within this many degrees

MARKS = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
DEGREE = re.compile(r"^([#b]*)([1-7])([+\-]*)$")
SYL_REF = re.compile(r"@([\w.]+):(\d+)-(\d+)$")

PITFALL_AR = {
    "prosodic_fit": "مواءمة العروض",
    "period_phrasing": "الصدر والعجز والتنفس",
    "hook_development": "الخطاف والتسلسل",
    "rhythmic_contrast": "التضاد الإيقاعي",
    "register_arc": "القوس الطبقي",
}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "")
    s = MARKS.sub("", s).replace("\u0671", "\u0627")
    for a in ("\u0623", "\u0625", "\u0622"):
        s = s.replace(a, "\u0627")
    return re.sub(r"\s+", "", s)


def word_final_flags(text: str, syllables: list[str]):
    """True for each syllable that ends a word; None when the map is unsafe."""
    words = [norm(w) for w in text.split() if norm(w)]
    toks = [norm(t) for t in syllables]
    if not words or "".join(words) != "".join(toks):
        return None
    flags, wi, pos = [], 0, 0
    for t in toks:
        pos += len(t)
        end = pos == len(words[wi])
        flags.append(end)
        if end:
            wi += 1
            pos = 0
    return flags if wi == len(words) else None


def to_beats(x: str) -> Fraction:
    x = x.strip()
    return Fraction(x) if "/" in x else Fraction(x).limit_denominator(64)


def bar_events(voc):
    """-> [(kind, beats, degrees)] with kind 'n' (sung group) or 'r' (rest)."""
    if voc is None or voc == "rest":
        return []
    out, depth, cur, toks = [], 0, "", []
    for ch in str(voc).strip() + " ":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch.isspace() and depth == 0:
            if cur:
                toks.append(cur)
            cur = ""
        else:
            cur += ch
    for t in toks:
        if t.startswith("r:"):
            out.append(("r", to_beats(t[2:]), []))
        elif t.startswith("("):
            parts = t.strip("()").split()
            out.append(("n", sum(to_beats(p.split(":")[1]) for p in parts),
                        [p.split(":")[0] for p in parts]))
        elif ":" in t:
            deg, d = t.split(":", 1)
            out.append(("n", to_beats(d), [deg]))
    return out


def height(degree: str):
    m = DEGREE.match(degree)
    if not m:
        return None
    octave = m.group(3).count("+") - m.group(3).count("-")
    return int(m.group(2)) - 1 + 7 * octave


def load(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_bars(fill: dict):
    """-> list of bars: {section, bar, line, a, b, events, sig}."""
    bars = []
    for sec, rows in (fill.get("fill") or {}).items():
        for i, row in enumerate(rows):
            if isinstance(row, dict):
                voc, syl = row.get("voc"), row.get("syl")
            else:
                voc = row[0] if row else None
                syl = row[3] if len(row) > 3 else None
            ev = bar_events(voc)
            if not any(k == "n" for k, _, _ in ev):
                continue
            m = SYL_REF.match(syl or "")
            sig = tuple((k, str(d)) for k, d, _ in ev)
            bars.append({"section": sec, "bar": i + 1, "events": ev, "sig": sig,
                         "line": m.group(1) if m else None,
                         "a": int(m.group(2)) if m else None,
                         "b": int(m.group(3)) if m else None})
    return bars


def line_profiles(bars):
    prof: dict[str, dict] = {}
    for bar in bars:
        if not bar["line"]:
            continue
        p = prof.setdefault(bar["line"], {"durs": [], "rests_after": {}})
        for kind, d, _ in bar["events"]:
            if kind == "n":
                p["durs"].append(d)
            else:
                idx = len(p["durs"]) - 1
                p["rests_after"][idx] = p["rests_after"].get(idx, 0) + d
    return prof


def span(first: int, last: int, section: str) -> str:
    return (f"{section} bar {first}" if first == last
            else f"{section} bars {first}-{last}")


def find_runs(bars):
    """Runs of >= RUN_BARS consecutive sung bars with one identical rhythm."""
    runs, i = [], 0
    while i < len(bars):
        j = i
        while (j + 1 < len(bars) and bars[j + 1]["section"] == bars[i]["section"]
               and bars[j + 1]["bar"] == bars[j]["bar"] + 1
               and bars[j + 1]["sig"] == bars[i]["sig"]):
            j += 1
        if j - i + 1 >= RUN_BARS:
            runs.append((bars[i]["section"], bars[i]["bar"], bars[j]["bar"],
                         bars[i]["sig"]))
        i = j + 1
    return runs


def cell_text(sig) -> str:
    return " ".join((f"r{d}" if k == "r" else d) for k, d in sig)


def observe(fill: dict, intake: dict) -> list[dict]:
    lines = {l["id"]: l for l in intake.get("lines", [])}
    bars = read_bars(fill)
    prof = line_profiles(bars)
    obs: list[dict] = []

    # 1. rhythm reuse -------------------------------------------------------
    for sec, a, b, sig in find_runs(bars):
        obs.append({
            "pitfall": "rhythmic_contrast", "where": span(a, b, sec),
            "saw": f"{b - a + 1} bars in a row share one rhythm ({cell_text(sig)})",
            "ask": "Do the words of these bars really want the same durations? "
                   "If yes, say why (a refrain, a chant). If not, rewrite each "
                   "bar from its own words."})
    if len(bars) >= 2 * RUN_BARS:
        common = Counter(x["sig"] for x in bars).most_common(TEMPLATE_COUNT)
        covered = sum(n for _, n in common)
        if covered / len(bars) >= TEMPLATE_SHARE:
            obs.append({
                "pitfall": "rhythmic_contrast", "where": "whole song",
                "saw": f"{len(common)} rhythms make up {covered} of {len(bars)} sung bars "
                       f"(most used: {cell_text(common[0][0])})",
                "ask": "Which bars could carry a different rhythm because their "
                       "words are heavier, lighter or end sooner? A song may "
                       "repeat on purpose; say so if this one does."})

    # 2./3. weights and word ends, from the fill's own durations -------------
    heavy, light, fin, mid, odd = [], [], [], [], []
    for lid, p in prof.items():
        line = lines.get(lid)
        if not line:
            continue
        w = (line.get("prosody") or {}).get("weights") or ""
        d = [float(x) for x in p["durs"]]
        if len(d) != len(w) or len(d) < 3:
            continue
        flags = word_final_flags(line.get("text", ""), line.get("syllables", []))
        h = [d[i] for i in range(len(d) - 1) if w[i] == "H"]
        l = [d[i] for i in range(len(d) - 1) if w[i] != "H"]
        heavy += h
        light += l
        if h and l and st.mean(h) < st.mean(l):
            odd.append(lid)
        if flags:
            for i in range(len(d) - 1):
                (fin if flags[i] else mid).append(d[i])
    if heavy and light and st.mean(heavy) <= st.mean(light):
        obs.append({
            "pitfall": "prosodic_fit", "where": "all lines with weights",
            "saw": "on average heavy syllables are not held longer than light "
                   f"ones (heavy {st.mean(heavy):.2f} beat, light {st.mean(light):.2f})",
            "ask": "Where does the stressed syllable of a word get its own "
                   "time? Pick three lines and lengthen those syllables."})
    elif odd:
        shown = ", ".join(odd[:8]) + (" ..." if len(odd) > 8 else "")
        obs.append({
            "pitfall": "prosodic_fit", "where": shown,
            "saw": "in these lines the light syllables are held longer than the heavy ones",
            "ask": "Is that a deliberate turn against the words? If not, swap "
                   "the durations so the stress lands on the longer note."})
    if fin and mid and st.mean(fin) <= st.mean(mid):
        obs.append({
            "pitfall": "prosodic_fit", "where": "all lines with word maps",
            "saw": f"word endings are not longer than word middles "
                   f"(ends {st.mean(fin):.2f} beat, middles {st.mean(mid):.2f})",
            "ask": "Let the last syllable of some words breathe, especially "
                   "before a rest."})

    # 4. breaths --------------------------------------------------------------
    mid_word, no_breath = [], []
    for lid, p in prof.items():
        line = lines.get(lid)
        if not line:
            continue
        syl = line.get("syllables", [])
        flags = word_final_flags(line.get("text", ""), syl)
        inner = [i for i in p["rests_after"] if i < len(p["durs"]) - 1]
        if flags:
            for i in inner:
                if not flags[i]:
                    mid_word.append(f"{lid} after syllable {i + 1} ({syl[i]})")
        if len(syl) >= LONG_LINE and not inner:
            no_breath.append(lid)
    if mid_word:
        obs.append({
            "pitfall": "period_phrasing", "where": "; ".join(mid_word[:6]),
            "saw": "a rest falls inside a word",
            "ask": "Move each breath to a word boundary, or say why the word "
                   "is meant to break."})
    if no_breath:
        shown = ", ".join(no_breath[:8]) + (" ..." if len(no_breath) > 8 else "")
        obs.append({
            "pitfall": "period_phrasing", "where": shown,
            "saw": f"lines of {LONG_LINE}+ syllables with no breath inside",
            "ask": "Where does the singer take air? A word boundary at the "
                   "caesura is the usual place; say if the line is meant to run on."})

    # 5. register by section --------------------------------------------------
    sec_heights: dict[str, list[int]] = {}
    for bar in bars:
        for kind, _d, degs in bar["events"]:
            if kind == "n":
                for g in degs:
                    h = height(g)
                    if h is not None:
                        sec_heights.setdefault(bar["section"], []).append(h)
    meds = {s: st.median(v) for s, v in sec_heights.items() if len(v) >= 4}
    if len(meds) >= 3 and max(meds.values()) - min(meds.values()) <= SECTION_SPAN:
        obs.append({
            "pitfall": "register_arc", "where": "sections " + ", ".join(meds),
            "saw": "every sung section sits at nearly the same pitch height",
            "ask": "What lets a listener hear that the chorus (or the last "
                   "section) is a new place: higher, lower, wider or sparser?"})
    return obs


def print_mirror(obs: list[dict], out=None) -> None:
    out = out or sys.stdout
    print("[mirror] report only: it blocks nothing and has no target. Answer "
          "each item in 16_work/revision.md by changing the music or by "
          "giving a musical reason.", file=out)
    if not obs:
        print("  nothing to ask on the points it looks at; it does not hear the "
              "music, so listening stays with the owner", file=out)
        return
    for i, o in enumerate(obs, 1):
        name = o["pitfall"]
        print(f"  {i}. {name} / {PITFALL_AR[name]} - {o['where']}", file=out)
        print(f"     saw: {o['saw']}", file=out)
        print(f"     ask: {o['ask']}", file=out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--song-dir")
    ap.add_argument("--fill")
    ap.add_argument("--intake")
    ap.add_argument("--json", default=None, help="also write the observations here")
    args = ap.parse_args()
    fill_p = args.fill or (os.path.join(args.song_dir, "fill.json") if args.song_dir else None)
    intake_p = args.intake or (os.path.join(args.song_dir, "intake.json") if args.song_dir else None)
    if not fill_p or not intake_p or not os.path.exists(fill_p) or not os.path.exists(intake_p):
        print("[mirror] needs fill.json and intake.json (--song-dir, or --fill and --intake); "
              "nothing checked")
        return 0
    try:
        obs = observe(load(fill_p), load(intake_p))
    except Exception as exc:  # a mirror never stops the run
        print(f"[mirror] could not read the fill ({exc}); nothing checked")
        return 0
    print_mirror(obs)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"schema": "mirror/1", "items": obs}, f,
                      ensure_ascii=False, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # e.g. piped into head; a mirror never fails a run
        sys.exit(0)
