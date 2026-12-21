#!/usr/bin/env python3
"""save_lyrics.py - save the owner's words verbatim before any edit.

Usage:
    python3 save_lyrics.py <song-dir> --from input.txt
    python3 save_lyrics.py <song-dir> --lyrics-file lyrics.txt
    python3 save_lyrics.py <song-dir> --text "..."
    python3 save_lyrics.py <song-dir> --from input.txt --lyrics-file words.txt

The owner's lyric bytes, including section tags and performance cues, are
written to lyrics.txt.  source.json carries the sha256 and byte count.
lyrics_working.txt is a byte-identical copy for the composer to edit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

SEP_RE = re.compile(r"^\s*---\s*$")
HEADER_RE = re.compile(r"^\s*\[([^\]|]+?)(?:\s*\|\s*([^\]]*))?\]\s*$")
SECTION_WORDS = (
    "lyrics", "verse", "chorus", "intro", "outro", "bridge", "pre-chorus",
    "prechorus", "interlude", "hook", "refrain", "coda", "tag", "break",
    "instrumental",
)


def _is_section_header(line: str) -> tuple[bool, bool]:
    """Return (recognized, drop_line).  ``[Lyrics]`` is a delimiter heading."""
    m = HEADER_RE.match(line.strip())
    if not m:
        return False, False
    name = m.group(1).strip().lower()
    recognized = any(name == word or name.startswith(word + " ")
                     or name.startswith(word + "-")
                     or name.startswith(word + "_")
                     or (word == "verse" and name.startswith("verse")
                         and (len(name) == 5 or name[5].isdigit()))
                     or (word == "chorus" and name.startswith("chorus")
                         and (len(name) == 6 or name[6].isdigit()))
                     for word in SECTION_WORDS)
    if not recognized:
        return False, False
    return True, name == "lyrics"


def _strip_lyrics_heading(style: str) -> str:
    """Drop a standalone ``Lyrics:`` delimiter line from the style part."""
    kept = []
    for line in style.splitlines(keepends=True):
        if line.strip().lower() in ("lyrics", "lyrics:"):
            continue
        kept.append(line)
    return "".join(kept)


def split_paste(text: str) -> tuple[str, str] | None:
    """Return (style, lyrics) at one --- or the first clear section header.

    Ambiguous input returns None and the caller writes nothing.
    """
    lines = text.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if SEP_RE.match(line)]
    if len(hits) == 1:
        i = hits[0]
        return _strip_lyrics_heading("".join(lines[:i])), "".join(lines[i + 1:])
    if len(hits) > 1:
        return None
    headers = []
    for i, line in enumerate(lines):
        ok, drop = _is_section_header(line)
        if ok:
            headers.append((i, drop))
    if not headers:
        return None
    # A recognised header inside the first non-empty line with no style
    # before it is still a lyrics-only paste (style empty).
    i, drop = headers[0]
    style = _strip_lyrics_heading("".join(lines[:i]))
    lyric_lines = lines[i + 1:] if drop else lines[i:]
    return style, "".join(lyric_lines)


def write_verbatim(song_dir: str, lyric_text: str, source_label: str) -> dict:
    os.makedirs(song_dir, exist_ok=True)
    path = os.path.join(song_dir, "lyrics.txt")
    raw = lyric_text.encode("utf-8")
    with open(path, "wb") as f:
        f.write(raw)
    with open(os.path.join(song_dir, "lyrics_working.txt"), "wb") as f:
        f.write(raw)
    meta = {
        "schema": "lyrics_source/1",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "source": source_label,
    }
    with open(os.path.join(song_dir, "source.json"), "w",
              encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="save_lyrics.py")
    ap.add_argument("song_dir")
    ap.add_argument("--from", dest="from_file", default=None,
                    help="owner's paste, with style before a --- line")
    ap.add_argument("--lyrics-file", default=None,
                    help="file containing lyric text only")
    ap.add_argument("--text", default=None,
                    help="lyric text supplied directly")
    args = ap.parse_args(argv)
    given = [bool(args.from_file), bool(args.lyrics_file), args.text is not None]
    if sum(given) != 1 and not (args.from_file and args.lyrics_file):
        print("[lyrics] give one of --from, --lyrics-file or --text "
              "(or --from plus --lyrics-file)", file=sys.stderr)
        return 2
    if args.lyrics_file:
        try:
            with open(args.lyrics_file, encoding="utf-8") as f:
                text = f.read()
        except OSError as exc:
            print(f"[lyrics] cannot read --lyrics-file: {exc}", file=sys.stderr)
            return 2
        label = args.lyrics_file
        style = None
    elif args.text is not None:
        text = args.text
        label = "--text"
        style = None
    else:
        try:
            with open(args.from_file, encoding="utf-8") as f:
                paste = f.read()
        except OSError as exc:
            print(f"[lyrics] cannot read --from: {exc}", file=sys.stderr)
            return 2
        split = split_paste(paste)
        if split is None:
            print("[lyrics] cannot find one clear --- separator or section "
                  "header between style and lyrics; pass --lyrics-file PATH "
                  "or --text TEXT. No lyrics.txt was written.", file=sys.stderr)
            return 2
        style, text = split
        label = args.from_file
    if not text.strip():
        print("[lyrics] the lyric text is empty; no lyrics.txt was written",
              file=sys.stderr)
        return 2
    os.makedirs(args.song_dir, exist_ok=True)
    if style is not None and style.strip():
        with open(os.path.join(args.song_dir, "style.txt"), "w",
                  encoding="utf-8") as f:
            f.write(style)
    meta = write_verbatim(args.song_dir, text, label)
    print(f"[lyrics] saved {meta['bytes']} bytes sha256 {meta['sha256'][:12]} "
          f"to {os.path.join(args.song_dir, 'lyrics.txt')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
