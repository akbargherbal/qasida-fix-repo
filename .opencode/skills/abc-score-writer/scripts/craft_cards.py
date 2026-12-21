#!/usr/bin/env python3
"""Print the short craft cards before the model writes melody/ins/arrangement.

The card file is static behavior evidence. It never gates delivery and the
run needs no reference file; cards are craft standards, not templates.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARDS = os.path.join(BASE, "assets", "craft_cards.json")


def load_cards(path: str = CARDS) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("schema") != "craft_cards/1":
        raise SystemExit("[craft_cards] expected schema craft_cards/1")
    return data


def _when(card: dict) -> str:
    when = str(card.get("when") or "writing").strip()
    return when if when.startswith("before ") else "before " + when


def render(card: dict) -> str:
    out = [f"CRAFT CARD {card['id']} — {card['name']} ({_when(card)})"]
    for row in card.get("witness") or []:
        label = f" [{row['label']}]" if row.get("label") else ""
        out.append(f"  bar {row.get('bar', '?')}{label}: vocal {row.get('vocal', '-')} | ins {row.get('ins', '-')}")
    out.append(f"  Notice: {card.get('notice', '')}")
    out.append(f"  What not to copy: {card.get('not_copy', '')}")
    out.append(f"  Question: {card.get('question', '')}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_show = sub.add_parser("show", help="print named card(s)")
    p_show.add_argument("ids", nargs="+")
    p_list = sub.add_parser("list", help="list card ids and names")
    p_init = sub.add_parser("init", help="create the empty decision record")
    p_init.add_argument("--song-dir", required=True)
    a = ap.parse_args(argv)
    data = load_cards()
    by_id = {c["id"]: c for c in data["cards"]}
    if a.cmd == "list":
        for c in data["cards"]:
            print(f"{c['id']}: {c['name']} ({_when(c)})")
        print("Craft cards are expected standards; write one reason if you depart.")
        return 0
    if a.cmd == "init":
        work = os.path.join(a.song_dir, "16_work")
        path = os.path.join(work, "craft_decisions.json")
        if os.path.exists(path):
            print(path)
            return 0
        os.makedirs(work, exist_ok=True)
        record = {
            "answers": [
                {"card": c["id"], "question": c.get("question", ""),
                 "answer": "", "where": ""}
                for c in data["cards"]
            ],
            "deviations": [],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(path)
        return 0
    for cid in a.ids:
        if cid not in by_id:
            print(f"[craft_cards] unknown card {cid!r}; known: "
                  + ", ".join(sorted(by_id)), file=sys.stderr)
            return 2
        print(render(by_id[cid]))
        print()
    print("Craft cards are expected standards, not gates or note templates. "
          "Write the answers or one departure reason in 16_work/craft_decisions.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
