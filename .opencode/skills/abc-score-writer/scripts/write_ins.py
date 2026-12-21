#!/usr/bin/env python3
"""Expand the model's second voice (``ins.json``) into ``fill.json``.

The model writes ``ins.json`` (schema ``ins/2``): a map of at least two named
cells and one explicit rule for every skeleton section.  This script only
expands those small cells into the section's bars and checks the mechanical
facts: maqam degrees, exact bar sums or a cell that fits a real vocal gap,
known section ids, and the final outro rest bar.  It never chooses a pattern
or fills a missing creative cell.

Schema::

    {
      "schema": "ins/2",
      "cells": {
        "motif": ["5:1 b6:.5 5:.5 4:1 b3:1", "4:.5 b3:.5 2:1 1:2"],
        "answer": ["b3:.5 4:.5 5:1 4:.5 b3:.5 b3:1"],
        "turn": ["5:.5 b6:.5 4:.5 b3:.5"]
      },
      "sections": {
        "intro": [
          {"cell": "motif", "on": "instrumental", "density": 4},
          {"cell": "answer", "on": "line_ends", "density": 1}
        ],
        "verse_1": [
          {"cell": "answer", "on": "line_ends", "density": 1},
          {"cell": "turn", "on": "vocal_gaps", "density": 2}
        ],
        "interlude_1": [
          {"cell": "motif", "on": "all", "density": 4},
          {"cell": "answer", "on": "all", "density": 1}
        ],
        "outro": {"cell": "motif", "on": "all", "density": 4,
                  "rest_bars": [12]}
      }
    }

A cell is one to eight bar strings (list or ``|``-separated).  For full-bar
placement every bar must sum to the meter's bar length.  An 8-bar cell with
``on: "all"`` and density 4 fills an 8-bar interlude as one through-composed
phrase.  A short cell may be shorter than one bar only when used with
``on: "vocal_gaps"``: it is placed inside an explicit rest span in a sung
vocal bar, never over a sung syllable.  Degree tokens use the engine notation
(``1``, ``b3``, ``5-``); rest tokens are ``r:beats``.  ``on`` modes are
``all``, ``instrumental``, ``line_ends``, ``line_heads``, ``none`` and
``vocal_gaps``.  ``line_ends`` means the whole last sung bar (not just a rest
inside it).  Density 1-4 limits eligible bars in each four-bar block for
``all``/``instrumental``, consecutive line-edge bars for
``line_ends``/``line_heads``, or gap spans per four-bar block for
``vocal_gaps``.  A ``vocal_gaps`` rule may add ``gap_min`` and/or ``gap_max``
(positive beats) to choose only spans in that length range; smaller or larger
gaps are skipped before density selection.  Optional ``rest_bars`` are 1-based
bar numbers inside that section to leave as full-bar rests.

Run after ``author_fill.py`` and before ``compile_abc.py``.  Idempotent.
Before overwriting ``fill.json`` the previous fill is copied to
``16_work/history/fill.before_ins.json``.  Both a real run and ``--dry-run``
end with an instrument summary: active bars, distinct bar strings, the share
of active bars using the most repeated bar string, and the longest run of
consecutive active bars.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from fractions import Fraction

sys.path.insert(0, os.path.dirname(__file__))
from sketch_melody import MAQAM  # noqa: E402

TOKEN_LINE = re.compile(r"@([^:\s]+):")
LINE_ID_RE = re.compile(r"@([^:\s]+):")


class InsError(Exception):
    pass


def parse_meter(text):
    m = re.match(r"^(\d+)/(\d+)$", str(text or "").strip())
    if not m or int(m.group(1)) <= 0 or int(m.group(2)) <= 0:
        raise InsError("bad meter %r; accepted: N/D, for example 4/4" % text)
    return int(m.group(1)) * 4 / int(m.group(2))


def bar_beats(meter):
    beats = Fraction(meter).limit_denominator(64) if isinstance(meter, str) else Fraction(str(meter)).limit_denominator(64)
    return beats


def fmt_beats(value: Fraction) -> str:
    return (str(value.numerator) if value.denominator == 1
            else f"{value.numerator}/{value.denominator}")


def split_units(text: str) -> list[str]:
    units: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text or "":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch.isspace() and depth == 0:
            if buf:
                units.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        units.append("".join(buf))
    return units


def _dur_text(text: str) -> Fraction:
    text = text.strip().rstrip("~")
    if "/" in text:
        a, b = text.split("/", 1)
        return Fraction(int(a), int(b))
    return Fraction(text).limit_denominator(64)


def _unit_kind_dur(unit: str) -> tuple[str, Fraction]:
    if unit.startswith("r:"):
        return "rest", _dur_text(unit[2:])
    if unit.startswith("(") and unit.endswith(")"):
        inner = split_units(unit[1:-1])
        total = Fraction(0)
        for part in inner:
            _kind, dur = _unit_kind_dur(part)
            total += dur
        return "note", total
    return "note", _dur_text(unit.rsplit(":", 1)[-1])


def parse_cell(value, name, maqam, meter_beats):
    """Parse one named cell; return (bars, totals, raw_texts)."""
    if isinstance(value, str):
        raw_bars = value.split("|")
    elif isinstance(value, list) and value:
        raw_bars = []
        for item in value:
            if not isinstance(item, str):
                raise InsError("cell %r must be a list of bar strings" % name)
            raw_bars.extend(item.split("|"))
    else:
        raise InsError(
            "cell %r must be one to eight bar strings (list or '|'-separated)"
            % name)
    bars = [b.strip() for b in raw_bars]
    if not bars or any(not b for b in bars):
        raise InsError("cell %r has an empty bar" % name)
    if len(bars) > 8:
        raise InsError(
            "cell %r has %d bars; a cell may have at most eight bar strings"
            % (name, len(bars)))
    allowed = set(MAQAM.get(maqam, []))
    out = []
    totals = []
    for bi, text in enumerate(bars, 1):
        tokens = text.split()
        total = Fraction(0)
        for token in tokens:
            if token == "rest":
                raise InsError(
                    "cell %r bar %d: use r:<beats> for a partial rest, not "
                    "'rest' inside a cell" % (name, bi))
            if ":" not in token:
                raise InsError(
                    "cell %r bar %d: token %r needs degree:beats"
                    % (name, bi, token))
            degree, dur_text = token.split(":", 1)
            try:
                dur = Fraction(dur_text)
            except (ValueError, ZeroDivisionError):
                raise InsError(
                    "cell %r bar %d: bad duration %r in %r"
                    % (name, bi, dur_text, token))
            if dur <= 0:
                raise InsError(
                    "cell %r bar %d: duration must be positive in %r"
                    % (name, bi, token))
            if degree != "r":
                base = degree.rstrip("+-")
                if not base or base not in allowed:
                    raise InsError(
                        "cell %r bar %d: degree %r is outside maqam %s "
                        "(allowed: %s)" % (
                            name, bi, degree, maqam,
                            ", ".join(MAQAM.get(maqam, []))))
            total += dur
        if total > meter_beats:
            raise InsError(
                "cell %r bar %d sums to %s beats, meter needs %s"
                % (name, bi, fmt_beats(total), fmt_beats(meter_beats)))
        if total < meter_beats and len(bars) > 1:
            raise InsError(
                "cell %r bar %d sums to %s beats, meter needs %s; only a "
                "one-bar short cell may be used for vocal_gaps"
                % (name, bi, fmt_beats(total), fmt_beats(meter_beats)))
        out.append(" ".join(tokens))
        totals.append(total)
    return out, totals


def line_groups(bars):
    groups = {}
    order = []
    for i, bar in enumerate(bars):
        syl = str(bar.get("syl") or "")
        m = TOKEN_LINE.match(syl)
        if not m:
            continue
        lid = m.group(1)
        if lid not in groups:
            groups[lid] = []
            order.append(lid)
        groups[lid].append(i)
    return [groups[lid] for lid in order]


def select_bars(rule, bars):
    on = rule["on"]
    density = int(rule["density"])
    n = len(bars)
    if on == "none":
        return []
    if on == "all":
        eligible = list(range(n))
        blocks = {}
        for i in eligible:
            blocks.setdefault(i // 4, []).append(i)
        chosen = []
        for key in sorted(blocks):
            chosen.extend(blocks[key][:density])
        return chosen
    if on == "instrumental":
        eligible = [i for i, b in enumerate(bars)
                    if not TOKEN_LINE.match(str(b.get("syl") or ""))]
        blocks = {}
        for i in eligible:
            blocks.setdefault(i // 4, []).append(i)
        chosen = []
        for key in sorted(blocks):
            chosen.extend(blocks[key][:density])
        return chosen
    if on == "line_ends":
        chosen = []
        for group in line_groups(bars):
            chosen.extend(group[-density:])
        return chosen
    if on == "line_heads":
        chosen = []
        for group in line_groups(bars):
            chosen.extend(group[:density])
        return chosen
    if on == "vocal_gaps":
        return []
    raise InsError("unknown 'on' %r; accepted: all, instrumental, line_ends, "
                   "line_heads, none, vocal_gaps" % on)


def section_rules(entry, sid):
    if isinstance(entry, dict):
        rules = [entry]
    elif isinstance(entry, list) and entry and all(isinstance(x, dict) for x in entry):
        rules = entry
    else:
        raise InsError(
            "section %r needs a rule object or a non-empty list of rule "
            "objects with cell, on and density" % sid)
    return rules


def vocal_gap_spans(rows, bars):
    """Return explicit rest spans inside sung bars of one section.

    Each item is ``(bar_index, start_beat, gap_beats, line_id)`` where the bar
    has at least one vocal note and the span is a written rest inside that bar.
    """
    spans = []
    for bi, row in enumerate(rows):
        text = str(row[0] if row else "")
        if not text.strip() or text.strip() == "rest":
            continue
        units = split_units(text)
        parsed = []
        has_note = False
        for unit in units:
            kind, dur = _unit_kind_dur(unit)
            parsed.append((kind, dur))
            if kind == "note":
                has_note = True
        if not has_note:
            continue
        offset = Fraction(0)
        line_id = ""
        if bi < len(bars):
            m = LINE_ID_RE.search(str(bars[bi].get("syl") or ""))
            if m:
                line_id = m.group(1)
        for kind, dur in parsed:
            if kind == "rest" and dur > 0:
                spans.append((bi, offset, dur, line_id))
            offset += dur
    return spans


def _gap_bound(rule: dict, key: str, sid: str):
    value = rule.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise InsError(
            "section %r %s must be a positive number of beats" % (sid, key))
    try:
        beats = Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise InsError(
            "section %r %s must be a positive number of beats" % (sid, key))
    if beats <= 0:
        raise InsError(
            "section %r %s must be a positive number of beats" % (sid, key))
    return beats


def eligible_gap_spans(rows, bars, rule: dict, sid: str):
    """Rest spans inside sung bars, filtered by optional gap_min/gap_max."""
    spans = vocal_gap_spans(rows, bars)
    lo = _gap_bound(rule, "gap_min", sid)
    hi = _gap_bound(rule, "gap_max", sid)
    if lo is not None and hi is not None and lo > hi:
        raise InsError(
            "section %r gap_min %s is greater than gap_max %s"
            % (sid, fmt_beats(lo), fmt_beats(hi)))
    if lo is None and hi is None:
        return spans
    return [span for span in spans
            if (lo is None or span[2] >= lo) and (hi is None or span[2] <= hi)]


def select_gap_spans(rows, bars, rule: dict, sid: str):
    """Pick up to density eligible gap spans from each four-bar block."""
    spans = eligible_gap_spans(rows, bars, rule, sid)
    bounds = []
    if rule.get("gap_min") is not None:
        bounds.append("gap_min %s" % rule["gap_min"])
    if rule.get("gap_max") is not None:
        bounds.append("gap_max %s" % rule["gap_max"])
    if not spans:
        tail = (" matching " + " ".join(bounds)) if bounds else ""
        raise InsError(
            "section %r has no explicit vocal rest spans inside sung bars for "
            "on 'vocal_gaps'%s; write r:<beats> rests in the melody cell, "
            "widen gap_min/gap_max, or choose another 'on' mode" % (sid, tail))
    blocks: dict[int, list] = {}
    for span in spans:
        blocks.setdefault(span[0] // 4, []).append(span)
    selected = []
    for key in sorted(blocks):
        selected.extend(blocks[key][:int(rule["density"])])
    return selected


def instrument_summary(ins_by_section: dict) -> dict:
    """Report-only repetition summary over non-rest instrument bar strings."""
    active = []
    for _sid, bars in ins_by_section.items():
        active.extend(str(bar).strip() for bar in bars if str(bar).strip() != "rest")
    counts: dict[str, int] = {}
    for text in active:
        counts[text] = counts.get(text, 0) + 1
    top = max(counts.values()) if counts else 0
    top_text = max(counts, key=counts.get) if counts else None
    longest = run = 0
    for _sid, bars in ins_by_section.items():
        run = 0
        for bar in bars:
            if str(bar).strip() == "rest":
                run = 0
            else:
                run += 1
                longest = max(longest, run)
    return {
        "active_bars": len(active),
        "distinct_bars": len(counts),
        "most_repeated_count": top,
        "most_repeated_share": round(top / len(active), 3) if active else 0.0,
        "most_repeated_bar": top_text,
        "longest_active_run": longest,
    }


def print_instrument_summary(summary: dict, prefix: str = "[ins]") -> None:
    print("%s instrument summary: %d active bar(s), %d distinct bar string(s), "
          "most repeated %d (%.0f%%), longest active run %d bar(s)"
          % (prefix, summary["active_bars"], summary["distinct_bars"],
             summary["most_repeated_count"],
             100.0 * summary["most_repeated_share"],
             summary["longest_active_run"]))


def validate_spec(spec, sk, maqam, meter_beats, fill=None):
    if not isinstance(spec, dict):
        raise InsError("ins.json must be a JSON object")
    schema = spec.get("schema")
    if schema == "ins/1":
        raise InsError(
            "ins/1 is no longer accepted; migrate to schema 'ins/2': put "
            "each named cell in a 'cells' map (at least two cells) and use "
            "that cell name in every section rule")
    if schema != "ins/2":
        raise InsError(
            "ins.json schema must be 'ins/2', got %r" % schema)
    unknown_top = sorted(set(spec) - {"schema", "cells", "sections"})
    if unknown_top:
        raise InsError(
            "ins.json has unknown top-level key(s): %s; accepted: schema, "
            "cells, sections" % ", ".join(unknown_top))
    raw_cells = spec.get("cells")
    if not isinstance(raw_cells, dict) or len(raw_cells) < 2:
        raise InsError(
            "ins/2 needs a 'cells' object with at least two named cells")
    cells = {}
    cell_totals = {}
    for name, value in raw_cells.items():
        if not isinstance(name, str) or not name.strip():
            raise InsError("cell names must be non-empty strings")
        parsed, totals = parse_cell(value, name, maqam, meter_beats)
        cells[name] = parsed
        cell_totals[name] = totals
    smap = spec.get("sections")
    if not isinstance(smap, dict):
        raise InsError("ins.json needs a 'sections' object with one entry per "
                       "skeleton section")
    known = [s.get("id") for s in sk.get("sections") or []]
    for sid in known:
        if sid not in smap:
            raise InsError(
                "ins.json is missing a choice for section %r; add its cell, "
                "on and density" % sid)
    extra = sorted(set(smap) - set(known))
    if extra:
        raise InsError(
            "ins.json names unknown section(s): %s; skeleton sections are %s"
            % (", ".join(extra), ", ".join(str(x) for x in known)))

    fill_map = (fill or {}).get("fill") or {}
    resolved = {}
    for sec in sk.get("sections") or []:
        sid = sec.get("id")
        bars = sec.get("bars") or []
        n = len(bars)
        ins = ["rest"] * n
        rows = fill_map.get(sid) or []
        for rule in section_rules(smap[sid], sid):
            unknown = sorted(set(rule) - {
                "cell", "on", "density", "rest_bars", "gap_min", "gap_max"})
            if unknown:
                raise InsError(
                    "section %r rule has unknown key(s): %s; accepted keys: "
                    "cell, on, density, rest_bars, gap_min, gap_max"
                    % (sid, ", ".join(unknown)))
            if "cell" not in rule:
                raise InsError("section %r rule is missing 'cell'" % sid)
            if rule["cell"] not in cells:
                raise InsError(
                    "section %r cell %r is unknown; named cells: %s"
                    % (sid, rule["cell"], ", ".join(sorted(cells))))
            if "on" not in rule:
                raise InsError(
                    "section %r rule is missing 'on'; accepted: all, "
                    "instrumental, line_ends, line_heads, none, vocal_gaps" % sid)
            if "density" not in rule:
                raise InsError("section %r rule is missing 'density'" % sid)
            if isinstance(rule["density"], bool) or not isinstance(rule["density"], int) \
                    or not 1 <= rule["density"] <= 4:
                raise InsError(
                    "section %r density must be an integer 1-4" % sid)
            on = rule["on"]
            if rule.get("gap_min") is not None or rule.get("gap_max") is not None:
                if on != "vocal_gaps":
                    raise InsError(
                        "section %r gap_min/gap_max are only accepted with "
                        "on 'vocal_gaps'" % sid)
                _gap_bound(rule, "gap_min", sid)
                _gap_bound(rule, "gap_max", sid)
            if on == "vocal_gaps":
                names = cells[rule["cell"]]
                totals = cell_totals[rule["cell"]]
                if len(names) != 1:
                    raise InsError(
                        "section %r cell %r has %d bars; a vocal_gaps cell "
                        "must be one short bar string"
                        % (sid, rule["cell"], len(names)))
                if len(rows) != n:
                    raise InsError(
                        "section %r fill has %d rows but skeleton has %d bars"
                        % (sid, len(rows), n))
                cell_beats = totals[0]
                selected = select_gap_spans(rows, bars, rule, sid)
                used_bars = set()
                for bi, start, gap_beats, line_id in selected:
                    if bi in used_bars:
                        continue
                    if cell_beats > gap_beats:
                        label = line_id or "unknown"
                        raise InsError(
                            "section %r line %s bar %d: vocal gap is %s "
                            "beat(s) but cell %r is %s beat(s); shorten the "
                            "cell or write a longer rest"
                            % (sid, label, bi + 1, fmt_beats(gap_beats),
                               rule["cell"], fmt_beats(cell_beats)))
                    pieces = []
                    if start > 0:
                        pieces.append("r:" + fmt_beats(start))
                    pieces.append(names[0])
                    trailing = meter_beats - start - cell_beats
                    if trailing < 0:
                        raise InsError(
                            "section %r bar %d: cell %r does not fit the bar"
                            % (sid, bi + 1, rule["cell"]))
                    if trailing > 0:
                        pieces.append("r:" + fmt_beats(trailing))
                    ins[bi] = " ".join(pieces)
                    used_bars.add(bi)
                continue
            # Full-bar placement requires every bar of the cell to fill a bar.
            for bi_cell, total in enumerate(cell_totals[rule["cell"]], 1):
                if total != meter_beats:
                    raise InsError(
                        "section %r cell %r bar %d sums to %s beats, meter "
                        "needs %s for full-bar placement"
                        % (sid, rule["cell"], bi_cell,
                           fmt_beats(total), fmt_beats(meter_beats)))
            try:
                selected = select_bars(rule, bars)
            except InsError as exc:
                raise InsError("section %r: %s" % (sid, exc))
            cell = cells[rule["cell"]]
            for k, bi in enumerate(selected):
                if 0 <= bi < n:
                    ins[bi] = cell[k % len(cell)]
            rest_bars = rule.get("rest_bars") or []
            if not isinstance(rest_bars, list):
                raise InsError("section %r rest_bars must be a list" % sid)
            for rb in rest_bars:
                if isinstance(rb, bool) or not isinstance(rb, int):
                    raise InsError(
                        "section %r rest_bars must be 1-based bar numbers"
                        % sid)
                if not 1 <= rb <= n:
                    raise InsError(
                        "section %r rest bar %r is outside 1..%d"
                        % (sid, rb, n))
                ins[rb - 1] = "rest"
        # Rest bars are allowed with vocal_gaps too.
        for rule in section_rules(smap[sid], sid):
            rest_bars = rule.get("rest_bars") or []
            if not isinstance(rest_bars, list):
                raise InsError("section %r rest_bars must be a list" % sid)
            for rb in rest_bars:
                if isinstance(rb, bool) or not isinstance(rb, int):
                    raise InsError(
                        "section %r rest_bars must be 1-based bar numbers"
                        % sid)
                if not 1 <= rb <= n:
                    raise InsError(
                        "section %r rest bar %r is outside 1..%d"
                        % (sid, rb, n))
                ins[rb - 1] = "rest"
        if sec.get("kind") == "outro" and n and ins[-1] != "rest":
            raise InsError(
                "section %r final bar %d must be a rest; add %d to rest_bars "
                "or choose 'on': 'none'" % (sid, n, n))
        resolved[sid] = ins
    return resolved


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--song-dir", required=True)
    ap.add_argument("--dry-run", "--explain", dest="dry_run",
                    action="store_true",
                    help="print per-section/rule bar placement without writing")
    a = ap.parse_args()
    sd = a.song_dir
    sk_path = os.path.join(sd, "blueprint_skeleton.json")
    fill_path = os.path.join(sd, "fill.json")
    brief_path = os.path.join(sd, "brief.json")
    ins_path = os.path.join(sd, "ins.json")
    if not os.path.isfile(ins_path):
        sys.exit("[ins] missing %s; write the model's named cells and "
                 "section map there (schema ins/2), then rerun" % ins_path)
    try:
        sk = json.load(open(sk_path, encoding="utf-8"))
        fill = json.load(open(fill_path, encoding="utf-8"))
        brief = json.load(open(brief_path, encoding="utf-8"))
        spec = json.load(open(ins_path, encoding="utf-8"))
        raw_maqam = brief["parameters"].get("maqam")
        if not isinstance(raw_maqam, str) or not raw_maqam.strip():
            raise InsError("[missing_maqam] brief.json parameters.maqam is "
                           "missing; set it in brief.json before write_ins.py")
        m = raw_maqam.strip().lower()
        if m not in MAQAM:
            raise InsError("unknown maqam %s" % m)
        meter = str(brief["parameters"].get("meter") or "4/4")
        resolved = validate_spec(spec, sk, m, bar_beats(parse_meter(meter)),
                                 fill=fill)
    except (OSError, json.JSONDecodeError, KeyError, InsError) as exc:
        sys.exit("[ins] %s" % exc)

    if a.dry_run:
        meter_beats = bar_beats(parse_meter(meter))
        fill_map = fill.get("fill") or {}
        print("[dry-run] no file written")
        for sec in sk.get("sections") or []:
            sid = sec.get("id")
            bars = sec.get("bars") or []
            rows = fill_map.get(sid) or []
            print(f"section {sid} ({len(bars)} bars)")
            for ridx, rule in enumerate(section_rules(
                    spec["sections"][sid], sid), 1):
                on = rule["on"]
                if on == "vocal_gaps":
                    selected = select_gap_spans(rows, bars, rule, sid)
                    chosen = []
                    for bi, _start, _gap, _line in selected:
                        if bi not in chosen:
                            chosen.append(bi)
                else:
                    chosen = list(select_bars(rule, bars))
                rest_bars = set(int(x) - 1 for x in (rule.get("rest_bars") or []))
                labels = []
                for bi in chosen:
                    if bi in rest_bars:
                        state = "rest-bar"
                    else:
                        text = str(rows[bi][0] if bi < len(rows) and rows[bi]
                                   else "").strip()
                        if not text or text == "rest":
                            state = "vocal-silent"
                        else:
                            units = split_units(text)
                            try:
                                has_note = any(_unit_kind_dur(u)[0] == "note"
                                               for u in units)
                                has_rest = any(
                                    _unit_kind_dur(u)[0] == "rest"
                                    and _unit_kind_dur(u)[1] > 0 for u in units)
                                state = ("vocal-silent" if not has_note else
                                         "vocal-gap" if has_rest else
                                         "under-vocal")
                            except ValueError:
                                state = "unparsed"
                    labels.append(f"bar {bi + 1}:{state}")
                print(f"  rule {ridx}: cell {rule['cell']!r} on {on!r} "
                      f"density {rule['density']} -> "
                      + (", ".join(labels) if labels else "no bars"))
        print_instrument_summary(instrument_summary(resolved), "[dry-run]")
        return

    stats = {}
    for sec in sk.get("sections") or []:
        sid = sec.get("id")
        rows = fill.get("fill", {}).get(sid)
        if rows is None:
            continue
        if len(rows) != len(sec.get("bars") or []):
            sys.exit("[ins] section %r fill has %d rows but skeleton has %d "
                     "bars" % (sid, len(rows), len(sec.get("bars") or [])))
        ins = resolved[sid]
        for i, row in enumerate(rows):
            row[1] = ins[i]
        stats[sid] = sum(1 for x in ins if x != "rest")

    # Keep a history copy before overwriting the previous fill.
    history_dir = os.path.join(sd, "16_work", "history")
    os.makedirs(history_dir, exist_ok=True)
    if os.path.isfile(fill_path):
        shutil.copyfile(fill_path,
                        os.path.join(history_dir, "fill.before_ins.json"))
    json.dump(fill, open(fill_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("[ins] wrote instrument bars: " + ", ".join(
        "%s %d/%d" % (k, v, len(fill["fill"][k])) for k, v in stats.items()))
    print_instrument_summary(instrument_summary(resolved))


if __name__ == "__main__":
    main()
