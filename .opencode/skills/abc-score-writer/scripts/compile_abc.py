#!/usr/bin/env python3
"""Compile a musical Blueprint (JSON) into a SheetSage2-style two-voice ABC.

The model composes in scale degrees and beats.  This script does the notation
math: bar sums, voice alignment, key-signature spelling, chord validation,
motif/repeat expansion, syllable alignment, and grid conversion.  It never
chooses a note.

Usage:
    python3 scripts/compile_abc.py blueprint.json -o song.abc \
        --report song.report.json --validation-out song.validation.abc \
        --intake intake.json --strict
    python3 scripts/compile_abc.py --skeleton sk.json --fill fill.json --check
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from abc_common import (  # noqa: E402
    LETTERS, degree_to_midi, dump_json, load_json, parse_key, spell_midi,
    split_duration, split_units_native,
)
from craft_checks import (  # noqa: E402
    analyse_craft, analyse_variety, load_thresholds,
)
from lyric_duration import bars_for_seconds  # noqa: E402
from score_metrics import leap_report  # noqa: E402

CHORD_QUALITIES = [
    "", "m", "maj7", "m7", "7", "6", "m6", "m7b5", "dim", "aug", "sus2",
    "sus4", "7sus4", "9", "m9", "dim7", "maj9", "5",
]
CHORD_RE = re.compile(
    r"^([A-G][#b]?)(" + "|".join(re.escape(q) for q in sorted(CHORD_QUALITIES, key=len, reverse=True)) + r")?(?:/([A-G][#b]?))?$"
)

class CompileError(Exception):
    def __init__(self, code: str, msg: str, section: str | None = None,
                 bar: int | None = None):
        super().__init__(msg)
        self.code = code
        self.msg = msg
        self.section = section
        self.bar = bar


def tagged_error(err: dict) -> dict:
    """Return a copy of an error with ``[code]`` as the first message token.

    ``CompileError.msg`` and the in-memory error dicts stay raw so tests and
    internal callers keep the old substring; only the printed/JSON surfaces are
    tagged.  The guard keeps a tag from being added twice.
    """
    code = str(err.get("code") or "error")
    msg = str(err.get("msg") or "")
    tagged = dict(err)
    if not msg.startswith(f"[{code}]"):
        tagged["msg"] = f"[{code}] {msg}"
    return tagged


def tagged_result(result: dict) -> dict:
    """Copy a result whose ``errors`` messages carry the bracketed tag."""
    out = dict(result)
    out["errors"] = [tagged_error(err) for err in result.get("errors") or []]
    return out


def as_fraction(value, default: Fraction | None = None) -> Fraction:
    if value is None:
        if default is not None:
            return default
        raise ValueError("missing duration")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        return Fraction(str(value)).limit_denominator(64)
    s = str(value).strip()
    if s.endswith("~"):
        s = s[:-1]
    if "/" in s:
        a, b = s.split("/", 1)
        return Fraction(int(a), int(b))
    if "." in s:
        return Fraction(s).limit_denominator(64)
    return Fraction(int(s))


def parse_duration_token(token: str) -> tuple[Fraction, bool]:
    tie = token.endswith("~")
    if tie:
        token = token[:-1]
    return as_fraction(token), tie


def parse_meter(text) -> tuple[int, int]:
    if isinstance(text, (tuple, list)) and len(text) == 2:
        num, den = int(text[0]), int(text[1])
        if num > 0 and den > 0:
            return num, den
    m = re.match(r"^(\d+)/(\d+)$", str(text).strip())
    if not m:
        raise CompileError("bad_meter", f"bad meter {text!r}")
    num, den = int(m.group(1)), int(m.group(2))
    if num <= 0 or den <= 0:
        raise CompileError("bad_meter", f"bad meter {text!r}")
    return num, den


def bar_beats(meter: tuple[int, int]) -> Fraction:
    return Fraction(meter[0] * 4, meter[1])


def validate_chord(ch: str) -> str:
    if ch is None:
        return ""
    ch = str(ch).strip()
    if not ch:
        return ""
    if not CHORD_RE.match(ch):
        raise CompileError(
            "bad_chord",
            f"unsupported chord symbol {ch!r}; accepted roots A-G with "
            "optional #/b; qualities: '', m, maj7, m7, 7, 6, m6, m7b5, dim, "
            "aug, sus2, sus4, 7sus4, 9, m9, dim7, maj9, 5; optional /bass")
    return ch


def normalize_chords(ch, beats: Fraction) -> list[dict]:
    """A bar's `ch` as [{'beat': Fraction, 'symbol': str}].

    A string is one chord on beat 0.  A list may hold ``{'beat', 'symbol'}``
    dicts or ``[beat, symbol]`` pairs, so two chords can share a bar (the
    reference does this).  A chord beat must be inside the bar.
    """
    if ch in (None, ""):
        return []
    items = ch if isinstance(ch, list) else [{"beat": 0, "symbol": ch}]
    out = []
    for item in items:
        if isinstance(item, dict):
            beat, symbol = item.get("beat", 0), item.get("symbol")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            beat, symbol = item
        else:
            raise CompileError(
                "bad_chord",
                f"bad chord entry {item!r}; accepted: "
                "{'beat': 0, 'symbol': 'Dm'} or [0, 'Dm']")
        try:
            beat = as_fraction(beat)
        except Exception:
            raise CompileError(
                "bad_chord",
                f"bad chord beat {beat!r}; accepted: a beat inside the bar")
        if beat < 0 or beat >= beats:
            raise CompileError(
                "bad_chord",
                f"chord beat {beat} is outside the {beats}-beat bar; "
                "accepted: a beat inside the bar")
        out.append({"beat": beat, "symbol": validate_chord(symbol)})
    out.sort(key=lambda x: x["beat"])
    return out


# ---------------------------------------------------------------------------
# Voice-string parsing
# ---------------------------------------------------------------------------

def tokenize_voice(text: str) -> list[str]:
    return re.findall(r"\(|\)|[^\s()]+", text or "")


def parse_voice_string(text: str, key_info: dict, octave_offset: int = 0,
                       default_dur: Fraction = Fraction(1)) -> tuple[list[dict], int]:
    """Parse a literal voice string into events and syllable-group count."""
    text = (text or "").strip()
    if not text:
        return [], 0
    if text == "rest":
        return [{"type": "rest", "dur": Fraction(0)}], 0

    tokens = tokenize_voice(text)
    events: list[dict] = []
    group = 0
    in_group = False
    group_start = len(events)
    group_id = None
    bare_count = 0

    def close_group():
        nonlocal group_start, group_id, in_group
        if in_group:
            group_events = events[group_start:]
            if not any(ev["type"] == "note" for ev in group_events):
                raise CompileError("bad_group", "a melisma group needs at least one note")
            for ev in group_events:
                if ev["type"] == "note":
                    ev["group"] = group_id
            in_group = False
            group_start = len(events)
            group_id = None

    for tok in tokens:
        if tok == "(":
            if in_group:
                raise CompileError("bad_group", "nested melisma groups are not supported")
            group += 1
            group_id = group
            group_start = len(events)
            in_group = True
            continue
        if tok == ")":
            if not in_group:
                raise CompileError("bad_group", "unmatched ')' in voice string")
            close_group()
            continue
        if tok.startswith("r:"):
            dur, tie = parse_duration_token(tok[2:])
            ev = {"type": "rest", "dur": dur}
            if in_group:
                ev["group"] = group_id
            events.append(ev)
            continue
        if tok in ("rest", "|"):
            continue

        if ":" in tok:
            degree, dur_s = tok.split(":", 1)
        else:
            degree, dur_s = tok, None
        dur, tie = parse_duration_token(dur_s) if dur_s else (default_dur, False)
        if dur <= 0:
            raise CompileError("bad_duration", f"duration must be positive: {tok!r}")
        midi, letter, norm_degree = degree_to_midi(degree, key_info, octave_offset)
        ev = {
            "type": "note",
            "midi": midi,
            "letter": letter,
            "degree": norm_degree,
            "dur": dur,
            "tie": tie,
            "group": None,
        }
        if in_group:
            ev["group"] = group_id
            ev["group_first"] = not any(
                e["type"] == "note" for e in events[group_start:]
            )
        else:
            group += 1
            ev["group"] = group
            ev["group_first"] = True
            bare_count += 1
        events.append(ev)

    if in_group:
        raise CompileError("bad_group", "unclosed '(' in voice string")
    return events, group


def apply_vary(events: list[dict], vary: str, key_info: dict,
               octave_offset: int = 0) -> None:
    """vary:end-<degree> replaces the final note's degree."""
    if not vary.startswith("end-"):
        raise CompileError("bad_motif", f"unknown vary transform {vary!r}")
    degree = vary[4:]
    note = None
    for ev in reversed(events):
        if ev["type"] == "note":
            note = ev
            break
    if note is None:
        raise CompileError("bad_motif", f"vary:{vary} but no note to vary")
    midi, letter, norm = degree_to_midi(degree, key_info, octave_offset)
    # Keep the varied note in the octave of the note it replaces.
    midi += 12 * int(round((note["midi"] - midi) / 12.0))
    note["midi"] = midi
    note["letter"] = letter
    note["degree"] = norm


def apply_transpose(events: list[dict], semitones: int) -> None:
    if not semitones:
        return
    for ev in events:
        if ev["type"] != "note":
            continue
        ev["midi"] = ev["midi"] + semitones
        steps = int(round(semitones * 7 / 12.0))
        ev["letter"] = LETTERS[(LETTERS.index(ev["letter"]) + steps) % 7]


def trailing_rest(events) -> Fraction:
    total = Fraction(0)
    for ev in reversed(events):
        if ev["type"] == "note":
            break
        total += ev["dur"]
    return total


def breath_shortfall(events: list[dict], required: float) -> Fraction:
    """Beats of trailing rest a requested breath still needs, without editing.

    0.2.18 never shortens a note to make room.  The caller reports a shortfall
    as a non-blocking note; a rest the composer wrote is honoured as written.
    """
    need = Fraction(str(required)).limit_denominator(64) - trailing_rest(events)
    return need if need > 0 else Fraction(0)


