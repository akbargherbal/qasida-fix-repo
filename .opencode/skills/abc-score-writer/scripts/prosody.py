#!/usr/bin/env python3
"""Read syllable weights, suggest a classical metre and offer rhythm settings.

This module is a writer's card, not a gate.  A line either matches one of the
small classical tables in ``assets/prosody_meters.json`` (with the documented
licences, or with a single flagged irregular syllable) or it falls back to
``free``.  Either way the lyric is usable and no process fails.

The rhythm settings are named ``A`` (balanced), ``B`` (reciting) and ``C``
(lifted).  Every generated setting fills the line's bars exactly, and a heavy
syllable is never given a shorter duration than a light syllable.

Usage:
    python3 scripts/prosody.py --text "وَلَقَدْ ذَكَرْتُكِ وَالرِّمَاحُ نَوَاهِلٌ" --json
    python3 scripts/prosody.py --weights LLHLHLLHLHLLHLH --bars 4 --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lyric_duration import beats_per_bar  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_METERS = os.path.join(BASE, "assets", "prosody_meters.json")
DEFAULT_VOCAB = os.path.join(BASE, "assets", "rhythm_vocab.json")

# Rhythm weights are quarter-beat units.  ``heavy`` is never less than
# ``light``.  ``reserve_first``/``reserve_last`` give one whole quarter-beat
# unit to that edge before the proportional share, so the three settings stay
# distinct even on a line whose syllables all have the same weight.
RHYTHM_SETTINGS = {
    "A": {
        "label": "balanced",
        "light": 2,
        "heavy": 3,
        "first": 0,
        "last": 0,
        "reserve_first": 0,
        "reserve_last": 0,
        "tie": "index",
    },
    "B": {
        "label": "reciting",
        "light": 1,
        "heavy": 4,
        "first": 1,
        "last": 0,
        "reserve_first": 1,
        "reserve_last": 0,
        "tie": "heavy",
    },
    "C": {
        "label": "lifted",
        "light": 2,
        "heavy": 3,
        "first": 0,
        "last": 1,
        "reserve_first": 0,
        "reserve_last": 1,
        "tie": "last",
    },
}


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def load_meters(path: str | None = None) -> dict:
    return load_json(path or DEFAULT_METERS)


def load_vocab(path: str | None = None) -> dict:
    try:
        return load_json(path or DEFAULT_VOCAB)
    except (OSError, ValueError):
        return {}


def normalise_weights(value) -> list[bool]:
    """Accept an ``H``/``L`` string or a bool/int list."""
    if isinstance(value, str):
        return [ch == "H" for ch in value.upper() if ch in "HL"]
    if isinstance(value, (list, tuple)):
        return [bool(item) for item in value]
    raise ValueError("weights must be an H/L string or a list of booleans")


def weight_string(heavy: list[bool]) -> str:
    return "".join("H" if value else "L" for value in heavy)


def _meter_options(meter_def: dict) -> list[list[dict]]:
    """Per-foot options: canonical, then zihaf, then a final cut on the last."""
    feet = list(meter_def.get("feet") or [])
    zihaf = meter_def.get("zihaf") or {}
    cuts = meter_def.get("final_cuts") or {}
    options: list[list[dict]] = []
    for index, canonical in enumerate(feet):
        choices = [{
            "pattern": str(canonical),
            "name": "canonical",
            "cut": "none",
            "kind": "canonical",
        }]
        seen = {str(canonical)}
        for variant in zihaf.get(str(canonical)) or []:
            pattern = str(variant.get("pattern") or "")
            if not pattern or pattern in seen:
                continue
            seen.add(pattern)
            choices.append({
                "pattern": pattern,
                "name": str(variant.get("name") or "zihaf"),
                "cut": str(variant.get("name") or "zihaf"),
                "kind": "zihaf",
            })
        if index == len(feet) - 1:
            for variant in cuts.get(str(canonical)) or []:
                pattern = str(variant.get("pattern") or "")
                if not pattern or pattern in seen:
                    continue
                seen.add(pattern)
                choices.append({
                    "pattern": pattern,
                    "name": str(variant.get("name") or "final_cut"),
                    "cut": str(variant.get("name") or "final_cut"),
                    "kind": "final_cut",
                })
        options.append(choices)
    return options


def _best_segment(weights: list[bool], meter_def: dict) -> dict | None:
    options = _meter_options(meter_def)
    target = len(weights)
    if not options or target <= 0:
        return None
    best: dict | None = None

    def visit(index: int, position: int, chosen: list[dict],
              mismatches: list[int], noncanon: int,
              ranks: list[int]) -> None:
        nonlocal best
        if index == len(options):
            if position != target:
                return
            score = (len(mismatches), noncanon, tuple(ranks))
            if best is None or score < best["score"]:
                best = {
                    "score": score,
                    "chosen": list(chosen),
                    "mismatches": list(mismatches),
                }
            return
        for rank, option in enumerate(options[index]):
            pattern = option["pattern"]
            end = position + len(pattern)
            if end > target:
                continue
            local = [
                position + offset + 1
                for offset, expected in enumerate(pattern)
                if weights[position + offset] != (expected == "H")
            ]
            chosen.append(option)
            ranks.append(rank)
            visit(index + 1, end, chosen, mismatches + local,
                  noncanon + (0 if option["kind"] == "canonical" else 1),
                  ranks)
            ranks.pop()
            chosen.pop()

    visit(0, 0, [], [], 0, [])
    return best


def match_line(tokens=None, heavy=None, meters_data: dict | None = None,
               **kwargs) -> dict:
    """Match one line's weights against the classical meter table.

    Returns exactly ``{meter, feet, scans, irregular, fallback}``.  A legal
    licence is a scan.  A single altered syllable is still a scan of the
    guessed metre but is listed in ``irregular`` (1-based positions).  No
    usable match returns ``scans: false`` and ``fallback: "free"`` with no
    invented feet.
    """
    if "weights" in kwargs and heavy is None:
        heavy = kwargs["weights"]
    if heavy is None:
        if isinstance(tokens, str):
            heavy = tokens
            tokens = None
        elif isinstance(tokens, (list, tuple)) and tokens and all(
                isinstance(item, bool) for item in tokens):
            heavy = tokens
            tokens = None
        elif tokens is None:
            heavy = []
    try:
        values = normalise_weights(heavy)
    except ValueError:
        values = []
    free = {
        "meter": None,
        "feet": [],
        "scans": False,
        "irregular": [],
        "fallback": "free",
    }
    if not values:
        return free
    table = meters_data if meters_data is not None else load_meters()
    meters = table.get("meters") or {}
    best_meter = None
    best_key = None
    best_segment = None
    for order, (meter_name, meter_def) in enumerate(meters.items()):
        segment = _best_segment(values, meter_def)
        if segment is None:
            continue
        key = (segment["score"][0], segment["score"][1], order,
               segment["score"][2])
        if best_key is None or key < best_key:
            best_key = key
            best_meter = meter_name
            best_segment = segment
    if best_segment is None or best_meter is None:
        return free
    mismatches = sorted(best_segment["mismatches"])
    tolerance = max(1, len(values) // 10)
    if len(mismatches) > tolerance:
        return free
    meter_def = meters[best_meter]
    foot_names = list(meter_def.get("foot_names") or [])
    feet = []
    position = 0
    for index, option in enumerate(best_segment["chosen"]):
        pattern = option["pattern"]
        end = position + len(pattern)
        got = weight_string(values[position:end])
        local_irregular = [
            offset + 1 for offset, expected in enumerate(pattern)
            if got[offset] != expected
        ]
        cut = option["cut"]
        feet.append({
            "index": index + 1,
            "name": (foot_names[index] if index < len(foot_names)
                     else f"foot {index + 1}"),
            "pattern": pattern,
            "canonical": str((meter_def.get("feet") or [])[index]),
            "cut": cut,
            "kind": option["kind"],
            "start": position + 1,
            "end": end,
            "irregular": [position + value for value in local_irregular],
        })
        position = end
    return {
        "meter": best_meter,
        "feet": feet,
        "scans": True,
        "irregular": mismatches,
        "fallback": None,
    }


# Friendly aliases for callers that name the action differently.
analyze_line = match_line
scan_line = match_line


def allocate_units(needs: list[int], heavies: list[bool], cap_units: int,
                   setting: str) -> list[int]:
    """Quarter-beat units for each syllable group, summing to ``cap_units``.

    ``needs`` is the minimum unit count for a group (the number of notes in a
    melisma, normally 1).  Heavy syllables are kept at least as long as light
    syllables whenever the capacity allows it.
    """
    if setting not in RHYTHM_SETTINGS:
        raise ValueError(f"unknown rhythm setting {setting!r}")
    spec = RHYTHM_SETTINGS[setting]
    count = len(needs)
    if count == 0:
        return []
    if cap_units < sum(needs):
        raise ValueError(
            f"needs {sum(needs)} quarter-beats for {count} group(s), "
            f"only {cap_units} available")
    units = [int(value) for value in needs]
    extra = int(cap_units) - sum(units)
    if extra > 0 and spec.get("reserve_first") and count > 1:
        units[0] += min(int(spec["reserve_first"]), extra)
        extra -= min(int(spec["reserve_first"]), extra)
    if extra > 0 and spec.get("reserve_last") and count > 1:
        take = min(int(spec["reserve_last"]), extra)
        units[-1] += take
        extra -= take
    if extra > 0:
        weights = []
        for index, is_heavy in enumerate(heavies):
            weight = spec["heavy"] if is_heavy else spec["light"]
            if index == 0:
                weight += spec.get("first", 0)
            if index == count - 1:
                weight += spec.get("last", 0)
            weights.append(max(1, weight))
        total = sum(weights)
        quotas = [Fraction(extra * weight, total) for weight in weights]
        adds = [int(quota) for quota in quotas]
        remainders = [quotas[i] - adds[i] for i in range(count)]
        left = extra - sum(adds)
        if left > 0:
            tie = spec.get("tie")
            if tie == "heavy":
                order = sorted(range(count),
                               key=lambda i: (-remainders[i],
                                              0 if heavies[i] else 1, i))
            elif tie == "last":
                order = sorted(range(count),
                               key=lambda i: (-remainders[i],
                                              0 if i == count - 1 else 1, -i))
            else:
                order = sorted(range(count),
                               key=lambda i: (-remainders[i], i))
            for index in order[:left]:
                adds[index] += 1
        for index in range(count):
            units[index] += adds[index]
    # Heavy syllables are never shorter than light syllables in the same bar.
    if any(heavies) and not all(heavies):
        for _ in range(cap_units + count):
            light_indices = [i for i, value in enumerate(heavies) if not value]
            heavy_indices = [i for i, value in enumerate(heavies) if value]
            if not light_indices or not heavy_indices:
                break
            light_max = max(units[i] for i in light_indices)
            heavy_min = min(units[i] for i in heavy_indices)
            if heavy_min >= light_max:
                break
            donor = max(
                (i for i in light_indices if units[i] == light_max
                 and units[i] > needs[i]),
                key=lambda i: (i,), default=None)
            if donor is None:
                break
            receiver = min(
                (i for i in heavy_indices if units[i] == heavy_min),
                key=lambda i: (i,))
            units[donor] -= 1
            units[receiver] += 1
    return units


def _split_syllable_bars(count: int, bars: int,
                         foot_cuts: list[int] | None) -> list[list[int]]:
    bars = max(1, int(bars or 1))
    if count <= 0:
        return [[] for _ in range(bars)]
    if bars == 1:
        return [list(range(count))]
    cuts = [int(value) for value in (foot_cuts or []) if 0 < int(value) < count]
    if bars >= count:
        groups = [[index] for index in range(count)]
        groups.extend([] for _ in range(bars - count))
        return groups
    boundaries: list[int] = []
    previous = 0
    for k in range(1, bars):
        target = int(round(k * count / bars))
        minimum = previous + 1
        maximum = count - (bars - k)
        if minimum > maximum:
            minimum = maximum
        position = max(minimum, min(maximum, target))
        candidates = [
            cut for cut in cuts
            if minimum <= cut <= maximum and cut not in boundaries
            and abs(cut - target) <= 1
        ]
        if candidates:
            position = min(candidates, key=lambda value: (abs(value - target),
                                                          value))
        boundaries.append(position)
        previous = position
    groups = []
    start = 0
    for boundary in boundaries:
        groups.append(list(range(start, boundary)))
        start = boundary
    groups.append(list(range(start, count)))
    return groups


def _meter_block(vocab: dict, meter: str) -> dict | None:
    blocks = (vocab or {}).get("meters") or {}
    if meter in blocks:
        return blocks[meter]
    beats = beats_per_bar(meter)
    for block in blocks.values():
        if abs(float(block.get("bar_beats") or 0) - beats) < 1e-6:
            return block
    return None


def _corpus_choices(vocab: dict, meter: str, syllables: int) -> list[dict]:
    block = _meter_block(vocab, meter)
    if not block:
        return []
    rows = [row for row in block.get("shapes") or []
            if int(row.get("syllables") or 0) == syllables]
    rows.sort(key=lambda row: (-int(row.get("count") or 0), str(row.get("rhythm"))))
    return [{"rhythm": row.get("rhythm"), "count": int(row.get("count") or 0)}
            for row in rows[:3]]


def rhythm_settings(heavy=None, *, weights=None, tokens=None, bars: int = 1,
                    meter: str = "4/4", foot_cuts: list[int] | None = None,
                    vocab: dict | None = None,
                    meters_data: dict | None = None) -> dict:
    """Offer the A/B/C rhythm settings for one line.

    Each setting fills every generated bar exactly with quarter-beat values.
    If ``vocab`` is supplied (or the default vocabulary exists) the common
    corpus bar shapes for that bar's syllable count are included as counts.
    """
    if weights is not None and heavy is None:
        heavy = weights
    values = normalise_weights(heavy if heavy is not None else [])
    count = len(values)
    bars = max(1, int(bars or 1))
    if foot_cuts is None and count:
        match = match_line(tokens, values, meters_data)
        foot_cuts = [foot["end"] for foot in match.get("feet") or []]
    if vocab is None:
        vocab = load_vocab()
    bar_beats = float(beats_per_bar(meter))
    units_per_bar = int(round(bar_beats * 4))
    groups = _split_syllable_bars(count, bars, foot_cuts)
    out: dict[str, dict] = {}
    for name, spec in RHYTHM_SETTINGS.items():
        bar_rows: list[dict] = []
        flat: list[float] = []
        for bar_index, group in enumerate(groups, start=1):
            if not group:
                durations: list[float] = []
                total_beats = bar_beats
                corpus = _corpus_choices(vocab, meter, 0)
                bar_rows.append({
                    "bar": bar_index,
                    "indices": [],
                    "syllables": 0,
                    "durations": durations,
                    "total_beats": total_beats,
                    "fills_bar": True,
                    "rest_beats": bar_beats,
                    "corpus": corpus[0] if corpus else None,
                })
                continue
            if units_per_bar < len(group):
                # Too many syllables for quarter-beat resolution.  Keep the
                # bar exact with equal fractions rather than failing a scan.
                each = Fraction(units_per_bar, len(group)) / 4
                durations = [float(each) for _ in group]
                total_beats = float(each * len(group))
            else:
                heavies = [values[index] for index in group]
                units = allocate_units([1] * len(group), heavies,
                                       units_per_bar, name)
                durations = [unit / 4.0 for unit in units]
                total_beats = sum(durations)
            choices = _corpus_choices(vocab, meter, len(group))
            bar_rows.append({
                "bar": bar_index,
                "indices": [index + 1 for index in group],
                "syllables": len(group),
                "durations": durations,
                "total_beats": round(total_beats, 6),
                "fills_bar": abs(total_beats - bar_beats) < 1e-9,
                "corpus": choices[0] if choices else None,
            })
            flat.extend(durations)
        pattern = " ".join(
            f"{'H' if values[index] else 'L'}:{duration:g}"
            for index, duration in enumerate(flat)
        )
        heavy_beats = spec["heavy"] / 4.0
        light_beats = spec["light"] / 4.0
        out[name] = {
            "label": spec["label"],
            "heavy": heavy_beats,
            "light": light_beats,
            "heavy_beats": heavy_beats,
            "light_beats": light_beats,
            "durations": flat,
            "total_beats": round(bars * bar_beats, 6),
            "fills_bars": (len(flat) == count
                           and all(row["fills_bar"] for row in bar_rows)
                           and abs(sum(flat) - bars * bar_beats) < 1e-6),
            "bars": bar_rows,
            "pattern": pattern,
        }
    return out


def build_block(tokens: list[str] | None, heavy: list[bool], *,
                bars: int = 1, meter: str = "4/4",
                vocab: dict | None = None,
                meters_data: dict | None = None) -> dict:
    """Full per-line prosody block used by the scan and line plan."""
    token_list = list(tokens or [])
    values = normalise_weights(heavy)
    matched = match_line(token_list, values, meters_data)
    cuts = [foot["end"] for foot in matched.get("feet") or []]
    if vocab is None:
        vocab = load_vocab()
    rhythm = rhythm_settings(values, tokens=token_list, bars=bars, meter=meter,
                             foot_cuts=cuts, vocab=vocab,
                             meters_data=meters_data)
    return {
        "tokens": token_list,
        "weights": weight_string(values),
        "meter": matched["meter"],
        "scans": matched["scans"],
        "feet": matched["feet"],
        "foot_cuts": cuts,
        "irregular": matched["irregular"],
        "fallback": matched["fallback"],
        "flagged": (not matched["scans"]) or bool(matched["irregular"]),
        "rhythm": rhythm,
    }


def analyze_text(text: str, *, syllables=None, bars: int = 1,
                 meter: str = "4/4", vocab: dict | None = None,
                 meters_data: dict | None = None) -> dict:
    """Compute a line's prosody block from its lyric text."""
    from prosody_weight import weights as syllable_weights
    tokens_w, heavy_w = syllable_weights(text or "")
    if syllables is None:
        tokens = list(tokens_w)
    else:
        tokens = list(syllables)
    if len(heavy_w) == len(tokens):
        heavy = list(heavy_w)
    elif len(tokens_w) == len(tokens):
        heavy = list(heavy_w)
    else:
        heavy = [False] * len(tokens)
    return build_block(tokens, heavy, bars=bars, meter=meter, vocab=vocab,
                       meters_data=meters_data)


