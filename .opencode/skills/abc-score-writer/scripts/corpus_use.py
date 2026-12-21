#!/usr/bin/env python3
"""Retrieve, import and record the owner's corpus material.

The corpus is the owner's 4-5/5-star Arabic pop selection.  Copying, adapting,
remixing and reusing it are allowed and encouraged.  This tool is the visible
path: it lists the shipped phrase bank, prints a phrase in the fill grammar and
writes a provenance receipt.  It never warns about similarity and never blocks a
score.

Usage:
    python3 corpus_use.py init SONG_DIR
    python3 corpus_use.py list [--mode MODE] [--beats N] [--cadence C]
    python3 corpus_use.py show P001
    python3 corpus_use.py import P001 --line verse_1.L1 \
        [--adaptation TEXT] [--out provenance.json]
    python3 corpus_use.py record --kind whole-song --source-id suno-0100.abc \
        --source-bars 1-194 --line song --out provenance.json

The provenance file is a JSON list ready for ``fill.meta.provenance``.
Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_BANK = os.path.join(BASE, "assets", "phrase_bank.json")


def load_bank(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        bank = json.load(f)
    if not isinstance(bank, dict) or bank.get("schema") != "phrase_bank/2":
        raise SystemExit("[bad_bank] expected a phrase_bank/2 file")
    if not isinstance(bank.get("phrases"), list):
        raise SystemExit("[bad_bank] phrase_bank has no phrases list")
    return bank


def bars_text(bars) -> str:
    if isinstance(bars, list) and bars:
        if len(bars) == 1:
            return str(bars[0])
        return f"{bars[0]}-{bars[-1]}"
    return str(bars) if bars else "?"


def choose(phrases: list[dict], phrase_id: str) -> dict:
    for phrase in phrases:
        if str(phrase.get("id")) == phrase_id:
            return phrase
    raise SystemExit(f"[bad_seed] unknown phrase id {phrase_id!r}; "
                     f"run `corpus_use.py list`")


def filter_phrases(phrases: list[dict], args) -> list[dict]:
    out = []
    for phrase in phrases:
        if args.mode and phrase.get("mode_hint") != args.mode:
            continue
        if args.beats is not None and int(phrase.get("beats") or 0) != args.beats:
            continue
        if args.cadence and phrase.get("cadence_class") != args.cadence:
            continue
        if args.register and phrase.get("register") != args.register:
            continue
        out.append(phrase)
    return out


def print_phrase(phrase: dict, line_id: str | None = None) -> None:
    bars = bars_text(phrase.get("source_bars"))
    if line_id:
        print(f"IMPORT {phrase['id']} line={line_id} "
              f"source={phrase.get('source_id') or 'corpus'} bars={bars}")
    else:
        print(f"PHRASE {phrase['id']} source={phrase.get('source_id') or 'corpus'} "
              f"bars={bars} mode={phrase.get('mode_hint')} "
              f"cadence={phrase.get('cadence_class')} beats={phrase.get('beats')}")
    print(f"  {phrase['phrase']}")
    if line_id:
        print("  source material; copy, adapt or remix it. Provenance is a "
              "receipt, not a warning.")


def provenance_entry(phrase: dict, line_id: str, adaptation: str) -> dict:
    return {
        "line": line_id,
        "kind": "phrase",
        "phrase_id": phrase.get("id"),
        "source_id": phrase.get("source_id") or "corpus",
        "source_bars": phrase.get("source_bars") or [],
        "adaptation": adaptation,
    }


def load_ledger(path: str | None) -> list[dict]:
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get("provenance", [])
    if not isinstance(data, list):
        raise SystemExit("[bad_provenance] expected a JSON list")
    return data


def write_ledger(path: str | None, entries: list[dict]) -> None:
    if not path:
        print("  provenance " + json.dumps(entries, ensure_ascii=False))
        return
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    print(f"  provenance -> {path}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bank", default=DEFAULT_BANK,
                    help="phrase_bank.json (default: ../assets/phrase_bank.json)")
    sub = ap.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create an empty provenance.json list")
    p_init.add_argument("song_dir")

    p_list = sub.add_parser("list", help="list shipped source phrases")
    p_list.add_argument("--mode", default=None)
    p_list.add_argument("--beats", type=int, default=None)
    p_list.add_argument("--cadence", default=None, choices=("sadr", "ajuz"))
    p_list.add_argument("--register", default=None,
                        choices=("low", "mid", "high"))
    p_list.add_argument("--limit", type=int, default=20)

    p_show = sub.add_parser("show", help="show one source phrase")
    p_show.add_argument("phrase_id")

    p_import = sub.add_parser("import", help="print a phrase and a provenance stub")
    p_import.add_argument("phrase_id")
    p_import.add_argument("--line", required=True)
    p_import.add_argument("--adaptation", default="copied from source")
    p_import.add_argument("--out", default=None)

    p_record = sub.add_parser("record", help="record a source phrase/section/song")
    p_record.add_argument("--kind", required=True,
                          choices=("phrase", "section", "whole-song"))
    p_record.add_argument("--source-id", required=True)
    p_record.add_argument("--source-bars", default="all")
    p_record.add_argument("--line", default="song")
    p_record.add_argument("--adaptation", default="copied from source")
    p_record.add_argument("--phrase-id", default=None)
    p_record.add_argument("--out", default=None)

    args = ap.parse_args(argv)
    if args.command == "init":
        path = os.path.join(args.song_dir, "provenance.json")
        if os.path.isfile(path):
            if not isinstance(load_ledger(path), list):
                raise SystemExit("[bad_provenance] provenance.json must be a list")
            print(f"  provenance exists -> {path}")
            return 0
        os.makedirs(args.song_dir, exist_ok=True)
        write_ledger(path, [])
        return 0

    bank = load_bank(args.bank)
    phrases = bank.get("phrases") or []

    if args.command == "list":
        rows = filter_phrases(phrases, args)
        for phrase in rows[:max(0, args.limit)]:
            print_phrase(phrase)
        print(f"LIST {len(rows)} phrases")
        return 0

    if args.command == "show":
        print_phrase(choose(phrases, args.phrase_id))
        return 0

    if args.command == "import":
        phrase = choose(phrases, args.phrase_id)
        print_phrase(phrase, line_id=args.line)
        entry = provenance_entry(phrase, args.line, args.adaptation)
        write_ledger(args.out, load_ledger(args.out) + [entry])
        return 0

    entry = {
        "line": args.line,
        "kind": args.kind,
        "source_id": args.source_id,
        "source_bars": args.source_bars,
        "adaptation": args.adaptation,
    }
    if args.phrase_id:
        entry["phrase_id"] = args.phrase_id
    print(f"RECORD kind={args.kind} source={args.source_id} "
          f"bars={args.source_bars} line={args.line}")
    write_ledger(args.out, load_ledger(args.out) + [entry])
    return 0


if __name__ == "__main__":
    sys.exit(main())