def expand_voice(text: str, motifs: dict, field: str, key_info: dict,
                 octave_offset: int = 0, stack: tuple[str, ...] = ()) -> list[dict]:
    """Expand a motif reference or a literal voice string into events."""
    raw = (text or "").strip()
    if not raw:
        return []
    toks = raw.split()
    if toks and toks[0] in motifs:
        name = toks[0]
        transforms = toks[1:]
        if name in stack:
            raise CompileError("bad_motif", f"motif cycle: {' -> '.join(stack + (name,))}")
        motif = motifs[name]
        if not isinstance(motif, dict) or field not in motif:
            raise CompileError("bad_motif", f"motif {name!r} has no {field!r} line")
        events = expand_voice(motif[field], motifs, field, key_info,
                              octave_offset, stack + (name,))
        semis = 0
        vary = None
        for tr in transforms:
            if tr == "+oct":
                semis += 12
            elif tr == "-oct":
                semis -= 12
            elif tr.startswith("shift:"):
                semis += int(tr.split(":", 1)[1])
            elif tr.startswith("vary:"):
                vary = tr.split(":", 1)[1]
            else:
                raise CompileError("bad_motif", f"unknown motif transform {tr!r}")
        if vary:
            apply_vary(events, vary, key_info, octave_offset)
        apply_transpose(events, semis)
        return events
    return parse_voice_string(raw, key_info, octave_offset)[0]


# ---------------------------------------------------------------------------
# Section / bar resolution
# ---------------------------------------------------------------------------

def resolve_sections(bp: dict) -> list[dict]:
    raw_sections = bp.get("sections") or []
    by_id = {}
    for s in raw_sections:
        if "id" not in s:
            raise CompileError("bad_section", "every section needs an id")
        if s["id"] in by_id:
            raise CompileError("bad_section", f"duplicate section id {s['id']!r}")
        by_id[s["id"]] = s

    resolved: dict[str, dict] = {}
    resolving: set[str] = set()

    def get(sec_id: str) -> dict:
        if sec_id in resolved:
            return resolved[sec_id]
        if sec_id not in by_id:
            raise CompileError("bad_section", f"unknown section id {sec_id!r}")
        if sec_id in resolving:
            raise CompileError("bad_section", f"section cycle at {sec_id!r}")
        resolving.add(sec_id)
        raw = by_id[sec_id]
        source_id = raw.get("same_as")
        if source_id:
            src = get(source_id)
            bars = copy.deepcopy(src["bars"])
            take = raw.get("take")
            if take is None and isinstance(raw.get("bars"), list) and raw["bars"] and all(isinstance(x, int) for x in raw["bars"]):
                take = raw["bars"]
            if take is not None:
                bad = [i for i in take if not (0 <= i < len(bars))]
                if bad:
                    raise CompileError(
                        "bad_repeat",
                        f"take indexes {bad} are outside section {source_id!r} "
                        f"(0-{len(bars)-1})",
                    )
                bars = [copy.deepcopy(bars[i]) for i in take]
            vshift = int(raw.get("voc_shift", 0) or 0)
            ishift = int(raw.get("ins_shift", 0) or 0)
            syl_override = raw.get("syl")
            for i, b in enumerate(bars):
                b["_voc_shift"] = b.get("_voc_shift", 0) + vshift
                b["_ins_shift"] = b.get("_ins_shift", 0) + ishift
                if syl_override is not None:
                    if isinstance(syl_override, list):
                        if i < len(syl_override):
                            b["syl"] = syl_override[i]
                    else:
                        b["syl"] = syl_override
            out = {
                "id": sec_id,
                "kind": raw.get("kind", src.get("kind", "verse")),
                "meter": parse_meter(raw.get("meter", src.get("meter", bp["meta"].get("meter", "4/4")))),
                "bars": bars,
                "cues": raw.get("cues", src.get("cues", "")),
            }
        else:
            bars = copy.deepcopy(raw.get("bars") or [])
            meter = parse_meter(raw.get("meter", bp["meta"].get("meter", "4/4")))
            out = {
                "id": sec_id,
                "kind": raw.get("kind", "verse"),
                "meter": meter,
                "bars": bars,
                "cues": raw.get("cues", ""),
            }
        # Resolve bar-level copies.
        for i, b in enumerate(out["bars"]):
            src_id = b.get("from") or b.get("repeat")
            if src_id:
                src = get(src_id)
                take = b.get("take")
                if take is None and isinstance(b.get("bars"), list) and b["bars"] and all(isinstance(x, int) for x in b["bars"]):
                    take = b["bars"]
                if take is None:
                    copied = copy.deepcopy(src["bars"])
                else:
                    bad = [j for j in take if not (0 <= j < len(src["bars"]))]
                    if bad:
                        raise CompileError(
                            "bad_repeat",
                            f"take indexes {bad} are outside section {src_id!r} "
                            f"(0-{len(src['bars'])-1})",
                            out["id"], i,
                        )
                    copied = [copy.deepcopy(src["bars"][j]) for j in take]
                if len(copied) != 1:
                    raise CompileError(
                        "bad_repeat",
                        f"bar-level copy must resolve to exactly 1 bar, got {len(copied)}",
                        out["id"], i,
                    )
                newbar = copied[0]
                # Explicit fields on the copy override the source.
                for k in ("voc", "ins", "syl", "ch"):
                    if k in b:
                        newbar[k] = b[k]
                newbar["_voc_shift"] = newbar.get("_voc_shift", 0) + int(b.get("voc_shift", 0) or 0)
                newbar["_ins_shift"] = newbar.get("_ins_shift", 0) + int(b.get("ins_shift", 0) or 0)
                out["bars"][i] = newbar
            else:
                if "voc_shift" in b:
                    b["_voc_shift"] = int(b.get("voc_shift", 0) or 0)
                if "ins_shift" in b:
                    b["_ins_shift"] = int(b.get("ins_shift", 0) or 0)
        resolving.remove(sec_id)
        resolved[sec_id] = out
        return out

    return [get(s["id"]) for s in raw_sections]


# ---------------------------------------------------------------------------
# Syllables
# ---------------------------------------------------------------------------

def build_line_map(intake: dict | None) -> dict:
    if not intake:
        return {}
    return {line["id"]: line for line in intake.get("lines", [])}


def line_refs(syl) -> list[str]:
    """Unique intake line ids referenced by a bar's syl field, in order."""
    if syl is None:
        return []
    tokens = []
    if isinstance(syl, list):
        for item in syl:
            tokens.extend(str(item).split())
    else:
        tokens = str(syl).split()
    seen = []
    for tok in tokens:
        if not tok.startswith("@"):
            continue
        m = re.match(r"^@([^:]+)", tok)
        if m and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def syl_tokens(syl) -> list[str]:
    if syl is None:
        return []
    if isinstance(syl, list):
        tokens = []
        for item in syl:
            tokens.extend(str(item).split())
        return tokens
    return str(syl).split()


def literal_line_hint(tokens: list[str], line_map: dict, raw_syl) -> str | None:
    refs = line_refs(raw_syl)
    if refs:
        return refs[0]
    n = len(tokens)
    if n and line_map:
        for lid, line in line_map.items():
            syls = line.get("syllables") or []
            for start in range(0, max(0, len(syls) - n + 1)):
                if syls[start:start + n] == tokens:
                    return lid
    return None


def syllable_meta(syl, line_map: dict) -> list[dict]:
    """Resolve each syllable slot to (line, index, text) for the word table."""
    out = []
    for tok in syl_tokens(syl):
        if not tok.startswith("@"):
            out.append({"line": None, "index": None, "text": tok})
            continue
        m = re.match(r"^@([^:]+)(?::(\d+)-(\d+))?$", tok)
        if not m:
            out.append({"line": None, "index": None, "text": tok})
            continue
        line_id, a_s, b_s = m.group(1), m.group(2), m.group(3)
        line = line_map.get(line_id)
        if not line:
            out.append({"line": line_id, "index": None, "text": tok})
            continue
        syls = line.get("syllables") or []
        if a_s and b_s:
            a, b = int(a_s), int(b_s)
            for idx in range(a, b + 1):
                out.append({"line": line_id, "index": idx,
                            "text": syls[idx - 1]})
        else:
            for idx, text in enumerate(syls, 1):
                out.append({"line": line_id, "index": idx, "text": text})
    return out


def resolve_syllables(syl, line_map: dict, used: dict | None = None) -> list[str] | None:
    if syl is None:
        return None
    if isinstance(syl, list):
        tokens = []
        for item in syl:
            tokens.extend(str(item).split())
    else:
        tokens = str(syl).split()
    out = []
    for tok in tokens:
        if not tok.startswith("@"):
            out.append(tok)
            continue
        m = re.match(r"^@([^:]+)(?::(\d+)-(\d+))?$", tok)
        if not m:
            raise CompileError("bad_syl", f"bad lyric reference {tok!r}")
        line_id, a_s, b_s = m.group(1), m.group(2), m.group(3)
        if line_id not in line_map:
            raise CompileError(
                "bad_syl",
                f"unknown lyric line {line_id!r}; run intake_lyrics.py and pass --intake",
            )
        line = line_map[line_id]
        syls = line["syllables"]
        if a_s and b_s:
            a, b = int(a_s), int(b_s)
            if not (1 <= a <= b <= len(syls)):
                raise CompileError(
                    "bad_syl",
                    f"{tok!r} is outside {line_id} (1-{len(syls)})",
                )
            chunk = syls[a - 1:b]
        else:
            chunk = syls
        if used is not None:
            used[line_id] = used.get(line_id, 0) + len(chunk)
        out.extend(chunk)
    return out


# ---------------------------------------------------------------------------
# Fill merge
# ---------------------------------------------------------------------------

