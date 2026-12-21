#!/usr/bin/env python3
"""paper.py - the one tool that owns the four paper artifacts.

Every artifact has a JSON source the tools read and a Markdown page the owner
reads.  Stdlib only.  See references/paper.md.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lyric_duration import (  # noqa: E402
    TRADE_ACCEPTED_BY, TRADE_KINDS, beats_per_bar, scan_bars_needed,
    trade_total_bars, validate_shorter_trade,
)
from style_targets import STATUSES, TARGETS, TESTS  # noqa: E402

FILES = {
    "brief": "brief.json",
    "shape": "shape.json",
    "record": "record.json",
    "read_back": "read_back.json",
    "form_plan": "form_plan.json",
    "plan": "plan.json",
    "report": "song.report.json",
    "lyrics_scan": "lyrics_scan.json",
}

PARAM_KEYS = ("key", "maqam", "meter", "tempo")
LINE_ROLES = ("spine", "exclusion", "example")
METER_RE = re.compile(r"^(\d+)/(\d+)$")

QUESTIONS = ["stop", "height", "return", "second_line", "peak"]
QUESTION_LABELS = {
    "stop": "Stop",
    "height": "Height",
    "return": "Return",
    "second_line": "Second line",
    "peak": "Peak",
}

EMPTY = {
    "brief": {"schema": "brief/1", "parameters": {}, "assumed": [],
              "assumptions": [], "lines": [], "style_decisions": []},
    "shape": {"schema": "shape/1", "spine": "", "sections": [],
              "relations": [], "anchors": {}, "cut": []},
    "record": {"schema": "record/1", "entries": []},
    "read_back": {"schema": "read_back/1", "answers": []},
    "plan": {"schema": "plan/1", "form": "", "sections": [], "lines": [],
             "hook": {"bars": [], "statements": []},
             "climax": {"bar": None, "prepared_by": ""}},
}


# --------------------------------------------------------------------------
# loading and saving
# --------------------------------------------------------------------------

def paths(song_dir):
    return {k: os.path.join(song_dir, v) for k, v in FILES.items()}


def load(path, default=None):
    if not os.path.exists(path):
        if default is not None:
            return json.loads(json.dumps(default))
        raise SystemExit(f"[paper] missing {path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def song_dir(args):
    d = getattr(args, "song_dir", None) or "."
    if not os.path.isdir(d):
        raise SystemExit(f"[paper] no such song folder: {d}")
    return d


# --------------------------------------------------------------------------
# init
# --------------------------------------------------------------------------

def cmd_init(args):
    d = args.song_dir
    os.makedirs(d, exist_ok=True)
    p = paths(d)
    for key, name in (("brief", "brief"), ("shape", "shape"),
                      ("record", "record"), ("read_back", "read_back")):
        if not os.path.exists(p[name]):
            save(p[name], EMPTY[key])
    print(f"[paper] init {d}")


# --------------------------------------------------------------------------
# add
# --------------------------------------------------------------------------

def slug(text, fallback):
    s = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return s or fallback


def cmd_add_brief(args):
    d = song_dir(args)
    path = paths(d)["brief"]
    brief = load(path, EMPTY["brief"])
    lines = brief.setdefault("lines", [])
    n = len(lines) + 1
    line = {"id": f"B{n}", "role": args.role, "text": args.text}
    if args.checkable:
        line["checkable"] = args.checkable
    lines.append(line)
    save(path, brief)
    print(f"[paper] brief {line['id']}: {args.text}")


def cmd_add_shape(args):
    d = song_dir(args)
    path = paths(d)["shape"]
    shape = load(path, EMPTY["shape"])
    touched = False

    if args.spine is not None:
        shape["spine"] = args.spine
        touched = True
    if args.cut is not None:
        shape.setdefault("cut", []).append(args.cut)
        touched = True
    if args.section is not None:
        sections = shape.setdefault("sections", [])
        sid = args.id or slug(args.section, f"s{len(sections) + 1}")
        if any(s.get("id") == sid for s in sections):
            raise SystemExit(f"[paper] duplicate section id: {sid}")
        sec = {
            "id": sid,
            "name": args.section,
            "bars": args.bars,
            "density": args.density,
            "intensity": args.intensity,
            "sounds": args.sounds or [],
            "job": args.job or "",
            "kind": args.kind,
            "vocal_bars": args.vocal_bars if args.vocal_bars is not None
            else args.bars,
            "instrumental_before": args.instrumental_before or 0,
            "instrumental_after": args.instrumental_after or 0,
            "copy_from": args.copy_from,
            "tag_from_bar": args.tag_from_bar,
            "meter_changes": args.meter_change or [],
        }
        sections.append(sec)
        touched = True
        print(f"[paper] shape {sid}: {args.bars} bars")
    if args.relation is not None:
        relations = shape.setdefault("relations", [])
        rid = f"R{len(relations) + 1}"
        relations.append({"id": rid, "text": args.relation})
        touched = True
        print(f"[paper] shape {rid}: {args.relation}")
    if args.anchor is not None:
        anchors = shape.setdefault("anchors", {})
        anchor = {"bar": args.bar}
        if args.anchor == "return" and args.change:
            anchor["change"] = args.change
        anchors[args.anchor] = anchor
        touched = True
        print(f"[paper] shape {args.anchor}: bar {args.bar}")

    if not touched:
        raise SystemExit(
            "[paper] add shape needs --section, --relation, --anchor, "
            "--spine or --cut")
    save(path, shape)


def cmd_add_record(args):
    d = song_dir(args)
    path = paths(d)["record"]
    record = load(path, EMPTY["record"])
    record.setdefault("entries", []).append({
        "bar": args.bar,
        "what": args.what,
        "serves": args.serves,
        "alternative": args.alternative,
    })
    save(path, record)
    print(f"[paper] record bar {args.bar}: {args.what}")


def cmd_add_readback(args):
    if args.question not in QUESTIONS:
        raise SystemExit(
            f"[paper] question must be one of: {', '.join(QUESTIONS)}")
    d = song_dir(args)
    path = paths(d)["read_back"]
    read_back = load(path, EMPTY["read_back"])
    answers = read_back.setdefault("answers", [])
    answers = [a for a in answers if a.get("question") != args.question]
    answers.append({"question": args.question, "text": args.text,
                    "bar": args.bar})
    read_back["answers"] = answers
    save(path, read_back)
    where = "admission" if args.bar is None else f"bar {args.bar}"
    print(f"[paper] read-back {args.question}: {where}")


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------

def render_brief(brief):
    params = brief.get("parameters") or {}
    assumed = set(brief.get("assumed") or [])
    reasons = {}
    for item in brief.get("assumptions") or []:
        if isinstance(item, dict) and item.get("field"):
            reasons[str(item["field"])] = str(item.get("why") or "")
    out = ["# Brief", ""]
    if _is_text(brief.get("spine")):
        out += [f"**Spine:** {brief['spine']}", ""]
    for label, key in (("Key", "key"), ("Maqam", "maqam"),
                       ("Metre", "meter"), ("Tempo", "tempo")):
        value = params.get(key)
        if value in (None, ""):
            continue
        text = f"- **{label}:** {value}"
        if key in assumed:
            why = reasons.get(key)
            text += f" (assumed: {why})" if why else " (assumed)"
        out.append(text)
    duration = brief.get("duration") or {}
    if isinstance(duration, dict):
        low = duration.get("min_seconds")
        high = duration.get("max_seconds")
        if isinstance(low, int) and isinstance(high, int):
            out.append(f"- **Duration:** {_clock(low)}-{_clock(high)} "
                       f"({low}-{high} s)")
        ceiling = duration.get("ceiling_seconds")
        natural = duration.get("natural_seconds")
        if isinstance(ceiling, int):
            line = (f"- **Ceiling:** {_clock(ceiling)} ({ceiling} s) "
                    "owner maximum")
            if isinstance(natural, int):
                line += f"; natural pace {_clock(natural)}"
            out.append(line)
        reason = duration.get("allow_long")
        if isinstance(reason, str) and reason.strip():
            out.append(f"- **Length override:** {reason.strip()}")
        trade = duration.get("trade")
        if isinstance(trade, dict):
            cost = ""
            if isinstance(trade.get("cost"), dict):
                value = trade["cost"].get("beats_per_syllable")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    cost = f"; cost {value:g} beats per syllable"
            out.append(
                f"- **Length trade:** {trade.get('kind')} "
                f"({trade.get('accepted_by', 'owner')}): "
                f"{trade.get('reason')}{cost}")
    if len(out) > 2:
        out.append("")
    out.append("## Lines")
    out.append("")
    if not brief.get("lines"):
        out.append("_No lines yet._")
    for line in brief.get("lines") or []:
        if not isinstance(line, dict):
            continue
        text = (f"- **{line.get('id', '?')}** "
                f"({line.get('role', 'spine')}): {line.get('text', '')}")
        if line.get("checkable"):
            text += f" - checkable: {line['checkable']}"
        out.append(text)
    terms = brief.get("style_terms") or []
    targets = brief.get("targets") or {}
    if terms:
        out += ["", "## Style ledger", ""]
        for row in terms:
            if not isinstance(row, dict):
                continue
            tail = ""
            target = row.get("target")
            if target:
                tail += f" -> {target}"
                if target in targets:
                    tail += f" = {targets[target]}"
            where = row.get("where")
            if where:
                tail += f" in {where}"
            why = row.get("why")
            if why:
                tail += f": {why}"
            replaced = row.get("replaced_by")
            if replaced:
                tail += f"; replaced by {replaced}"
            names = row.get("terms") or [row.get("term")]
            label = ", ".join(str(n) for n in names if n) or "?"
            out.append(f"- **{label}** - "
                       f"{row.get('status', '?')}{tail}")
    decisions = brief.get("style_decisions") or []
    if decisions:
        out += ["", "## Style decisions", ""]
        for d in decisions:
            if not isinstance(d, dict):
                continue
            out.append(f"- Kept {d.get('kept', '?')}; dropped "
                       f"{d.get('dropped', '?')} - {d.get('why', '')}")
    waivers = brief.get("waivers") or []
    if waivers:
        out += ["", "## Waivers", ""]
        for row in waivers:
            if not isinstance(row, dict):
                continue
            kind = row.get("kind") or "test"
            out.append(f"- **{kind}: {row.get('name', '?')}** - "
                       f"{row.get('why', '')}")
    return "\n".join(out) + "\n"


def render_shape(shape):
    out = ["# Shape", ""]
    if shape.get("spine"):
        out += [f"**Spine:** {shape['spine']}", ""]
    out += ["## Sections", "",
            "| id | section | kind | bars | vocal | in before | in after | "
            "density | intensity | sounds | job |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in shape.get("sections") or []:
        sounds = ", ".join(s.get("sounds") or [])
        out.append(
            f"| {s.get('id', '')} | {s.get('name', '')} | {s.get('kind', '')} "
            f"| {s.get('bars', '')} | {s.get('vocal_bars', '')} "
            f"| {s.get('instrumental_before', 0)} "
            f"| {s.get('instrumental_after', 0)} | {s.get('density', '')} "
            f"| {s.get('intensity', '')} | {sounds} | {s.get('job', '')} |")
    relations = shape.get("relations") or []
    if relations:
        out += ["", "## Relations", ""]
        for r in relations:
            out.append(f"- **{r['id']}:** {r['text']}")
    anchors = shape.get("anchors") or {}
    if anchors:
        out += ["", "## Anchors", ""]
        for name in ("opening", "peak", "return"):
            a = anchors.get(name)
            if not a:
                continue
            tail = f" (change: {a['change']})" if a.get("change") else ""
            out.append(f"- **{name.capitalize()}:** bar {a.get('bar')}{tail}")
    cut = shape.get("cut") or []
    if cut:
        out += ["", "## Cut", ""]
        out += [f"- {c}" for c in cut]
    return "\n".join(out) + "\n"


def render_record(record):
    out = ["# Record", ""]
    entries = sorted(record.get("entries") or [],
                     key=lambda e: (e.get("bar") is None, e.get("bar") or 0))
    if not entries:
        out.append("_No entries yet._")
        return "\n".join(out) + "\n"
    out += ["| Bar | What | Serves | Alternative |",
            "|---|---|---|---|"]
    for e in entries:
        out.append(f"| {e.get('bar', '')} | {e.get('what', '')} "
                   f"| {e.get('serves', '')} | {e.get('alternative', '')} |")
    return "\n".join(out) + "\n"


def _beats_text(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    text = f"{number:.4f}".rstrip("0").rstrip(".")
    return text or "0"


def render_read_back(read_back):
    out = ["# Read-back", ""]
    answers = {a.get("question"): a for a in read_back.get("answers") or []}
    for q in QUESTIONS:
        a = answers.get(q)
        if a is None:
            out.append(f"- **{QUESTION_LABELS[q]}:** _not answered_")
            continue
        bar = a.get("bar")
        if isinstance(bar, int) and not isinstance(bar, bool):
            where = f"bar {bar}"
        elif a.get("measured"):
            where = "measured"
        else:
            where = "admission"
        out.append(f"- **{QUESTION_LABELS[q]}** ({where}): {a.get('text', '')}")
    stop = answers.get("stop") or {}
    accounting = ((stop.get("measured") or {}).get("line_accounting")
                  or [])
    if accounting:
        out += ["", "## Per-line accounting", "",
                "| Line | Syllables | Sung beats | Box beats | Leftover beats |",
                "|---|---:|---:|---:|---:|"]
        for row in accounting:
            out.append(
                f"| {row.get('line', '')} | {row.get('syllables', 0)} "
                f"| {_beats_text(row.get('sung_beats', 0))} "
                f"| {_beats_text(row.get('box_beats', 0))} "
                f"| {_beats_text(row.get('leftover_beats', 0))} |")
    return "\n".join(out) + "\n"


def cmd_render(args):
    d = song_dir(args)
    p = paths(d)
    pages = {
        "brief.md": render_brief(load(p["brief"], EMPTY["brief"])),
        "shape.md": render_shape(load(p["shape"], EMPTY["shape"])),
        "record.md": render_record(load(p["record"], EMPTY["record"])),
        "read_back.md": render_read_back(
            load(p["read_back"], EMPTY["read_back"])),
    }
    for name, text in pages.items():
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(text)
    print(f"[paper] rendered {len(pages)} pages in {d}")


# --------------------------------------------------------------------------
# check-brief and render-brief
# --------------------------------------------------------------------------

class BriefError(ValueError):
    pass


def _is_text(value):
    return isinstance(value, str) and bool(value.strip())


def _clock(seconds):
    total = int(seconds)
    return f"{total // 60}:{total % 60:02d}"


def _check_parameter(key, value):
    if key in ("key", "maqam"):
        if not _is_text(value):
            raise BriefError(f"parameter {key} must be a non-empty string")
        return
    if key == "meter":
        if not isinstance(value, str):
            raise BriefError("parameter meter must look like N/D")
        match = METER_RE.match(value.strip())
        if not match:
            raise BriefError("parameter meter must look like N/D")
        if int(match.group(1)) <= 0 or int(match.group(2)) <= 0:
            raise BriefError("parameter meter must look like N/D")
        return
    if key == "tempo":
        if not isinstance(value, int) or isinstance(value, bool):
            raise BriefError("parameter tempo must be an integer in 20..300")
        if not 20 <= value <= 300:
            raise BriefError("parameter tempo must be an integer in 20..300")


def _validate_trade(duration):
    """Validate duration.trade structure; return the trade or None."""
    trade = duration.get("trade")
    if trade is None:
        return None
    if not isinstance(trade, dict):
        raise BriefError("duration.trade must be an object")
    kind = trade.get("kind")
    if kind not in TRADE_KINDS:
        raise BriefError(
            "duration.trade.kind must be one of: " + ", ".join(TRADE_KINDS))
    if not _is_text(trade.get("reason")):
        raise BriefError("duration.trade.reason is required")
    for key in ("old", "new"):
        if key in trade and not _is_text(trade.get(key)):
            raise BriefError(f"duration.trade.{key} must be non-empty text")
    if trade.get("accepted_by") not in TRADE_ACCEPTED_BY:
        raise BriefError(
            "duration.trade.accepted_by must be owner or assumption")
    if kind == "shorter_line":
        line_bars = trade.get("line_bars")
        if not isinstance(line_bars, dict) or not line_bars:
            raise BriefError(
                "a shorter_line trade needs duration.trade.line_bars")
        for lid, bars in line_bars.items():
            if (not isinstance(lid, str) or not lid.strip()
                    or not isinstance(bars, int) or isinstance(bars, bool)
                    or bars <= 0):
                raise BriefError(
                    "duration.trade.line_bars must map a line id to a "
                    "positive integer")
        cost = trade.get("cost")
        if not isinstance(cost, dict) or "beats_per_syllable" not in cost:
            raise BriefError(
                "a shorter_line trade needs cost.beats_per_syllable")
        value = cost.get("beats_per_syllable")
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or value <= 0):
            raise BriefError(
                "duration.trade.cost.beats_per_syllable must be a positive "
                "number")
    return trade


def validate_brief(brief, require_parameters=False, require_duration=False,
                   require_style=False):
    """Return None or raise BriefError with one line."""
    if not isinstance(brief, dict):
        raise BriefError("brief.json must be an object")
    if brief.get("schema") != "brief/1":
        raise BriefError("schema must be brief/1")

    params = brief.get("parameters")
    if not isinstance(params, dict):
        raise BriefError("parameters must be an object")
    if "metre" in params:
        raise BriefError("metre is not a parameter; use meter")
    unknown = [key for key in params if key not in PARAM_KEYS]
    if unknown:
        raise BriefError("unknown parameter: " + ", ".join(sorted(unknown)))
    if require_parameters:
        missing = [key for key in PARAM_KEYS if key not in params]
        if missing:
            raise BriefError("missing parameter: " + ", ".join(missing))
    for key in PARAM_KEYS:
        if key in params:
            _check_parameter(key, params[key])

    duration = brief.get("duration")
    if duration is None:
        if require_duration:
            raise BriefError("missing duration")
    else:
        if not isinstance(duration, dict):
            raise BriefError(
                "duration must be an object with min_seconds and max_seconds")
        unknown = [key for key in duration
                   if key not in ("min_seconds", "max_seconds",
                                  "ceiling_seconds", "natural_seconds",
                                  "bar_budget", "allow_long", "trade")]
        if unknown:
            raise BriefError(
                "unknown duration key: " + ", ".join(sorted(unknown)))
        # Owner length bounds are optional.  When the owner gave no length,
        # both fields are omitted; never invent them.
        for key in ("min_seconds", "max_seconds"):
            if key not in duration:
                continue
            value = duration.get(key)
            if not isinstance(value, int) or isinstance(value, bool):
                raise BriefError(f"duration.{key} must be an integer")
            if not 30 <= value <= 1800:
                raise BriefError(
                    f"duration.{key} must be an integer in 30..1800")
        if ("min_seconds" in duration and "max_seconds" in duration
                and duration["min_seconds"] >= duration["max_seconds"]):
            raise BriefError(
                "duration.min_seconds must be less than max_seconds")
        ceiling = duration.get("ceiling_seconds")
        if not isinstance(ceiling, int) or isinstance(ceiling, bool):
            raise BriefError(
                "duration.ceiling_seconds is missing; run "
                "scripts/song_budget.py on the lyric and copy its ceiling")
        if not 30 <= ceiling <= 1800:
            raise BriefError(
                "duration.ceiling_seconds must be an integer in 30..1800")
        natural = duration.get("natural_seconds")
        if natural is not None and (
                not isinstance(natural, int) or isinstance(natural, bool)
                or not 0 < natural <= 1800):
            raise BriefError(
                "duration.natural_seconds must be an integer in 1..1800")
        bars = duration.get("bar_budget")
        if bars is not None and (
                not isinstance(bars, int) or isinstance(bars, bool)
                or bars <= 0):
            raise BriefError(
                "duration.bar_budget must be a positive integer")
        reason = duration.get("allow_long")
        if reason is not None and not _is_text(reason):
            raise BriefError(
                "duration.allow_long must be a non-empty reason")
        trade = _validate_trade(duration)
        longer_reason = (trade.get("reason") if trade
                         and trade.get("kind") == "longer_ceiling" else None)
        if ("max_seconds" in duration
                and duration["max_seconds"] > ceiling
                and reason is None and longer_reason is None):
            raise BriefError(
                f"duration.max_seconds {duration['max_seconds']} s is above "
                f"the owner ceiling {ceiling} s: lower max_seconds or record "
                "why with check-brief --allow-long \"reason\"")

    spine = brief.get("spine")
    if spine is not None and not _is_text(spine):
        raise BriefError("spine must be one non-empty sentence")
    if require_style and not _is_text(spine):
        raise BriefError("spine is missing; write the one sentence the "
                         "negotiation cannot spend")

    targets = brief.get("targets", {})
    if not isinstance(targets, dict):
        raise BriefError("targets must be an object of target keys and numbers")
    for key, value in targets.items():
        if key not in TARGETS:
            raise BriefError(f"targets.{key} is not a target key; known keys: "
                             + ", ".join(sorted(TARGETS)))
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BriefError(f"targets.{key} must be a number")
        row = TARGETS[key]
        if not row["low"] <= float(value) <= row["high"]:
            raise BriefError(
                f"targets.{key} must be between {row['low']} and "
                f"{row['high']}")

    terms = brief.get("style_terms", [])
    if not isinstance(terms, list):
        raise BriefError("style_terms must be a list of term rows")
    if require_style and not terms:
        raise BriefError("style_terms is missing; every style word needs a "
                         "kept, adapted, scheduled or dropped row")
    seen_terms = set()
    for index, row in enumerate(terms, 1):
        if not isinstance(row, dict):
            raise BriefError(f"style_terms[{index}] must be an object")
        single = row.get("term")
        group = row.get("terms")
        if single is not None and group is not None:
            raise BriefError(
                f"style_terms[{index}]: use term or terms, not both")
        if group is not None:
            if (not isinstance(group, list) or not group
                    or not all(_is_text(t) for t in group)):
                raise BriefError(
                    f"style_terms[{index}]: terms must be a non-empty list "
                    "of strings")
            names = [str(t) for t in group]
        elif _is_text(single):
            names = [str(single)]
        else:
            raise BriefError(
                f"style_terms[{index}]: term or terms is required")
        label = ", ".join(names)
        for term in names:
            if term in seen_terms:
                raise BriefError(
                    f"style_terms[{index}]: duplicate term {term!r}")
            seen_terms.add(term)
        status = row.get("status")
        if status not in STATUSES:
            raise BriefError(
                f"style_terms[{index}] ({label}): status must be one of: "
                + ", ".join(STATUSES))
        target = row.get("target")
        if target is not None:
            if target not in TARGETS:
                raise BriefError(
                    f"style_terms[{index}] ({label}): {target!r} is not a "
                    "target key")
            if (status == "kept" and target not in targets
                    and (TARGETS.get(target) or {}).get("direction") != "observation"):
                raise BriefError(
                    f"style_terms[{index}] ({label}): kept {target} has no "
                    f"number in targets.{target}")
        if status == "kept" and target is None:
            raise BriefError(
                f"style_terms[{index}] ({label}): kept needs a target")
        if status == "adapted" and not _is_text(row.get("why")):
            raise BriefError(
                f"style_terms[{index}] ({label}): adapted needs a reason")
        if status == "scheduled":
            if not _is_text(row.get("where")):
                raise BriefError(
                    f"style_terms[{index}] ({label}): scheduled needs a "
                    "section")
            if not _is_text(row.get("why")):
                raise BriefError(
                    f"style_terms[{index}] ({label}): scheduled needs a "
                    "reason")
        if status == "dropped":
            if not _is_text(row.get("why")):
                raise BriefError(
                    f"style_terms[{index}] ({label}): dropped needs a reason")
            if not _is_text(row.get("replaced_by")):
                raise BriefError(
                    f"style_terms[{index}] ({label}): dropped needs "
                    "replaced_by")
        if not (_is_text(row.get("where")) or _is_text(row.get("why"))):
            raise BriefError(
                f"style_terms[{index}] ({label}): needs a non-empty where or why")

    waivers = brief.get("waivers", [])
    if not isinstance(waivers, list):
        raise BriefError("waivers must be a list of waivers")
    kept_targets = {
        row.get("target") for row in terms
        if isinstance(row, dict) and row.get("status") == "kept"
        and row.get("target")
    }
    seen_waivers = set()
    for index, row in enumerate(waivers, 1):
        if not isinstance(row, dict):
            raise BriefError(f"waivers[{index}] must be an object")
        kind = row.get("kind", "test")
        if kind not in ("test", "target"):
            raise BriefError(
                f"waivers[{index}]: kind must be test or target")
        name = row.get("name")
        if kind == "test":
            if name not in TESTS:
                raise BriefError(
                    f"waivers[{index}]: test name must be one of: "
                    + ", ".join(TESTS))
        else:
            if name not in TARGETS:
                raise BriefError(
                    f"waivers[{index}]: target name must be one of: "
                    + ", ".join(sorted(TARGETS)))
            if name not in targets:
                raise BriefError(
                    f"waivers[{index}] ({name}): target is not declared in "
                    "targets")
            if name in kept_targets:
                raise BriefError(
                    f"waivers[{index}] ({name}): a kept style term names this "
                    "target; change that row to adapted with a reason before "
                    "waiving it")
        if (kind, name) in seen_waivers:
            raise BriefError(
                f"waivers[{index}]: duplicate {kind} waiver for {name}")
        seen_waivers.add((kind, name))
        if not _is_text(row.get("why")):
            raise BriefError(
                f"waivers[{index}] ({kind}: {name}): a reason is required")

    lines = brief.get("lines")
    if not isinstance(lines, list) or not lines:
        raise BriefError("lines must be a non-empty list")
    spines = 0
    for index, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            raise BriefError(f"line {index} must be an object")
        expected = f"B{index}"
        if line.get("id") != expected:
            raise BriefError(f"line {index}: id must be {expected}")
        role = line.get("role")
        if role not in LINE_ROLES:
            raise BriefError(
                f"line {index}: role must be one of: {', '.join(LINE_ROLES)}")
        if role == "spine":
            spines += 1
        if not _is_text(line.get("text")):
            raise BriefError(f"line {index}: empty text")
    if spines < 1:
        raise BriefError("lines need at least one spine")

    decisions = brief.get("style_decisions", [])
    if not isinstance(decisions, list):
        raise BriefError("style_decisions must be a list of objects")
    for index, entry in enumerate(decisions, 1):
        if not isinstance(entry, dict):
            raise BriefError(
                f"style_decisions[{index}] must be an object with kept, "
                "dropped and why")
        for key in ("kept", "dropped", "why"):
            if not _is_text(entry.get(key)):
                raise BriefError(
                    f"style_decisions[{index}] must be an object with kept, "
                    "dropped and why")

    assumed = brief.get("assumed", [])
    if not isinstance(assumed, list):
        raise BriefError("assumed must be a list of parameter names")
    seen_assumed = set()
    for field in assumed:
        if not isinstance(field, str) or field not in PARAM_KEYS:
            raise BriefError(f"assumed field {field!r} is not a parameter")
        if field in seen_assumed:
            raise BriefError(f"assumed field {field!r} is listed twice")
        if field not in params:
            raise BriefError(f"assumed field {field!r} is not in parameters")
        seen_assumed.add(field)

    assumptions = brief.get("assumptions", [])
    if not isinstance(assumptions, list):
        raise BriefError("assumptions must be a list of field/value/why objects")
    covered = set()
    for index, item in enumerate(assumptions, 1):
        if not isinstance(item, dict):
            raise BriefError(
                f"assumptions[{index}]: field, value and why are required")
        field = item.get("field")
        if not isinstance(field, str) or field not in seen_assumed:
            raise BriefError(
                f"assumptions[{index}]: field must be an assumed parameter")
        if field in covered:
            raise BriefError(
                f"assumptions[{index}]: duplicate assumption for {field}")
        if not _is_text(item.get("why")):
            raise BriefError(
                f"assumptions[{index}]: field, value and why are required")
        if "value" not in item or item.get("value") is None:
            raise BriefError(
                f"assumptions[{index}]: field, value and why are required")
        if str(item.get("value")) != str(params.get(field)):
            raise BriefError(
                f"assumptions[{index}]: value does not match parameter "
                f"{field}")
        covered.add(field)
    missing_assumptions = sorted(seen_assumed - covered)
    if missing_assumptions:
        raise BriefError("assumed field has no assumption: "
                         + ", ".join(missing_assumptions))
    return None


def _norm_phrase(text):
    import unicodedata
    import re as _re
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold()
    value = _re.sub(r"[^\w\s-]+", " ", value)
    value = value.replace("-", " ").replace("_", " ")
    return _re.sub(r"\s+", " ", value).strip()


def _style_source_text(song_dir):
    for name in ("style.txt",):
        path = os.path.join(song_dir, name)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError:
                return ""
    path = os.path.join(song_dir, "input.txt")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            return text.split("\n---", 1)[0]
        except OSError:
            return ""
    return ""


def _source_style_phrases(text):
    import re as _re
    phrases = []
    for chunk in _re.split(r"[,\n;]+", text or ""):
        raw = chunk.strip()
        if not raw:
            continue
        low = _norm_phrase(raw)
        if not low:
            continue
        # Parameter declarations (maqam, key, meter, tempo/BPM) belong to the
        # parameters block, not the style-word ledger.
        if (low.startswith("maqam ") or low in ("maqam", "key", "meter",
                                                 "metre", "tempo")
                or low.startswith("key ") or low.startswith("meter ")
                or low.startswith("metre ") or low.startswith("tempo ")
                or "bpm" in low
                or _re.fullmatch(r"\d+\s+\d+", low)
                or _re.fullmatch(r"\d+\s+\d+\s+bpm", low)):
            continue
        phrases.append((raw, low))
    return phrases


def _validate_style_source(song_dir, brief, require_style=False):
    style_text = _style_source_text(song_dir)
    terms = brief.get("style_terms")
    if not _is_text(style_text):
        return
    if not isinstance(terms, list) or not terms:
        raise BriefError(
            "style.txt has style text but style_terms is empty; add a kept, "
            "adapted, scheduled or dropped row for every style phrase")
    ledger = []
    for row in terms:
        if not isinstance(row, dict):
            continue
        names = row.get("terms") if isinstance(row.get("terms"), list) else []
        if _is_text(row.get("term")):
            names = list(names) + [row.get("term")]
        for name in names:
            if _is_text(name):
                ledger.append(_norm_phrase(name))
    for raw, low in _source_style_phrases(style_text):
        if not any(t and (low == t or low in t or t in low)
                   for t in ledger):
            raise BriefError(
                f"style phrase {raw!r} from style.txt has no ledger row; "
                "add it as kept, adapted, scheduled or dropped")


def _form_section_ids(song_dir, brief):
    form_path = os.path.join(song_dir, "form_plan.json")
    doc = None
    if os.path.isfile(form_path):
        try:
            doc = load(form_path)
        except (SystemExit, OSError, json.JSONDecodeError):
            doc = None
    if doc is None:
        doc = brief.get("form") or brief.get("sections")
    ids = set()
    if isinstance(doc, dict):
        sections = doc.get("sections")
        if isinstance(sections, list):
            for sec in sections:
                if isinstance(sec, dict) and _is_text(sec.get("id")):
                    ids.add(str(sec["id"]))
                if isinstance(sec, dict) and _is_text(sec.get("source")):
                    ids.add(str(sec["source"]))
    elif isinstance(doc, list):
        for sec in doc:
            if isinstance(sec, dict) and _is_text(sec.get("id")):
                ids.add(str(sec["id"]))
    return ids


def _validate_scheduled_sections(song_dir, brief):
    ids = _form_section_ids(song_dir, brief)
    if not ids:
        return
    for index, row in enumerate(brief.get("style_terms") or [], 1):
        if not isinstance(row, dict) or row.get("status") != "scheduled":
            continue
        where = row.get("where")
        if not _is_text(where):
            continue
        norm_where = _norm_phrase(where)
        known = {_norm_phrase(x) for x in ids}
        if not any(k and k in norm_where for k in known):
            names = row.get("terms") or [row.get("term")]
            label = ", ".join(str(x) for x in names if x)
            raise BriefError(
                f"style_terms[{index}] ({label}): scheduled section "
                f"{where!r} is not in form_plan.json (known: "
                + ", ".join(sorted(ids)) + ")")


def _validate_anchored_lines(song_dir, brief):
    scan_path = os.path.join(song_dir, "lyrics_scan.json")
    if not os.path.isfile(scan_path):
        return
    try:
        scan = load(scan_path)
    except (SystemExit, OSError, json.JSONDecodeError):
        return
    ids = {str(row.get("id")) for row in (scan.get("lines") or [])
           if isinstance(row, dict) and row.get("id")}
    if not ids:
        return
    import re as _re
    found = []

    def walk(value, explicit=False):
        if isinstance(value, str):
            for hit in _re.findall(r"\b[A-Za-z0-9_-]+\.L\d+\b", value):
                found.append(hit)
            if explicit and value.strip() and not _re.findall(
                    r"\b[A-Za-z0-9_-]+\.L\d+\b", value):
                found.append(value.strip())
        elif isinstance(value, list):
            for item in value:
                walk(item, explicit)
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, explicit or key in (
                    "anchor", "anchors", "line_id", "scan_line", "scan_id"))

    walk(brief.get("spine"))
    walk(brief.get("lines") or [])
    walk(brief.get("anchors"))
    unknown = sorted({x for x in found if x not in ids})
    if unknown:
        raise BriefError(
            "anchored line id(s) not in lyrics_scan.json: "
            + ", ".join(unknown))


def cmd_check_brief(args):
    d = song_dir(args)
    try:
        brief = load(paths(d)["brief"])
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[brief] bad brief.json: {exc}", file=sys.stderr)
        return 1
    reason = (args.allow_long or "").strip()
    if args.allow_long is not None and not reason:
        print("[brief] --allow-long needs a reason", file=sys.stderr)
        return 1
    if reason:
        duration = brief.get("duration")
        if not isinstance(duration, dict):
            print("[brief] --allow-long needs a duration block in brief.json",
                  file=sys.stderr)
            return 1
        ceiling = duration.get("ceiling_seconds")
        old = (f"ceiling {ceiling} s" if isinstance(ceiling, int)
               else "old ceiling")
        high = duration.get("max_seconds")
        new = (f"{high} s max" if isinstance(high, int)
               else "longer ceiling accepted")
        accepted = getattr(args, "accepted_by", None) or "owner"
        duration["allow_long"] = reason
        duration["trade"] = {
            "kind": "longer_ceiling",
            "reason": reason,
            "old": old,
            "new": new,
            "accepted_by": accepted,
        }
        save(paths(d)["brief"], brief)
        print(f"[brief] recorded longer_ceiling trade: {reason}")
    try:
        validate_brief(brief, require_parameters=args.require_parameters,
                       require_duration=args.require_duration,
                       require_style=args.require_style)
        _validate_style_source(d, brief, require_style=args.require_style)
        _validate_scheduled_sections(d, brief)
        _validate_anchored_lines(d, brief)
    except BriefError as exc:
        print(f"[brief] {exc}", file=sys.stderr)
        return 1

    params = brief.get("parameters") or {}
    duration = brief.get("duration") if isinstance(
        brief.get("duration"), dict) else {}
    budget_path = os.path.join(d, "budget.json")
    if os.path.exists(budget_path):
        try:
            budget_doc = load(budget_path)
        except (SystemExit, OSError, json.JSONDecodeError) as exc:
            print(f"[brief] bad budget.json: {exc}", file=sys.stderr)
            return 1
        budget_ceiling = (budget_doc.get("ceiling_seconds")
                          if isinstance(budget_doc, dict) else None)
        brief_ceiling = duration.get("ceiling_seconds")
        if (isinstance(budget_ceiling, int)
                and not isinstance(budget_ceiling, bool)):
            if (not isinstance(brief_ceiling, int)
                    or isinstance(brief_ceiling, bool)
                    or brief_ceiling != budget_ceiling):
                print(
                    f"[brief] duration.ceiling_seconds {brief_ceiling!r} does "
                    f"not match the budget ceiling {budget_ceiling} s; copy "
                    "the ceiling from budget.json (or rerun song_budget.py "
                    "with the owner maximum)", file=sys.stderr)
                return 1
            high = duration.get("max_seconds")
            if (isinstance(high, int) and not isinstance(high, bool)
                    and high > budget_ceiling):
                print(
                    f"[brief] duration.max_seconds {high} s is above the "
                    f"budget ceiling {budget_ceiling} s", file=sys.stderr)
                return 1
    trade = duration.get("trade")
    allow_long = str(duration.get("allow_long") or "").strip()
    if allow_long:
        if (not isinstance(trade, dict)
                or trade.get("kind") != "longer_ceiling"
                or str(trade.get("reason") or "").strip() != allow_long):
            print("[brief] duration.allow_long needs a matching longer_ceiling "
                  "duration.trade; run check-brief --allow-long \"why\"",
                  file=sys.stderr)
            return 1
    scan = _load_scan(d)
    if scan is not None and not isinstance(scan, dict):
        print("[brief] bad lyrics_scan.json: must be an object", file=sys.stderr)
        return 1
    bars = None
    trade_cost = None
    if scan is not None:
        bars = scan_bars_needed(scan)
        if isinstance(trade, dict) and trade.get("kind") == "shorter_line":
            meter = params.get("meter") or "4/4"
            try:
                checked = validate_shorter_trade(trade, scan, str(meter))
            except ValueError as exc:
                print(f"[brief] {exc}", file=sys.stderr)
                return 1
            bars = checked["bars"]
            trade_cost = checked["beats_per_syllable"]
    else:
        # Compatibility for old song folders with a written budget card but
        # no scan.  The scan path above never needs budget.json.
        budget_path = os.path.join(d, "budget.json")
        if os.path.exists(budget_path):
            try:
                budget = load(budget_path)
            except (SystemExit, OSError, json.JSONDecodeError) as exc:
                print(f"[brief] bad budget.json: {exc}", file=sys.stderr)
                return 1
            raw_bars = budget.get("bars_needed")
            if isinstance(raw_bars, int) and not isinstance(raw_bars, bool):
                bars = raw_bars
    ceiling = duration.get("ceiling_seconds")
    tempo = params.get("tempo")
    meter = params.get("meter") or "4/4"
    if (bars is not None and isinstance(bars, int) and bars > 0
            and isinstance(ceiling, int) and not isinstance(ceiling, bool)
            and isinstance(tempo, int) and not isinstance(tempo, bool)
            and tempo > 0):
        beats = beats_per_bar(str(meter))
        if beats > 0:
            seconds = bars * beats * 60.0 / tempo
            longer_ok = (allow_long or
                         (isinstance(trade, dict)
                          and trade.get("kind") == "longer_ceiling"))
            if seconds > ceiling + 1e-9 and not longer_ok:
                detail = ""
                if isinstance(trade, dict) and trade.get("kind") == "shorter_line":
                    detail = (f"; the shorter_line trade leaves {bars} bars "
                              f"at {int(round(seconds))} s")
                print(
                    f"[brief] tempo {tempo} BPM does not fit {bars} bars "
                    f"in {ceiling} s ({int(round(seconds))} s){detail}; "
                    "rerun scripts/song_budget.py and pick one trade from "
                    "the TRADE card: widen tempo, longer ceiling, or an "
                    "explicit shorter_line trade with line_bars and cost",
                    file=sys.stderr)
                return 1
    print(f"[brief] ok: {d}")
    if isinstance(trade, dict):
        cost = ""
        if isinstance(trade.get("cost"), dict):
            value = trade["cost"].get("beats_per_syllable")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cost = f"; cost {value:g} beats per syllable"
        elif trade_cost is not None:
            cost = f"; cost {trade_cost:g} beats per syllable"
        print(f"[brief] trade: {trade.get('kind')} "
              f"({trade.get('accepted_by', 'owner')}){cost}")
    return 0

def cmd_render_brief(args):
    d = song_dir(args)
    brief = load(paths(d)["brief"], EMPTY["brief"])
    text = render_brief(brief)
    with open(os.path.join(d, "brief.md"), "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[paper] rendered brief.md in {d}")
    return 0


def cmd_set_param(args):
    d = song_dir(args)
    path = paths(d)["brief"]
    brief = load(path, EMPTY["brief"])
    params = brief.setdefault("parameters", {})
    for pair in args.pairs:
        key, sep, value = pair.partition("=")
        key = key.strip()
        if not sep or key not in PARAM_KEYS:
            raise SystemExit(
                f"[paper] set-param needs key=value with key in: "
                f"{', '.join(PARAM_KEYS)}")
        if key == "tempo":
            try:
                value = int(value.strip())
            except ValueError:
                raise SystemExit("[paper] tempo must be an integer")
        params[key] = value.strip() if isinstance(value, str) else value
    save(path, brief)
    # Keep the already-built skeleton in step with the four parameters too.
    skel_path = os.path.join(d, "blueprint_skeleton.json")
    if os.path.isfile(skel_path):
        skel = load(skel_path, {})
        if isinstance(skel, dict):
            meta = skel.setdefault("meta", {})
            if isinstance(meta, dict):
                for key in PARAM_KEYS:
                    if key in params:
                        meta[key] = params[key]
                save(skel_path, skel)
    print("[paper] set " + ", ".join(args.pairs))
    return 0


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------

def section_spans(shape):
    spans, start = [], 1
    for s in shape.get("sections") or []:
        bars = int(s.get("bars") or 0)
        spans.append((start, start + bars - 1, s.get("id")))
        start += bars
    return spans


def fail(message):
    print(f"[check] {message}", file=sys.stderr)
    return 1


DEGREE_RE = re.compile(r"^([#b]*)([1-7])([+\-]*)$")
SECOND_VOICES = ("answer", "silent", "pedal")


def validate_plan(plan, shape, scan, total_bars):
    """Return every reason `plan.json` cannot guide the fill yet."""
    errors = []
    if plan.get("schema") != "plan/1":
        errors.append('schema is not "plan/1"')
    if not _is_text(plan.get("form")):
        errors.append("form is empty")

    shape_sections = shape.get("sections") or []
    by_id = {s.get("id"): s for s in shape_sections}
    plan_sections = plan.get("sections") or []
    if not plan_sections:
        errors.append("no sections")
    seen = []
    for i, sec in enumerate(plan_sections, 1):
        sid = sec.get("id")
        if not _is_text(sid):
            errors.append(f"section {i}: id is empty")
            continue
        if sid in seen:
            errors.append(f"section {i}: duplicate id {sid}")
        seen.append(sid)
        source = by_id.get(sid)
        if source is None:
            errors.append(f"section {i}: {sid} is not in shape.json")
            continue
        pitch = sec.get("mean_pitch")
        if pitch is not None:
            # The mean is optional: a section may decline the promise.  When
            # it is stated it must still be a real MIDI note.
            if (not isinstance(pitch, int) or isinstance(pitch, bool)
                    or not 0 <= pitch <= 127):
                errors.append(
                    f"section {sid}: mean_pitch {pitch!r} is not MIDI")
        if not _is_text(sec.get("texture")):
            errors.append(f"section {sid}: texture is empty")
        voices = sec.get("voices")
        if (not isinstance(voices, list) or not voices
                or not all(_is_text(v) for v in voices)):
            errors.append(f"section {sid}: voices must be a non-empty list")
        if sec.get("second_voice") not in SECOND_VOICES:
            errors.append(f"section {sid}: second_voice is not "
                          "answer, silent or pedal")
    missing = [s.get("id") for s in shape_sections if s.get("id") not in seen]
    if missing:
        errors.append("shape section(s) missing: " + ", ".join(missing))

    scan_lines = scan.get("lines") or []
    scan_ids = [r.get("id") for r in scan_lines if r.get("id")]
    plan_lines = plan.get("lines") or []
    if not plan_lines and scan_ids:
        errors.append("no lines")
    line_seen = []
    for i, row in enumerate(plan_lines, 1):
        lid = row.get("id")
        if not _is_text(lid):
            errors.append(f"line {i}: id is empty")
            continue
        if lid in line_seen:
            errors.append(f"line {i}: duplicate id {lid}")
        line_seen.append(lid)
        if lid not in scan_ids:
            errors.append(f"line {i}: {lid} is not in lyrics_scan.json")
        if not _is_text(row.get("cadence")):
            errors.append(f"line {lid}: cadence is empty")
        degree = row.get("end_degree")
        if not _is_text(degree) or not DEGREE_RE.match(degree.strip()):
            errors.append(f"line {lid}: end_degree {degree!r} is not a degree")
    missing = [lid for lid in scan_ids if lid not in line_seen]
    if missing:
        errors.append("scan line(s) missing: " + ", ".join(missing))

    def bar_ok(bar):
        return (isinstance(bar, int) and not isinstance(bar, bool)
                and 1 <= bar <= total_bars)

    hook = plan.get("hook") or {}
    hook_bars = hook.get("bars") or []
    if not hook_bars:
        errors.append("hook.bars is empty")
    for bar in hook_bars:
        if not bar_ok(bar):
            errors.append(f"hook bar {bar!r} is outside 1..{total_bars}")
    statements = hook.get("statements") or []
    if not statements:
        errors.append("hook.statements is empty")
    stated = []
    for i, row in enumerate(statements, 1):
        bar = row.get("bar")
        if not bar_ok(bar):
            errors.append(f"hook statement {i}: bar {bar!r} is outside "
                          f"1..{total_bars}")
        if bar in stated:
            errors.append(f"hook statement {i}: duplicate bar {bar}")
        stated.append(bar)
        if not _is_text(row.get("change")):
            errors.append(f"hook statement {i}: change is empty")

    climax = plan.get("climax") or {}
    bar = climax.get("bar")
    if not bar_ok(bar):
        errors.append(f"climax bar {bar!r} is outside 1..{total_bars}")
    prepared = climax.get("prepared_by")
    if not _is_text(prepared):
        errors.append("climax.prepared_by is empty")
    elif prepared not in seen:
        errors.append(f"climax.prepared_by {prepared} is not a plan section")
    return errors


def cmd_plan(args):
    d = song_dir(args)
    p = paths(d)
    if os.path.exists(p["plan"]) and not args.force:
        print(f"[paper] {FILES['plan']} exists; edit it or use --force",
              file=sys.stderr)
        return 1
    shape = load(p["shape"], EMPTY["shape"])
    scan = load(p["lyrics_scan"], {"schema": "lyrics_scan/1", "lines": []})
    sections = []
    for sec in shape.get("sections") or []:
        vocal = int(sec.get("vocal_bars") or 0)
        sections.append({
            "id": sec.get("id"),
            "mean_pitch": None,
            "texture": "medium",
            "voices": ["voc", "oud"],
            "second_voice": "answer" if vocal > 0 else "silent",
        })
    lines = [{"id": row.get("id"), "cadence": "", "end_degree": ""}
             for row in scan.get("lines") or [] if row.get("id")]
    plan = {
        "schema": "plan/1",
        "form": " ".join(str(s.get("kind") or "verse")
                         for s in shape.get("sections") or []),
        "sections": sections,
        "lines": lines,
        "hook": {"bars": [], "statements": []},
        "climax": {"bar": None, "prepared_by": ""},
    }
    save(p["plan"], plan)
    print(f"[paper] plan: {len(sections)} sections, {len(lines)} lines -> "
          f"{FILES['plan']}")
    print("[paper] fill texture, voices, second_voice, cadence, end_degree, "
          "hook and climax before the fill; mean_pitch is optional")
    return 0


READBACK_TESTS = {
    "stop": "phrasing",
    "height": "tessitura",
    "return": "variation",
    "second_line": "counterpoint",
    "peak": "climax",
}


def _readback_text(question, measured):
    """One plain sentence from the numbers; never a claim of its own."""
    if question == "stop":
        first = measured.get("first_full_rest")
        head = (f"the voice first stops for a full bar at bar {first}"
                if first else "the voice never stops for a full bar")
        rows = measured.get("line_accounting") or []
        if rows:
            return (f"{head}; see the per-line table for syllables, sung "
                    f"beats, box beats and leftover beats")
        return f"{head}; no per-line accounting in the measured craft"
    if question == "height":
        means = measured.get("means") or {}
        pairs = [(k, v) for k, v in means.items()
                 if str(k).lower().startswith("verse") and v is not None]
        lift = measured.get("chorus_lift")
        outer = measured.get("first_to_last")
        bits = [f"{name} at {value}" for name, value in pairs]
        if len(pairs) >= 2:
            change = pairs[-1][1] - pairs[0][1]
            bits.append(f"{pairs[-1][0]} {change:+.1f} st against {pairs[0][0]}")
        if lift is not None:
            bits.append(f"chorus {lift:+.1f} st above the verse mean")
        if outer is not None:
            bits.append(f"first to last {outer:+.1f} st")
        return "; ".join(bits) if bits else "no sung section to compare"
    if question == "return":
        rows = measured.get("returns") or []
        if not rows:
            return "no section returns with the same head"
        changed = sum(1 for row in rows if row.get("tail_changed"))
        names = ", ".join(f"{row.get('section')} from {row.get('source')}"
                          for row in rows[:4])
        return (f"{len(rows)} returning cell(s), {changed} with a changed "
                f"tail: {names}")
    if question == "second_line":
        bars = measured.get("instrument_bars") or 0
        with_ins = measured.get("sections_with_instrument") or []
        contour = measured.get("contour_sections") or []
        return (f"the instrument plays {bars} bars; {len(contour)} of "
                f"{len(with_ins)} section(s) with an instrument line answer "
                "with a three-pitch phrase")
    peak = measured
    if peak.get("bar") is None:
        return "no vocal note to peak on"
    extra = " unique" if peak.get("unique") else ""
    return (f"bar {peak['bar']} is the{extra} peak at {peak['pitch']} MIDI, "
            f"+{peak['margin']} st over the next bar")
    return ""


def _readback_bar(question: str, block: dict):
    """The one bar a measured answer can cite, when it has one."""
    if question == "stop":
        bar = block.get("first_full_rest")
    elif question == "peak":
        bar = block.get("bar")
    elif question == "return":
        rows = block.get("returns") or []
        bar = next((row.get("bar") for row in rows
                    if isinstance(row.get("bar"), int)), None)
    else:
        bar = None
    if isinstance(bar, int) and not isinstance(bar, bool):
        return bar
    return None


def cmd_measure_readback(args):
    d = song_dir(args)
    p = paths(d)
    if not args.craft:
        print("[paper] measure-readback needs --craft craft.json",
              file=sys.stderr)
        return 1
    try:
        craft = load(args.craft)
    except (SystemExit, OSError, json.JSONDecodeError) as exc:
        print(f"[paper] bad craft file {args.craft}: {exc}", file=sys.stderr)
        return 1
    measured = craft.get("read_back") or {}
    if not measured:
        print("[paper] craft.json has no read_back block", file=sys.stderr)
        return 1
    status = {row.get("test"): row.get("status")
              for row in craft.get("tests") or []}
    old = load(p["read_back"], EMPTY["read_back"])
    old_by_q = {row.get("question"): row
                for row in old.get("answers") or []}
    answers = []
    for question in QUESTIONS:
        block = measured.get(question) or {}
        answer = {
            "question": question,
            "measured": block,
            "text": _readback_text(question, block),
        }
        bar = _readback_bar(question, block)
        if bar is not None:
            answer["bar"] = bar
        mapped = READBACK_TESTS[question]
        if status.get(mapped) == "fail":
            explain = (old_by_q.get(question) or {}).get("explain")
            if explain:
                answer["explain"] = explain
        answers.append(answer)
    save(p["read_back"], {"schema": "read_back/1", "measured": True,
                          "answers": answers})
    for answer in answers:
        print(f"READ-BACK {answer['question']} {answer['text']}")
    print(f"[paper] measured read-back -> {FILES['read_back']}")
    return 0


def cmd_check(args):
    d = song_dir(args)
    p = paths(d)
    try:
        brief = load(p["brief"])
        shape = load(p["shape"])
        record = load(p["record"])
        read_back = load(p["read_back"])
        form_plan = load(p["form_plan"])
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 1

    brief_ids = {line.get("id") for line in brief.get("lines") or []}
    relation_ids = {r.get("id") for r in shape.get("relations") or []}

    report_path = p["report"]
    if os.path.exists(report_path):
        total_bars = int(load(report_path).get("bars") or 0)
    else:
        total_bars = sum(int(s.get("bars") or 0)
                         for s in shape.get("sections") or [])
    if total_bars <= 0:
        return fail("no bars: shape and song.report.json are empty")

    # 4. form plan order and bar counts equal the shape's.
    plan_sections = form_plan.get("sections") or []
    shape_sections = shape.get("sections") or []
    if len(plan_sections) != len(shape_sections):
        return fail("form plan has "
                    f"{len(plan_sections)} sections, shape has "
                    f"{len(shape_sections)}")
    for i, (ps, ss) in enumerate(zip(plan_sections, shape_sections), 1):
        if ps.get("id") != ss.get("id"):
            return fail(f"form plan section {i} is {ps.get('id')}, "
                        f"shape has {ss.get('id')}")
        if int(ps.get("bars") or 0) != int(ss.get("bars") or 0):
            return fail(f"form plan section {i} ({ss.get('id')}) has "
                        f"{ps.get('bars')} bars, shape has {ss.get('bars')}")

    # 1 + 2. record citations and bars.
    for i, entry in enumerate(record.get("entries") or [], 1):
        serves = str(entry.get("serves", "-"))
        if serves != "-" and serves not in brief_ids \
                and serves not in relation_ids:
            return fail(f"record entry {i}: {serves} is not in brief.json "
                        "or shape.json")
        bar = entry.get("bar")
        if not isinstance(bar, int) or isinstance(bar, bool):
            return fail(f"record entry {i}: bar {bar!r} is not an integer")
        if not 1 <= bar <= total_bars:
            return fail(f"record entry {i}: bar {bar} is outside "
                        f"1..{total_bars}")
        if not str(entry.get("what") or "").strip():
            return fail(f"record entry {i}: empty what")
        if not str(entry.get("alternative") or "").strip():
            return fail(f"record entry {i}: empty alternative")

    # 3. anchor bars fall inside one section span.
    spans = section_spans(shape)
    for name in ("opening", "peak", "return"):
        anchor = (shape.get("anchors") or {}).get(name)
        if not anchor:
            continue
        bar = anchor.get("bar")
        if not isinstance(bar, int) or isinstance(bar, bool):
            return fail(f"anchor {name}: bar {bar!r} is not an integer")
        if not 1 <= bar <= total_bars:
            return fail(f"anchor {name}: bar {bar} is outside 1..{total_bars}")
        if not any(lo <= bar <= hi for lo, hi, _ in spans):
            return fail(f"anchor {name}: bar {bar} is not inside a "
                        "section span")

    # 5. read-back: exactly the five question keys, no empty answer.
    answers = read_back.get("answers") or []
    seen = [a.get("question") for a in answers]
    missing = [q for q in QUESTIONS if q not in seen]
    extra = [q for q in seen if q not in QUESTIONS]
    if missing:
        return fail("read-back missing " + ", ".join(missing))
    if extra:
        return fail("read-back has unknown question " + ", ".join(
            str(q) for q in extra))
    if len(seen) != len(set(seen)):
        return fail("read-back has a duplicate question")
    for a in answers:
        if not str(a.get("text") or "").strip():
            return fail(f"read-back {a.get('question')}: empty answer")
        bar = a.get("bar")
        if bar is None:
            continue  # an admission is a valid answer
        if not isinstance(bar, int) or isinstance(bar, bool):
            return fail(f"read-back {a.get('question')}: bar {bar!r} is not "
                        "an integer")
        if not 1 <= bar <= total_bars:
            return fail(f"read-back {a.get('question')}: bar {bar} is "
                        f"outside 1..{total_bars}")

    if os.path.exists(p["plan"]) or getattr(args, "require_plan", False):
        if not os.path.exists(p["plan"]):
            return fail("plan.json is required but missing")
        plan_data = load(p["plan"], EMPTY["plan"])
        errors = validate_plan(plan_data, shape,
                               load(p["lyrics_scan"],
                                    {"schema": "lyrics_scan/1", "lines": []}),
                               total_bars)
        if errors:
            for err in errors:
                print(f"[check] plan: {err}", file=sys.stderr)
            return 1
        print("[check] plan ok")

    if getattr(args, "craft", None):
        try:
            craft = load(args.craft)
        except (SystemExit, OSError, json.JSONDecodeError) as exc:
            return fail(f"bad craft file {args.craft}: {exc}")
        expected = craft.get("read_back") or {}
        actual = {row.get("question"): row.get("measured")
                  for row in read_back.get("answers") or []}
        if not read_back.get("measured") or not actual:
            return fail("read_back.json is not measured; run "
                        "measure-readback")
        for question in QUESTIONS:
            if actual.get(question) != expected.get(question):
                return fail(f"read-back {question} does not match the "
                            "measured craft")
        status = {row.get("test"): row.get("status")
                  for row in craft.get("tests") or []}
        for answer in read_back.get("answers") or []:
            question = answer.get("question")
            if answer.get("explain") and status.get(
                    READBACK_TESTS.get(question)) == "pass":
                return fail(f"read-back {question}: explain is allowed only "
                            "on a fail")

    print("[check] ok")
    return 0


# --------------------------------------------------------------------------
# scan-lyrics: run intake_lyrics --scan and store lyrics_scan.json
# --------------------------------------------------------------------------

def _run_scan(d, p):
    """Scan the words and write lyrics_scan.json. Returns True on success."""
    # Prefer the laid-out file once it exists: its section tags are the ones the
    # shape and form plan use. Before layout, scan the raw fixed words.
    working = os.path.join(d, "lyrics_working.txt")
    lyrics_path = working if os.path.exists(working) else os.path.join(d, "lyrics.txt")
    if not os.path.exists(lyrics_path):
        return False
    brief_path = p["brief"] if os.path.exists(p["brief"]) else None
    scan_path = p["lyrics_scan"]
    script = os.path.join(os.path.dirname(__file__), "intake_lyrics.py")
    import subprocess
    cmd = ["python3", script, "--scan", lyrics_path, "-o", scan_path]
    if brief_path:
        cmd += ["--brief", brief_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise SystemExit(f"[paper] scan failed: {result.stderr.strip()}")
    print(result.stdout.strip())
    print(f"[paper] scan of {os.path.basename(lyrics_path)} -> {scan_path}")
    return True


def cmd_scan_lyrics(args):
    d = song_dir(args)
    p = paths(d)
    if not _run_scan(d, p):
        raise SystemExit(f"[paper] missing lyrics.txt in {d}")
    return 0


# --------------------------------------------------------------------------
# form-plan generator
# --------------------------------------------------------------------------

def _load_scan(song_dir):
    """Load lyrics_scan.json if it exists."""
    scan_path = os.path.join(song_dir, "lyrics_scan.json")
    if not os.path.exists(scan_path):
        return None
    with open(scan_path, encoding="utf-8") as f:
        return json.load(f)


def _slug_key(text):
    """Normalize a section name/id/source to a comparable key."""
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def _scan_section_bars(scan):
    """Index the scan by section id, display name and kind.

    A display name can point at more than one id when two choruses share it.
    That is not a match: budgeting one chorus from the other is the 0.3.4 bug.
    """
    by_id = {}
    by_name = {}
    for line in scan.get("lines", []):
        sid = _slug_key(line.get("section", ""))
        name = _slug_key(line.get("section_name", ""))
        if not sid:
            continue
        bars = int(line.get("est_bars") or 0)
        row = by_id.setdefault(sid, {"bars": 0, "name": name})
        row["bars"] += bars
        if name:
            by_name.setdefault(name, set()).add(sid)
    by_kind = {}
    for sid in by_id:
        kind = sid.split("_", 1)[0]
        by_kind.setdefault(kind, []).append(sid)
    return {"by_id": by_id, "by_name": by_name, "by_kind": by_kind}


def _match_scan_key(sec, scan_index):
    """Find the scan section this form-plan section draws its words from.

    Ids come first and never merge.  A display name matches only when it
    points to exactly one id.  A kind matches only when exactly one id exists.
    """
    if not scan_index:
        return None, 0
    by_id = scan_index.get("by_id") or {}
    by_name = scan_index.get("by_name") or {}
    by_kind = scan_index.get("by_kind") or {}

    def key_of(value):
        return _slug_key(value)

    for field in ("source", "id"):
        key = key_of(sec.get(field))
        if key in by_id:
            return key, by_id[key]["bars"]
    for field in ("source", "id"):
        cand = key_of(sec.get(field))
        for key in by_id:
            if key.replace("_", "") == cand.replace("_", ""):
                return key, by_id[key]["bars"]
    for field in ("name", "source", "id"):
        cand = key_of(sec.get(field))
        ids = by_name.get(cand, set())
        if len(ids) == 1:
            key = next(iter(ids))
            return key, by_id[key]["bars"]
    kind = key_of(sec.get("kind"))
    ids = by_kind.get(kind) or []
    if len(ids) == 1:
        return ids[0], by_id[ids[0]]["bars"]
    return None, 0


def _scan_line_budgets(scan):
    """Group scan line ids and their ``est_bars`` by section key."""
    by_sec = {}
    for line in scan.get("lines") or []:
        key = _slug_key(line.get("section"))
        lid = line.get("id")
        if not key or not lid:
            continue
        by_sec.setdefault(key, []).append(
            (str(lid), int(line.get("est_bars") or 0)))
    return by_sec


def _distribute_line_bars(line_rows, vocal_bars):
    """Allocate a section's vocal bars across its lines.

    Each line starts at its scan ``est_bars``.  Any vocal bars above the sum
    of the line needs are added round-robin in line order and recorded, so one
    box owner carries the exact per-line count.
    """
    if not line_rows:
        return {}
    counts = [max(0, int(est)) for _lid, est in line_rows]
    extra = max(0, int(vocal_bars) - sum(counts))
    for n in range(extra):
        counts[n % len(counts)] += 1
    return {lid: counts[i] for i, (lid, _est) in enumerate(line_rows)}


def _fit_vocal_bars(form_plan, scan):
    """Grow each section's vocal_bars to fit the scan's per-line need.

    Writes ``form_plan['line_bars']``: one entry per lyric line in a matched
    section.  A section below the sum of its lines' scan budgets grows by the
    exact deficit; a section above that sum distributes the extra bars and
    records them.  Returns (changes, unmatched, zero).
    """
    changes = []
    unmatched = []
    zero = []
    line_bars = {}
    if not scan:
        form_plan["line_bars"] = line_bars
        return changes, unmatched, zero
    scan_index = _scan_section_bars(scan)
    if not scan_index.get("by_id"):
        form_plan["line_bars"] = line_bars
        return changes, unmatched, zero
    lines_by_section = _scan_line_budgets(scan)
    for sec in form_plan.get("sections", []):
        key, needed = _match_scan_key(sec, scan_index)
        have = int(sec.get("vocal_bars") or 0)
        if key is None or needed <= 0:
            if have > 0:
                unmatched.append(sec.get("id"))
            continue
        # The section owns words but budgeted no vocal bars. A copy is allowed
        # to be instrumental; a primary is not, because words cannot be deleted.
        if have <= 0:
            if not sec.get("copy_from"):
                zero.append(sec.get("id"))
            continue
        rows = lines_by_section.get(key) or []
        if have < needed:
            delta = needed - have
            sec["vocal_bars"] = needed
            sec["bars"] = int(sec.get("bars") or 0) + delta
            changes.append({"id": sec.get("id"), "from": have,
                            "to": needed, "added": delta})
            line_bars.update(_distribute_line_bars(rows, needed))
        else:
            line_bars.update(_distribute_line_bars(rows, have))
    form_plan["line_bars"] = line_bars
    return changes, unmatched, zero


def _apply_shorter_trade(form_plan, scan, trade_line_bars):
    """Write the accepted shorter bars into the form plan exactly."""
    changes = []
    line_bars = {}
    scan_index = _scan_section_bars(scan)
    lines_by_section = _scan_line_budgets(scan)
    for sec in form_plan.get("sections", []):
        key, needed = _match_scan_key(sec, scan_index)
        if key is None:
            continue
        rows = lines_by_section.get(key) or []
        if not rows:
            continue
        counts = {lid: int(trade_line_bars.get(lid, est))
                  for lid, est in rows}
        target = sum(counts.values())
        before = max(0, int(sec.get("instrumental_before") or 0))
        after = max(0, int(sec.get("instrumental_after") or 0))
        old_bars = int(sec.get("bars") or 0)
        old_vocal = sec.get("vocal_bars")
        if old_vocal is None:
            old_vocal = max(0, old_bars - before - after)
        old_vocal = int(old_vocal)
        if old_vocal != target:
            sec["vocal_bars"] = target
            sec["bars"] = old_bars + (target - old_vocal)
            changes.append({
                "id": sec.get("id"), "from": old_vocal, "to": target,
                "added": target - old_vocal, "trade": True,
            })
        line_bars.update(counts)
    form_plan["line_bars"] = line_bars
    return changes, line_bars


def _slowest_fitting_tempo(total_bars, meter, ceiling):
    """Smallest integer BPM whose total bars fit the ceiling."""
    beats = beats_per_bar(str(meter))
    try:
        ceiling_f = float(ceiling)
    except (TypeError, ValueError):
        return None
    if total_bars <= 0 or beats <= 0 or ceiling_f <= 0:
        return None
    import math
    return int(math.ceil(total_bars * beats * 60.0 / ceiling_f - 1e-9))


def cmd_form_plan(args):
    d = song_dir(args)
    p = paths(d)
    shape = load(p["shape"], EMPTY["shape"])
    keep_flag = getattr(args, "keep_bars", None) is not None
    if keep_flag:
        keep_reason = str(args.keep_bars).strip()
        if not keep_reason:
            print("[form-plan] --keep-bars needs a reason", file=sys.stderr)
            return 2

    def shape_to_plan(shape):
        sections = []
        for s in shape.get("sections") or []:
            entry = {
                "id": s.get("id"),
                "name": s.get("name"),
                "kind": s.get("kind") or "verse",
                "source": s.get("id"),
                "bars": int(s.get("bars") or 0),
            }
            if s.get("instrumental_before"):
                entry["instrumental_before"] = int(s["instrumental_before"])
            if s.get("instrumental_after"):
                entry["instrumental_after"] = int(s["instrumental_after"])
            if s.get("vocal_bars") is not None:
                entry["vocal_bars"] = int(s["vocal_bars"])
            if s.get("copy_from"):
                entry["copy_from"] = s["copy_from"]
            if s.get("tag_from_bar"):
                entry["tag_from_bar"] = int(s["tag_from_bar"])
            if s.get("meter_changes"):
                entry["meter_changes"] = s["meter_changes"]
            sections.append(entry)
        return {"schema": "form_plan/1", "sections": sections}

    plan = shape_to_plan(shape)
    brief = load(p["brief"], EMPTY["brief"])
    params = brief.get("parameters") or {}
    duration = brief.get("duration") if isinstance(
        brief.get("duration"), dict) else {}
    budget_path = os.path.join(d, "budget.json")
    if os.path.exists(budget_path):
        try:
            budget_doc = load(budget_path)
        except (SystemExit, OSError, json.JSONDecodeError) as exc:
            print(f"[brief] bad budget.json: {exc}", file=sys.stderr)
            return 1
        budget_ceiling = (budget_doc.get("ceiling_seconds")
                          if isinstance(budget_doc, dict) else None)
        brief_ceiling = duration.get("ceiling_seconds")
        if (isinstance(budget_ceiling, int)
                and not isinstance(budget_ceiling, bool)):
            if (not isinstance(brief_ceiling, int)
                    or isinstance(brief_ceiling, bool)
                    or brief_ceiling != budget_ceiling):
                print(
                    f"[brief] duration.ceiling_seconds {brief_ceiling!r} does "
                    f"not match the budget ceiling {budget_ceiling} s; copy "
                    "the ceiling from budget.json (or rerun song_budget.py "
                    "with the owner maximum)", file=sys.stderr)
                return 1
            high = duration.get("max_seconds")
            if (isinstance(high, int) and not isinstance(high, bool)
                    and high > budget_ceiling):
                print(
                    f"[brief] duration.max_seconds {high} s is above the "
                    f"budget ceiling {budget_ceiling} s", file=sys.stderr)
                return 1
    trade = duration.get("trade")
    shorter_trade = (trade if isinstance(trade, dict)
                     and trade.get("kind") == "shorter_line" else None)
    if isinstance(trade, dict):
        try:
            _validate_trade(duration)
        except BriefError as exc:
            print(f"[form-plan] {exc}", file=sys.stderr)
            return 2

    # Fit the lyric budget before writing anything: a form plan that cannot
    # hold its words is the root of the density spiral.
    # Always rescan first: a missing or stale scan must never under-budget the
    # form. The scan reads lyrics_working.txt when it exists, else lyrics.txt.
    if _run_scan(d, p):
        scan = _load_scan(d)
    else:
        scan = None
        print("[form-plan] no lyrics.txt to scan; cannot guard lyric budget")
    changes, unmatched, zero = [], [], []
    trade_cost = None
    if scan:
        if shorter_trade is not None:
            meter = params.get("meter") or "4/4"
            try:
                checked = validate_shorter_trade(
                    shorter_trade, scan, str(meter))
            except ValueError as exc:
                print(f"[form-plan] {exc}", file=sys.stderr)
                return 2
            changes, line_bars = _apply_shorter_trade(
                plan, scan, checked["line_bars"])
            trade_cost = checked["beats_per_syllable"]
            for ch in changes:
                print(f"[form-plan] {ch['id']}: vocal_bars {ch['from']} -> "
                      f"{ch['to']} ({ch['added']:+d} bars) by shorter_line "
                      "trade")
            print(f"[form-plan] shorter_line trade: {len(checked['line_bars'])}"
                  f" line(s), cost {trade_cost:g} beats per syllable")
        elif keep_flag:
            trial = shape_to_plan(shape)
            short_changes, unmatched, zero = _fit_vocal_bars(trial, scan)
            if short_changes:
                short = ", ".join(str(c["id"]) for c in short_changes)
                print(f"[form-plan] --keep-bars cannot shorten a lyric line; "
                      f"the written shape is short in "
                      f"{len(short_changes)} section(s): {short}. Rerun "
                      "form-plan without --keep-bars to grow the form.",
                      file=sys.stderr)
                return 2
            plan["line_bars"] = trial.get("line_bars") or {}
            changes = []
        else:
            changes, unmatched, zero = _fit_vocal_bars(plan, scan)

        # Filter unmatched: don't warn about instrumental kinds
        kind_by_id = {s.get("id"): (s.get("kind") or "").lower()
                      for s in shape.get("sections") or []}
        instrumental_kinds = {"intro", "interlude", "outro", "prelude", "coda"}
        unmatched = [uid for uid in unmatched
                     if kind_by_id.get(uid) not in instrumental_kinds]
        total_bars = sum(int(s.get("bars") or 0)
                         for s in plan.get("sections") or [])
        tempo = params.get("tempo")
        meter = params.get("meter") or "4/4"
        ceiling = duration.get("ceiling_seconds")
        longer_ceiling = (trade.get("reason") if isinstance(trade, dict)
                          and trade.get("kind") == "longer_ceiling" else "")
        allow_long = str(duration.get("allow_long") or "").strip()
        if not allow_long and isinstance(longer_ceiling, str):
            allow_long = longer_ceiling.strip()
        seconds = None
        if tempo and ceiling:
            try:
                seconds = (total_bars * beats_per_bar(str(meter)) * 60.0
                           / float(tempo))
            except (TypeError, ValueError, ZeroDivisionError):
                seconds = None
        if changes:
            for ch in changes:
                print(f"[form-plan] {ch['id']}: vocal_bars {ch['from']} -> "
                      f"{ch['to']} (+{ch['added']} bars) to fit lyrics")
        if seconds is not None:
            print(f"[form-plan] {total_bars} bars = {int(round(seconds))} s "
                  f"at {tempo} BPM; the ceiling is {ceiling} s.")
        if (seconds is not None and ceiling
                and seconds > float(ceiling)):
            if allow_long:
                print(f"[form-plan] over the {ceiling} s ceiling; allowed by "
                      f"allow_long: {allow_long}")
            else:
                if changes:
                    print(f"[form-plan] the lyric budget needs {total_bars} "
                          f"bars = {int(round(seconds))} s; the ceiling is "
                          f"{ceiling} s.")
                    print("[form-plan] no section was grown; return to the "
                          "brief for a fitting tempo or a longer duration.")
                else:
                    print(f"[form-plan] the written shape is {total_bars} "
                          f"bars = {int(round(seconds))} s; the ceiling is "
                          f"{ceiling} s.")
                fitted = _slowest_fitting_tempo(total_bars, meter, ceiling)
                if fitted is not None:
                    print(f"[form-plan] the slowest fitting tempo at this "
                          f"ceiling is {fitted} BPM; if it is outside the "
                          "owner's range, widen the range and record why in "
                          "the brief assumptions.")
                print("[form-plan] or record a longer duration:")
                print(f'            paper.py check-brief {d} '
                      '--allow-long "why"')
                return 2
        if unmatched:
            print("[form-plan] WARNING: no scan section matches "
                  + ", ".join(str(x) for x in unmatched)
                  + "; rename the shape section to match a lyric header, or "
                  "check `--strict-density` will catch compression")
        if zero:
            print("[form-plan] WARNING: section(s) "
                  + ", ".join(str(x) for x in zero)
                  + " match lyric words but have vocal_bars=0; give them bars "
                  "or mark them copy_from")
        if not changes and not unmatched and not zero:
            print("[form-plan] lyric budget already fits every section")
    else:
        print("[form-plan] no words file to scan; add lyrics.txt to guard "
              "against lyric compression")

    if not args.apply:
        print("[form-plan] dry run: no files written; add --apply to write")
        return 0
    if changes:
        # Mirror the corrections into shape.json so `paper.py check`
        # (which compares bars) stays consistent.  Only --apply does this.
        by_id = {s.get("id"): s for s in shape.get("sections") or []}
        for ch in changes:
            s = by_id.get(ch["id"])
            if s is not None:
                s["vocal_bars"] = ch["to"]
                s["bars"] = int(s.get("bars") or 0) + ch["added"]
        save(p["shape"], shape)
    save(p["form_plan"], plan)
    print(f"[paper] form plan: {len(plan['sections'])} sections -> "
          f"{FILES['form_plan']}")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(prog="paper.py")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="create empty paper artifacts")
    p.add_argument("song_dir")
    p.set_defaults(func=cmd_init)

    add = sub.add_parser("add", help="append one line or row")
    add_sub = add.add_subparsers(dest="kind", required=True)

    b = add_sub.add_parser("brief")
    b.add_argument("text")
    b.add_argument("--role", default="spine",
                   choices=["spine", "exclusion", "example"])
    b.add_argument("--checkable", default=None)
    b.add_argument("--song-dir", default=".")
    b.set_defaults(func=cmd_add_brief)

    s = add_sub.add_parser("shape")
    s.add_argument("--section", default=None,
                   help="section name, one table row")
    s.add_argument("--id", default=None)
    s.add_argument("--bars", type=int, default=0)
    s.add_argument("--kind", default="verse")
    s.add_argument("--density", type=int, default=0)
    s.add_argument("--intensity", type=int, default=0)
    s.add_argument("--sounds", default=None,
                   help="comma-separated sounding voices")
    s.add_argument("--job", default="")
    s.add_argument("--vocal-bars", type=int, default=None)
    s.add_argument("--instrumental-before", type=int, default=0)
    s.add_argument("--instrumental-after", type=int, default=0)
    s.add_argument("--copy-from", default=None)
    s.add_argument("--tag-from-bar", type=int, default=None)
    s.add_argument("--meter-change", action="append", default=None,
                   help='JSON object, e.g. {"bar":5,"meter":"1/4"}')
    s.add_argument("--relation", default=None)
    s.add_argument("--anchor", default=None,
                   choices=["opening", "peak", "return"])
    s.add_argument("--bar", type=int, default=None)
    s.add_argument("--change", default=None)
    s.add_argument("--spine", default=None)
    s.add_argument("--cut", default=None)
    s.add_argument("--song-dir", default=".")
    s.set_defaults(func=cmd_add_shape)

    r = add_sub.add_parser("record")
    r.add_argument("--bar", type=int, required=True)
    r.add_argument("--what", required=True)
    r.add_argument("--serves", default="-")
    r.add_argument("--alternative", required=True)
    r.add_argument("--song-dir", default=".")
    r.set_defaults(func=cmd_add_record)

    rb = add_sub.add_parser("readback")
    rb.add_argument("--question", required=True, choices=QUESTIONS)
    rb.add_argument("--text", required=True)
    rb.add_argument("--bar", type=int, default=None)
    rb.add_argument("--song-dir", default=".")
    rb.set_defaults(func=cmd_add_readback)

    p = sub.add_parser("render", help="write the four Markdown pages")
    p.add_argument("song_dir")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("render-brief", help="write only brief.md")
    p.add_argument("song_dir")
    p.set_defaults(func=cmd_render_brief)

    p = sub.add_parser("check-brief", help="validate brief.json")
    p.add_argument("song_dir")
    p.add_argument("--require-parameters", action="store_true",
                   help="require key, maqam, meter and tempo")
    p.add_argument("--require-duration", action="store_true",
                   help="require the duration block")
    p.add_argument("--allow-long", default=None, metavar="REASON",
                   help="record a longer_ceiling trade and its reason")
    p.add_argument("--accepted-by", choices=("owner", "assumption"),
                   default="owner",
                   help="who accepted the --allow-long trade")
    p.add_argument("--require-style", action="store_true",
                   help="require the spine and the style-term ledger")
    p.set_defaults(func=cmd_check_brief)

    p = sub.add_parser("set-param", help="set parameters in brief.json")
    p.add_argument("song_dir")
    p.add_argument("pairs", nargs="+", metavar="key=value")
    p.set_defaults(func=cmd_set_param)

    p = sub.add_parser("check", help="resolve the citations")
    p.add_argument("song_dir")
    p.add_argument("--require-plan", action="store_true",
                   help="require a filled plan.json")
    p.add_argument("--craft", default=None,
                   help="craft.json; recompute the measured read-back")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("measure-readback",
                       help="write read_back.json from craft.json")
    p.add_argument("song_dir")
    p.add_argument("--craft", default=None, help="craft.json")
    p.set_defaults(func=cmd_measure_readback)

    p = sub.add_parser("plan", help="write the plan.json template")
    p.add_argument("song_dir")
    p.add_argument("--force", action="store_true",
                   help="replace an existing plan.json")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("form-plan", help="generate form_plan.json from shape")
    p.add_argument("song_dir")
    p.add_argument("--apply", action="store_true",
                   help="write form_plan.json and mirror into shape.json")
    p.add_argument("--keep-bars", default=None, metavar="REASON",
                   help="compatibility only: refuses a shape short of the "
                        "lyric budget and writes no keep_bars block")
    p.set_defaults(func=cmd_form_plan)

    p = sub.add_parser("scan-lyrics", help="run intake scan and store lyrics_scan.json")
    p.add_argument("song_dir")
    p.set_defaults(func=cmd_scan_lyrics)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    # add shape: turn meter-change JSON strings into objects.
    if getattr(args, "func", None) is cmd_add_shape \
            and getattr(args, "meter_change", None):
        changes = []
        for raw in args.meter_change:
            try:
                changes.append(json.loads(raw))
            except json.JSONDecodeError as exc:
                print(f"[paper] bad --meter-change {raw!r}: {exc}",
                      file=sys.stderr)
                return 1
        args.meter_change = changes
    if getattr(args, "func", None) is cmd_add_shape \
            and getattr(args, "sounds", None):
        args.sounds = [x.strip() for x in args.sounds.split(",") if x.strip()]
    if getattr(args, "func", None) is cmd_add_shape \
            and args.section is not None and args.bar is not None \
            and args.anchor is None:
        print("[paper] --bar belongs with --anchor", file=sys.stderr)
        return 1
    if getattr(args, "func", None) is cmd_add_shape \
            and args.anchor is not None and args.bar is None:
        print("[paper] --anchor needs --bar", file=sys.stderr)
        return 1
    result = args.func(args)
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())