def analyze_record(record: dict, *, bars: int | None = None,
                   meter: str = "4/4", vocab: dict | None = None,
                   meters_data: dict | None = None) -> dict:
    """Prosody block for one intake/scan line record."""
    if bars is None:
        bars = int(record.get("est_bars") or 1)
    return analyze_text(
        str(record.get("text") or ""),
        syllables=list(record.get("syllables") or []),
        bars=bars, meter=meter, vocab=vocab, meters_data=meters_data)


def summarize_lines(lines: list[dict]) -> dict:
    """Summary block for scan/intake: meters, flags and section variation."""
    line_map: dict[str, dict] = {}
    meter_counts: dict[str, int] = {}
    scanned = 0
    free = 0
    irregular_lines: list[str] = []
    free_lines: list[str] = []
    flagged: list[str] = []
    section_order: list[str] = []
    sections: dict[str, dict] = {}
    for line in lines:
        lid = str(line.get("id") or "")
        block = line.get("prosody") or {}
        meter = block.get("meter")
        scans = bool(block.get("scans"))
        weights = str(block.get("weights") or "")
        cuts = list(block.get("foot_cuts") or [])
        irregular = list(block.get("irregular") or [])
        rhythm = block.get("rhythm") or {}
        if scans:
            scanned += 1
            if meter:
                meter_counts[meter] = meter_counts.get(meter, 0) + 1
        else:
            free += 1
            free_lines.append(lid)
        if irregular:
            irregular_lines.append(lid)
        is_flagged = (not scans) or bool(irregular)
        if is_flagged:
            flagged.append(lid)
        line_map[lid] = {
            "meter": meter,
            "scans": scans,
            "weights": weights,
            "weight_string": weights,
            "foot_cuts": cuts,
            "rhythm": sorted(rhythm.keys()),
            "irregular": irregular,
            "fallback": block.get("fallback"),
            "flagged": is_flagged,
        }
        sec_key = str(line.get("section") or line.get("section_name") or "")
        sec_name = str(line.get("section_name") or sec_key)
        if sec_key not in sections:
            section_order.append(sec_key)
            sections[sec_key] = {
                "section": sec_key,
                "name": sec_name,
                "lines": 0,
                "syllables": 0,
                "heavy": 0,
                "scanned": 0,
                "free": 0,
                "irregular": 0,
                "suggested": "A",
            }
        sec = sections[sec_key]
        sec["lines"] += 1
        sec["syllables"] += len(weights)
        sec["heavy"] += weights.count("H")
        if scans:
            sec["scanned"] += 1
        else:
            sec["free"] += 1
        if irregular:
            sec["irregular"] += 1
    total = max(1, sum(1 for _ in line_map))
    guess = None
    if meter_counts:
        guess = sorted(meter_counts.items(),
                       key=lambda item: (-item[1], item[0]))[0][0]
    entries = []
    for position, key in enumerate(section_order):
        sec = sections[key]
        share = (sec["heavy"] / sec["syllables"]) if sec["syllables"] else 0.0
        sec["heavy_share"] = round(share, 3)
        name = sec["name"].lower()
        if "chorus" in name:
            suggested = "C"
        elif share >= 0.60:
            suggested = "B"
        elif position == len(section_order) - 1 and len(section_order) > 1:
            suggested = "C"
        else:
            suggested = "A"
        sec["suggested"] = suggested
        entries.append(sec)
    settings_seen = sorted({row["suggested"] for row in entries})
    shares = {round(row["heavy_share"], 3) for row in entries}
    varied = len(settings_seen) > 1 or len(shares) > 1
    return {
        "schema": "prosody_scan/1",
        "meter_guess": guess,
        "meters": {key: meter_counts[key] for key in sorted(meter_counts)},
        "scanned": scanned,
        "free": free,
        "scanned_share": round(scanned / total, 3),
        "flagged_lines": flagged,
        "lines_flagged": flagged,
        "irregular_lines": irregular_lines,
        "free_lines": free_lines,
        "lines": line_map,
        "section_variation": {
            "varied": varied,
            "settings": settings_seen,
            "sections": entries,
        },
    }