def merge_fill(skeleton: dict, fill: dict) -> dict:
    """Merge a compact ``fill.json`` into a generated skeleton.

    The skeleton owns meta, sections, bars, chords, and syl ranges.  The fill
    owns the musical strings, one row per bar in section order.  A row is a
    ``[voc, ins]`` pair, a ``[voc, ins, ch, syl]`` list, or a dict with any of
    those keys (``voc``/``ins`` default to rests, ``ch``/``syl`` override the
    skeleton).  A ``same_as`` section is filled from its source and must not
    appear in the fill.
    """
    merged = copy.deepcopy(skeleton)
    fill_meta = fill.get("meta") or {}
    if fill_meta:
        merged.setdefault("meta", {})
        for key, value in fill_meta.items():
            if key == "targets" and isinstance(value, dict):
                merged["meta"].setdefault("targets", {}).update(value)
            else:
                merged["meta"][key] = value
    if "motifs" in fill:
        merged["motifs"] = fill["motifs"] or {}

    rows_by_section = fill.get("fill")
    if not isinstance(rows_by_section, dict):
        raise CompileError(
            "bad_fill",
            "fill.json needs a 'fill' object keyed by section; accepted "
            "top-level keys: meta, motifs, fill")
    sections = merged.get("sections") or []
    known = {s.get("id") for s in sections}
    unknown = [sid for sid in rows_by_section if sid not in known]
    if unknown:
        raise CompileError(
            "bad_fill",
            f"unknown section(s) in fill: {', '.join(unknown)}; known "
            f"sections: {', '.join(sorted(k for k in known if k))}")

    for sec in sections:
        sid = sec.get("id")
        if sec.get("same_as"):
            if sid in rows_by_section:
                raise CompileError(
                    "bad_fill",
                    f"section {sid!r} uses same_as {sec['same_as']!r}; "
                    f"fill the source section instead",
                )
            continue
        if sid not in rows_by_section:
            raise CompileError(
                "bad_fill",
                f"missing section {sid!r} in fill; accepted: add every "
                "skeleton section; same_as sections are filled through "
                "their source")
        rows = rows_by_section[sid]
        bars = sec.get("bars") or []
        if not isinstance(rows, list) or len(rows) != len(bars):
            got = len(rows) if isinstance(rows, list) else "not a list"
            raise CompileError(
                "bad_fill",
                f"section {sid!r} needs {len(bars)} rows, got {got}; "
                "accepted rows: [voc, ins], [voc, ins, ch, syl], or "
                "{voc, ins, ch, syl}",
            )
        for i, row in enumerate(rows):
            ch = syl = None
            if isinstance(row, dict):
                unknown_keys = sorted(set(row) - {"voc", "ins", "ch", "syl"})
                if unknown_keys:
                    raise CompileError(
                        "bad_fill",
                        f"section {sid!r} bar {i + 1} has unknown key(s): "
                        f"{', '.join(unknown_keys)}; accepted keys: voc, ins, "
                        "ch, syl",
                    )
                voc = row.get("voc")
                ins = row.get("ins")
                ch = row.get("ch")
                syl = row.get("syl")
            elif isinstance(row, (list, tuple)) and len(row) in (2, 4):
                voc, ins = row[0], row[1]
                if len(row) == 4:
                    ch, syl = row[2], row[3]
            else:
                raise CompileError(
                    "bad_fill",
                    f"section {sid!r} bar {i + 1} must be one of [voc, ins], "
                    "[voc, ins, ch, syl], or {voc, ins, ch, syl}",
                )
            bars[i]["voc"] = "rest" if voc in (None, "") else str(voc)
            bars[i]["ins"] = "rest" if ins in (None, "") else str(ins)
            if ch is not None:
                bars[i]["ch"] = ch
            if syl is not None:
                bars[i]["syl"] = syl
    return merged


# ---------------------------------------------------------------------------
# Compilation
# ---------------------------------------------------------------------------

