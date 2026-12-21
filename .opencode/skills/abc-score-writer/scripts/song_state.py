#!/usr/bin/env python3
"""song_state.py - the durable return contract for one unattended song run.

The ``song`` agent owns the run.  The chat can be closed, so the run state
lives in ``status.json`` and the human summary lives in ``RUN.md``.  This tool
writes both files and verifies the delivery; it never composes.

Commands:
    song_state.py start  <song-dir>
    song_state.py stage  <song-dir> interpreter|composer
    song_state.py session <song-dir> interpreter|composer <session-id>
    song_state.py attempt <song-dir> interpreter|composer
    song_state.py fail   <song-dir> --stage interpreter|composer --error "one line"
    song_state.py verify <song-dir> [--out-zip PATH]
    song_state.py judge  <song-dir> [--outcome ok|failed|missing] [--path PATH] [--error "one line"] [--mode independent|self-review]
    song_state.py done   <song-dir> [--out-zip PATH]
    song_state.py run-md <song-dir>
    song_state.py show   <song-dir> [--json]

Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from datetime import datetime, timezone

STATUS = "status.json"
RUN_MD = "RUN.md"
STAGES = ("interpreter", "composer")
JUDGE_OUTCOMES = ("ok", "failed", "missing")
JUDGE_MODES = ("independent", "self-review")
DELIVERY = ("song.abc", "report.json")
FULL_REVIEW = ("song.abc", "report.json", "record.json", "read_back.json",
               "plan.json", "craft.json")
SONG_SLOT = "09_song.abc"
PLAN_SLOT = "04_plan.json"
CRAFT_SLOT = "10_craft.json"
REPORT_SLOT = "12_report.json"
TRACE_SLOT = "15_trace.jsonl"


def now() -> str:
    return (datetime.now(timezone.utc).replace(microsecond=0)
            .isoformat().replace("+00:00", "Z"))


def song_dir(path: str, create: bool = False) -> str:
    d = os.path.abspath(path)
    if create:
        os.makedirs(d, exist_ok=True)
    elif not os.path.isdir(d):
        raise SystemExit(f"[run] no such song folder: {path}")
    return d


def status_path(d: str) -> str:
    return os.path.join(d, STATUS)


def load_status(d: str) -> dict:
    path = status_path(d)
    if not os.path.isfile(path):
        raise SystemExit(f"[run] missing {path}; run start first")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"[run] bad {path}: {exc}")
    if not isinstance(data, dict):
        raise SystemExit(f"[run] {path} is not an object")
    return data


def save_status(d: str, data: dict) -> None:
    data["updated_at"] = now()
    path = status_path(d)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    write_run_md(d, data)


def one_line(text: str) -> str:
    return " ".join(str(text).split())


def fail(message: str) -> int:
    print(f"[run] {one_line(message)}", file=sys.stderr)
    return 1


def cmd_start(args) -> int:
    d = song_dir(args.song_dir, create=True)
    stamp = now()
    data = {
        "schema": "run/1",
        "state": "running",
        "stage": "interpreter",
        "song_dir": d,
        "started_at": stamp,
        "updated_at": stamp,
        "interpreter_session": None,
        "composer_session": None,
        "out_zip": None,
        "judge": None,
        "error": None,
        "attempts": {"interpreter": 0, "composer": 0},
    }
    save_status(d, data)
    print(f"[run] running: interpreter -> {d}")
    return 0


def cmd_stage(args) -> int:
    if args.stage not in STAGES:
        return fail(f"stage must be one of: {', '.join(STAGES)}")
    d = song_dir(args.song_dir)
    data = load_status(d)
    if data.get("state") != "running":
        return fail(f"cannot move stage while state is {data.get('state')}")
    data["stage"] = args.stage
    save_status(d, data)
    print(f"[run] stage: {args.stage}")
    return 0


def cmd_session(args) -> int:
    d = song_dir(args.song_dir)
    data = load_status(d)
    key = f"{args.role}_session"
    data[key] = args.session_id
    save_status(d, data)
    print(f"[run] {key}: {args.session_id}")
    return 0


def cmd_attempt(args) -> int:
    d = song_dir(args.song_dir)
    data = load_status(d)
    attempts = data.setdefault("attempts", {"interpreter": 0, "composer": 0})
    attempts[args.role] = int(attempts.get(args.role) or 0) + 1
    save_status(d, data)
    print(f"[run] attempts.{args.role}: {attempts[args.role]}")
    return 0


def cmd_judge(args) -> int:
    """Record the post-package judge page outcome; never a delivery gate."""
    d = song_dir(args.song_dir)
    data = load_status(d)
    outcome = args.outcome
    if outcome is None:
        page = os.path.join(d, "judge.md")
        outcome = "ok" if os.path.isfile(page) and os.path.getsize(page) > 0 \
            else "missing"
    path = None
    if outcome == "ok":
        path = os.path.abspath(args.path or os.path.join(d, "judge.md"))
    elif args.path:
        path = os.path.abspath(args.path)
    error = one_line(args.error) if args.error else None
    mode = args.mode
    if mode is None and outcome == "ok" and path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                first = f.read(2000).lower()
            if "review mode" in first:
                if "self-review" in first:
                    mode = "self-review"
                elif "independent" in first:
                    mode = "independent"
        except OSError:
            pass
    record = {
        "outcome": outcome,
        "path": path,
        "error": error,
        "at": now(),
    }
    if mode is not None:
        record["judge_mode"] = mode
    data["judge"] = record
    save_status(d, data)
    if outcome == "ok":
        print(f"[run] judge: ok {path}")
    else:
        detail = f": {error}" if error else ""
        print(f"[run] judge: {outcome}{detail}")
    return 0


def cmd_fail(args) -> int:
    if args.stage not in STAGES:
        return fail(f"stage must be one of: {', '.join(STAGES)}")
    d = song_dir(args.song_dir)
    data = load_status(d)
    data["state"] = "failed"
    data["stage"] = args.stage
    data["error"] = one_line(args.error)
    save_status(d, data)
    print(f"[run] failed at {args.stage}: {data['error']}", file=sys.stderr)
    return 1


def run_mode(d: str) -> str:
    path = os.path.join(d, "brief.json")
    try:
        with open(path, encoding="utf-8") as f:
            brief = json.load(f)
    except (OSError, json.JSONDecodeError):
        return "delivery"
    if isinstance(brief, dict) and brief.get("mode") == "full_review":
        return "full_review"
    return "delivery"


def delivery_problems(d: str, out_zip: str | None) -> list[str]:
    problems = []
    mode = run_mode(d)
    required = FULL_REVIEW if mode == "full_review" else DELIVERY
    for name in required:
        path = os.path.join(d, name)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            problems.append(f"missing {name}")
    report_path = os.path.join(d, "report.json")
    if os.path.isfile(report_path) and os.path.getsize(report_path) > 0:
        try:
            with open(report_path, encoding="utf-8") as f:
                report_doc = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"bad report.json: {exc}")
            report_doc = None
        if isinstance(report_doc, dict):
            if report_doc.get("ok") is False:
                detail = "; ".join(str(x) for x in
                                   (report_doc.get("errors") or [])[:2])
                problems.append("report.json says not ok"
                                + (f": {detail}" if detail else ""))
            elif report_doc.get("errors"):
                detail = "; ".join(str(x) for x in report_doc["errors"][:2])
                problems.append(f"report.json has errors: {detail}")
    out = os.path.abspath(out_zip) if out_zip else os.path.join(d, "out.zip")
    if not os.path.isfile(out) or os.path.getsize(out) == 0:
        problems.append(f"missing {os.path.basename(out)}")
        return problems
    try:
        z = zipfile.ZipFile(out)
    except zipfile.BadZipFile as exc:
        problems.append(f"bad {os.path.basename(out)}: {exc}")
        return problems
    with z:
        names = z.namelist()
        name_set = set(names)
        if SONG_SLOT not in name_set:
            problems.append(f"{os.path.basename(out)} has no {SONG_SLOT}")
        slots = ((PLAN_SLOT, CRAFT_SLOT, REPORT_SLOT)
                 if mode == "full_review" else (REPORT_SLOT,))
        for slot in slots:
            if slot not in name_set:
                problems.append(f"{os.path.basename(out)} has no {slot}")
        # Compare packed score and report with the folder copies.
        for arc, folder_name in ((SONG_SLOT, "song.abc"),
                                 (REPORT_SLOT, "report.json")):
            folder_path = os.path.join(d, folder_name)
            if arc in name_set and os.path.isfile(folder_path):
                if z.read(arc) != open(folder_path, "rb").read():
                    problems.append(f"{arc} differs from {folder_name}")
        # Re-hash every archive member against the trace manifest.
        if TRACE_SLOT not in name_set:
            problems.append(f"{os.path.basename(out)} has no {TRACE_SLOT}")
        else:
            entries = []
            try:
                raw = z.read(TRACE_SLOT).decode("utf-8")
                for line in raw.splitlines():
                    if line.strip():
                        row = json.loads(line)
                        if isinstance(row, dict):
                            entries.append(row)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                problems.append(f"bad {TRACE_SLOT}: {exc}")
                entries = []
            manifest = {}
            for row in entries:
                arc = row.get("file")
                if isinstance(arc, str) and arc and row.get("sha256"):
                    manifest[arc] = row
            if not manifest:
                problems.append(f"{TRACE_SLOT} has no file manifest")
            for arc, row in manifest.items():
                if arc not in name_set:
                    problems.append(
                        f"{TRACE_SLOT} names missing member {arc}")
                    continue
                data = z.read(arc)
                if hashlib.sha256(data).hexdigest() != row.get("sha256"):
                    problems.append(
                        f"{arc} sha256 does not match {TRACE_SLOT}")
                size = row.get("bytes")
                if isinstance(size, int) and not isinstance(size, bool):
                    if len(data) != size:
                        problems.append(
                            f"{arc} bytes does not match {TRACE_SLOT}")
            for member in names:
                if member == TRACE_SLOT:
                    continue
                if member not in manifest:
                    problems.append(f"{member} is not in {TRACE_SLOT}")
    # Craft results are reports, not a delivery gate.
    return problems


def cmd_verify(args) -> int:
    d = song_dir(args.song_dir)
    problems = delivery_problems(d, args.out_zip)
    if problems:
        return fail("delivery incomplete: " + "; ".join(problems))
    out = os.path.abspath(args.out_zip) if args.out_zip else os.path.join(
        d, "out.zip")
    print(f"[run] verified {out}")
    return 0


def assumed_line(brief: dict) -> str:
    assumed = brief.get("assumed") or []
    if not isinstance(assumed, list) or not assumed:
        return "none"
    reasons = {}
    for item in brief.get("assumptions") or []:
        if isinstance(item, dict) and item.get("field"):
            reasons[str(item["field"])] = one_line(item.get("why") or "")
    parts = []
    for field in assumed:
        why = reasons.get(str(field)) or "no reason recorded"
        parts.append(f"{field}: {why}" if why else str(field))
    return "; ".join(parts)


def write_run_md(d: str, data: dict) -> str:
    brief = {}
    brief_path = os.path.join(d, "brief.json")
    if os.path.isfile(brief_path):
        try:
            with open(brief_path, encoding="utf-8") as f:
                brief = json.load(f)
        except (OSError, json.JSONDecodeError):
            brief = {}
    params = brief.get("parameters") or {}
    pages = [name for name in ("brief.md", "shape.md", "record.md",
                               "read_back.md")
             if os.path.isfile(os.path.join(d, name))]
    out = data.get("out_zip") or "-"
    judge = data.get("judge") or {}
    if judge.get("outcome") == "ok":
        judge_line = judge.get("path") or "ok"
    elif judge.get("outcome"):
        detail = f": {judge['error']}" if judge.get("error") else ""
        judge_line = f"{judge['outcome']}{detail}"
    else:
        judge_line = "-"
    lines = [
        "# Run",
        "",
        f"- **State:** {data.get('state', '')}",
        f"- **Stage:** {data.get('stage', '')}",
        f"- **Output:** {out}",
        f"- **Judge:** {judge_line}",
        f"- **Judge mode:** {judge.get('judge_mode') or '-'}",
        f"- **Key:** {params.get('key') or '-'}",
        f"- **Maqam:** {params.get('maqam') or '-'}",
        f"- **Meter:** {params.get('meter') or '-'}",
        f"- **Tempo:** {params.get('tempo') if params.get('tempo') is not None else '-'}",
        f"- **Pages:** {', '.join(pages) if pages else '-'}",
        f"- **Assumed:** {assumed_line(brief)}",
        f"- **Updated:** {data.get('updated_at', '')}",
        "",
    ]
    if data.get("error"):
        lines.insert(5, f"- **Error:** {one_line(data['error'])}")
    path = os.path.join(d, RUN_MD)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def cmd_run_md(args) -> int:
    d = song_dir(args.song_dir)
    data = load_status(d)
    path = write_run_md(d, data)
    print(f"[run] wrote {path}")
    return 0


def cmd_done(args) -> int:
    d = song_dir(args.song_dir)
    data = load_status(d)
    problems = delivery_problems(d, args.out_zip)
    if problems:
        return fail("cannot finish: " + "; ".join(problems))
    out = os.path.abspath(args.out_zip) if args.out_zip else os.path.join(
        d, "out.zip")
    data["state"] = "done"
    data["stage"] = "done"
    data["out_zip"] = out
    data["error"] = None
    save_status(d, data)
    path = write_run_md(d, data)
    print(f"[run] done: {out}")
    print(f"[run] wrote {path}")
    return 0


def cmd_show(args) -> int:
    d = song_dir(args.song_dir)
    data = load_status(d)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print(f"state: {data.get('state')}  stage: {data.get('stage')}")
    print(f"song_dir: {data.get('song_dir')}")
    print(f"out_zip: {data.get('out_zip') or '-'}")
    judge = data.get("judge") or {}
    if judge:
        detail = judge.get("path") if judge.get("outcome") == "ok" else judge.get("error")
        mode = judge.get("judge_mode")
        print(f"judge: {judge.get('outcome')}"
              + (f" {detail}" if detail else "")
              + (f" ({mode})" if mode else ""))
    if data.get("error"):
        print(f"error: {data['error']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="song_state.py")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("start")
    p.add_argument("song_dir")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("stage")
    p.add_argument("song_dir")
    p.add_argument("stage")
    p.set_defaults(func=cmd_stage)

    p = sub.add_parser("session")
    p.add_argument("song_dir")
    p.add_argument("role", choices=STAGES)
    p.add_argument("session_id")
    p.set_defaults(func=cmd_session)

    p = sub.add_parser("attempt")
    p.add_argument("song_dir")
    p.add_argument("role", choices=STAGES)
    p.set_defaults(func=cmd_attempt)

    p = sub.add_parser("fail")
    p.add_argument("song_dir")
    p.add_argument("--stage", required=True, choices=STAGES)
    p.add_argument("--error", required=True)
    p.set_defaults(func=cmd_fail)

    p = sub.add_parser("verify")
    p.add_argument("song_dir")
    p.add_argument("--out-zip", default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("judge")
    p.add_argument("song_dir")
    p.add_argument("--outcome", choices=JUDGE_OUTCOMES, default=None)
    p.add_argument("--path", default=None)
    p.add_argument("--error", default=None)
    p.add_argument("--mode", choices=JUDGE_MODES, default=None,
                   help="judge mode when known: independent or self-review")
    p.set_defaults(func=cmd_judge)

    p = sub.add_parser("done")
    p.add_argument("song_dir")
    p.add_argument("--out-zip", default=None)
    p.set_defaults(func=cmd_done)

    p = sub.add_parser("run-md")
    p.add_argument("song_dir")
    p.set_defaults(func=cmd_run_md)

    p = sub.add_parser("show")
    p.add_argument("song_dir")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    result = args.func(args)
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())