def card_lines(lines: list[dict], *, limit: int | None = None) -> list[str]:
    """Short text card for scan output and logs."""
    out = ["PROSODY  (report only; H heavy, L light; rhythm A/B/C)"]
    rows = lines if limit is None else lines[:limit]
    for line in rows:
        block = line.get("prosody") or {}
        lid = str(line.get("id") or "")
        meter = block.get("meter") or "free"
        scans = "true" if block.get("scans") else "false"
        weights = str(block.get("weights") or "")
        cuts = ",".join(str(value) for value in block.get("foot_cuts") or [])
        irregular = block.get("irregular") or []
        rhythm_block = block.get("rhythm") or {}
        rhythm = ",".join(sorted(rhythm_block.keys()))
        if rhythm_block:
            rhythm += " " + " ".join(
                f"{name}:H{rhythm_block[name].get('heavy', 0):g}/"
                f"L{rhythm_block[name].get('light', 0):g}"
                for name in sorted(rhythm_block))
        extra = ""
        if irregular:
            extra += " irregular=" + ",".join(str(value) for value in irregular)
        if block.get("fallback"):
            extra += f" fallback={block['fallback']}"
        out.append(
            f"  {lid:18s} {str(meter):12s} scans={scans:5s} {weights} "
            f"| cuts {cuts or '-'} | rhythm {rhythm or '-'}{extra}")
    return out


