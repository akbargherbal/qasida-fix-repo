#!/usr/bin/env python3
"""Zip one song folder into ``out.zip`` in delivery or full-review mode.

Delivery (the default) uses the short path: source words, brief, budget, scan,
auto form, intake, skeleton, melody, fill, score, validation, compact
``report.json``, provenance, trace and work files.  Full review adds the paper
slots and runs ``paper.py check``.

Folder names are fixed.  The archive prefixes each name with a two-digit slot
so the zip lists in pipeline order; a skipped optional file leaves a gap rather
than renumbering the rest.

Delivery slots::

    00_lyrics.txt            00_source.json
    01_lyrics_working.txt
    02_brief.json            02_budget.json
    04_form_plan.json
    05_lyrics_scan.json
    06_intake.json
    07_blueprint_skeleton.json
    08_melody.json           08_fill.json
    09_song.abc
    10_song.report.json      10_craft.json          (optional)
    11_song.validation.abc
    12_report.json
    14_provenance.json
    15_trace.jsonl
    16_work/...              every other agent-written file
    judge.md                 one-page owner review, beside out.zip, never in the zip

Full review also requires the owner pages and paper artifacts::

    02_brief.md
    03_shape.json            03_shape.md
    04_plan.json
    10_song.report.json      10_craft.json
    12_record.json           12_record.md
    13_read_back.json        13_read_back.md

Before writing, delivery runs the source-word and mechanical report gates;
full review also runs ``paper.py check``.  A broken gate prints one line and
writes no zip.  ``brief.json`` ``mode: "full_review"`` or ``--full-review``
selects full review.

Usage:
    python3 package_out.py --song-dir song -o out.zip [--full-review]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone

SCRIPTS = os.path.dirname(os.path.abspath(__file__))

# (slot, folder name, archive name, legacy_required).  The fourth column is
# kept for old callers; required files are selected per mode below.
SLOTS = [
    ("00", "lyrics.txt", "lyrics.txt", True),
    ("00", "source.json", "source.json", True),
    ("01", "lyrics_working.txt", "lyrics_working.txt", True),
    ("02", "brief.json", "brief.json", True),
    ("02", "brief.md", "brief.md", True),
    ("02", "budget.json", "budget.json", False),
    ("03", "shape.json", "shape.json", True),
    ("03", "shape.md", "shape.md", True),
    ("04", "form_plan.json", "form_plan.json", True),
    ("04", "plan.json", "plan.json", False),
    ("05", "lyrics_scan.json", "lyrics_scan.json", True),
    ("06", "intake.json", "intake.json", True),
    ("07", "blueprint_skeleton.json", "blueprint_skeleton.json", True),
    ("08", "melody.json", "melody.json", False),
    ("08", "lines.json", "lines.json", False),
    ("08", "fill.json", "fill.json", True),
    ("09", "song.abc", "song.abc", True),
    ("10", "song.report.json", "song.report.json", False),
    ("10", "craft.json", "craft.json", False),
    ("11", "song.validation.abc", "song.validation.abc", True),
    ("12", "report.json", "report.json", False),
    ("12", "record.json", "record.json", True),
    ("12", "record.md", "record.md", True),
    ("13", "read_back.json", "read_back.json", True),
    ("13", "read_back.md", "read_back.md", True),
    ("14", "provenance.json", "provenance.json", True),
]

SHARED_REQUIRED = {
    "lyrics.txt", "source.json", "lyrics_working.txt", "brief.json",
    "form_plan.json", "lyrics_scan.json", "intake.json",
    "blueprint_skeleton.json", "fill.json", "song.abc",
    "song.validation.abc", "provenance.json",
}
DELIVERY_REQUIRED = SHARED_REQUIRED | {
    "budget.json", "melody.json", "report.json",
}
FULL_REVIEW_REQUIRED = SHARED_REQUIRED | {
    "brief.md", "shape.json", "shape.md", "plan.json",
    "song.report.json", "craft.json", "record.json", "record.md",
    "read_back.json", "read_back.md",
}
PAPER_ONLY = {
    "brief.md", "shape.json", "shape.md", "plan.json",
    "record.json", "record.md", "read_back.json", "read_back.md",
}

TRACE = "trace.jsonl"
JUDGE_PAGE = "judge.md"
WORK_PREFIX = "16_work/"


def archive_name(prefix: str, name: str) -> str:
    return f"{prefix}_{name}"


def mode_of(song_dir: str, full_review: bool = False) -> str:
    """Return ``delivery`` or ``full_review``; the CLI flag overrides."""
    if full_review:
        return "full_review"
    path = os.path.join(song_dir, "brief.json")
    try:
        with open(path, encoding="utf-8") as f:
            brief = json.load(f)
    except (OSError, json.JSONDecodeError):
        return "delivery"
    if isinstance(brief, dict) and brief.get("mode") == "full_review":
        return "full_review"
    return "delivery"


def slots_for(mode: str) -> list[tuple]:
    """The slot rows that travel in this mode."""
    if mode == "full_review":
        return list(SLOTS)
    return [row for row in SLOTS if row[1] not in PAPER_ONLY]


def slot_names(mode: str = "delivery") -> set[str]:
    return {name for _prefix, name, _arc, _required in slots_for(mode)}


def required_for(mode: str) -> set[str]:
    return FULL_REVIEW_REQUIRED if mode == "full_review" else DELIVERY_REQUIRED


def required_archive_names(mode: str = "delivery") -> list[str]:
    """The archive names a complete package must carry, for reports."""
    required = required_for(mode)
    names = [archive_name(prefix, name)
             for prefix, name, _arc, _required in slots_for(mode)
             if name in required]
    names.extend(["15_trace.jsonl", "16_work/"])
    return names


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def skill_version() -> str:
    """The metadata.version in SKILL.md, which always sits beside scripts/."""
    path = os.path.join(os.path.dirname(SCRIPTS), "SKILL.md")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        fm = re.match(r"---\n(.*?)\n---", text, re.S)
        front = fm.group(1) if fm else ""
        in_meta = False
        for line in front.splitlines():
            if re.match(r"^metadata:\s*$", line):
                in_meta = True
                continue
            if in_meta:
                if line and not line[0].isspace():
                    in_meta = False
                else:
                    hit = re.match(r"\s+version:\s*\"?([^\"\s]+)", line)
                    if hit:
                        return hit.group(1)
        hit = re.search(r'^version:\s*"?([^"\s]+)', front, re.M)
        if hit:
            return hit.group(1)
    except OSError:
        pass
    return "unknown"


def work_files(song_dir: str, out: str, mode: str = "delivery") -> list[str]:
    """Agent-written files in the song folder, relative and sorted."""
    slots = slot_names(mode)
    skip_dirs = {".git", "__pycache__", ".pytest_cache"}
    out_abs = os.path.abspath(out)
    found = []
    for root, dirs, files in os.walk(song_dir):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, song_dir)
            if (rel in slots or rel in (TRACE, JUDGE_PAGE)
                    or name.endswith(".tmp")
                    or name.lower().endswith(".zip")):
                continue
            if mode != "full_review" and rel in PAPER_ONLY:
                continue
            if os.path.abspath(path) == out_abs:
                continue
            found.append(rel)
    return sorted(found)


def work_arc(rel: str) -> str:
    """The archive name for an agent file, with one ``16_work/`` at most."""
    rel = rel.replace(os.sep, "/")
    if rel.startswith(WORK_PREFIX):
        return rel
    return WORK_PREFIX + rel


def provenance_is_ledger(path: str) -> bool:
    """A ledger is a list; ``{}`` is the 0.3.3 empty file that taught nothing."""
    try:
        with open(path, encoding="utf-8") as f:
            return isinstance(json.load(f), list)
    except (OSError, json.JSONDecodeError):
        return False


def write_trace(song_dir: str, out: str, mode: str = "delivery",
                gates: dict | None = None) -> str:
    """Write trace.jsonl: the run record the zip carries."""
    path = os.path.join(song_dir, TRACE)
    inputs = {}
    for name in ("input.txt", "lyrics.txt", "lyrics_working.txt", "brief.json"):
        candidate = os.path.join(song_dir, name)
        if os.path.isfile(candidate):
            inputs[name] = sha256(candidate)
    lines = [{
        "schema": "trace/1",
        "tool": "package_out.py",
        "mode": mode,
        "version": skill_version(),
        "at": datetime.now(timezone.utc).replace(microsecond=0)
              .isoformat().replace("+00:00", "Z"),
        "inputs": inputs,
        "gates": gates or {},
    }]
    for prefix, name, _arc, _required in slots_for(mode):
        candidate = os.path.join(song_dir, name)
        if os.path.isfile(candidate):
            arc = archive_name(prefix, name)
            lines.append({"file": arc, "role": "slot",
                          "bytes": os.path.getsize(candidate),
                          "sha256": sha256(candidate)})
    for rel in work_files(song_dir, out, mode):
        candidate = os.path.join(song_dir, rel)
        arc = work_arc(rel)
        if any(row.get("file") == arc for row in lines):
            raise SystemExit(f"[collision] package_out: two files map to {arc}")
        lines.append({"file": arc, "role": "agent",
                      "bytes": os.path.getsize(candidate),
                      "sha256": sha256(candidate)})
    with open(path, "w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def missing_files(song_dir: str, mode: str = "delivery") -> list[str]:
    required = required_for(mode)
    missing = []
    for _prefix, name, _arc, _required in slots_for(mode):
        if name not in required:
            continue
        path = os.path.join(song_dir, name)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            missing.append(name)
    return missing


def gate(cmd: list[str]) -> str | None:
    """Run one hard gate.  Return a one-line reason, or None when it passes."""
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode == 0:
        return None
    lines = [ln.strip() for ln in (p.stderr or p.stdout).splitlines()
             if ln.strip()]
    return lines[-1] if lines else f"{os.path.basename(cmd[0])} failed"


def report_reason(song_dir: str) -> str | None:
    """Refuse a compact report that says the mechanical check failed."""
    path = os.path.join(song_dir, "report.json")
    try:
        with open(path, encoding="utf-8") as f:
            report = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        return f"[report] package_out: bad report.json: {exc}"
    if not isinstance(report, dict):
        return "[report] package_out: report.json is not an object"
    if report.get("ok") is False:
        errors = report.get("errors") or []
        detail = "; ".join(str(item) for item in errors[:2]) or "not ok"
        return f"[report] package_out: report.json says {detail}"
    if report.get("errors"):
        detail = "; ".join(str(item) for item in report["errors"][:2])
        return f"[report] package_out: report.json has errors: {detail}"
    return None



def craft_record_reason(song_dir: str) -> str | None:
    """Parse a present craft_decisions.json; never gate answers or reasons."""
    path = os.path.join(song_dir, "16_work", "craft_decisions.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        return (f"[craft_record] package_out: bad "
                f"16_work/craft_decisions.json: {exc}")
    if (not isinstance(data, dict) or not isinstance(data.get("answers"), list)
            or not isinstance(data.get("deviations"), list)):
        return ("[craft_record] package_out: "
                "16_work/craft_decisions.json must be an object with list "
                "'answers' and list 'deviations'")
    return None

def craft_reason(song_dir: str, allow: str | None) -> str | None:
    """Craft rows are reports in 0.3.11; they never block a package."""
    return None


def build(song_dir: str, out: str, allow_craft: str | None = None,
          require_craft: bool = False, full_review: bool = False) -> list[str]:
    """Write ``out`` and return the archive member names in order."""
    mode = mode_of(song_dir, full_review=full_review)
    missing = missing_files(song_dir, mode)
    if "provenance.json" in missing:
        raise SystemExit(
            "[missing_file] package_out: missing provenance.json; run "
            "`python3 <skill>/scripts/corpus_use.py init <song-dir>` to write "
            "[] when nothing was reused, or record receipts with corpus_use.py")
    if missing:
        raise SystemExit("[missing_file] package_out: cannot build out.zip; "
                         "missing " + ", ".join(missing))

    reason = gate([sys.executable, os.path.join(SCRIPTS, "check_lyrics.py"),
                   song_dir])
    if reason:
        raise SystemExit(reason)
    reason = gate([sys.executable, os.path.join(SCRIPTS, "paper.py"),
                   "check-brief", song_dir, "--require-parameters",
                   "--require-duration", "--require-style"])
    if reason:
        raise SystemExit(reason)
    if mode == "full_review":
        reason = gate([sys.executable, os.path.join(SCRIPTS, "paper.py"),
                       "check", song_dir])
        if reason:
            raise SystemExit(reason)
    else:
        reason = report_reason(song_dir)
        if reason:
            raise SystemExit(reason)
    # --allow-craft and --require-craft are retained as accepted no-ops for
    # old callers.  Craft results are measured and reported, never gates.
    reason = craft_record_reason(song_dir)
    if reason:
        raise SystemExit(reason)

    provenance = os.path.join(song_dir, "provenance.json")
    if not os.path.isfile(provenance):
        raise SystemExit(
            "[missing_file] package_out: missing provenance.json; run "
            "`python3 <skill>/scripts/corpus_use.py init <song-dir>` to write "
            "[] when nothing was reused, or record receipts with corpus_use.py")
    if not provenance_is_ledger(provenance):
        raise SystemExit(
            "[empty_provenance] package_out: provenance.json must be a list; "
            "run `python3 <skill>/scripts/corpus_use.py init <song-dir>` to "
            "write [] when nothing was reused, or add entries from corpus_use.py")
    gates = {"check_lyrics": True, "check_brief": True, "report": True}
    trace = write_trace(song_dir, out, mode, gates=gates)

    members = []
    tmp = out + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for prefix, name, _arc, _required in slots_for(mode):
            path = os.path.join(song_dir, name)
            if not os.path.isfile(path) or os.path.getsize(path) == 0:
                if name in required_for(mode):
                    raise SystemExit(
                        "[missing_file] package_out: cannot build out.zip; "
                        f"missing {name}")
                continue
            arc = archive_name(prefix, name)
            z.write(path, arc)
            members.append(arc)
        z.write(trace, "15_" + TRACE)
        members.append("15_" + TRACE)
        for rel in work_files(song_dir, out, mode):
            arc = work_arc(rel)
            if arc in members:
                raise SystemExit(
                    f"[collision] package_out: two files map to {arc}")
            z.write(os.path.join(song_dir, rel), arc)
            members.append(arc)
    os.replace(tmp, out)
    return members


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--song-dir", required=True,
                    help="song folder with the fixed file names")
    ap.add_argument("-o", "--out", default="out.zip",
                    help="archive to write (default: out.zip)")
    ap.add_argument("--full-review", action="store_true",
                    help="require the paper slots and run paper.py check")
    ap.add_argument("--require-craft", action="store_true",
                    help="deprecated no-op; craft rows never block packaging")
    ap.add_argument("--allow-craft", default=None, metavar="REASON",
                    help="deprecated no-op; craft rows never block packaging")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.song_dir):
        print(f"[missing_file] package_out: no such song folder: "
              f"{args.song_dir}", file=sys.stderr)
        return 1
    try:
        if args.allow_craft is not None or args.require_craft:
            print("[deprecated] --allow-craft/--require-craft are no-ops; "
                  "craft tests are reports, not gates", file=sys.stderr)
        members = build(args.song_dir, args.out, allow_craft=args.allow_craft,
                        require_craft=args.require_craft,
                        full_review=args.full_review)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{args.out}: " + ", ".join(members))
    return 0


if __name__ == "__main__":
    sys.exit(main())