def compile_blueprint(bp: dict, intake: dict | None = None, strict: bool = False,
                      allow_literal_syl: bool = False) -> dict:
    meta = bp.get("meta") or {}
    if "key" not in meta:
        raise CompileError("bad_meta", "meta.key is required")
    key_info = parse_key(meta["key"])
    key_out = key_info["tonic_letter"] + key_info["tonic_acc"] + ("m" if key_info["minor"] else "")
    meter = parse_meter(meta.get("meter", "4/4"))
    tempo = int(meta.get("tempo", 90))
    vocals_oct = int(meta.get("vocal_octave", 0) or 0)
    inst_oct = int(meta.get("instrument_octave", 0) or 0)
    vrange = meta.get("vocal_range")
    irange = meta.get("instrument_range") or [36, 96]
    motifs = bp.get("motifs") or {}
    breath_override = meta.get("breath_beats")
    line_map = build_line_map(intake)
    line_plan = ((intake or {}).get("line_plan") or {}).get("lines") or {}
    used_lines: dict[str, int] = {}

    sections = resolve_sections(bp)
    if not sections:
        raise CompileError("bad_section", "the Blueprint has no sections")

    errors: list[dict] = []
    warnings: list[dict] = []
    compiled_sections = []
    all_events = []
    auto_breath: list[dict] = []
    word_rows: list[dict] = []
    compiled_bar = 0
    literal_used = 0

    for sec in sections:
        sec_bars = sec["bars"]
        if not sec_bars:
            errors.append({"code": "empty_section", "section": sec["id"],
                           "msg": "section has no bars"})
            continue
        beats = bar_beats(sec["meter"])
        line_ends = {}
        for bi0, rb0 in enumerate(sec_bars):
            for lid0 in line_refs(rb0.get("syl")):
                line_ends[lid0] = bi0
        out_bars = []
        for bi, rawbar in enumerate(sec_bars):
            try:
                bar_meter = (parse_meter(rawbar.get("meter"))
                             if rawbar.get("meter") else sec["meter"])
                beats = bar_beats(bar_meter)
                bar_chords = normalize_chords(rawbar.get("ch"), beats)
                ch = bar_chords[0]["symbol"] if bar_chords else ""
                voc_events = expand_voice(rawbar.get("voc", "rest"), motifs, "voc",
                                          key_info, vocals_oct)
                if rawbar.get("voc") in (None, "", "rest"):
                    voc_events = [{"type": "rest", "dur": beats}]
                ins_events = expand_voice(rawbar.get("ins", "rest"), motifs, "ins",
                                          key_info, inst_oct)
                if rawbar.get("ins") in (None, "", "rest"):
                    ins_events = [{"type": "rest", "dur": beats}]

                # Bar-level transposition from copied bars.
                if rawbar.get("_voc_shift"):
                    apply_transpose(voc_events, int(rawbar["_voc_shift"]))
                if rawbar.get("_ins_shift"):
                    apply_transpose(ins_events, int(rawbar["_ins_shift"]))

                # A literal "rest" event with dur 0 means "fill the bar".
                for evs in (voc_events, ins_events):
                    if len(evs) == 1 and evs[0]["type"] == "rest" and evs[0]["dur"] == 0:
                        evs[0]["dur"] = beats

                # 0.2.18: never inject a mechanical sadr/ajuz breath and never
                # shorten the composer's notes.  Only an explicit
                # meta.breath_beats or an opted-in line-plan `rest:<b>` asks
                # for one; if the bar has no room, say so and leave the bar
                # exactly as written.
                # A 3+1 line has a silent answer bar next; that counts as the
                # breath space, so do not warn when the next bar is a full-bar
                # vocal rest.
                next_is_vocal_rest = False
                if bi + 1 < len(sec_bars):
                    next_voc = sec_bars[bi + 1].get("voc", "rest")
                    if next_voc in (None, "", "rest"):
                        next_is_vocal_rest = True

                breath = 0.0
                for lid in line_refs(rawbar.get("syl")):
                    if line_ends.get(lid) != bi:
                        continue
                    plan = line_plan.get(lid) if line_plan else None
                    if breath_override is not None:
                        try:
                            breath = max(breath, float(breath_override))
                        except (TypeError, ValueError):
                            breath = max(breath, 0.5)
                    elif plan:
                        ending = str(plan.get("ending") or "run")
                        if ending.startswith("rest:"):
                            try:
                                want = float(ending.split(":", 1)[1])
                            except ValueError:
                                want = 0.5
                            breath = max(breath, want)
                        # hold / run: no forced breath.
                if breath and any(ev["type"] == "note" for ev in voc_events):
                    if next_is_vocal_rest:
                        pass  # the answer bar provides the breath
                    else:
                        short = breath_shortfall(voc_events, breath)
                        if short > 0:
                            warnings.append({
                                "code": "breath_space",
                                "section": sec["id"], "bar": bi + 1,
                                "msg": f"line ends with "
                                       f"{float(trailing_rest(voc_events)):g} beats "
                                       f"of rest, wanted {breath:g}; notes left "
                                       f"unchanged",
                            })

                if bar_chords:
                    bounds = {Fraction(0)}
                    pos = Fraction(0)
                    for ev in voc_events:
                        pos += ev["dur"]
                        bounds.add(pos)
                    late = [c for c in bar_chords if c["beat"] not in bounds]
                    if late:
                        raise CompileError(
                            "bad_chord",
                            f"chord at beat {late[0]['beat']} does not start on an "
                            f"event boundary", sec["id"], bi,
                        )

                vsum = sum((e["dur"] for e in voc_events), Fraction(0))
                isum = sum((e["dur"] for e in ins_events), Fraction(0))
                if vsum != beats:
                    raise CompileError(
                        "bar_sum",
                        f"vocal sums to {vsum} beats, meter needs {beats}",
                        sec["id"], bi,
                    )
                if isum != beats:
                    raise CompileError(
                        "bar_sum",
                        f"instrument sums to {isum} beats, meter needs {beats}",
                        sec["id"], bi,
                    )

                # Range checks.  The vocal range is a gate only when the owner
                # declares it in meta.vocal_range; otherwise it is measured and
                # reported, not enforced.
                if vrange is not None:
                    for ev in voc_events:
                        if ev["type"] == "note" and not (vrange[0] <= ev["midi"] <= vrange[1]):
                            raise CompileError(
                                "range",
                                f"vocal {ev['degree']} is MIDI {ev['midi']}, outside "
                                f"{vrange[0]}-{vrange[1]}",
                                sec["id"], bi,
                            )
                for ev in ins_events:
                    if ev["type"] == "note" and not (irange[0] <= ev["midi"] <= irange[1]):
                        raise CompileError(
                            "range",
                            f"instrument {ev['degree']} is MIDI {ev['midi']}, outside "
                            f"{irange[0]}-{irange[1]}",
                            sec["id"], bi,
                        )

                groups = sum(1 for e in voc_events if e["type"] == "note" and e.get("group_first"))
                raw_syl = rawbar.get("syl")
                raw_tokens = syl_tokens(raw_syl)
                literals = [t for t in raw_tokens if not t.startswith("@")]
                if line_map and literals and not allow_literal_syl:
                    hint = literal_line_hint(raw_tokens, line_map, raw_syl)
                    line_name = hint if hint else "unlabeled"
                    raise CompileError(
                        "literal_syl",
                        f"literal syllable(s) {', '.join(literals[:6])!r} on "
                        f"line {line_name}; use @line:a-b from intake or pass "
                        f"--allow-literal-syl",
                        sec["id"], bi,
                    )
                if literals:
                    literal_used += len(literals)
                syls = resolve_syllables(raw_syl, line_map, used_lines)
                if syls is None:
                    if groups:
                        warnings.append({
                            "code": "no_syl", "section": sec["id"], "bar": bi,
                            "msg": f"{groups} vocal groups have no syl; alignment not verified",
                        })
                        if strict:
                            raise CompileError(
                                "no_syl",
                                f"missing syl for {groups} vocal groups (strict mode)",
                                sec["id"], bi,
                            )
                elif len(syls) != groups:
                    raise CompileError(
                        "syl_mismatch",
                        f"{len(syls)} syllables for {groups} vocal groups: "
                        f"{' '.join(syls[:8])}{'...' if len(syls) > 8 else ''}",
                        sec["id"], bi,
                    )
                # Attach syllable text to every note in a group; group_first
                # marks where a new syllable begins for the validation w: line.
                if syls is not None:
                    gi = 0
                    group_syl = {}
                    for ev in voc_events:
                        if ev["type"] == "note" and ev.get("group_first"):
                            group_syl[ev["group"]] = syls[gi]
                            gi += 1
                    for ev in voc_events:
                        if ev["type"] == "note":
                            ev["syl"] = group_syl.get(ev["group"])
                    counts_by_group: dict = {}
                    group_order = []
                    for ev in voc_events:
                        if ev["type"] != "note":
                            continue
                        gid = ev.get("group")
                        if ev.get("group_first"):
                            group_order.append(gid)
                        counts_by_group[gid] = counts_by_group.get(gid, 0) + 1
                    for i, item in enumerate(syllable_meta(raw_syl, line_map)):
                        gid = group_order[i] if i < len(group_order) else None
                        word_rows.append({
                            "bar": compiled_bar + 1,
                            "line": item["line"],
                            "syllable": item["index"],
                            "text": item["text"],
                            "notes": counts_by_group.get(gid, 0),
                        })

                out_bars.append({
                    "ch": ch,
                    "chords": bar_chords,
                    "meter": f"{bar_meter[0]}/{bar_meter[1]}",
                    "beats": beats,
                    "voc": voc_events,
                    "ins": ins_events,
                    "syls": syls,
                    "groups": groups,
                    "line_ids": line_refs(rawbar.get("syl")),
                })
                all_events.extend(voc_events)
                all_events.extend(ins_events)
                compiled_bar += 1
            except CompileError as exc:
                exc.section = exc.section or sec["id"]
                exc.bar = bi if exc.bar is None else exc.bar
                errors.append({"code": exc.code, "section": exc.section,
                               "bar": exc.bar, "msg": exc.msg})
        compiled_sections.append({
            "id": sec["id"], "kind": sec["kind"], "meter": sec["meter"],
            "bars": out_bars, "cues": sec.get("cues", ""),
        })

    # Ties must connect the same pitch; a rest or a different pitch breaks one.
    for sec in compiled_sections:
        for voice, key in (("vocal", "voc"), ("instrument", "ins")):
            pending = None
            for bi, bar in enumerate(sec["bars"]):
                for ev in bar[key]:
                    if ev["type"] == "rest":
                        if pending is not None:
                            errors.append({
                                "code": "bad_tie", "section": sec["id"], "bar": bi,
                                "msg": f"{voice} tie is broken by a rest",
                            })
                            pending = None
                        continue
                    if pending is not None:
                        if ev["midi"] != pending:
                            errors.append({
                                "code": "bad_tie", "section": sec["id"], "bar": bi,
                                "msg": f"{voice} tie ends on a different pitch "
                                       f"({pending} -> {ev['midi']})",
                            })
                        pending = None
                    if ev.get("tie"):
                        pending = ev["midi"]
            if pending is not None:
                errors.append({
                    "code": "bad_tie", "section": sec["id"], "bar": len(sec["bars"]) - 1,
                    "msg": f"{voice} tie is not resolved before the section ends",
                })

    if errors:
        return {
            "ok": False,
            "errors": errors,
            "warnings": warnings,
            "sections": [],
            "meta": meta,
        }

    # Choose a grid from the gcd of every duration.
    durs = [e["dur"] for e in all_events if e["dur"] > 0]
    if not durs:
        raise CompileError("empty_song", "no durations to compile")
    g = durs[0]
    for d in durs[1:]:
        g = Fraction(math.gcd(g.numerator * d.denominator, d.numerator * g.denominator),
                     g.denominator * d.denominator)
    if g >= Fraction(1, 4):
        l_den, units_per_beat = 16, Fraction(4)
    elif g >= Fraction(1, 8):
        l_den, units_per_beat = 32, Fraction(8)
    else:
        raise CompileError(
            "grid",
            f"smallest duration {g} beats is finer than 1/32; use 0.125 or larger",
        )

    # 1/16 is the preferred grid.  Sub-1/16 values are legal inside a melisma
    # (several notes on one syllable) or with an explicit opt-in; otherwise
    # they are a rhythm-planning warning, not a silent whole-file downgrade.
    sub_16 = [e for e in all_events if 0 < e["dur"] < Fraction(1, 4)]
    if sub_16 and not meta.get("allow_1_32"):
        group_sizes: dict = {}
        for e in all_events:
            gid = e.get("group")
            if gid is not None and e["type"] == "note":
                group_sizes[gid] = group_sizes.get(gid, 0) + 1
        outside = [e for e in sub_16
                   if e.get("group") is None or group_sizes.get(e["group"], 0) < 2]
        if outside:
            msg = (f"{len(outside)} note(s) below 0.25 beats need L:1/32; "
                   f"use 0.25-beat values or set meta.allow_1_32")
            warnings.append({"code": "grid", "msg": msg})
            if strict:
                raise CompileError("grid", msg)

    # Every duration must land on an integer grid unit.
    for d in durs:
        u = d * units_per_beat
        if u.denominator != 1:
            raise CompileError("grid", f"duration {d} does not fit L:1/{l_den}")

    # Build the ABC.  The corpus keeps T: empty; a title belongs in notes.md.
    header = [
        "X:1",
        "T:",
        f"M:{meter[0]}/{meter[1]}",
        f"L:1/{l_den}",
        f"Q:1/4={tempo}",
        'V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
        'V: Ins clef=treble name="Ins Melody" snm="Inst."',
        f"K:{key_out}",
    ]
    body_lines: list[str] = []
    validation_lines: list[str] = []
    current_meter = meter
    section_report = []
    bar_cursor = 0
    w_counter = 0

    def voice_key(voice: str) -> str:
        return "voc" if voice == "Vocal" else "ins"

    def unit_parts(dur, units_per_beat, what, native=False):
        """Integer grid units of one event, split into usable parts.

        The validation score uses abcjs-representable parts.  The native
        ``song.abc`` uses the narrower YuE2 native set (no 7/14/15 units), so
        the runtime parser accepts every token.
        """
        u = dur * units_per_beat
        if u.denominator != 1:
            raise CompileError("grid", f"{what} {dur} does not fit grid")
        if native:
            return split_units_native(int(u))
        whole_per_unit = Fraction(1, 4) / units_per_beat
        parts = []
        for part in split_duration(u * whole_per_unit):
            pu = part / whole_per_unit
            if pu.denominator != 1:
                raise CompileError("grid", f"{what} {dur} cannot be split on the grid")
            parts.append(int(pu))
        return parts

    def render_events(events, chords, voice, beats, units_per_beat, key_info,
                      native=False):
        out = []
        ci = 0
        position = Fraction(0)

        def place(at):
            nonlocal ci
            while (voice == "Vocal" and ci < len(chords)
                   and chords[ci]["beat"] == at):
                out.append(f'"{chords[ci]["symbol"]}"')
                ci += 1

        place(Fraction(0))
        had_event = False
        for ev in events:
            place(position)
            if ev["type"] == "rest":
                for pu in unit_parts(ev["dur"], units_per_beat, "rest", native):
                    out.append("z" + ("" if pu == 1 else str(pu)))
                had_event = True
            else:
                parts = unit_parts(ev["dur"], units_per_beat, "note", native)
                pitch = spell_midi(ev["midi"], ev["letter"], key_info)
                for i, pu in enumerate(parts):
                    txt = pitch + ("" if pu == 1 else str(pu))
                    if i < len(parts) - 1 or ev.get("tie"):
                        txt += "-"
                    out.append(txt)
                had_event = True
            position += ev["dur"]
        if not had_event:
            for pu in unit_parts(beats, units_per_beat, "rest", native):
                out.append("z" + ("" if pu == 1 else str(pu)))
        return "".join(out)

    def is_silent(bar, voice):
        if voice == "Vocal" and (bar.get("chords") or bar["ch"]):
            return False
        return not any(ev["type"] == "note" for ev in bar[voice_key(voice)])

    def bar_chords(b):
        if b.get("chords") is not None:
            return b["chords"]
        return [{"beat": Fraction(0), "symbol": b["ch"]}] if b.get("ch") else []

    def make_tokens(bars, voice, initial_meter, native=False):
        tokens = []
        run = 0
        current_meter = initial_meter
        for b in bars:
            bar_meter = parse_meter(b.get("meter") or f"{initial_meter[0]}/{initial_meter[1]}")
            changed = bar_meter != current_meter
            if is_silent(b, voice) and not changed:
                run += 1
                continue
            if run:
                while run > 4:
                    tokens.append(("Z4", 4, [], None))
                    run -= 4
                tokens.append(("Z" + ("" if run == 1 else str(run)), run, [], None))
                run = 0
            txt = render_events(b[voice_key(voice)], bar_chords(b), voice,
                                b.get("beats"), units_per_beat, key_info, native)
            token_meter = None
            if changed:
                token_meter = bar_meter
                current_meter = bar_meter
            tokens.append((txt, 1, [b], token_meter))
        if run:
            while run > 4:
                tokens.append(("Z4", 4, [], None))
                run -= 4
            tokens.append(("Z" + ("" if run == 1 else str(run)), run, [], None))
        return tokens

    def format_tokens(tokens):
        lines = []
        line, n = [], 0
        for tok, nbars, bars, meter in tokens:
            if n + nbars > 4 and line:
                lines.append((line, n))
                line, n = [], 0
            line.append((tok, nbars, bars, meter))
            n += nbars
            if n == 4:
                lines.append((line, n))
                line, n = [], 0
        if line:
            lines.append((line, n))
        return lines

    def expand_token_bars(tokens):
        """One text token per bar, in bar order (Z runs expanded)."""
        out = []
        for tok, nbars, _bars, _meter in tokens:
            if tok.startswith("Z"):
                out.extend(["Z"] * nbars)
            else:
                out.append(tok)
        return out

    def full_bar_rest(txt):
        body = re.sub(r'"[^"]*"', "", txt).strip()
        return bool(re.fullmatch(r"Z[2-4]?|(?:z\d*)+", body))

    native_prev_meter = meter
    for sec in compiled_sections:
        sec_meter = sec["meter"]
        sec_beats = bar_beats(sec_meter)
        marker = f"% {sec['id']}"
        body_lines.append(marker)
        validation_lines.append(marker)
        change = sec_meter != current_meter
        current_meter = sec_meter

        # Validation .abc: the lyric-annotated 4-bar layout.  It is not the
        # runtime score and keeps its w: rows and inline [M:...] changes.
        for voice in ("Vocal", "Ins"):
            vline = f"V: {voice}"
            validation_lines.append(vline)
            if change:
                validation_lines.append(f"M:{sec_meter[0]}/{sec_meter[1]}")
            tokens = make_tokens(sec["bars"], voice, sec["meter"], native=False)
            lines = format_tokens(tokens)
            for line, nbars in lines:
                text = "|".join(
                    (f"[M:{m[0]}/{m[1]}]" if m else "") + t
                    for t, _, _, m in line
                ) + "|"
                validation_lines.append(text)
                if voice == "Vocal":
                    w_tokens = []
                    for t, nb, bars, _m in line:
                        if t.startswith("Z"):
                            continue
                        for b in bars:
                            for ev in b["voc"]:
                                if ev["type"] != "note":
                                    continue
                                if "syl" in ev:
                                    if ev.get("group_first"):
                                        token = str(ev.get("syl") or "x").strip()
                                        token = token.replace(" ", "_") or "x"
                                        w_tokens.append(token)
                                    else:
                                        w_tokens.append("*")
                                else:
                                    w_tokens.append("x")
                    if w_tokens:
                        validation_lines.append("w:" + " ".join(w_tokens))
                    else:
                        # abc2midi warns about a music line with no lyric line
                        # once any w: appears; '_' is a harmless placeholder.
                        validation_lines.append("w:_")

        # Native song.abc: paired V groups, one music line per voice,
        # 1-4 bars per line, M: fields for meter changes.
        v_tokens = expand_token_bars(
            make_tokens(sec["bars"], "Vocal", sec["meter"], native=True))
        i_tokens = expand_token_bars(
            make_tokens(sec["bars"], "Ins", sec["meter"], native=True))
        if len(v_tokens) != len(sec["bars"]) or len(i_tokens) != len(sec["bars"]):
            raise CompileError(
                "voice",
                f"{sec['id']}: native token count does not match bars")
        bar_meters = [
            parse_meter(b.get("meter") or f"{sec_meter[0]}/{sec_meter[1]}")
            for b in sec["bars"]
        ]
        chunks: list[list[int]] = []
        current: list[int] = []
        for idx, bar_meter in enumerate(bar_meters):
            if current and (bar_meter != bar_meters[idx - 1] or len(current) == 4):
                chunks.append(current)
                current = []
            current.append(idx)
        if current:
            chunks.append(current)
        for chunk in chunks:
            group_meter = bar_meters[chunk[0]]
            meter_line = None
            if group_meter != native_prev_meter:
                meter_line = f"M:{group_meter[0]}/{group_meter[1]}"
            body_lines.append("V: Vocal")
            if meter_line:
                body_lines.append(meter_line)
            body_lines.append("|".join(v_tokens[i] for i in chunk) + "|")
            body_lines.append("V: Ins")
            if meter_line:
                body_lines.append(meter_line)
            body_lines.append("|".join(i_tokens[i] for i in chunk) + "|")
            native_prev_meter = group_meter

        section_report.append({
            "id": sec["id"], "kind": sec["kind"], "meter": f"{sec_meter[0]}/{sec_meter[1]}",
            "bars": len(sec["bars"]), "start_bar": bar_cursor + 1,
            "same_as": sec.get("same_as"),
        })
        bar_cursor += len(sec["bars"])

    # The native dialect uses a final full-bar rest as its clean stop signal.
    # It is a technical tail, not a musical edit: the cadence stays where the
    # composer wrote it, and the stop bar is one silent bar after it.
    native_stop_bars = 0
    last_v = expand_token_bars(
        make_tokens(compiled_sections[-1]["bars"], "Vocal",
                    compiled_sections[-1]["meter"], native=True))[-1]
    last_i = expand_token_bars(
        make_tokens(compiled_sections[-1]["bars"], "Ins",
                    compiled_sections[-1]["meter"], native=True))[-1]
    if not (full_bar_rest(last_v) and full_bar_rest(last_i)):
        body_lines.extend(["V: Vocal", "Z|", "V: Ins", "Z|"])
        native_stop_bars = 1

    abc_text = "\n".join(header + body_lines) + "\n"
    validation_text = "\n".join(header + validation_lines) + "\n"

    # Exact serialized length, including per-bar meter changes and the stop
    # bar.  ``predicted_seconds`` below stays the musical length.
    musical_seconds = 0.0
    for sec in compiled_sections:
        for b in sec["bars"]:
            bm = parse_meter(b.get("meter") or f"{sec['meter'][0]}/{sec['meter'][1]}")
            musical_seconds += float(bar_beats(bm))
    musical_seconds = musical_seconds * 60.0 / max(1, tempo)
    stop_seconds = (float(bar_beats(native_prev_meter)) * 60.0 / max(1, tempo)
                    if native_stop_bars else 0.0)
    file_seconds = round(musical_seconds + stop_seconds, 1)

    # Coverage and metrics.
    vocal_notes = [e for s in compiled_sections for b in s["bars"] for e in b["voc"] if e["type"] == "note"]
    ins_notes = [e for s in compiled_sections for b in s["bars"] for e in b["ins"] if e["type"] == "note"]
    syl_total = sum(len(b["syls"]) for s in compiled_sections for b in s["bars"] if b["syls"] is not None)
    used_total = sum(used_lines.values())
    missing_lines = []
    partial_lines = []
    over_lines = []
    if line_map:
        for lid, line in line_map.items():
            got = used_lines.get(lid, 0)
            if got == 0:
                missing_lines.append(lid)
            elif got < len(line["syllables"]):
                partial_lines.append({"id": lid, "used": got, "total": len(line["syllables"])})
            elif got > len(line["syllables"]):
                over_lines.append({"id": lid, "used": got, "total": len(line["syllables"])})
    scan_total = (sum(len(line.get("syllables") or [])
                      for line in line_map.values()) if line_map else 0)
    if line_map and not allow_literal_syl:
        coverage_errors = []
        if missing_lines:
            coverage_errors.append({
                "code": "lyrics_unused",
                "msg": f"{len(missing_lines)} intake lines are not referenced: "
                       f"{', '.join(missing_lines[:8])}",
            })
        if partial_lines:
            coverage_errors.append({
                "code": "lyrics_partial",
                "msg": f"{len(partial_lines)} intake lines are only partly used",
            })
        if over_lines:
            coverage_errors.append({
                "code": "lyrics_extra",
                "msg": f"{len(over_lines)} intake lines are used more than once: "
                       f"{', '.join(x['id'] for x in over_lines[:8])}",
            })
        if used_total != scan_total:
            coverage_errors.append({
                "code": "lyrics_total",
                "msg": f"syllables used {used_total} != scan total {scan_total}",
            })
        if coverage_errors:
            return {
                "ok": False,
                "errors": coverage_errors,
                "warnings": warnings,
                "sections": [],
                "meta": meta,
            }
    alignment_bars = sum(1 for s in compiled_sections for b in s["bars"] if b["syls"] is not None and b["groups"])
    total_vocal_bars = sum(1 for s in compiled_sections for b in s["bars"] if b["groups"])

    if missing_lines:
        warnings.append({
            "code": "lyrics_unused",
            "msg": f"{len(missing_lines)} intake lines are not referenced: {', '.join(missing_lines[:8])}",
        })
    if partial_lines:
        warnings.append({
            "code": "lyrics_partial",
            "msg": f"{len(partial_lines)} intake lines are only partly used",
        })

    # Per-line map: which bars carry each intake line, and how the line ends.
    # This changes no ABC; it gives the inspector the prosodic structure that
    # an external ABC cannot carry without w: lines.
    def leading_rest(events) -> float:
        total = 0.0
        for ev in events:
            if ev["type"] == "note":
                break
            total += float(ev["dur"])
        return total

    def trailing_rest_seconds(events) -> float:
        total = 0.0
        for ev in reversed(events):
            if ev["type"] == "note":
                break
            total += float(ev["dur"])
        return total

    line_report = []
    global_bar = 0
    for sec in compiled_sections:
        per_line: dict[str, list[tuple[int, dict]]] = {}
        for bi, bar in enumerate(sec["bars"]):
            for lid in bar.get("line_ids", []):
                per_line.setdefault(lid, []).append((bi, bar))
        for lid, hits in per_line.items():
            bars = [bar for _, bar in hits]
            notes = [ev for bar in bars for ev in bar["voc"] if ev["type"] == "note"]
            first = bars[0]["voc"]
            last = bars[-1]["voc"]
            rec = line_map.get(lid, {})
            syllables = sum(1 for bar in bars for ev in bar["voc"]
                            if ev["type"] == "note"
                            and ev.get("group_first"))
            sung_beats = sum((ev["dur"] for ev in notes), Fraction(0))
            box_beats = sum((bar["beats"] for bar in bars), Fraction(0))
            leftover_beats = box_beats - sung_beats
            line_report.append({
                "line": lid,
                "section": sec["id"],
                "kind": sec["kind"],
                "role": rec.get("role"),
                "bayt": rec.get("bayt"),
                "start_bar": global_bar + hits[0][0] + 1,
                "end_bar": global_bar + hits[-1][0] + 1,
                "bars": len({bi for bi, _ in hits}),
                "syllables": syllables,
                "sung_beats": round(float(sung_beats), 4),
                "box_beats": round(float(box_beats), 4),
                "leftover_beats": round(float(leftover_beats), 4),
                "lyric_count": len(rec.get("syllables") or []),
                "notes": len(notes),
                "melisma": round(len(notes) / len(rec["syllables"]), 2) if rec.get("syllables") else None,
                "median": round(sorted(ev["midi"] for ev in notes)[len(notes) // 2], 2) if notes else None,
                "lead_rest": round(leading_rest(first), 2),
                "end_rest": round(trailing_rest_seconds(last), 2),
                "end_pitch": notes[-1]["midi"] if notes else None,
            })
        global_bar += len(sec["bars"])
    line_report.sort(key=lambda r: r["start_bar"])

    plan_report = None
    plan_all_present = bool(line_plan)
    if line_plan:
        bars_for_line: dict[str, list[dict]] = {}
        for sec in compiled_sections:
            for bar in sec["bars"]:
                for lid in bar.get("line_ids") or []:
                    bars_for_line.setdefault(lid, []).append(bar)
        plan_lines = {}
        n_lines = n_breaths = n_breaths_present = n_breaths_missing = 0
        n_endings_missing = 0
        for lid, plan in line_plan.items():
            n_lines += 1
            bars = bars_for_line.get(lid) or []
            line_present = bool(bars)
            seq: list[tuple[str, int, Fraction]] = []
            syllables_seen = 0
            for bar in bars:
                for ev in bar.get("voc") or []:
                    if ev["type"] == "note":
                        if ev.get("group_first"):
                            syllables_seen += 1
                        seq.append(("note", syllables_seen, ev["dur"]))
                    elif ev["type"] == "rest":
                        seq.append(("rest", syllables_seen, ev["dur"]))
            breaths_out = []
            line_ok = line_present
            for item in plan.get("inner_breaths") or []:
                after = int(item.get("after_syl") or 0)
                max_beats = float(item.get("max_beats", 0) or 0)
                present = Fraction(0)
                last_note_syl = 0
                for kind, sylno, dur in seq:
                    if kind == "note":
                        last_note_syl = sylno
                    elif last_note_syl == after:
                        present += dur
                ok = line_present and present > 0
                status = "present" if ok else "missing"
                breaths_out.append({
                    "after_syl": after,
                    "max_beats": max_beats,
                    "present_beats": round(float(present), 4),
                    "status": status,
                })
                n_breaths += 1
                if ok:
                    n_breaths_present += 1
                else:
                    n_breaths_missing += 1
                    line_ok = False
            ending = str(plan.get("ending") or "run")
            required_beats = None
            present_end = Fraction(0)
            if ending.startswith("rest:"):
                try:
                    required_beats = float(ending.split(":", 1)[1])
                except ValueError:
                    required_beats = 0.5
                if bars:
                    for ev in reversed(bars[-1].get("voc") or []):
                        if ev["type"] == "note":
                            break
                        if ev["type"] == "rest":
                            present_end += ev["dur"]
                ok = (line_present
                      and float(present_end) + 1e-9 >= required_beats)
                status = "present" if ok else "missing"
                if not ok:
                    n_endings_missing += 1
                    line_ok = False
            elif ending in ("hold", "run"):
                status = "not_forced"
                ok = line_present
            else:
                status = "not_forced"
                ok = line_present
            if not line_ok:
                plan_all_present = False
            plan_lines[lid] = {
                "present_in_score": line_present,
                "inner_breaths": breaths_out,
                "ending": {
                    "planned": ending,
                    "required_beats": required_beats,
                    "present_beats": round(float(present_end), 4),
                    "status": status,
                },
                "applied": line_ok,
            }
        plan_report = {
            "lines": plan_lines,
            "summary": {
                "lines": n_lines,
                "inner_breaths": n_breaths,
                "breaths_present": n_breaths_present,
                "breaths_missing": n_breaths_missing,
                "endings_missing": n_endings_missing,
                "applied": plan_all_present,
            },
        }

    report = {
        "ok": True,
        "meta": {
            "key": key_out, "maqam": meta.get("maqam"), "meter": f"{meter[0]}/{meter[1]}",
            "tempo": tempo, "grid": f"1/{l_den}", "targets": meta.get("targets", {}),
            "intake_targets": meta.get("intake_targets", {}),
            "waivers": meta.get("waivers", []),
            "intake_waivers": meta.get("intake_waivers", []),
            "flag_exceptions": meta.get("flag_exceptions", []),
        },
    }
    if breath_override is not None:
        report["meta"]["breath_beats"] = breath_override
    if meta.get("hold_band") is not None:
        report["meta"]["hold_band"] = meta["hold_band"]
    duration = copy.deepcopy((intake or {}).get("duration"))
    if duration:
        old_predicted = duration.get("predicted_seconds")
        if old_predicted is not None:
            duration["intake_predicted_seconds"] = old_predicted
        duration["predicted_seconds"] = round(
            bar_cursor * float(bar_beats(meter)) * 60.0 / max(1, tempo), 1)
        duration["file_seconds"] = file_seconds
        duration["tempo"] = tempo
    more = {
        "bars": bar_cursor,
        "file_bars": bar_cursor + native_stop_bars,
        "native": {
            "layout": "native",
            "stop_bars": native_stop_bars,
            "file_bars": bar_cursor + native_stop_bars,
            "file_seconds": file_seconds,
        },
        "sections": section_report,
        "vocal_notes": len(vocal_notes),
        "ins_notes": len(ins_notes),
        "syllables": syl_total,
        "duration": duration,
        "melisma_rate": (len(vocal_notes) / syl_total) if syl_total else None,
        "vocal_range": [
            min((e["midi"] for e in vocal_notes), default=None),
            max((e["midi"] for e in vocal_notes), default=None),
        ],
        "alignment": {
            "vocal_bars": total_vocal_bars,
            "bars_with_syl": alignment_bars,
            "lines_total": len(line_map),
            "syllables_used": used_total + literal_used,
            "missing_lines": missing_lines,
            "partial_lines": partial_lines,
        },
        "line_map": False if allow_literal_syl else line_report,
        "word_table": word_rows,
        "auto_breath": auto_breath,
        "errors": [],
        "warnings": warnings,
    }
    if plan_report is not None:
        more["line_plan"] = plan_report
    report.update(more)
    flat_v_bars = [
        {"events": [
            {"type": ev["type"], "midi": ev.get("midi"),
             "dur": float(ev["dur"])} for ev in bar["voc"]]}
        for sec in compiled_sections for bar in sec["bars"]]
    leap = leap_report(flat_v_bars,
                       tonic_pc=key_info.get("tonic_pc"),
                       line_map=line_report if isinstance(line_report, list)
                       else None)
    report["leap_report"] = leap
    if leap.get("leaps_ge_8_count"):
        report["warnings"].append({
            "code": "leap_report",
            "msg": (f"vocal leaps >=8 st: {leap['leaps_ge_8_count']} "
                    f"(largest {leap['largest_leap_semitones']} st, "
                    f"suspected octave markers "
                    f"{leap['suspected_octave_count']}); see leap_report"),
            "leap_report": leap,
        })
    if plan_report is not None and plan_all_present:
        report["line_plan_applied"] = True
    # Provenance is a receipt, not a gate: copy it through unchanged.
    provenance = meta.get("provenance")
    if provenance:
        report["provenance"] = provenance
        if not isinstance(provenance, list):
            report["provenance_note"] = (
                "provenance is copied as-is; expected a list of entries")
    # The brief's ceiling is the hard maximum.  This is arithmetic, like a bar
    # sum: under is normal, over is an error that names the bars to cut.
    ceiling = (duration or {}).get("ceiling_seconds")
    if isinstance(ceiling, int) and not isinstance(ceiling, bool):
        actual = float(duration.get("file_seconds")
                       or duration.get("predicted_seconds") or 0)
        reason = str((duration or {}).get("allow_long") or "").strip()
        trade = (duration or {}).get("trade")
        if not reason and isinstance(trade, dict) \
                and trade.get("kind") == "longer_ceiling":
            reason = str(trade.get("reason") or "").strip()
        if actual > ceiling and not reason:
            over = round(actual - ceiling, 1)
            cut = bars_for_seconds(over, tempo, f"{meter[0]}/{meter[1]}")
            return {
                "ok": False,
                "errors": [{
                    "code": "duration_over",
                    "msg": (f"the score is {actual:.0f} s and the brief's "
                            f"ceiling is {ceiling} s (+{over:.0f} s). Trim "
                            f"about {cut} non-vocal bars, return to the "
                            "brief for a fitting tempo or wider range, or "
                            "record the chosen trade in duration.trade "
                            "(longer_ceiling with a reason and allow_long)"),
                }],
                "warnings": warnings,
                "sections": [],
                "meta": meta,
            }
    return {
        "ok": True,
        "abc": abc_text,
        "validation_abc": validation_text,
        "report": report,
        "sections": compiled_sections,
    }


# ---------------------------------------------------------------------------
# Dry run: check the fill without writing ABC or running abc2midi
# ---------------------------------------------------------------------------

def _check_views(result: dict) -> tuple[list[dict], list[dict], list[dict], dict]:
    """Turn compiled sections into the bar views the craft checks expect."""
    sections = []
    v_bars = []
    i_bars = []
    start = 1
    for sec in result["sections"]:
        count = len(sec["bars"])
        sections.append({"id": sec["id"], "label": sec["kind"],
                         "start_bar": start, "bars": count})
        for bar in sec["bars"]:
            common = {
                "section": sec["kind"], "beats": float(bar["beats"]),
                "events": bar["voc"],
                "chords": [c["symbol"] for c in (bar.get("chords") or [])],
                "sum_ok": True,
            }
            v_bars.append(dict(common))
            i_bars.append(dict(common, events=bar["ins"]))
        start += count
    key_info = parse_key(result["report"]["meta"]["key"])
    return v_bars, i_bars, sections, key_info


def _count_syllables_from_syl(syl_ref: str) -> int:
    if not syl_ref:
        return 0
    total = 0
    parts = syl_ref.replace("@", "").split()
    for p in parts:
        if ":" not in p:
            continue
        rng = p.split(":")[-1]
        if "-" not in rng:
            continue
        try:
            a, b = map(int, rng.split("-"))
            total += b - a + 1
        except ValueError:
            continue
    return total


def _count_vocal_groups(voc) -> int:
    """Count the number of sung groups (syllables) in a voc string.
    A group is either:
    - a parenthesized melisma like `(1:.25 b2:.25)` = 1 syllable
    - a single note/rest token like `1:1` = 1 syllable (if not rest)
    Rest tokens (`r:...`, `rest`) and comments (`/* ... */`) don't count."""
    if not voc or not isinstance(voc, str):
        return 0
    s = voc.strip()
    if not s:
        return 0

    count = 0
    i = 0
    while i < len(s):
        # Skip whitespace
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s):
            break

        if s[i] == '(':
            # Parenthesized melisma = 1 syllable
            count += 1
            # Find matching ')'
            depth = 1
            i += 1
            while i < len(s) and depth > 0:
                if s[i] == '(':
                    depth += 1
                elif s[i] == ')':
                    depth -= 1
                i += 1
        elif s[i] == 'r':
            # Rest token: r:beats or rest
            # Find end of token
            while i < len(s) and not s[i].isspace():
                i += 1
            # Doesn't count as a sung syllable
        elif s[i] == '/' and i + 1 < len(s) and s[i+1] == '*':
            # Comment /* ... */
            i += 2
            while i < len(s) and not (s[i] == '*' and i + 1 < len(s) and s[i+1] == '/'):
                i += 1
            if i < len(s) and s[i] == '*':
                i += 2  # skip */
        else:
            # Note token: degree:beats
            count += 1
            while i < len(s) and not s[i].isspace():
                i += 1

    return count


def _extract_voc_ins(row) -> tuple[str, str, str | None, str | None]:
    """Extract voc, ins, ch, syl from a fill row (array or object format)."""
    if isinstance(row, dict):
        return (row.get("voc", ""), row.get("ins", ""),
                row.get("ch"), row.get("syl"))
    elif isinstance(row, (list, tuple)):
        if len(row) >= 2:
            voc = str(row[0]) if row[0] else ""
            ins = str(row[1]) if row[1] else ""
            ch = str(row[2]) if len(row) > 2 and row[2] else None
            syl = str(row[3]) if len(row) > 3 and row[3] else None
            return voc, ins, ch, syl
    return "", "", None, None


def _fill_summary(errors: list[dict]) -> str | None:
    """One human line for the common 'not filled yet' case."""
    empty = [e for e in errors
             if e.get("code") == "voc_syl_count"
             and "0 vocal groups" in str(e.get("msg"))]
    if not empty:
        return None
    first = empty[0]
    bar = int(first.get("bar") or 0) + 1
    return (f"{len(empty)} bar(s) still need a vocal line; first at "
            f"{first.get('section')} bar {bar}")


def _validate_fill_against_skeleton(skeleton: dict, fill: dict) -> list[dict]:
    """Validate fill.json against blueprint_skeleton.json before compilation.
    Returns list of error dicts (empty if all ok)."""
    errors = []
    skel_sections = {s.get("id"): s for s in skeleton.get("sections") or []}
    fill_sections = fill.get("fill") or {}

    for sec_id, skel_sec in skel_sections.items():
        if skel_sec.get("same_as"):
            # A same_as section is filled through its source and must not
            # appear in the fill.
            continue
        fill_bars = fill_sections.get(sec_id, [])
        skel_bars = skel_sec.get("bars") or []

        if not fill_bars:
            errors.append({
                "code": "missing_section",
                "section": sec_id,
                "bar": None,
                "msg": f"section {sec_id!r} missing in fill.json",
            })
            continue

        for i, (skel_bar, fill_bar) in enumerate(zip(skel_bars, fill_bars)):
            bar_num = i
            syl_ref = skel_bar.get("syl", "")
            expected_syl = _count_syllables_from_syl(syl_ref)

            voc, ins, ch, fill_syl = _extract_voc_ins(fill_bar)
            actual_syl = _count_syllables_from_syl(fill_syl) if fill_syl else expected_syl
            voc_groups = _count_vocal_groups(voc)

            # Check syl key matches skeleton (only if fill provides one)
            if fill_syl and fill_syl != syl_ref:
                errors.append({
                    "code": "syl_mismatch",
                    "section": sec_id,
                    "bar": bar_num,
                    "msg": f"bar {bar_num+1}: fill.syl {fill_syl!r} != skeleton.syl {syl_ref!r}",
                })

            # Check vocal group count matches syllable count
            if expected_syl > 0 and voc_groups != expected_syl:
                errors.append({
                    "code": "voc_syl_count",
                    "section": sec_id,
                    "bar": bar_num,
                    "msg": f"bar {bar_num+1}: {voc_groups} vocal groups but {expected_syl} syllables (syl={syl_ref!r})",
                })

            # Check bar sum with rational arithmetic (only for bars with vocal content)
            if voc.strip() and voc.strip() != "rest":
                meter = skel_sec.get("meter") or skel_sec.get("section_meter") or skeleton.get("meta", {}).get("meter") or "4/4"
                try:
                    num, den = parse_meter(meter)
                    beats_per_bar = Fraction(num * 4, den)
                except Exception:
                    beats_per_bar = Fraction(4, 1)

                # Sum durations in voc (handle parenthesized melisma groups)
                total = Fraction(0, 1)
                s = voc.strip()
                i = 0
                while i < len(s):
                    # Skip whitespace
                    while i < len(s) and s[i].isspace():
                        i += 1
                    if i >= len(s):
                        break

                    if s[i] == '(':
                        # Parenthesized melisma - sum durations inside
                        i += 1
                        while i < len(s) and s[i] != ')':
                            # Skip whitespace
                            while i < len(s) and s[i].isspace():
                                i += 1
                            if i >= len(s) or s[i] == ')':
                                break
                            # Parse note token
                            start = i
                            while i < len(s) and not s[i].isspace() and s[i] != ')':
                                i += 1
                            token = s[start:i]
                            if token:
                                try:
                                    dur = as_fraction(token.split(":")[-1]) if ":" in token else as_fraction(token)
                                    total += dur
                                except Exception:
                                    errors.append({
                                        "code": "bad_duration",
                                        "section": sec_id,
                                        "bar": bar_num,
                                        "msg": f"bar {bar_num+1}: cannot parse duration in token {token!r}",
                                    })
                        if i < len(s) and s[i] == ')':
                            i += 1
                    elif s[i] == '/':
                        # Comment - skip to the end of the token
                        while i < len(s) and not s[i].isspace():
                            i += 1
                    elif s[i] == 'r':
                        # A rest carries duration: r:1 is one beat.  A bare r
                        # has no duration and the compiler rejects it, so the
                        # dry run says so too.
                        start = i
                        while i < len(s) and not s[i].isspace():
                            i += 1
                        token = s[start:i]
                        if ":" not in token:
                            errors.append({
                                "code": "bad_duration",
                                "section": sec_id,
                                "bar": bar_num,
                                "msg": f"bar {bar_num+1}: a rest needs a "
                                       f"duration, e.g. r:1, not {token!r}",
                            })
                        else:
                            try:
                                total += as_fraction(token.split(":", 1)[1])
                            except Exception:
                                errors.append({
                                    "code": "bad_duration",
                                    "section": sec_id,
                                    "bar": bar_num,
                                    "msg": f"bar {bar_num+1}: cannot parse "
                                           f"duration in token {token!r}",
                                })
                    else:
                        # Note token
                        start = i
                        while i < len(s) and not s[i].isspace():
                            i += 1
                        token = s[start:i]
                        if token:
                            try:
                                dur = as_fraction(token.split(":")[-1]) if ":" in token else as_fraction(token)
                                total += dur
                            except Exception:
                                errors.append({
                                    "code": "bad_duration",
                                    "section": sec_id,
                                    "bar": bar_num,
                                    "msg": f"bar {bar_num+1}: cannot parse duration in token {token!r}",
                                })

                if total != beats_per_bar:
                    errors.append({
                        "code": "bar_sum",
                        "section": sec_id,
                        "bar": bar_num,
                        "msg": f"bar {bar_num+1}: durations sum to {total} (need {beats_per_bar})",
                    })

        # Extra fill bars beyond skeleton
        if len(fill_bars) > len(skel_bars):
            for i in range(len(skel_bars), len(fill_bars)):
                errors.append({
                    "code": "extra_bar",
                    "section": sec_id,
                    "bar": i,
                    "msg": f"bar {i+1}: extra bar in fill not in skeleton",
                })

    return errors


def check_result(result: dict) -> dict:
    """Return the dry-run card: errors, warnings and style flags.

    The compiler already collects every per-bar ``CompileError``; this adds the
    craft and variety checks that normally need a written ABC.  It never writes
    a file and never calls abc2midi.
    """
    if not result.get("ok"):
        return {"ok": False, "errors": result.get("errors", []),
                "warnings": result.get("warnings", [])}
    v_bars, i_bars, sections, key_info = _check_views(result)
    thresholds = load_thresholds()
    report = result["report"]
    craft = analyse_craft(v_bars, sections, key_info,
                          compiler_report=report, thresholds=thresholds)
    variety = analyse_variety(v_bars, i_bars, sections, key_info,
                              compiler_report=report, thresholds=thresholds)
    return {
        "ok": True,
        "errors": [],
        "warnings": report.get("warnings", []),
        "report": report,
        "craft": craft,
        "variety": variety,
    }


def print_check(result: dict, verbose: bool = False) -> None:
    if not result["ok"]:
        print(f"CHECK FAILED  {len(result['errors'])} error(s)")
        for err in result["errors"][:20]:
            where = ""
            if err.get("section"):
                where = f" in {err['section']}"
                if err.get("bar") is not None:
                    where += f" bar {int(err['bar']) + 1}"
            print(f"  [{err['code']}]{where}: {err['msg']}")
        if len(result["errors"]) > 20:
            print(f"  ... {len(result['errors']) - 20} more errors")
        for warn in result.get("warnings", [])[:8]:
            print(f"  warn {warn.get('code')}: {warn.get('msg')}")
        return
    report = result["report"]
    meta = report["meta"]
    print(f"NOTATION CHECK OK  {report['bars']} bars  {meta['key']} {meta['meter']}  "
          f"{meta['tempo']} BPM  | no ABC written, abc2midi not run")
    print(f"vocal {report['vocal_notes']} notes / {report['syllables']} syl"
          + (f" ({report['melisma_rate']:.2f} notes/syl)"
             if report.get("melisma_rate") else "")
          + f"  range {report['vocal_range']}")
    alignment = report.get("alignment") or {}
    if alignment:
        print(f"alignment {alignment.get('bars_with_syl', 0)}/"
              f"{alignment.get('vocal_bars', 0)} vocal bars with syl; "
              f"missing lines {len(alignment.get('missing_lines') or [])}, "
              f"partial {len(alignment.get('partial_lines') or [])}")
    if verbose:
        for item in (report.get("auto_breath") or [])[:6]:
            print(f"INFO compiler would shorten {item['section']} bar {item['bar']} "
                  f"by {item['beats']:g} beats to fit a {item['required']:g}-beat breath")
        bb = meta.get("breath_beats")
        if bb is not None:
            try:
                shown = f"{float(bb):g}"
            except (TypeError, ValueError):
                shown = str(bb)
            print(f"INFO breath {shown} beats (meta.breath_beats)")
        craft = result.get("craft") or {}
        cm = craft.get("metrics") or {}
        if cm:
            print(f"CRAFT long-notes {cm.get('long_note_share')}  "
                  f"register-range {cm.get('verse_register_range')}  "
                  f"breath-misses {cm.get('breath_misses')}")
        if craft.get("flags"):
            print("CRAFT FLAGS " + "; ".join(craft["flags"][:8]))
        variety = result.get("variety") or {}
        vm = variety.get("metrics") or {}
        whole = (vm.get("rhythm_variety_whole") or {}).get("ratio")
        if whole is not None:
            print(f"VARIETY rhythm variety {whole:.2f}  "
                  f"({vm['rhythm_variety_whole']['distinct']} patterns / "
                  f"{vm['rhythm_variety_whole']['bars']} sung bars)")
        if variety.get("flags"):
            print("VARIETY FLAGS " + "; ".join(variety["flags"][:6]))
    for warn in result.get("warnings", [])[:8]:
        print(f"warn {warn.get('code')}: {warn.get('msg')}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("blueprint", nargs="?", default=None)
    ap.add_argument("-o", "--out", required=False, default=None,
                    help="ABC output path (not needed with --check)")
    ap.add_argument("--report", default=None)
    ap.add_argument("--validation-out", default=None)
    ap.add_argument("--intake", default=None)
    ap.add_argument("--skeleton", default=None,
                    help="generated blueprint_skeleton.json")
    ap.add_argument("--fill", default=None,
                    help="fill.json with only voc/ins rows")
    ap.add_argument("--strict", action="store_true",
                    help="require syl on every vocal bar")
    ap.add_argument("--allow-literal-syl", action="store_true",
                    help="legacy override: allow literal syllables even with "
                         "--intake (report line_map: false)")
    ap.add_argument("--check", action="store_true",
                    help="dry run: report all fill problems and style flags "
                         "without writing ABC or running abc2midi")
    ap.add_argument("--check-fill", action="store_true",
                    help="validate fill.json against skeleton: bar sums, "
                         "syllable counts, and rational durations; no ABC output")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pretty", action="store_true")
    ap.add_argument("--verbose", action="store_true",
                    help="also print the authoring-cost line (fill bytes vs ABC bytes)")
    args = ap.parse_args()

    try:
        if bool(args.skeleton) != bool(args.fill):
            raise CompileError("bad_fill", "pass --skeleton and --fill together")
        if args.blueprint and args.skeleton:
            raise CompileError("bad_fill", "pass either a full blueprint or --skeleton/--fill")
        if not args.blueprint and not args.skeleton:
            raise CompileError("bad_meta", "pass a blueprint or --skeleton/--fill")
        if not args.check and not args.check_fill and not args.out:
            raise CompileError("bad_meta", "pass -o/--out, or use --check/--check-fill for a dry run")
        if args.skeleton:
            skel = load_json(args.skeleton)
            fill = load_json(args.fill)
            bp = merge_fill(skel, fill)

            if args.check_fill:
                errors = _validate_fill_against_skeleton(skel, fill)
                summary = _fill_summary(errors)
                result = {"ok": not errors, "errors": errors}
                if summary:
                    result["summary"] = summary
                elif not errors:
                    result["msg"] = "fill.json valid against skeleton"
                print(json.dumps(result, indent=2))
                if summary:
                    print(f"[check-fill] {summary}", file=sys.stderr)
                return 1 if errors else 0
        else:
            bp = load_json(args.blueprint)
        intake = load_json(args.intake) if args.intake else None
        result = compile_blueprint(bp, intake=intake, strict=args.strict,
                                   allow_literal_syl=args.allow_literal_syl)
    except CompileError as exc:
        err = {"ok": False, "errors": [tagged_error(
            {"code": exc.code, "section": exc.section,
             "bar": exc.bar, "msg": exc.msg})]}
        print(dump_json(err, args.report, pretty=True))
        return 1
    except FileNotFoundError as exc:
        print(json.dumps({"ok": False, "errors": [
            {"code": "missing_file", "msg": f"[missing_file] {exc}"}]}))
        return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "errors": [
            {"code": "internal", "msg": f"[internal] {exc}"}]}))
        return 2

    if args.check:
        checked = check_result(result)
        if args.json:
            print(dump_json(tagged_result(checked), None, pretty=args.pretty))
        else:
            print_check(checked, verbose=args.verbose)
        return 0 if checked["ok"] else 1

    if not result["ok"]:
        rep = {"ok": False,
               "errors": [tagged_error(err)
                          for err in result.get("errors", [])],
               "warnings": result.get("warnings", [])}
        print(dump_json(rep, args.report, pretty=True))
        return 1

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(result["abc"])
    if args.validation_out:
        with open(args.validation_out, "w", encoding="utf-8") as f:
            f.write(result["validation_abc"])
    report = result["report"]
    # Authoring-cost proxy: thinking text is not visible from outside, but the
    # bytes the author wrote (the fill, or the full Blueprint) against the ABC
    # it produced are.  Compact card output is unchanged; see --verbose.
    authored = args.fill or args.blueprint
    fill_bytes = os.path.getsize(authored)
    abc_bytes = len(result["abc"].encode("utf-8"))
    report["fill_bytes"] = fill_bytes
    report["abc_bytes"] = abc_bytes
    report["fill_to_abc_ratio"] = round(fill_bytes / abc_bytes, 3) if abc_bytes else None
    if args.report:
        dump_json(report, args.report, pretty=True)

    if args.json:
        print(dump_json(report, None, pretty=args.pretty))
    else:
        r = report
        bars_txt = f"{r['bars']} bars"
        if r.get("file_bars") is not None and r["file_bars"] != r["bars"]:
            bars_txt += f" ({r['file_bars']} written)"
        print(f"NOTATION OK  {args.out}  {bars_txt}  {r['meta']['key']} {r['meta']['meter']} "
              f"L:{r['meta']['grid']}  {r['meta']['tempo']} BPM")
        print(f"vocal {r['vocal_notes']} notes / {r['syllables']} syl"
              + (f" ({r['melisma_rate']:.2f})" if r['melisma_rate'] else "")
              + f"  range {r['vocal_range']}")
        print("sections: " + " | ".join(f"{s['kind']} {s['bars']}" for s in r["sections"]))
        if r["warnings"]:
            for w in r["warnings"][:8]:
                print(f"warn {w['code']}: {w['msg']}")
        if args.verbose:
            print(f"cost fill {r['fill_bytes']} B -> abc {r['abc_bytes']} B "
                  f"(ratio {r['fill_to_abc_ratio']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
