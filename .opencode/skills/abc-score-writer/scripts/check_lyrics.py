#!/usr/bin/env python3
"""check_lyrics.py - the words are fixed, the layout is free.

Reads ``lyrics.txt`` (source) and ``lyrics_working.txt`` (composer layout).
Tags, punctuation, line breaks and whitespace may change.  The word sequence
may not.  Tashkeel (the vowel marks) is text: a re-typed mark does not block
delivery, but the check names it so the composer can restore the source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata

TAG_RE = re.compile(r"\[[^\]]*\]")
SECTION_RE = re.compile(r"^\s*\[([^\]|]+?)(?:\s*\|[^\]]*)?\]\s*$")
ARABIC_LETTER = "\u0621-\u064A\u066E-\u06D3\u06FA-\u06FF"
WORD_CHAR_RE = re.compile(rf"[{ARABIC_LETTER}A-Za-z0-9\u064B-\u065F\u0670\u0640]")
TATWEEL = "\u0640"
# Tashkeel and tatweel, for the comparison only.  U+0653..U+0655 stay: they
# are the hamza and madda that make أ, إ and آ distinct letters, not vowels.
TASHKEEL = set(chr(c) for c in list(range(0x064B, 0x0653))
               + [0x0670] + list(range(0x0656, 0x0660))
               + list(range(0x06D6, 0x06EE))) | {TATWEEL}


class Token:
    __slots__ = ("raw", "bare", "body", "line", "section")

    def __init__(self, raw, line, section):
        self.raw = raw
        self.bare = bare_form(raw)
        self.body = raw.replace(TATWEEL, "")
        self.line = line
        self.section = section


def bare_form(word: str) -> str:
    """Drop tashkeel and tatweel for the comparison only.

    Canonical normalization only: no letter is substituted, so أ, ا and ى
    stay distinct.
    """
    word = unicodedata.normalize("NFC", word)
    word = "".join(ch for ch in word if ch not in TASHKEEL)
    return unicodedata.normalize("NFC", word)


def section_name(tag: str) -> str:
    name = tag.split("|", 1)[0].strip().lower()
    name = re.sub(r"[^a-z0-9\u0600-\u06FF]+", "_", name).strip("_")
    return name or "section"


def extract(text: str) -> list[Token]:
    tokens: list[Token] = []
    section = "source"
    for line_no, line in enumerate(text.splitlines(), 1):
        line = unicodedata.normalize("NFC", line)
        m = SECTION_RE.match(line)
        if m:
            section = section_name(m.group(1))
            continue
        line = TAG_RE.sub(" ", line)
        word: list[str] = []
        for ch in line:
            if WORD_CHAR_RE.match(ch):
                word.append(ch)
            elif word:
                tokens.append(Token("".join(word), line_no, section))
                word = []
        if word:
            tokens.append(Token("".join(word), line_no, section))
    return tokens


def where(token: Token) -> str:
    return f"{token.section} line {token.line}"


def first_break(source: list[Token], working: list[Token]) -> str | None:
    n = min(len(source), len(working))
    for i in range(n):
        if source[i].bare == working[i].bare:
            continue
        s, w = source[i], working[i]
        later = {t.bare for t in working[i + 1:]}
        earlier = {t.bare for t in source[i + 1:]}
        if s.bare in later or w.bare in earlier:
            kind = "moved"
        else:
            kind = "changed"
        return (f"[lyrics_changed] word {i + 1} {kind} "
                f"({where(s)})")
    if len(source) > len(working):
        s = source[n]
        return (f"[lyrics_changed] word {n + 1} dropped "
                f"({where(s)})")
    if len(working) > len(source):
        w = working[n]
        return (f"[lyrics_changed] word {n + 1} added "
                f"({where(w)})")
    return None


def tashkeel_differences(source: list[Token], working: list[Token]) -> list[str]:
    out = []
    for i, (s, w) in enumerate(zip(source, working), 1):
        if s.body == w.body:
            continue
        out.append(f"[tashkeel_changed] word {i}: source \u00ab{s.raw}\u00bb "
                   f"working \u00ab{w.raw}\u00bb \u2014 restore the marks")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check_lyrics.py")
    ap.add_argument("song_dir", nargs="?", default=None)
    ap.add_argument("--source", default=None)
    ap.add_argument("--working", default=None)
    args = ap.parse_args(argv)

    if args.song_dir:
        source_path = os.path.join(args.song_dir, "lyrics.txt")
        working_path = os.path.join(args.song_dir, "lyrics_working.txt")
        record_path = os.path.join(args.song_dir, "source.json")
        if not os.path.exists(record_path):
            print("[source_missing] save_lyrics.py must save the owner's "
                  "words before the check; missing source.json",
                  file=sys.stderr)
            return 1
        try:
            with open(record_path, encoding="utf-8") as f:
                record = json.load(f)
            want = record.get("sha256")
            nbytes = int(record.get("bytes"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            print(f"[source_changed] source.json is not readable: {exc}",
                  file=sys.stderr)
            return 1
        if not os.path.exists(source_path):
            print(f"[source_changed] missing {source_path}", file=sys.stderr)
            return 1
        with open(source_path, "rb") as f:
            raw = f.read()
        if hashlib.sha256(raw).hexdigest() != want or len(raw) != nbytes:
            print("[source_changed] lyrics.txt differs from the saved source "
                  "in source.json; save the owner's words again with "
                  "save_lyrics.py", file=sys.stderr)
            return 1
    else:
        source_path = args.source or "lyrics.txt"
        working_path = args.working or "lyrics_working.txt"

    if not os.path.exists(source_path):
        print(f"[lyrics_error] missing {source_path}", file=sys.stderr)
        return 1
    if not os.path.exists(working_path):
        print(f"[lyrics_error] missing {working_path}; copy lyrics.txt to "
              "lyrics_working.txt before the check", file=sys.stderr)
        return 1

    with open(source_path, encoding="utf-8") as f:
        source_text = f.read()
    with open(working_path, encoding="utf-8") as f:
        working_text = f.read()

    source = extract(source_text)
    working = extract(working_text)

    break_line = first_break(source, working)
    if break_line:
        print(break_line, file=sys.stderr)
        return 1

    for line in tashkeel_differences(source, working):
        print(line)

    print("[lyrics] ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
