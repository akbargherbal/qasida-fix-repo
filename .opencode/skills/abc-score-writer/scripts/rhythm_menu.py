#!/usr/bin/env python3
"""rhythm_menu.py -- offer the corpus bar rhythms that fit each sung bar.

The skeleton already says how many syllables every sung bar carries.  This tool
reads that count and lists the bar rhythms the corpus uses with the same count
at the same meter, most common first.  It chooses nothing: the composer may copy
a shape, bend it, or ignore the whole page.

A bar whose syllable count the corpus barely uses is still covered; the card
prints how many corpus bars use that count, and a count with no exact shape
falls back to the nearest one, marked ``fallback``.

Usage:
    python3 scripts/rhythm_menu.py --skeleton blueprint_skeleton.json \\
        --vocab assets/rhythm_vocab.json --out rhythm_menu.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lyric_duration import beats_per_bar  # noqa: E402

SCHEMA = "rhythm_menu/1"
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_VOCAB = os.path.join(BASE, "assets", "rhythm_vocab.json")
RANGE_RE = re.compile(r":(\d+)-(\d+)")
PLAIN_RE = re.compile(r"^\s*(\d+)\s*$")


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"[bad_json] {path} is not an object")
    return data


def syllables_in(syl) -> int:
    """Syllables in a bar's ``syl`` value: a range, a list of ranges, or a count."""
    if isinstance(syl, int) and not isinstance(syl, bool):
        return max(0, syl)
    text = str(syl or "")
    total = 0
    for first, last in RANGE_RE.findall(text):
        a, b = int(first), int(last)
        if b >= a:
            total += b - a + 1
    if total:
        return total
    hit = PLAIN_RE.match(text)
    return int(hit.group(1)) if hit else 0


def meter_of(section: dict, bar: dict, meta: dict) -> str:
    return str(bar.get("meter") or section.get("meter")
               or meta.get("meter") or "4/4")


def meter_block(vocab: dict, meter: str) -> dict | None:
    blocks = vocab.get("meters") or {}
    if meter in blocks:
        return blocks[meter]
    beats = beats_per_bar(meter)
    for block in blocks.values():
        if abs(float(block.get("bar_beats") or 0) - beats) < 1e-6:
            return block
    return None


def nearest(counts: list[int], wanted: int) -> int | None:
    if not counts:
        return None
    return min(counts, key=lambda value: (abs(value - wanted), value))


def build(skeleton: dict, vocab: dict) -> dict:
    meta = skeleton.get("meta") or {}
    rows: list[dict] = []
    with_shape = 0
    fallback_bars = 0
    instrumental = 0
    blocks: dict[str, dict] = {}
    global_bar = 0
    for section in skeleton.get("sections") or []:
        for index, bar in enumerate(section.get("bars") or []):
            global_bar += 1
            syl = bar.get("syl")
            if not syl:
                instrumental += 1
                continue
            wanted = syllables_in(syl)
            if wanted <= 0:
                instrumental += 1
                continue
            meter = meter_of(section, bar, meta)
            if meter not in blocks:
                found = meter_block(vocab, meter)
                if found is None:
                    raise SystemExit(
                        f"[no_meter] the rhythm menu has no {meter} shapes; "
                        "write this bar without the menu.")
                blocks[meter] = found
            table = blocks[meter].get("shapes") or []
            exact = [row for row in table if row["syllables"] == wanted]
            chosen = exact
            matched = wanted
            fallback = False
            if not chosen:
                counts = sorted({row["syllables"] for row in table})
                matched = nearest(counts, wanted)
                chosen = [row for row in table if row["syllables"] == matched]
                fallback = True
                fallback_bars += 1
            shapes = [{"rhythm": row["rhythm"], "count": row["count"]}
                      for row in chosen]
            if shapes:
                with_shape += 1
            rows.append({
                "section": section.get("id"),
                "bar": index + 1,
                "global_bar": global_bar,
                "meter": meter,
                "syllables": wanted,
                "matched_syllables": matched,
                "fallback": fallback,
                "shapes": shapes,
            })
    meters = sorted({row["meter"] for row in rows})
    return {
        "schema": SCHEMA,
        "meters": meters,
        "counts": {
            "sung_bars": len(rows),
            "with_shape": with_shape,
            "fallback": fallback_bars,
            "instrumental": instrumental,
        },
        "bars": rows,
    }


def print_card(menu: dict, vocab: dict, out: str | None) -> None:
    counts = menu["counts"]
    print(f"[menu] {counts['sung_bars']} sung bars, "
          f"{counts['with_shape']} with a shape, "
          f"{counts['fallback']} fallback, "
          f"{counts['instrumental']} instrumental")
    for meter in menu["meters"]:
        block = meter_block(vocab, meter) or {}
        table = block.get("shapes") or []
        corpus_bars = block.get("sung_bars") or 0
        rows = [row for row in menu["bars"] if row["meter"] == meter]
        by_count = Counter(row["syllables"] for row in rows)
        for syllables in sorted(by_count):
            shapes = [row for row in table if row["syllables"] == syllables]
            if not shapes:
                continue
            used = sum(row["count"] for row in shapes)
            head = " | ".join(f'"{row["rhythm"]}"' for row in shapes[:3])
            more = "" if len(shapes) <= 3 else f" | +{len(shapes) - 3} more"
            print(f"[menu] {meter} {syllables} syllables in "
                  f"{by_count[syllables]} bars; {len(shapes)} shapes in "
                  f"{used} of {corpus_bars} corpus bars: {head}{more}")
    if out:
        print(f"[menu] wrote {out}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="List the corpus bar rhythms that fit every sung bar.")
    ap.add_argument("--skeleton", required=True, help="blueprint_skeleton.json")
    ap.add_argument("--vocab", default=DEFAULT_VOCAB,
                    help="rhythm_vocab.json")
    ap.add_argument("-o", "--out", default=None,
                    help="write a rhythm_menu/1 JSON here (default: print only)")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.skeleton):
        print(f"[bad_skeleton] missing {args.skeleton}", file=sys.stderr)
        return 2
    if not os.path.isfile(args.vocab):
        print(f"[bad_vocab] missing {args.vocab}", file=sys.stderr)
        return 2
    try:
        skeleton = load_json(args.skeleton)
        vocab = load_json(args.vocab)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[bad_json] {exc}", file=sys.stderr)
        return 2
    if vocab.get("schema") != "rhythm_vocab/1":
        print(f"[bad_vocab] {args.vocab} is not rhythm_vocab/1",
              file=sys.stderr)
        return 2

    try:
        menu = build(skeleton, vocab)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not menu["meters"]:
        print("[menu] no sung bars; nothing to offer")
        return 0

    if args.out:
        folder = os.path.dirname(os.path.abspath(args.out))
        os.makedirs(folder, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(menu, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print_card(menu, vocab, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
