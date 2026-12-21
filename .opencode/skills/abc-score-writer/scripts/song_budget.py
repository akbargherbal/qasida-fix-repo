#!/usr/bin/env python3
"""song_budget.py -- what the words can hold, in seconds and in bars.

The lyric sets the length.  This card derives it and writes it down; it chooses
nothing and judges nothing.  It is read-only apart from its own output file.

The chain, all derived from the lyric on each run:

    Arabic letters -> natural seconds (0.371 s/letter)
                   -> ceiling seconds (p95 envelope, five seconds under)
                   -> bar budget at the brief's tempo and meter
                   -> syllables per bar (estimate)

Nothing here is stored between runs.  A different poem, tempo or meter gives a
different card with no edit.

Usage:
    python3 scripts/song_budget.py --lyrics lyrics.txt --tempo 69 --meter 4/4
    python3 scripts/song_budget.py --lyrics lyrics.txt --tempo 69 --meter 4/4 \
        --out budget.json
    python3 scripts/song_budget.py --lyrics lyrics.txt --scan lyrics_scan.json \
        --tempo 69 --meter 4/4 --tempo-min 85 --tempo-max 115

The room table always holds the scan's bars_needed.  The clock is paid by
tempo, never by cutting a line's bars.  If no tempo in the range fits, widen
the range and record why; never cut the words silently.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lyric_duration import (  # noqa: E402
    BARS_PER_PHRASE, DEFAULT_CAP_QUANTILE, NATURAL_SECONDS_PER_LETTER,
    WINDOW_LETTERS, arabic_letters, bars_for_seconds, beats_per_bar,
    cap_seconds, window, window_status,
)
from prosody_weight import weights  # noqa: E402

SCHEMA = "budget/1"


def read_text(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n").replace("\r", "\n")


def clock(seconds: float) -> str:
    """Seconds as ``m:ss`` for the card."""
    total = int(round(float(seconds)))
    return f"{total // 60}:{total % 60:02d}"


def tempo_text(tempo: float) -> str:
    return str(int(tempo)) if float(tempo).is_integer() else f"{tempo:g}"


def scan_bars(scan: dict) -> int:
    """The lyric's form budget: the sum of every line's ``est_bars``."""
    return sum(int(row.get("est_bars") or 0)
               for row in (scan.get("lines") or []))


def scan_syllables(scan: dict) -> int:
    total = (scan.get("totals") or {}).get("syllables")
    if total is not None:
        return int(total)
    return sum(int(row.get("syllables") or row.get("syllable_count") or 0)
               for row in (scan.get("lines") or []))


def tempo_table(scan: dict, ceiling_seconds: float, meter: str,
                tempo_min: float = 90, tempo_max: float = 115,
                step: float = 1) -> list[dict]:
    """One row per tempo: bars_needed, seconds, fit, and room per syllable.

    ``beats per syllable`` is the honest answer to "is there room for melisma?".
    The slowest fitting tempo is marked ``recommended``: it is the cheapest
    clock that keeps the words inside their ceiling without cutting bars.
    """
    bars = scan_bars(scan)
    syllables = scan_syllables(scan)
    beats = beats_per_bar(meter)
    rows: list[dict] = []
    if not bars or beats <= 0 or step <= 0:
        return rows
    recommended = None
    tempo = float(tempo_min)
    while tempo <= float(tempo_max) + 1e-9:
        seconds = bars * beats * 60.0 / tempo
        fits = seconds <= float(ceiling_seconds) + 1e-9
        row = {
            "tempo": int(tempo) if float(tempo).is_integer() else round(tempo, 3),
            "bars": bars,
            "seconds": int(round(seconds)),
            "seconds_exact": round(seconds, 1),
            "fits": bool(fits),
            "syllables_per_bar": (round(syllables / bars, 2)
                                  if syllables else None),
            "beats_per_syllable": (round(bars * beats / syllables, 2)
                                   if syllables else None),
            "recommended": False,
        }
        if fits and recommended is None:
            recommended = row["tempo"]
            row["recommended"] = True
        rows.append(row)
        tempo += float(step)
    return rows


def build(text: str, tempo: float, meter: str,
          quantile: float = DEFAULT_CAP_QUANTILE,
          scan: dict | None = None, tempo_min: float = 90,
          tempo_max: float = 115, step: float = 1,
          max_seconds: float = 300) -> dict:
    """Return the budget for one lyric text.  Pure: it writes nothing.

    ``max_seconds`` is the owner's one hard clock ceiling.  The lyric-derived
    window is stored as an informational reference only.
    """
    letters = arabic_letters(text)
    status = window_status(letters)
    win = window(letters, quantile)
    natural = cap_seconds(letters)
    ceiling = int(round(float(max_seconds)))
    bars = bars_for_seconds(ceiling, tempo, meter)
    tokens, heavy = weights(text)
    syllables = len(tokens)
    warnings: list[str] = []
    if status != "window":
        lo, hi = WINDOW_LETTERS
        warnings.append(
            f"{letters} letters is outside the measured "
            f"{lo}-{hi} range; the ceiling is extrapolated")
    budget = {
        "schema": SCHEMA,
        "letters": letters,
        "tempo": int(tempo) if float(tempo).is_integer() else tempo,
        "meter": str(meter),
        "beats_per_bar": round(beats_per_bar(meter), 3),
        "window_status": status,
        "quantile": float(quantile),
        "seconds_per_letter": NATURAL_SECONDS_PER_LETTER,
        "natural_seconds": int(round(natural)),
        "ceiling_seconds": ceiling,
        "max_seconds": ceiling,
        "ceiling_source": "owner_maximum",
        "reference_window": {
            "min_seconds": round(float(win["min_s"]), 1),
            "max_seconds": round(float(win["max_s"]), 1),
            "cap_seconds": round(float(win["cap_s"]), 1),
            "role": "informational_reference",
            "note": "lyric-derived reference only, not a ceiling",
        },
        "bar_budget": bars,
        "bars_per_phrase": BARS_PER_PHRASE,
        "syllables": syllables,
        "heavy_syllables": sum(1 for value in heavy if value),
        "syllables_per_bar": (round(syllables / bars, 2) if bars else None),
        "warnings": warnings,
        "source": ("owner maximum is the one hard clock ceiling; "
                   "natural cap 0.371 s/letter and lyric window are "
                   "informational references"),
    }
    if scan is not None:
        bars_needed = scan_bars(scan)
        table = tempo_table(scan, ceiling, meter, tempo_min, tempo_max, step)
        budget["bars_needed"] = bars_needed
        budget["scan_syllables"] = scan_syllables(scan)
        budget["tempo_table"] = table
        fitted = [row["tempo"] for row in table if row["fits"]]
        budget["recommended_tempo"] = fitted[0] if fitted else None
        budget["tempo_range"] = [tempo_min, tempo_max]
        chosen_seconds = (bars_needed * beats_per_bar(meter) * 60.0
                          / float(tempo))
        budget["chosen_tempo_seconds"] = int(round(chosen_seconds))
        budget["chosen_tempo_fits"] = (
            chosen_seconds <= ceiling + 1e-9)
        per = (bars_needed * beats_per_bar(meter)
               / budget["scan_syllables"]
               if budget["scan_syllables"] else None)
        if per is not None and per < 1.0:
            warnings.append(
                f"{per:.2f} beats per syllable at {bars_needed} bars: "
                "a melismatic style is very tight")
    return budget


def print_card(budget: dict, out: str | None) -> None:
    ref = budget.get("reference_window") or {}
    ref_txt = ""
    if ref.get("max_seconds") is not None:
        ref_txt = (f"; lyric reference window "
                   f"{ref.get('min_seconds')}-{ref.get('max_seconds')} s "
                   "(informational, not a ceiling)")
    print(f"[budget] {budget['letters']} letters -> "
          f"natural {round(budget['natural_seconds'])} s "
          f"({clock(budget['natural_seconds'])}){ref_txt}; "
          f"owner ceiling {budget['ceiling_seconds']} s "
          f"({clock(budget['ceiling_seconds'])})")
    print(f"[budget] {budget['bar_budget']} bars at "
          f"{tempo_text(budget['tempo'])} BPM in {budget['meter']}, "
          f"rounded to {budget['bars_per_phrase']}-bar phrases")
    if budget["syllables"]:
        print(f"[budget] ~{budget['syllables']} syllables, "
              f"~{budget['syllables_per_bar']} per bar "
              f"(estimate, over the whole budget)")
    for line in budget["warnings"]:
        print(f"[budget] note: {line}")
    table = budget.get("tempo_table") or []
    if table:
        print(f"[budget] room table for {budget['bars_needed']} bars "
              "(the scan's bar need)")
        print("tempo  bars  seconds  fits  syl/bar  beats/syl")
        for row in table:
            fits = "yes" if row["fits"] else "no"
            if row.get("recommended"):
                fits += " *"
            syl = (f"{row['syllables_per_bar']:.2f}"
                   if row.get("syllables_per_bar") is not None else "n/a")
            per = (f"{row['beats_per_syllable']:.2f}"
                   if row.get("beats_per_syllable") is not None else "n/a")
            print(f"{row['tempo']:5} {row['bars']:5} {row['seconds']:7} "
                  f"{fits:>5} {syl:>7} {per:>10}")
        rec = budget.get("recommended_tempo")
        lo, hi = budget.get("tempo_range") or ("?", "?")
        if rec is not None:
            print(f"[budget] recommended tempo: {rec} BPM "
                  "(the slowest fitting tempo in range)")
            chosen = budget.get("tempo")
            if (budget.get("chosen_tempo_fits")
                    and float(chosen) > float(rec)):
                print(f"[budget] note: chosen {tempo_text(chosen)} BPM is "
                      f"faster than the slowest fitting tempo {rec} BPM")
        else:
            print(f"[budget] no tempo in {tempo_text(lo)}-{tempo_text(hi)} "
                  f"fits the {budget['ceiling_seconds']} s owner ceiling at "
                  f"{budget['bars_needed']} bars.")
            print("[budget] no tempo in range fits: widen the tempo range, "
                  "accept an explicitly priced shorter_line trade naming "
                  "each cut line and cost, or raise the ceiling only with "
                  "the owner's approval; never silently cut bars or delete "
                  "a breath.")
    if out:
        print(f"[budget] wrote {out}")


def trade_card(budget: dict, scan: dict) -> str:
    """One card with the three ways out of a length conflict and their prices."""
    bars = int(budget["bars_needed"])
    ceiling = float(budget["ceiling_seconds"])
    tempo = float(budget["tempo"])
    meter = budget["meter"]
    beats = beats_per_bar(meter)
    syllables = int(budget.get("scan_syllables") or 0)
    lines = len(scan.get("lines") or [])
    chosen_s = float(budget.get("chosen_tempo_seconds") or 0)
    old_cost = (bars * beats / syllables) if syllables else None
    fit_tempo = int(math.ceil(bars * beats * 60.0 / ceiling - 1e-9))
    lo, hi = budget.get("tempo_range") or (90, 115)
    out = [
        (f"TRADE: {tempo_text(tempo)} BPM needs {bars} bars = "
         f"{int(round(chosen_s))} s; ceiling is {budget['ceiling_seconds']} s "
         f"(+{max(0, int(round(chosen_s - ceiling)))} s)."),
    ]
    if float(lo) <= fit_tempo <= float(hi):
        out.append(
            f"  1. widen tempo: the slowest fitting tempo is {fit_tempo} BPM "
            f"(inside {tempo_text(lo)}-{tempo_text(hi)}).")
    else:
        edge = "down" if fit_tempo < float(lo) else "up"
        new_lo = min(float(lo), float(fit_tempo)) if edge == "down" else float(lo)
        new_hi = max(float(hi), float(fit_tempo)) if edge == "up" else float(hi)
        out.append(
            f"  1. widen tempo: widen the range {tempo_text(lo)}-{tempo_text(hi)}"
            f" {edge} to {tempo_text(new_lo)}-{tempo_text(new_hi)} so the "
            f"slowest fitting tempo {fit_tempo} BPM is allowed.")
    need_s = int(round(chosen_s))
    out.append(
        f"  2. longer ceiling: keep all {bars} bars at {tempo_text(tempo)} BPM "
        f"and raise the ceiling {budget['ceiling_seconds']} s "
        f"({clock(ceiling)}) to {need_s} s ({clock(need_s)}).")
    fit_bars = max(1, int(math.floor(ceiling * tempo / (60.0 * beats)
                                     + 1e-9)))
    cut = max(0, bars - fit_bars)
    per_line = (cut / lines) if lines else None
    new_per_line = (fit_bars / lines) if lines else None
    per_text = (f", about {per_line:.2f} bar/line over {lines} lines"
                if per_line is not None else "")
    line_text = (f"; {new_per_line:.2f} bars/line"
                 if new_per_line is not None else "")
    if syllables:
        new_cost = fit_bars * beats / syllables
        cost_text = f"{new_cost:.2f} beats per syllable"
        if old_cost is not None:
            cost_text += f" (was {old_cost:.2f})"
    else:
        cost_text = "beats per syllable not measured"
    out.append(
        f"  3. shorter lines: cut {bars} -> {fit_bars} bars "
        f"(-{cut}{per_text}{line_text}); cost {cost_text}.")
    return "\n".join(out)


def write_budget(budget: dict, path: str, lyrics: str) -> None:
    record = {"lyrics": lyrics, **budget}
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Derive a lyric's length ceiling and bar budget.")
    ap.add_argument("--lyrics", required=True, help="lyrics file, tags allowed")
    ap.add_argument("--scan", default=None, metavar="SCAN",
                    help="lyrics_scan.json; adds the tempo room table")
    ap.add_argument("--tempo-min", type=float, default=90,
                    help="first tempo in the room table (default: 90)")
    ap.add_argument("--tempo-max", type=float, default=115,
                    help="last tempo in the room table (default: 115)")
    ap.add_argument("--step", type=float, default=1,
                    help="tempo step in the room table (default: 1)")
    ap.add_argument("--tempo", required=True, type=float,
                    help="the brief's tempo in BPM")
    ap.add_argument("--max-seconds", type=int, default=300,
                    help="owner maximum in seconds, the one hard ceiling "
                         "(default: 300)")
    ap.add_argument("--meter", required=True,
                    help="the brief's meter, e.g. 4/4")
    ap.add_argument("--quantile", type=float, default=DEFAULT_CAP_QUANTILE,
                    choices=[0.9, 0.95, 0.975],
                    help="p95 envelope by default")
    ap.add_argument("-o", "--out", default="budget.json",
                    help="write a budget/1 JSON here (default: budget.json)")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.lyrics):
        print(f"[bad_lyrics] missing {args.lyrics}", file=sys.stderr)
        return 2
    if args.tempo <= 0:
        print(f"[bad_tempo] {args.tempo:g} BPM is not a tempo", file=sys.stderr)
        return 2
    if beats_per_bar(args.meter) <= 0:
        print(f"[bad_meter] {args.meter} is not a meter", file=sys.stderr)
        return 2
    if args.step <= 0:
        print(f"[bad_step] {args.step:g} is not a step", file=sys.stderr)
        return 2
    if args.tempo_min > args.tempo_max:
        print(f"[bad_range] tempo-min {args.tempo_min:g} is above "
              f"tempo-max {args.tempo_max:g}", file=sys.stderr)
        return 2
    if not 30 <= args.max_seconds <= 1800:
        print(f"[bad_ceiling] max-seconds {args.max_seconds} must be in "
              "30..1800", file=sys.stderr)
        return 2
    scan = None
    if args.scan:
        if not os.path.isfile(args.scan):
            print(f"[bad_scan] missing {args.scan}", file=sys.stderr)
            return 2
        try:
            scan = json.loads(read_text(args.scan))
        except Exception as exc:
            print(f"[bad_scan] bad scan {args.scan}: {exc}", file=sys.stderr)
            return 2

    text = read_text(args.lyrics)
    budget = build(text, args.tempo, args.meter, float(args.quantile),
                   scan=scan, tempo_min=float(args.tempo_min),
                   tempo_max=float(args.tempo_max), step=float(args.step),
                   max_seconds=float(args.max_seconds))
    if not budget["letters"]:
        print("[bad_lyrics] no Arabic letters in "
              f"{args.lyrics}", file=sys.stderr)
        return 2

    # The room table is always written before any exit, including a no-fit
    # exit.  A failed check must still leave its evidence on disk.
    if args.out:
        write_budget(budget, args.out, args.lyrics)
    print_card(budget, args.out)

    if scan is not None and not budget.get("chosen_tempo_fits"):
        print(trade_card(budget, scan))
        rec = budget.get("recommended_tempo")
        if rec is not None:
            print(f"[budget] {tempo_text(args.tempo)} BPM does not fit "
                  f"{budget['bars_needed']} bars: "
                  f"{budget['chosen_tempo_seconds']} s exceeds the "
                  f"{budget['ceiling_seconds']} s ceiling. "
                  f"The slowest fitting tempo in range is {rec} BPM.",
                  file=sys.stderr)
        else:
            print(f"[budget] {tempo_text(args.tempo)} BPM does not fit "
                  f"{budget['bars_needed']} bars: "
                  f"{budget['chosen_tempo_seconds']} s exceeds the "
                  f"{budget['ceiling_seconds']} s ceiling. "
                  "Choose one of the three TRADE choices.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