def _parse_tokens(value: str | None) -> list[str]:
    if not value:
        return []
    text = value.strip()
    if text.startswith("["):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [str(item) for item in data]
        except ValueError:
            pass
    if "," in text:
        return [item.strip() for item in text.split(",") if item.strip()]
    return text.split()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--text", default=None, help="lyric line text")
    ap.add_argument("--tokens", default=None,
                    help="syllable tokens, JSON list or comma/space separated")
    ap.add_argument("--weights", default=None,
                    help="H/L weights, e.g. LLHLHLLHLHLLHLH")
    ap.add_argument("--bars", type=int, default=1,
                    help="bar count for the rhythm settings (default 1)")
    ap.add_argument("--meter", "--bar-meter", dest="meter", default="4/4",
                    help="music meter for bar beats (default 4/4)")
    ap.add_argument("--vocab", default=None, help="rhythm_vocab.json")
    ap.add_argument("--meters", default=None, help="prosody_meters.json")
    ap.add_argument("--json", action="store_true", help="print JSON")
    args = ap.parse_args(argv)

    meters_data = load_meters(args.meters)
    vocab = load_vocab(args.vocab)
    tokens = _parse_tokens(args.tokens)
    if args.weights:
        heavy = normalise_weights(args.weights)
    elif args.text:
        from prosody_weight import weights as syllable_weights
        found_tokens, heavy = syllable_weights(args.text)
        if not tokens:
            tokens = list(found_tokens)
    elif tokens:
        from prosody_weight import weights as syllable_weights
        found_tokens, heavy = syllable_weights(" ".join(tokens))
        if len(found_tokens) != len(tokens):
            heavy = [False] * len(tokens)
    else:
        ap.error("pass --text, --tokens or --weights")
    block = build_block(tokens, heavy, bars=args.bars, meter=args.meter,
                        vocab=vocab, meters_data=meters_data)
    if args.json:
        print(json.dumps(block, ensure_ascii=False, indent=2))
    else:
        fake_line = {"id": "line", "prosody": block}
        for row in card_lines([fake_line]):
            print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
