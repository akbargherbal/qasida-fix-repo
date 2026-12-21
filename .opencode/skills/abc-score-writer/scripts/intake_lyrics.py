#!/usr/bin/env python3
"""Read a style + sectioned-lyrics prompt and return a compact structural brief.

It does not compose.  It gives the model:
  * the style tags and maqam hint,
  * one stable id per lyric line (for @id references in the Blueprint),
  * a syllable count and syllable tokens per line,
  * an estimated bar budget per line/section,
  * the relevant corpus defaults.

Arabic syllabification uses the short-vowel marks when the text has tashkeel.
Unvocalized text falls back to a consonant/vowel-density estimate and is marked
``estimated: true``.

Usage:
    python3 scripts/intake_lyrics.py --in prompt.txt -o intake.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from abc_common import load_json  # noqa: E402
from lyric_duration import (  # noqa: E402
    BARS_PER_PHRASE, MIN_INTRO_BARS, MIN_OUTRO_BARS, PLACEHOLDER_TEMPO,
    SHORT_LINE_BARS, SHORT_LINE_SYLLABLES, WIDE_LINE_BARS,
    WIDE_LINE_SYLLABLES, arabic_letters, bars_for_seconds, beats_per_bar,
    duration_budget, trade_line_bars_for, validate_shorter_trade, window,
    window_status,
)

# Arabic short vowels and related marks.
FATHA = "\u064E"
DAMMA = "\u064F"
KASRA = "\u0650"
TANWIN = "\u064B\u064C\u064D"
SHADDA = "\u0651"
SUKUN = "\u0652"
VOWEL_MARKS = set(FATHA + DAMMA + KASRA + TANWIN)
ALL_MARKS = set(VOWEL_MARKS | {SHADDA, SUKUN, "\u0670", "\u0653", "\u0654", "\u0655"})
DIACRITIC_RANGE = "\u064B-\u065F\u0670"
ARABIC_LETTER_RE = re.compile(r"[\u0621-\u064A\u066E-\u06D3\u06FA-\u06FF]")
WORD_RE = re.compile(r"[\u0621-\u064A\u066E-\u06D3\u06FA-\u06FF" + DIACRITIC_RANGE + r"\u0640]+")

HEADER_RE = re.compile(r"^\s*\[([^\]|]+?)(?:\s*\|\s*([^\]]*))?\]\s*$")
# A brief may carry the reference score after the words.  Stop at the first
# ABC header or "SCORE n:" marker instead of reading the score as lyrics.
STOP_RE = re.compile(r"^\s*(?:X:|SCORE\b|V:|M:|L:|Q:|K:|%)", re.I)
MAQAM_TONIC = {
    "kurd": ("D", "m"), "hijaz": ("D", "m"), "nahawand": ("D", "m"),
    "bayati": ("D", "m"), "saba": ("D", "m"), "huzam": ("E", "m"),
    "rast": ("C", ""), "ajam": ("Bb", ""), "jiharkah": ("F", ""),
}

# Optional phrase seeds.  The bank is read by this script, never pasted into
# the agent's context.  Seeds only add stdout lines; they never touch the
# intake JSON or the skeleton.
MAQAM_MODE_HINT = {
    "kurd": "kurd-like",
    "hijaz": "hijaz-like",
    "rast": "rast-like",
    "nahawand": "nahawand-like",
    "bayati": "bayati-like",
}
SEED_MAX_BYTES = 400
SEED_MAX_PHRASES = 3
SEED_MAX_PHRASE_BYTES = 130

KIND_MAP = {
    "intro": "intro", "opening": "intro",
    "verse": "verse", "v": "verse",
    "chorus": "chorus", "refrain": "chorus",
    "interlude": "interlude", "break": "interlude", "instrumental": "interlude",
    "bridge": "bridge",
    "pre-chorus": "pre-chorus", "prechorus": "pre-chorus", "pre chorus": "pre-chorus",
    "outro": "outro", "ending": "outro", "coda": "outro",
    "end": "outro", "the end": "outro", "finale": "outro",
    "silence": "silence",
}


def strip_marks_for_count(text: str) -> str:
    return "".join(ch for ch in text if ch not in ALL_MARKS)


def _has_vowel(chunk: str) -> bool:
    return any(ch in VOWEL_MARKS for ch in chunk)


def _clean_chunk(chunk: str) -> str:
    # Keep letters and marks, drop punctuation and Latin characters.
    return "".join(ch for ch in chunk if ARABIC_LETTER_RE.match(ch) or ch in ALL_MARKS)


def syllabify_word(word: str) -> tuple[list[str], bool]:
    """Split one Arabic word into syllable-like chunks.

    Returns (chunks, estimated).  With tashkeel the chunks are faithful enough
    for alignment counting.  Without tashkeel the result is an estimate.
    """
    word = unicodedata.normalize("NFC", word)
    word = word.replace("\u0640", "")  # tatweel
    word = "".join(ch for ch in word if ch not in "\u06D6\u06D7\u06D8\u06D9\u06DA\u06DB\u06DC\u06DD\u06DE\u06DF\u06E0\u06E1\u06E2\u06E3\u06E4\u06E5\u06E6\u06E7\u06E8\u06E9\u06EA\u06EB\u06EC\u06ED")
    if not word:
        return [], False

    has_tashkeel = any(ch in VOWEL_MARKS for ch in word) or SUKUN in word or SHADDA in word
    if not has_tashkeel:
        # Unvocalized fallback: long vowels and consonant clusters.
        letters = [ch for ch in word if ARABIC_LETTER_RE.match(ch)]
        if not letters:
            return [], False
        long_vowels = sum(1 for ch in letters if ch in "اوىي")
        clusters = 0
        for a, b in zip(letters, letters[1:]):
            if a not in "اوىي" and b not in "اوىي":
                clusters += 1
        estimate = max(1, 1 + long_vowels + clusters // 2)
        estimate = min(estimate, max(1, len(letters) // 2 + 1))
        return [strip_marks_for_count(word)] * estimate, True

    # Each regex match ends at one diacritic.  A chunk may begin with a
    # diacritic when a shadda and its vowel were separated; merge those.
    pattern = re.compile(rf"[^{DIACRITIC_RANGE}]*[{DIACRITIC_RANGE}]")
    raw = []
    pos = 0
    for m in pattern.finditer(word):
        raw.append(m.group())
        pos = m.end()
    if pos < len(word):
        raw.append(word[pos:])

    chunks: list[str] = []
    for chunk in raw:
        chunk = _clean_chunk(chunk)
        if not chunk:
            continue
        if chunk[0] in ALL_MARKS and chunks:
            chunks[-1] += chunk
            continue
        if chunks and not _has_vowel(chunk):
            # A coda (sukun) belongs to the previous syllable.  An initial
            # alef/wasla chunk is kept because it is the first nucleus.
            chunks[-1] += chunk
        else:
            chunks.append(chunk)

    # A chunk that is only an initial alef/wasla is a syllable; a chunk that
    # is only a consonant with sukun at word start is not useful on its own.
    fixed = []
    for i, ch in enumerate(chunks):
        letters = [c for c in ch if ARABIC_LETTER_RE.match(c)]
        if not letters:
            continue
        if i == 0 and not _has_vowel(ch) and letters[0] not in "اأإآٱ":
            # Rare: word starts with a closed consonant cluster.  Attach it to
            # the next chunk if one exists.
            if len(chunks) > 1:
                chunks[1] = ch + chunks[1]
                continue
        fixed.append(ch)
    return fixed or [strip_marks_for_count(word)], False


def syllabify_line(text: str) -> tuple[list[str], int, bool]:
    """Return (syllable tokens, count, estimated) for a lyric line."""
    words = WORD_RE.findall(text)
    tokens = []
    estimated = False
    for word in words:
        chunks, est = syllabify_word(word)
        tokens.extend(chunks)
        estimated = estimated or est
    if not tokens:
        # Latin or mixed text: fall back to word count, marked estimated.
        latin = re.findall(r"[A-Za-z]+", text)
        tokens = latin
        estimated = True
    return tokens, len(tokens), estimated


def parse_style(block: str, profile: dict | None,
                target: dict | None = None) -> dict:
    raw = " ".join(line.strip() for line in block.splitlines() if line.strip())
    tags = [t.strip(" .") for t in re.split(r",|\n", raw) if t.strip(" .")]
    maqam = None
    mood = None
    tempo_hint = None
    mm = re.search(r"maqam\s+([A-Za-z\u0600-\u06FF-]+)", raw, re.I)
    if mm:
        maqam = mm.group(1).strip()
    mm = re.search(r"mood\s*[:=]\s*[\"“]([^\"”]+)[\"”]", raw, re.I)
    if mm:
        mood = mm.group(1).strip()
    mm = re.search(r"\b(\d{2,3})\s*(?:bpm|beats per minute)\b", raw, re.I)
    if mm:
        tempo_hint = int(mm.group(1))
    style = {
        "raw": raw,
        "tags": tags,
        "maqam": maqam,
        "mood": mood,
        "tempo_hint": tempo_hint,
        "vocal_tags": [],
        "instrument_tags": [],
        "mood_tags": [],
    }
    if maqam:
        low = maqam.lower().replace(" ", "")
        for name, (tonic, mode) in MAQAM_TONIC.items():
            if low.startswith(name):
                style["suggested_key"] = tonic + mode
                break
    vocal_words = ("vocal", "belting", "operatic", "melisma", "tarab", "enunciation",
                   "delivery", "backing", "singer", "chant", "male", "female")
    inst_words = ("guitar", "bass", "drum", "orchestr", "symphonic", "metal", "piano",
                  "strings", "oud", "qanun", "ney", "percussion", "synth")
    for tag in tags:
        low = tag.lower()
        if any(w in low for w in vocal_words):
            style["vocal_tags"].append(tag)
        if any(w in low for w in inst_words):
            style["instrument_tags"].append(tag)
    if mood:
        style["mood_tags"] = [m.strip() for m in re.split(r"[,/]", mood) if m.strip()]
    # A vocal-forward brief asks for a sparse mix under the singer.
    style["vocal_forward"] = bool(re.search(
        r"vocal[\s-]*forward|voice[\s-]*led|voice[\s-]*forward|clean mix",
        raw, re.I))
    # A tempo in the brief is used as given.  The tool does not take a default
    # tempo from the target profile; the composer sets meta.tempo.
    target_defaults = (target or {}).get("defaults") or {}
    if style["tempo_hint"] is not None:
        style["tempo_default"] = int(style["tempo_hint"])
    meter_match = re.search(r"\b(\d+)/(\d+)\b", raw)
    style["meter_default"] = (
        meter_match.group(0) if meter_match
        else (target_defaults.get("meter") or "2/4"))
    return style


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "section"


def known_kind(name: str) -> str | None:
    """Section kind for a recognised header name, or None if unknown."""
    low = name.lower().strip()
    for key, kind in KIND_MAP.items():
        if low == key or low.startswith(key + " ") or low.startswith(key + "-"):
            return kind
    if low.startswith("verse"):
        return "verse"
    if low.startswith("chorus"):
        return "chorus"
    return None


def normalize_kind(name: str) -> str:
    return known_kind(name) or "verse"


def line_length_outliers(records: list[dict], distance: int = 4,
                         limit: int = 6) -> list[dict]:
    """Lines at least `distance` syllables from the median, capped at `limit`."""
    counts = sorted(int(r.get("count") or 0) for r in records)
    if not counts:
        return []
    mid = len(counts) // 2
    med = (counts[mid] if len(counts) % 2
           else (counts[mid - 1] + counts[mid]) / 2)
    out = []
    for rec in records:
        count = int(rec.get("count") or 0)
        if abs(count - med) >= distance:
            out.append({"id": rec["id"], "count": count, "median": med})
    return out[:limit]


def normalized_lyric_text(text: str) -> str:
    """Text identity for the reuse hint: tashkeel stripped, spacing collapsed."""
    text = unicodedata.normalize("NFC", text or "")
    text = "".join(ch for ch in text if ch not in ALL_MARKS)
    return re.sub(r"\s+", " ", text).strip()


def est_bars_for(syllables: int, tempo: int | None = None, role: str | None = None,
                 wide: bool = False) -> int:
    """Structural budget for one hemistich.

    A very short line (eight syllables or fewer) takes two bars, the other
    convention the corpus uses.  From 0.2.20 a line in a ``wide`` bayt takes
    five bars: the caller decides ``wide`` from the bayt's average syllable
    count, so sadr and ajuz stay symmetric and the bayt is eight or ten bars.
    Tempo is kept in the signature for callers that already pass it, but it
    does not change the budget; the meter and tempo set the pace.
    """
    if syllables <= SHORT_LINE_SYLLABLES:
        return SHORT_LINE_BARS
    return WIDE_LINE_BARS if wide else BARS_PER_PHRASE


def _answer_bar_count(sec: dict) -> int:
    """Full-bar answer bars booked after lyric lines inside a section."""
    ab = sec.get("answer_bars")
    if not isinstance(ab, dict):
        return 0
    return sum(max(0, int(v or 0)) for v in ab.values())


def _section_total_bars(sec: dict) -> int:
    """Bars a section contributes, including its instrumental head/tail."""
    return (int(sec.get("est_bars") or 0)
            + int(sec.get("instrumental_before") or 0)
            + int(sec.get("instrumental_after") or 0)
            + _answer_bar_count(sec))


def _skeleton_bar_count(skeleton: dict) -> int:
    """Compiled bar count, counting a same_as section at its source's length."""
    by_id = {s.get("id"): s for s in skeleton.get("sections") or []}
    total = 0
    for sec in skeleton.get("sections") or []:
        if sec.get("same_as"):
            total += len((by_id.get(sec["same_as"]) or {}).get("bars") or [])
        else:
            total += len(sec.get("bars") or [])
    return total


def _section_records(sec: dict, line_by_id: dict) -> list[dict]:
    return [line_by_id[x] for x in sec.get("lines") or [] if x in line_by_id]


def _shared_sections(sections: list[dict]) -> tuple[list[dict], dict[str, list]]:
    """Split sections into primaries and the copies build_skeleton marks same_as.

    A later section with the same name, kind and line count copies the first
    one's bars at compile time, so its own bar budget is not counted twice.
    """
    seen: dict[str, dict] = {}
    primaries: list[dict] = []
    followers: dict[str, list[dict]] = {}
    for sec in sections:
        base = str(sec.get("name") or sec.get("key") or "").strip().lower()
        n_lines = len(sec.get("lines") or [])
        src = seen.get(base)
        if src and src["kind"] == sec.get("kind") and src["n"] == n_lines:
            followers.setdefault(src["key"], []).append(sec)
            continue
        seen[base] = {"key": sec["key"], "kind": sec.get("kind"), "n": n_lines}
        primaries.append(sec)
    return primaries, followers


def _sync_followers(followers: dict[str, list[dict]],
                    primaries: list[dict]) -> None:
    by_key = {s["key"]: s for s in primaries}
    for src_key, copies in followers.items():
        src = by_key.get(src_key)
        if not src:
            continue
        for sec in copies:
            sec["est_bars"] = int(src.get("est_bars") or 0)
            sec["instrumental_before"] = int(src.get("instrumental_before") or 0)
            sec["instrumental_after"] = int(src.get("instrumental_after") or 0)
            if isinstance(src.get("answer_bars"), dict):
                sec["answer_bars"] = json.loads(
                    json.dumps(src["answer_bars"], ensure_ascii=False))


def _refresh_section_bars(sections: list[dict], line_by_id: dict) -> None:
    for sec in sections:
        recs = _section_records(sec, line_by_id)
        if recs:
            sec["est_bars"] = sum(int(r.get("est_bars") or 0) for r in recs)


def fit_sections_to_bars(sections: list[dict], line_by_id: dict,
                         cap_bars: int) -> dict:
    """Legacy trim: keep the form under the 0.371 s/letter cap.

    This path is used outside the measured 328–829 letter range and when a
    form plan or ``--no-fit-duration`` owns the form.  A shorter form is fine
    and is left untouched.  Only a form that runs past the cap is trimmed,
    first by dropping instrumental bars, then by narrowing an
    intro/outro/bridge line from four bars to two.  Verse and chorus lines stay
    at four bars so the shatr and bayt rules hold, and a same_as copy follows
    its source.  The 0.2.15 window path grows instead; see
    ``grow_sections_to_bars``.
    """
    primaries, followers = _shared_sections(sections)
    # A same_as copy is still a real section in the compiled score, so it
    # counts toward the total; it just follows its source's length.
    before = sum(_section_total_bars(s) for s in sections)
    over = before - int(cap_bars)
    summary = {
        "bars_before": before,
        "cap_bars": int(cap_bars),
        "trimmed": 0,
        "over_bars": max(0, over),
    }
    if not primaries or over <= 0:
        return summary
    # One phrase of slack is inside the inspector's 10% tolerance; trimming a
    # good form that close to the cap is worse than the tiny overshoot.
    need = over
    if need <= max(4, int(round(before * 0.10))):
        return summary
    for sec in primaries:
        for field in ("instrumental_after", "instrumental_before"):
            have = int(sec.get(field) or 0)
            take = min(have, need)
            if take:
                sec[field] = have - take
                need -= take
            if need <= 0:
                break
        if need <= 0:
            break
    if need > 0:
        for sec in reversed(primaries):
            if sec.get("lines"):
                continue
            minimum = 1 if sec.get("kind") == "silence" else 2
            have = int(sec.get("est_bars") or 0)
            take = min(max(0, have - minimum), need)
            if take:
                sec["est_bars"] = have - take
                need -= take
            if need <= 0:
                break
    if need > 0:
        flexible = []
        for sec in primaries:
            if (sec.get("kind") in ("verse", "chorus")
                    or sec["key"] in followers):
                continue
            for rec in _section_records(sec, line_by_id):
                if int(rec.get("est_bars") or 0) == 4:
                    flexible.append((sec, rec))
        flexible.sort(key=lambda pair: (
            int(pair[1].get("letters") or 0), str(pair[1].get("id") or "")))
        for _sec, rec in flexible:
            if need < 2:
                break
            rec["est_bars"] = 2
            need -= 2
        if flexible:
            _refresh_section_bars(primaries, line_by_id)
    summary["trimmed"] = over - max(0, need)
    summary["over_bars"] = max(0, need)
    _sync_followers(followers, primaries)
    return summary


def instrumental_bars_for(sung_bars: int, tempo: int, meter: str,
                          win: dict) -> int | None:
    """Smallest 4-bar instrumental block that reaches the window minimum.

    ``sung_bars`` is S, the bars that carry a lyric note.  The returned I is a
    multiple of four, or None when the sung bars alone already exceed the
    window maximum, or when no whole 4-bar block fits.  There is no non-vocal
    share cap: the report shows the share, the composer decides.
    """
    bar_s = beats_per_bar(meter) * 60.0 / max(1, int(tempo))
    if bar_s <= 0:
        return None
    min_total = int(-(-win["min_s"] // bar_s))  # ceil
    max_total = int(win["max_s"] // bar_s)
    if sung_bars > max_total:
        return None
    lo_i = max(0, 4 * int(-(-(min_total - sung_bars) // 4)))
    hi_i = 4 * int((max_total - sung_bars) // 4)
    if hi_i < lo_i:
        return None
    return lo_i


def choose_window_tempo(sung_bars: int, meter: str, win: dict,
                        tempo_hint: int | None = None) -> dict:
    """Estimate the form at the composer's tempo.

    A tempo in the brief is used as given.  If the brief has none, the
    neutral ``PLACEHOLDER_TEMPO`` is used for the estimate only; it is not a
    decision and the composer may change it.  There is no walk and no share
    cap.  If the chosen tempo cannot reach the window, the tempo is kept and
    a notice is returned; the composer changes the tempo or the form.
    """
    meter = str(meter or "4/4")
    tempo = int(tempo_hint) if tempo_hint else int(PLACEHOLDER_TEMPO)
    inst = instrumental_bars_for(sung_bars, tempo, meter, win)
    warning = None
    if inst is None:
        warning = (
            f"the chosen tempo {tempo} cannot reach the "
            f"{win['min_s']}-{win['max_s']} s window with whole 4-bar blocks; "
            f"change the tempo or the form")
        inst = 0
    return {
        "tempo": tempo,
        "instrumental_bars": inst,
        "auto": tempo_hint is None,
        "warning": warning,
        "respect_share": False,
    }


def grow_sections_to_bars(sections: list[dict], line_by_id: dict,
                          add_bars: int, meter: str, tempo: int,
                          line_count: int) -> dict:
    """Add instrumental bars in 4-bar blocks without lengthening a lyric line.

    ``add_bars`` is the window's minimum need from ``instrumental_bars_for``.
    From 0.2.20 the block is at least ``MIN_INTRO_BARS + MIN_OUTRO_BARS``: a
    four-bar lead-in and a four-bar tail are furniture the form needs.  The
    intro and outro take their share first; interludes take the rest only while
    the sung span stays near 8.4 s per lyric line (the PACE band's upper edge);
    any remainder goes to the tail.
    """
    requested = max(0, int(add_bars))
    add_bars = max(requested, MIN_INTRO_BARS + MIN_OUTRO_BARS)
    add_bars = max(0, add_bars // 4 * 4)
    before = sum(_section_total_bars(s) for s in sections)
    summary = {
        "bars_before": before,
        "requested": requested,
        "added": 0,
        "remaining": int(add_bars),
        "placement": [],
        "span_added": 0,
        "s_per_line": None,
    }
    if not add_bars:
        return summary
    primaries, followers = _shared_sections(sections)

    def give(sec: dict, field: str, amount: int) -> int:
        amount = min(int(amount), summary["remaining"])
        if amount <= 0:
            return 0
        sec[field] = int(sec.get(field) or 0) + amount
        summary["remaining"] -= amount
        summary["added"] += amount
        summary["placement"].append(
            {"section": sec["key"], "field": field, "bars": amount})
        return amount

    intros = [s for s in primaries if s.get("kind") == "intro"]
    outros = [s for s in primaries if s.get("kind") == "outro"]
    # 0.2.20: a four-bar lead-in and a four-bar tail are furniture, not a
    # duration target; the window only asks for more when it needs more.
    for sec in intros:
        field = "instrumental_before" if sec.get("lines") else "est_bars"
        give(sec, field, min(MIN_INTRO_BARS, summary["remaining"]))
    for sec in outros:
        field = "instrumental_after" if sec.get("lines") else "est_bars"
        give(sec, field, min(MIN_OUTRO_BARS, summary["remaining"]))

    bar_s = beats_per_bar(meter) * 60.0 / max(1, int(tempo))
    sung = sum(int(r.get("est_bars") or 0) for r in line_by_id.values())
    pace_cap = int((8.4 * max(1, line_count)) / bar_s) - sung if bar_s else 0
    interludes = [s for s in primaries
                  if s.get("kind") == "interlude" and not s.get("lines")]
    for sec in interludes:
        if summary["remaining"] <= 0 or pace_cap < 4:
            break
        amount = min(4 * (pace_cap // 4), summary["remaining"])
        gave = give(sec, "est_bars", amount)
        summary["span_added"] += gave
        pace_cap -= gave
    # A tail after the last vocal note is outside the sung span; use it before
    # falling back to an intro lead-in.
    tail = (outros or [s for s in primaries if s.get("lines")])[-1:] or []
    for sec in tail:
        field = "instrumental_after" if sec.get("lines") else "est_bars"
        give(sec, field, summary["remaining"])
    if summary["remaining"] > 0:
        head = intros[:1] or primaries[:1]
        for sec in head:
            field = "instrumental_before" if sec.get("lines") else "est_bars"
            give(sec, field, summary["remaining"])

    _sync_followers(followers, primaries)
    after = sum(_section_total_bars(s) for s in sections)
    summary["bars_after"] = after
    # Forecast only: bars inside the sung span are the lyric bars plus the
    # interlude blocks.  Lead-in and tail bars are outside the first/last note.
    summary["s_per_line"] = round(
        (sung + summary["span_added"]) * bar_s / max(1, line_count), 2)
    return summary


def load_phrase_bank(path: str) -> dict | None:
    """Load a phrase_bank/2 file, or None on any failure (skip silently)."""
    try:
        bank = load_json(path)
    except Exception:
        return None
    if not isinstance(bank, dict) or bank.get("schema") != "phrase_bank/2":
        return None
    if not isinstance(bank.get("phrases"), list):
        return None
    return bank


def _stable_choice(candidates: list[dict], line_id: str) -> dict | None:
    """Deterministic pick: sort by id, then a stable hash of the line id."""
    candidates = sorted(candidates, key=lambda p: str(p.get("id")))
    if not candidates:
        return None
    digest = hashlib.sha256(line_id.encode("utf-8")).digest()
    return candidates[int.from_bytes(digest[:8], "big") % len(candidates)]


def seed_for_line(rec: dict, phrases: list[dict],
                  maqam: str | None) -> tuple[dict, bool] | None:
    """Pick one optional seed for a lyric line, or None.

    Returns (phrase, mode_any).  Only 8-beat lines are seeded: the bank has 45
    eight-beat phrases and 3 sixteen-beat ones, and a 16-beat shatr must not be
    offered a mismatched 8-beat phrase.  The budget is bars x 4 because the
    skeleton is 4/4.
    """
    role = rec.get("role")
    budget = int(rec.get("est_bars") or 0) * 4
    if budget != 8:
        return None
    candidates = [
        p for p in phrases
        if p.get("cadence_class") == role
        and int(p.get("beats") or 0) == budget
        and p.get("fits_seed_budget", True)
        and int(p.get("phrase_bytes") or 0) <= SEED_MAX_PHRASE_BYTES
    ]
    if not candidates:
        return None
    mode_hint = MAQAM_MODE_HINT.get((maqam or "").lower())
    mode_any = False
    if mode_hint:
        matched = [p for p in candidates if p.get("mode_hint") == mode_hint]
        if matched:
            candidates = matched
        else:
            mode_any = True
    else:
        mode_any = True
    preferred = [p for p in candidates if p.get("register") in ("mid", "high")]
    if preferred:
        candidates = preferred
    phrase = _stable_choice(candidates, str(rec.get("id")))
    if phrase is None:
        return None
    return phrase, mode_any


def build_seed_block(out: dict, phrases: list[dict], limit: int) -> list[str]:
    """At most `limit` (cap 3) SEED lines, whole block <= 400 UTF-8 bytes."""
    limit = max(0, min(int(limit), SEED_MAX_PHRASES))
    if not limit or not phrases:
        return []
    maqam = ((out.get("style") or {}).get("maqam") or "").lower()
    lines: list[str] = []
    total = 0
    for rec in out.get("lines") or []:
        if len(lines) >= limit:
            break
        got = seed_for_line(rec, phrases, maqam)
        if not got:
            continue
        phrase, mode_any = got
        tag = " mode=any" if mode_any else ""
        source = str(phrase.get("source_id") or "corpus")
        bars = phrase.get("source_bars") or []
        bar_text = "-".join(str(b) for b in bars) if bars else "?"
        line = (f"SEED {phrase['id']} source={source} bars={bar_text} "
                f"{rec['role']} {int(phrase['beats'])}b{tag} {phrase['phrase']}")
        size = len(line.encode("utf-8")) + 1
        if total + size > SEED_MAX_BYTES:
            break
        lines.append(line)
        total += size
    return lines


def bar_syllable_ranges(line_id: str, count: int, bars: int,
                        reserve: int = 0) -> list[str]:
    """Split a line's syllables over its bars, middle-weighted.

    The last bar of a line carries the breath, so it should not also take the
    extra syllable when another bar can.  18 syllables over 4 bars becomes
    ``4/5/5/4``, not ``5/4/4/5``.  ``reserve`` moves syllables off that last
    bar into the earlier ones; zero is the 0.2.8 result.
    """
    bars = max(1, min(bars, count))
    base, rem = divmod(count, bars)
    sizes = [base] * bars
    if rem:
        # Fill extras from the middle outward, never the last bar unless it is
        # the only bar.  rem < bars, so the last bar is always avoidable.
        order = (list(range(bars - 1)) if bars > 1 else [0])
        center = (bars - 1) / 2
        order.sort(key=lambda i: (abs(i - center), i))
        for i in order[:rem]:
            sizes[i] += 1
    if reserve and bars > 1:
        give = min(int(reserve), max(0, sizes[-1] - 1))
        if give:
            sizes[-1] -= give
            order = list(range(bars - 1))
            center = (bars - 1) / 2
            order.sort(key=lambda i: (abs(i - center), i))
            for n in range(give):
                sizes[order[n % len(order)]] += 1
    out, start = [], 1
    for n in sizes:
        if n:
            out.append(f"@{line_id}:{start}-{start + n - 1}")
            start += n
    return out


def build_plan_sections(out: dict, plan: dict,
                        recompose: set[str] | None = None,
                        reserve: int = 0,
                        trade_bars: dict[str, int] | None = None) -> list[dict]:
    """Build Blueprint sections from a form_plan/1 document.

    The plan names the section order, bar budget, instrumental bars and any
    copy/tag structure.  Lyric lines come from the prompt's matching section;
    syllables are spread over the plan's vocal bars, not a fixed 4 per line.
    No bar carries a chord.
    """
    recompose = recompose or set()
    line_by_id = {r["id"]: r for r in out.get("lines") or []}
    density = out.setdefault("density", {"warnings": [], "errors": []})
    density.setdefault("errors", [])
    plan_line_bars = plan.get("line_bars") or {}
    out_line_bars: dict[str, int] = {}
    out["line_bars"] = out_line_bars
    out_answer_bars: dict[str, int] = {}
    source_sections = out.get("sections") or []
    by_name = {s["key"]: s for s in source_sections}
    built: dict[str, dict] = {}
    sections: list[dict] = []

    for pos, p in enumerate(plan.get("sections") or []):
        sid = str(p.get("id") or f"section_{pos + 1}")
        kind = p.get("kind") or normalize_kind(p.get("source") or sid)
        src = by_name.get(p.get("source") or "")
        if src is None:
            src = next((s for s in source_sections if s["kind"] == kind), None)
        recs = [line_by_id[x] for x in (src["lines"] if src else [])]

        total_bars = int(p.get("bars") or 0)
        before = max(0, int(p.get("instrumental_before") or 0))
        # `pickup` is an extra leading instrumental bar (an anacrusis
        # placeholder).  It is added to the instrumental lead-in.
        before += max(0, int(p.get("pickup") or 0))
        after = max(0, int(p.get("instrumental_after") or 0))
        plan_vocal = max(0, int(p.get("vocal_bars") or 0))
        raw_answers = p.get("answer_bars")
        answer_map: dict[str, int] = {}
        if isinstance(raw_answers, dict) and recs:
            known = {r["id"] for r in recs}
            for lid, count in raw_answers.items():
                if (lid in known and isinstance(count, int)
                        and not isinstance(count, bool) and count > 0):
                    answer_map[lid] = count
        answer_total = sum(answer_map.values())
        if total_bars <= 0:
            vocal_bars = plan_vocal or max(
                4, sum(r["est_bars"] for r in recs) + answer_total)
            total_bars = before + after + answer_total + vocal_bars
        else:
            vocal_bars = max(0, total_bars - before - after - answer_total)

        # Each line owns its plan `line_bars` budget, or its scan `est_bars`
        # for an older plan.  The exchange rate is bars, not syllable share.
        # A plan entry below the scan floor is an error; it does not shrink
        # the line.  Any surplus above the sum of budgets goes round-robin
        # and is recorded in `line_bars` before the skeleton is built.
        allocations: list[tuple[dict, int]] = []
        if recs:
            budgets: list[int] = []
            plan_short: dict[str, dict] = {}
            for rec in recs:
                lid = rec["id"]
                est = int(rec.get("est_bars") or 0)
                if est < 1 and rec.get("count"):
                    est = 1
                raw = plan_line_bars.get(lid)
                valid = isinstance(raw, int) and not isinstance(raw, bool)
                accepted = (trade_bars is not None
                            and lid in trade_bars
                            and valid and raw == trade_bars[lid])
                if valid and raw > 0:
                    if accepted:
                        budget = raw
                    else:
                        budget = max(raw, est) if est else raw
                        if est and raw < est:
                            plan_short[lid] = {
                                "line": lid,
                                "section": sid,
                                "syllables": int(rec.get("count") or 0),
                                "bars": int(raw),
                                "budget": int(est),
                            }
                    if (trade_bars is not None and lid in trade_bars
                            and not accepted):
                        row = {
                            "line": lid,
                            "section": sid,
                            "syllables": int(rec.get("count") or 0),
                            "bars": int(raw),
                            "budget": int(trade_bars[lid]),
                        }
                        plan_short[lid] = row
                else:
                    budget = est
                    if trade_bars is not None and lid in trade_bars:
                        plan_short[lid] = {
                            "line": lid,
                            "section": sid,
                            "syllables": int(rec.get("count") or 0),
                            "bars": int(budget),
                            "budget": int(trade_bars[lid]),
                        }
                if budget < 1 and rec.get("count"):
                    budget = 1
                budgets.append(budget)
            need = sum(budgets)
            if vocal_bars <= 0:
                counts = [0] * len(recs)
            elif vocal_bars >= need:
                counts = list(budgets)
                if counts:
                    extra = vocal_bars - need
                    for n in range(extra):
                        counts[n % len(counts)] += 1
            else:
                # A short section is a hard error; allocate a best-effort
                # skeleton for inspection without hiding the shortfall.
                counts = [0] * len(recs)
                remaining = vocal_bars
                for i in range(len(recs)):
                    if remaining <= 0:
                        break
                    give = min(1, budgets[i])
                    counts[i] = give
                    remaining -= give
                while remaining > 0:
                    progressed = False
                    for i in range(len(recs)):
                        if remaining <= 0:
                            break
                        if counts[i] < budgets[i]:
                            counts[i] += 1
                            remaining -= 1
                            progressed = True
                    if not progressed:
                        break
            allocations = list(zip(recs, counts))
            errors = dict(plan_short)
            for (rec, nbars), budget in zip(allocations, budgets):
                lid = rec["id"]
                out_line_bars[lid] = int(nbars)
                if nbars < budget:
                    errors[lid] = {
                        "line": lid,
                        "section": sid,
                        "syllables": int(rec.get("count") or 0),
                        "bars": int(nbars),
                        "budget": int(budget),
                    }
            for rec in recs:
                row = errors.get(rec["id"])
                if row is not None:
                    density["errors"].append(row)

        bars: list[dict] = []

        for _ in range(before):
            bars.append({})
        for rec, nbars in allocations:
            for rng in bar_syllable_ranges(rec["id"], rec["count"], nbars,
                                           reserve):
                bars.append({"syl": rng})
            answers = answer_map.get(rec["id"], 0)
            for _ in range(answers):
                bars.append({})
            if answers:
                out_answer_bars[rec["id"]] = answers
        while len(bars) < total_bars:
            bars.append({})
        # A plan may ask for one bar in a different meter (the reference has a
        # 1/4 bar inside a 2/4 bridge).
        for change in p.get("meter_changes") or []:
            at = int(change.get("bar") or 0) - 1
            if 0 <= at < len(bars) and change.get("meter"):
                bars[at]["meter"] = change["meter"]
        if p.get("metric_break"):
            at = int(p["metric_break"].get("bar") or 0) - 1
            if 0 <= at < len(bars) and p["metric_break"].get("meter"):
                bars[at]["meter"] = p["metric_break"]["meter"]

        entry = {"id": sid, "kind": kind, "bars": bars}
        if answer_map:
            entry["answer_bars"] = dict(answer_map)
        if p.get("cues"):
            entry["cues"] = p["cues"]
        if (p.get("copy_from") and sid not in recompose
                and not p.get("recompose") and not p.get("tag_from_bar")):
            # A plain copy_from is the form plan's way of saying "same music".
            # The compiled section follows its source bar for bar, so keep the
            # smaller same_as form.  A tag (tag_from_bar) needs real bars: its
            # tail wraps the source differently.
            copied_syl = [rng for rec, nbars in allocations
                          for rng in bar_syllable_ranges(
                              rec["id"], rec["count"], nbars, reserve)]
            same = {"id": sid, "kind": kind,
                    "same_as": str(p["copy_from"])}
            if copied_syl:
                same["syl"] = copied_syl
            sections.append(same)
            built[sid] = same
            continue
        if p.get("copy_from") and sid not in recompose and not p.get("recompose"):
            src_id = str(p["copy_from"])
            src_sec = built.get(src_id)
            if src_sec:
                src_len = len(src_sec["bars"])
                tag_from = int(p.get("tag_from_bar") or (total_bars + 1))
                for i in range(min(total_bars, len(bars))):
                    # Bars before the tag copy the source one-for-one; the tag
                    # wraps the source's bars so the model has a concrete
                    # starting point it can override.  The target section's
                    # own syl/meter win: a recomposed final chorus must be able
                    # to carry its own words, not the source's line references.
                    j = i if i < tag_from - 1 and i < src_len else i % src_len
                    source_bar = src_sec["bars"][j]
                    copied = {"from": src_id, "take": [j]}
                    if bars[i].get("meter"):
                        copied["meter"] = bars[i]["meter"]
                    if bars[i].get("syl") is not None:
                        copied["syl"] = bars[i]["syl"]
                    elif source_bar.get("syl") is not None:
                        copied["syl"] = source_bar["syl"]
                    bars[i] = copied
        sections.append(entry)
        built[sid] = entry
    if out_answer_bars:
        out["answer_bars"] = out_answer_bars
    return sections


def build_skeleton(out: dict, form_plan: dict,
                   recompose: set[str] | None = None,
                   cadence_reserve: int = 0,
                   targets: dict | None = None,
                   waivers: list | None = None,
                   trade_bars: dict[str, int] | None = None) -> dict:
    """Fill the mechanical parts: sections, bars and syl ranges.

    The form plan is required; the lyric headers no longer decide the form.
    No bar carries a chord.
    """
    style = out.get("style") or {}
    key = style.get("suggested_key") or "Dm"
    tempo_value = style.get("tempo_default") or style.get("tempo_hint")
    meta = {
        "key": key,
        "maqam": (style.get("maqam") or "").lower() or None,
        "meter": style.get("meter_default") or "2/4",
        "tempo": tempo_value if tempo_value is not None else PLACEHOLDER_TEMPO,
        "vocal_octave": 0,
        "targets": dict(targets or {}),
        "intake_targets": dict(targets or {}),
        "waivers": list(waivers or []),
        "intake_waivers": list(waivers or []),
    }
    if tempo_value is None or style.get("tempo_placeholder"):
        meta["tempo_placeholder"] = True
    if meta["maqam"] is None:
        meta.pop("maqam")

    sections = build_plan_sections(out, form_plan, recompose, cadence_reserve,
                                   trade_bars=trade_bars)
    return {"meta": meta, "motifs": {}, "sections": sections}


def style_from_params(params: dict) -> dict:
    """Build the style block from the brief's parameters block only."""
    tempo_value = params.get("tempo")
    if isinstance(tempo_value, str) and tempo_value.strip().isdigit():
        tempo_value = int(tempo_value.strip())
    maqam = params.get("maqam")
    return {
        "raw": "",
        "tags": [],
        "maqam": str(maqam).lower() if maqam else None,
        "mood": None,
        "tempo_hint": tempo_value,
        "vocal_tags": [],
        "instrument_tags": [],
        "mood_tags": [],
        "vocal_forward": False,
        "tempo_default": tempo_value,
        "meter_default": str(params.get("meter") or "2/4"),
        "suggested_key": str(params.get("key") or "Dm"),
        "tempo_placeholder": tempo_value is None,
    }


def read_lyrics(text: str, tempo: int) -> tuple[list[dict], list[dict]]:
    """Group lyric lines under their headers.  This is not a form decision."""
    lines = text.split("\n")
    first_header = None
    for i, line in enumerate(lines):
        if HEADER_RE.match(line):
            first_header = i
            break

    sections: list[dict] = []
    line_records: list[dict] = []
    current = None
    seen_slugs: dict[str, int] = {}

    def start_section(name: str, cues: str):
        nonlocal current
        base = slugify(name)
        seen_slugs[base] = seen_slugs.get(base, 0) + 1
        key = base if seen_slugs[base] == 1 else f"{base}_{seen_slugs[base]}"
        current = {
            "index": len(sections),
            "name": name.strip(),
            "key": key,
            "kind": normalize_kind(name),
            "_unknown_kind": known_kind(name) is None,
            "cues": (cues or "").strip(),
            "lines": [],
            "couplets": 0,
            "syllables": 0,
            "est_bars": 0,
            "instrumental_before": 0,
            "instrumental_after": 0,
        }
        sections.append(current)

    body = lines[first_header:] if first_header is not None else lines
    for raw_line in body:
        line = raw_line.strip()
        if not line:
            continue
        if STOP_RE.match(line):
            break
        hm = HEADER_RE.match(line)
        if hm:
            name = hm.group(1).strip()
            cues = (hm.group(2) or "").strip()
            # A zero-line section followed by an unknown header is a cue on
            # that section, not a new section.  Example:
            #   [Verse 3]
            #   [distorted guitar swell]
            #   ...lyrics...
            # The lyrics belong to verse_3; the swell is its arrangement cue.
            if (current is not None and not current["lines"]
                    and known_kind(name) is None):
                extra = name + (f" | {cues}" if cues else "")
                current["cues"] = "; ".join(
                    part for part in (current["cues"], extra) if part)
                continue
            start_section(name, cues)
            continue
        if current is None:
            start_section("Verse", "")
        # Ignore pure separators, but keep the lyric text itself.
        if re.fullmatch(r"[-—–_.…\s]+", line):
            continue
        # A trailing ellipsis is the transcriber's usual mark for the second
        # half of a bayt.  Capture it before stripping punctuation.
        ellipsis = bool(re.search(r"(?:\.{2,}|…)\s*$", line))
        text_line = re.sub(r"(?:\.{2,}|…)\s*$", "", line).strip()
        if not text_line:
            continue
        tokens, count, estimated = syllabify_line(text_line)
        idx = len(current["lines"]) + 1
        line_id = f"{current['key']}.L{idx}"
        rec = {
            "id": line_id,
            "section": current["key"],
            "section_name": current["name"],
            "index": idx,
            "text": text_line,
            "syllables": tokens,
            "count": count,
            "letters": arabic_letters(text_line),
            "estimated": estimated,
            "ellipsis": ellipsis,
            "role": None,
            "bayt": (idx + 1) // 2,
            "est_bars": est_bars_for(count, tempo),
        }
        current["lines"].append(line_id)
        current["syllables"] += count
        current["est_bars"] += rec["est_bars"]
        line_records.append(rec)

    # An unknown header with no lyric lines (e.g. [End], [Fin]) is not a
    # verse.  Last -> outro, otherwise interlude.  Sections with lyric lines
    # keep the verse default.
    for pos, sec in enumerate(sections):
        if sec.pop("_unknown_kind", False) and not sec["lines"]:
            sec["kind"] = "outro" if pos == len(sections) - 1 else "interlude"

    # A lyric section left with no lines is almost always an arrangement cue
    # that was written on its own line.  Name it; never let it pass silently.
    for sec in sections:
        if not sec["lines"] and sec["kind"] in (
                "verse", "chorus", "bridge", "pre-chorus"):
            sec["cues"] = "; ".join(
                part for part in (sec["cues"], "no lyric lines") if part)
    return sections, line_records


def assign_roles(sections: list[dict], line_records: list[dict],
                 tempo: int, wide_grid: bool) -> None:
    """Assign sadr/ajuz and the syllable-driven bar budget."""
    for sec in sections:
        sec["line_count"] = len(sec["lines"])
        sec["couplets"] = sec["line_count"] // 2
        # Prefer the ellipsis mark; if the section has none, alternate.  Either
        # way a bayt is a sadr followed by an ajuz, never two lines of the
        # same role.
        sec_records = [r for r in line_records if r["section"] == sec["key"]]
        has_ellipsis = any(r.get("ellipsis") for r in sec_records)
        for pos, rec in enumerate(sec_records):
            if has_ellipsis:
                rec["role"] = "ajuz" if rec.get("ellipsis") else "sadr"
            else:
                rec["role"] = "sadr" if pos % 2 == 0 else "ajuz"
            rec["bayt"] = pos // 2 + 1
        # The bar budget is a bayt decision, so a sadr and its ajuz match and
        # the bayt stays eight or ten bars.
        for start in range(0, len(sec_records), 2):
            pair = sec_records[start:start + 2]
            wide = (wide_grid
                    and sum(r["count"] for r in pair) >= 2 * WIDE_LINE_SYLLABLES)
            for rec in pair:
                rec["est_bars"] = est_bars_for(rec["count"], tempo,
                                               rec["role"], wide=wide)
        sec["est_bars"] = sum(r["est_bars"] for r in sec_records)
        if sec["kind"] in ("intro", "outro", "interlude"):
            empty_bars = {"interlude": 2, "silence": 1}.get(sec["kind"], 4)
            if sec["lines"]:
                # A short intro/outro still wants four bars; make up the
                # difference with instrumental bars so the section's budget
                # matches the bars the skeleton actually builds.
                deficit = max(0, 4 - sec["est_bars"])
                sec["instrumental_after"] += deficit
                sec["est_bars"] += deficit
            else:
                sec["est_bars"] = empty_bars
        if sec["kind"] in ("chorus", "verse") and sec["est_bars"] < 4:
            sec["est_bars"] = 4
        sec["bayts"] = sum(1 for r in sec_records if r["role"] == "ajuz")


def scan_mode(args) -> int:
    """Read-only word scan.  No form, skeleton, chords, seeds or targets."""
    path = args.scan
    if not os.path.exists(path):
        print(f"[bad_scan] missing {path}", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    brief = {}
    if args.brief:
        if not os.path.exists(args.brief):
            print(f"[bad_brief] missing {args.brief}", file=sys.stderr)
            return 2
        try:
            brief = load_json(args.brief)
        except Exception as exc:
            print(f"[bad_brief] bad brief {args.brief}: {exc}", file=sys.stderr)
            return 2
    params = brief.get("parameters") or {}
    style = style_from_params(params)
    tempo = int(style.get("tempo_default") or PLACEHOLDER_TEMPO)
    meter = style.get("meter_default") or "2/4"

    sections, line_records = read_lyrics(text, tempo)
    letters_total = sum(int(r.get("letters") or 0) for r in line_records)
    wide_grid = bool(window_status(letters_total) != "legacy")
    assign_roles(sections, line_records, tempo, wide_grid)

    bar_s = beats_per_bar(meter) * 60.0 / max(1, tempo)
    from prosody import (analyze_record, card_lines as prosody_card_lines,
                         load_vocab, summarize_lines)
    vocab = load_vocab()
    lines_out = []
    for rec in line_records:
        est = int(rec.get("est_bars") or 0)
        lo, hi = max(2, est - 1), est + 1
        row = {
            "id": rec["id"],
            "section": rec["section"],
            "section_name": rec["section_name"],
            "text": rec["text"],
            "role": rec["role"],
            "bayt": rec["bayt"],
            "syllables": rec["syllables"],
            "syllable_count": rec["count"],
            "letters": rec["letters"],
            "estimated": rec["estimated"],
            "est_bars": est,
            "bar_range": [lo, hi],
            "seconds": [round(lo * bar_s, 1), round(hi * bar_s, 1)],
        }
        row["prosody"] = analyze_record(rec, bars=est, meter=meter,
                                        vocab=vocab)
        lines_out.append(row)
    placeholder = bool(style.get("tempo_placeholder"))
    data = {
        "schema": "lyrics_scan/1",
        "bars_needed": sum(int(row["est_bars"]) for row in lines_out),
        "parameters": {
            "key": style.get("suggested_key"),
            "maqam": style.get("maqam"),
            "meter": meter,
            "tempo": tempo,
            "tempo_placeholder": placeholder,
            "seconds_note": (
                f"seconds are at the placeholder tempo {tempo}; the brief's "
                "tempo replaces it, and est_bars does not depend on tempo"
                if placeholder else
                f"seconds use the brief's tempo {tempo}; est_bars does not "
                "depend on tempo"),
        },
        "totals": {
            "lines": len(lines_out),
            "bayts": sum(1 for r in line_records if r["role"] == "ajuz"),
            "syllables": sum(r["count"] for r in line_records),
            "letters": letters_total,
            "estimated_lines": sum(1 for r in line_records if r["estimated"]),
        },
        "prosody": summarize_lines(lines_out),
        "lines": lines_out,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[scan] {len(lines_out)} lines -> {args.out}")
    for card_row in prosody_card_lines(lines_out):
        print(card_row)
    return 0


def _scan_like(line_records: list[dict]) -> dict:
    """The scan fields a trade check needs, built from the parsed lines."""
    return {
        "lines": [
            {"id": rec["id"], "est_bars": int(rec.get("est_bars") or 0),
             "syllables": int(rec.get("count") or 0)}
            for rec in line_records
        ],
        "totals": {"syllables": sum(int(r.get("count") or 0)
                                    for r in line_records)},
    }


def _check_trade(trade: dict, line_records: list[dict], meter: str):
    """Validate a shorter_line trade and return (line_bars, cost, bars)."""
    if not isinstance(trade, dict):
        raise ValueError("duration.trade must be an object")
    if not isinstance(trade.get("reason"), str) or not trade["reason"].strip():
        raise ValueError("duration.trade.reason is required")
    if trade.get("accepted_by") not in ("owner", "assumption"):
        raise ValueError(
            "duration.trade.accepted_by must be owner or assumption")
    checked = validate_shorter_trade(trade, _scan_like(line_records), meter)
    return checked["line_bars"], checked["beats_per_syllable"], checked["bars"]


def default_form_plan(sections: list[dict], line_records: list[dict],
                      brief: dict) -> tuple[dict, dict | None]:
    """Build form_plan/1 from lyric tags, scan floors and an accepted trade."""
    params = brief.get("parameters") or {}
    meter = str(params.get("meter") or "4/4")
    duration = brief.get("duration") if isinstance(
        brief.get("duration"), dict) else {}
    trade = duration.get("trade")
    trade_bars = None
    trade_info = None
    if isinstance(trade, dict) and trade.get("kind") == "shorter_line":
        bars, cost, total = _check_trade(trade, line_records, meter)
        trade_bars = bars
        trade_info = {"bars": total, "beats_per_syllable": cost,
                      "line_bars": bars}
    out_sections = []
    line_bars: dict[str, int] = {}
    for sec in sections:
        recs = [r for r in line_records if r["section"] == sec["key"]]
        before = max(0, int(sec.get("instrumental_before") or 0))
        after = max(0, int(sec.get("instrumental_after") or 0))
        entry = {
            "id": sec["key"],
            "name": sec["name"],
            "kind": sec["kind"],
            "source": sec["key"],
        }
        if recs:
            counts = {}
            for rec in recs:
                lid = rec["id"]
                floor = int(rec.get("est_bars") or 0) or 1
                counts[lid] = int(trade_bars.get(lid, floor)
                                  if trade_bars else floor)
            vocal = sum(counts.values())
            entry["bars"] = before + vocal + after
            entry["vocal_bars"] = vocal
            if before:
                entry["instrumental_before"] = before
            if after:
                entry["instrumental_after"] = after
            line_bars.update(counts)
        else:
            entry["bars"] = int(sec.get("est_bars") or before + after)
            if before:
                entry["instrumental_before"] = before
            if after:
                entry["instrumental_after"] = after
        out_sections.append(entry)
    plan = {"schema": "form_plan/1", "sections": out_sections,
            "line_bars": line_bars}
    return plan, trade_info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--in", dest="inp", default=None,
                    help="lyrics_working file, or - for stdin")
    ap.add_argument("--scan", default=None, metavar="LYRICS",
                    help="read-only word scan; writes lyrics_scan.json")
    ap.add_argument("--brief", default=None,
                    help="brief.json: the parameters block supplies key, "
                         "maqam, metre and tempo")
    ap.add_argument("-o", "--out", default="intake.json")
    ap.add_argument("--profile", default=None,
                    help="corpus_profile.json (reviewer only)")
    ap.add_argument("--target-profile", default=None,
                    help="target_profile.json (reviewer only)")
    ap.add_argument("--skeleton", default=None,
                    help="write the mechanical Blueprint skeleton here "
                         "(default: blueprint_skeleton.json beside -o)")
    ap.add_argument("--form-plan", default=None,
                    help="form_plan/1 JSON: section order, bar budgets, "
                         "instrumental bars and copy/tag structure "
                         "(required for a build)")
    ap.add_argument("--default-form", action="store_true",
                    help="build form_plan.json from lyric section tags and "
                         "the scan's est_bars (or an accepted shorter_line "
                         "trade); no shape.json needed")
    ap.add_argument("--recompose", action="append", default=[], metavar="SECTION_ID",
                    help="emit a normal (bars + syl) section instead of same_as "
                         "for this section id; repeat or comma-separate ids")
    ap.add_argument("--cadence-reserve", type=int, default=0, metavar="N",
                    help=argparse.SUPPRESS)
    ap.add_argument("--strict-density", action="store_true",
                    help="compatibility no-op: a short line is always an "
                         "error")
    ap.add_argument("--seeds", type=int, default=3,
                    help="reviewer only: print at most N optional phrase seeds "
                         "(default 3, 0=off, cap 3)")
    ap.add_argument("--phrase-bank", default=None,
                    help="phrase_bank.json (default: ../assets/phrase_bank.json)")
    ap.add_argument("--reviewer", action="store_true",
                    help="reviewer view: p50s, target form and seeds; the "
                         "composer does not need them")
    ap.add_argument("--line-plan-profile", default=None,
                    help="line_plan_profile.json (default: "
                         "../assets/line_plan_profile.json)")
    ap.add_argument("--line-plan", choices=("off", "plan", "legacy"),
                    default="off",
                    help="off (default): no line card; plan: optional "
                         "LINE PLAN card and line_plan JSON; legacy: alias "
                         "for off")
    ap.add_argument("--json", action="store_true", help="print full JSON to stdout")
    ap.add_argument("--pretty", action="store_true")
    args = ap.parse_args()

    if args.scan:
        return scan_mode(args)

    if not args.inp:
        ap.error("--in is required for a build")
    if not args.form_plan and not args.default_form:
        print("[no_form_plan] intake needs a form plan; the lyric headers do "
              "not decide the form", file=sys.stderr)
        return 1

    if args.inp == "-":
        text = sys.stdin.read()
    else:
        with open(args.inp, encoding="utf-8") as f:
            text = f.read()
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    if args.default_form and not args.form_plan:
        pre_brief = {}
        if args.brief:
            if not os.path.exists(args.brief):
                print(f"[bad_brief] missing {args.brief}", file=sys.stderr)
                return 2
            try:
                pre_brief = load_json(args.brief)
            except Exception as exc:
                print(f"[bad_brief] bad brief {args.brief}: {exc}",
                      file=sys.stderr)
                return 2
        pre_style = style_from_params(pre_brief.get("parameters") or {})
        pre_tempo = int(pre_style.get("tempo_default") or PLACEHOLDER_TEMPO)
        pre_sections, pre_lines = read_lyrics(text, pre_tempo)
        pre_letters = sum(int(r.get("letters") or 0) for r in pre_lines)
        assign_roles(pre_sections, pre_lines, pre_tempo,
                     bool(window_status(pre_letters) != "legacy"))
        try:
            plan_obj, trade_info = default_form_plan(
                pre_sections, pre_lines, pre_brief)
        except ValueError as exc:
            print(f"[default-form] {exc}", file=sys.stderr)
            return 2
        _pre_trade = (((pre_brief.get("duration") or {}).get("trade"))
                      if isinstance(pre_brief.get("duration"), dict) else None)
        if isinstance(_pre_trade, dict) and _pre_trade.get("kind") != "shorter_line":
            if not isinstance(_pre_trade.get("reason"), str) \
                    or not _pre_trade["reason"].strip():
                print("[default-form] duration.trade.reason is required",
                      file=sys.stderr)
                return 2
            if _pre_trade.get("accepted_by") not in ("owner", "assumption"):
                print("[default-form] duration.trade.accepted_by must be owner "
                      "or assumption", file=sys.stderr)
                return 2
        pre_duration = (pre_brief.get("duration")
                        if isinstance(pre_brief.get("duration"), dict) else {})
        ceiling = pre_duration.get("ceiling_seconds")
        pre_params = pre_brief.get("parameters") or {}
        tempo_value = pre_params.get("tempo")
        if (isinstance(ceiling, int) and not isinstance(ceiling, bool)
                and isinstance(tempo_value, int)
                and not isinstance(tempo_value, bool) and tempo_value > 0):
            total_bars = sum(int(sec.get("bars") or 0)
                             for sec in plan_obj["sections"])
            seconds = (total_bars * beats_per_bar(
                str(pre_params.get("meter") or "4/4")) * 60.0 / tempo_value)
            trade = pre_duration.get("trade")
            longer_ok = bool(str(pre_duration.get("allow_long") or "").strip())
            if isinstance(trade, dict) and trade.get("kind") == "longer_ceiling":
                longer_ok = True
            if seconds > ceiling + 1e-9 and not longer_ok:
                print(
                    f"[default-form] {total_bars} bars at {tempo_value} BPM "
                    f"= {int(round(seconds))} s, over the {ceiling} s ceiling. "
                    "Record one trade in duration.trade before writing a "
                    "fill: widen_tempo, longer_ceiling, or shorter_line with "
                    "line_bars and cost.", file=sys.stderr)
                return 2
        plan_dir = os.path.dirname(os.path.abspath(args.out))
        os.makedirs(plan_dir, exist_ok=True)
        plan_path = os.path.join(plan_dir, "form_plan.json")
        with open(plan_path, "w", encoding="utf-8") as f:
            json.dump(plan_obj, f, ensure_ascii=False, indent=2)
            f.write("\n")
        args.form_plan = plan_path
        print(f"[default-form] wrote {plan_path} "
              f"({len(plan_obj['sections'])} sections)")
        if trade_info is not None:
            print(f"[default-form] shorter_line trade accepted: "
                  f"{len(trade_info['line_bars'])} lines, cost "
                  f"{trade_info['beats_per_syllable']:g} beats per syllable")

    try:
        form_plan = load_json(args.form_plan)
    except Exception as exc:
        print(f"[bad_form_plan] bad form plan {args.form_plan}: {exc}",
              file=sys.stderr)
        return 2
    if form_plan.get("schema") not in (None, "form_plan/1"):
        print(f"[bad_form_plan] unsupported form plan schema: "
              f"{form_plan.get('schema')}", file=sys.stderr)
        return 2

    brief = {}
    if args.brief:
        if not os.path.exists(args.brief):
            print(f"[bad_brief] missing {args.brief}", file=sys.stderr)
            return 2
        try:
            brief = load_json(args.brief)
        except Exception as exc:
            print(f"[bad_brief] bad brief {args.brief}: {exc}", file=sys.stderr)
            return 2
    style = style_from_params(brief.get("parameters") or {})
    tempo = int(style.get("tempo_default") or PLACEHOLDER_TEMPO)

    recompose = {s.strip() for arg in args.recompose
                 for s in arg.split(",") if s.strip()}
    recompose |= {str(p.get("id")) for p in form_plan.get("sections") or []
                  if p.get("recompose") and p.get("id")}

    # The reviewer is the only reader of corpus p50s and target bands.
    profile = None
    target = None
    if args.reviewer:
        profile_path = args.profile or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "assets",
            "corpus_profile.json")
        if os.path.exists(profile_path):
            try:
                profile = load_json(profile_path)
            except Exception:
                profile = None
        target_path = args.target_profile or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "assets",
            "target_profile.json")
        if os.path.exists(target_path):
            try:
                target = load_json(target_path)
            except Exception:
                target = None

    sections, line_records = read_lyrics(text, tempo)
    letters_total = sum(int(r.get("letters") or 0) for r in line_records)
    # The syllable-driven five-bar grid follows the measured letter range.
    wide_grid = bool(window_status(letters_total) != "legacy")
    assign_roles(sections, line_records, tempo, wide_grid)

    # The score length is reported, not enforced: the form plan owns the form.
    meter_text = style.get("meter_default") or "2/4"
    bars_before = sum(_section_total_bars(s) for s in sections)
    win_status = window_status(letters_total)
    win = window(letters_total)
    budget = duration_budget(letters_total, tempo, meter_text)
    budget["reference_window"] = {
        "min_seconds": win["min_s"],
        "max_seconds": win["max_s"],
        "cap_seconds": win["cap_s"],
        "role": "informational_reference",
        "note": "lyric-derived reference only, not a ceiling",
    }
    if letters_total and win_status != "legacy":
        # The lyric window is an informational reference, not a gate: the
        # owner maximum in the brief's ceiling is the only hard clock ceiling.
        budget.update({
            "cap_seconds": win["cap_s"],
            "cap_minutes": round(win["cap_s"] / 60.0, 2),
            "cap_bars": bars_for_seconds(win["cap_s"], tempo, meter_text),
            "p95_seconds": win["raw_s"],
            "p95_bars": bars_for_seconds(win["raw_s"], tempo, meter_text),
        })
    fit = {"bars_before": bars_before, "cap_bars": budget["cap_bars"],
           "trimmed": 0}
    budget.update({"fit": "form_plan",
                   "tempo_auto": bool(style.get("tempo_placeholder"))})
    if win_status == "few":
        budget["notice"] = (
            "few data points for this letter count; the window is used "
            "but is less certain")
    elif win_status == "legacy":
        budget["notice"] = (
            "outside the 328-829 letter window; legacy 0.371 s/letter cap "
            "and tempo 74 are kept")
    budget.update({
        "skeleton_bars_before": fit["bars_before"],
        "skeleton_bars": sum(_section_total_bars(s) for s in sections),
        "trimmed": fit["trimmed"],
        "window_status": win_status,
        "window": win,
    })

    totals = {
        "lines": len(line_records),
        "bayts": sum(1 for r in line_records if r["role"] == "ajuz"),
        "syllables": sum(r["count"] for r in line_records),
        "letters": letters_total,
        "est_bars": sum(_section_total_bars(s) for s in sections),
        "sections": len(sections),
        "estimated_lines": sum(1 for r in line_records if r["estimated"]),
    }

    reference = {}
    if profile:
        p = profile["percentiles"]
        reference = {
            "tempo_p50": profile["tempos"]["percentiles"]["p50"],
            "bars_per_song_p50": p["bars_per_song"]["p50"],
            "vocal_span_p50": p["vocal_span"]["p50"],
            "onsets_per_beat_p50": p["onsets_per_beat"]["p50"],
            "rest_ratio_p50": p["rest_ratio"]["p50"],
            "chorus_lift_p50": p["chorus_lift_semitones"]["p50"],
            "section_lengths_p50": {
                k: v["p50"] for k, v in profile["sections"]["lengths"].items()
            },
            "top_forms": [f["form"] for f in profile["sections"]["forms"][:4]],
        }
    target_reference = {}
    if target:
        lengths = ((target.get("metrics") or {}).get("section_lengths") or {})
        if lengths.get("values"):
            target_reference = {
                "form": {k: v.get("median") for k, v in lengths["values"].items()},
                "status": lengths.get("status"),
                "n": lengths.get("n"),
                "source": target.get("source"),
            }

    line_plan = None
    prosody_summary = None
    plan_enabled = args.line_plan == "plan" or args.default_form
    if plan_enabled:
        from prosody import (analyze_record, load_vocab, summarize_lines)
        from line_plan import (build_plan, card_lines,
                               load_profile as load_line_plan)
        vocab = load_vocab()
        for rec in line_records:
            rec["prosody"] = analyze_record(
                rec, bars=int(rec.get("est_bars") or 1),
                meter=meter_text, vocab=vocab)
        line_plan = build_plan(line_records, meter_text,
                               load_line_plan(args.line_plan_profile))
        prosody_summary = summarize_lines(line_records)
    out = {
        "style": style,
        "sections": sections,
        "lines": line_records,
    }
    if line_plan is not None:
        out["line_plan"] = line_plan
    if prosody_summary is not None:
        out["prosody"] = prosody_summary
    out.update({
        "totals": totals,
        "duration": budget,
    })
    if args.reviewer:
        out["reference"] = reference
        out["target_reference"] = target_reference
    outliers = line_length_outliers(line_records)
    if outliers:
        out["outliers"] = outliers
    out["form_plan"] = form_plan

    skeleton_path = args.skeleton or os.path.join(
        os.path.dirname(os.path.abspath(args.out)), "blueprint_skeleton.json")
    if not 0 <= args.cadence_reserve <= 2:
        ap.error("--cadence-reserve must be 0, 1 or 2")
    brief_duration = (brief.get("duration")
                      if isinstance(brief.get("duration"), dict) else {})
    trade = brief_duration.get("trade")
    trade_bars = None
    trade_cost = None
    if isinstance(trade, dict) and trade.get("kind") == "shorter_line":
        try:
            trade_bars, trade_cost, _trade_total = _check_trade(
                trade, line_records, meter_text)
        except ValueError as exc:
            print(f"[trade] {exc}", file=sys.stderr)
            return 2
    skeleton = build_skeleton(out, form_plan, recompose=recompose,
                              cadence_reserve=args.cadence_reserve,
                              targets=brief.get("targets") or {},
                              waivers=brief.get("waivers") or [],
                              trade_bars=trade_bars)
    actual_bars = _skeleton_bar_count(skeleton)
    totals["est_bars"] = actual_bars
    budget["skeleton_bars"] = actual_bars
    budget["bars_delta"] = actual_bars - int(budget["cap_bars"])
    # The brief's ceiling is the hard maximum.  Measure the skeleton against it
    # now, so an over-budget form is named before a note is written.  Without a
    # brief there is no ceiling, and nothing is claimed.
    brief_duration = brief.get("duration") or {}
    ceiling = brief_duration.get("ceiling_seconds")
    if isinstance(ceiling, int) and not isinstance(ceiling, bool):
        skeleton_seconds = (actual_bars * beats_per_bar(meter_text)
                            * 60.0 / max(1, int(tempo)))
        over = round(max(0.0, skeleton_seconds - ceiling), 1)
        budget.update({
            "ceiling_seconds": ceiling,
            "max_seconds": ceiling,
            "ceiling_source": "owner_maximum",
            "skeleton_seconds": round(skeleton_seconds, 1),
            "over": over,
            "over_bars": (bars_for_seconds(over, tempo, meter_text)
                          if over else 0),
        })
        for key in ("min_seconds", "max_seconds"):
            if isinstance(brief_duration.get(key), int):
                budget[key] = brief_duration[key]
        reason = brief_duration.get("allow_long")
        if isinstance(reason, str) and reason.strip():
            budget["allow_long"] = reason.strip()
    else:
        budget.update({"over": None, "over_bars": None})
    density = out.setdefault("density", {"warnings": [], "errors": []})
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write("\n")
    with open(skeleton_path, "w", encoding="utf-8") as f:
        # The skeleton is machine-read; compact JSON keeps the agent's context
        # small while staying valid and easy to diff by section.
        json.dump(skeleton, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")

    has_errors = bool(density.get("errors"))
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2 if args.pretty else None))
        return 1 if has_errors else 0

    print(f"STYLE maqam={style.get('maqam')} mood={style.get('mood')!r} tempo={tempo}")
    print("CORPUS source=4-5/5-star Arabic pop (670 songs; 599 deduped; "
          "596 with vocal); reuse allowed; seed phrases are optional")
    print(f"SECTIONS {totals['sections']}  LINES {totals['lines']}  "
          f"BAYTS {totals['bayts']}  SYLLABLES {totals['syllables']}  "
          f"EST_BARS {totals['est_bars']}")
    print(f"DURATION letters={budget['letters']}  "
          f"cap={budget['cap_seconds']:.0f} s "
          f"({budget['cap_minutes']:.1f} min)  "
          f"p95={budget['p95_seconds']:.0f} s  "
          f"bars={budget['skeleton_bars']} "
          f"(cap {budget['cap_bars']}, was "
          f"{budget['skeleton_bars_before']})  [form plan]")
    if budget.get("notice"):
        print(f"NOTICE {budget['notice']}")
    if win_status != "legacy":
        print(f"WINDOW {win['min_s']}-{win['max_s']} s "
              f"(reference only, not a ceiling; cap {win['cap_s']} s, "
              f"p95 raw {win['raw_s']} s)")
    if budget.get("ceiling_seconds") is not None:
        tail = "fits"
        if budget.get("over"):
            tail = (f"+{budget['over']:.0f} s; trim about "
                    f"{budget['over_bars']} non-vocal bars or widen the "
                    "tempo range")
        print(f"CEILING {budget['ceiling_seconds']} s; skeleton "
              f"{budget['skeleton_seconds']:.0f} s ({tail})")
    print(f"SKELETON {skeleton_path}  (fill voc/ins; syl is an optional override)")
    if trade_bars is not None and trade_cost is not None:
        print(f"TRADE shorter_line: {len(trade_bars)} lines, cost "
              f"{trade_cost:g} beats per syllable")
    for row in (density.get("warnings") or []) + (density.get("errors") or []):
        print(f"[density] {row['line']}: {row['syllables']} syllables in "
              f"{row['bars']} bar(s); budget is {row['budget']} bars")
    if density.get("errors"):
        print(f"[density] {len(density['errors'])} line(s) below budget; fix "
              "the form plan so every line gets its bars", file=sys.stderr)
    line_bars_out = out.get("line_bars") or {}
    display_records = [
        dict(rec, est_bars=int(line_bars_out.get(rec["id"],
                                                 rec.get("est_bars") or 0)))
        for rec in line_records
    ]
    if line_plan is not None:
        for line in card_lines(line_plan, display_records, sections):
            print(line)
    else:
        for sec in sections:
            total_bars = _section_total_bars(sec)
            pad = total_bars - int(sec["est_bars"])
            pad_text = f" (+{pad} inst)" if pad else ""
            print(f"\n[{sec['name']}] key={sec['key']} kind={sec['kind']} "
                  f"lines={sec['line_count']} bayts={sec['bayts']} syl={sec['syllables']} "
                  f"bars~{total_bars}{pad_text}")
            if sec["cues"]:
                print(f"  cues: {sec['cues']}")
            for lid in sec["lines"]:
                r = next(x for x in line_records if x["id"] == lid)
                est = " estimated" if r["estimated"] else ""
                bars = int(line_bars_out.get(r["id"], r.get("est_bars") or 0))
                print(f"  {r['id']:18s} {r['role']:4s} bayt {r['bayt']} "
                      f"{r['count']:3d} syl  {bars} bars{est}  {r['text'][:60]}")
    for item in outliers:
        print(f"INFO outlier {item['id']} {item['count']} syl vs median "
              f"{item['median']:g}")

    same_as = {str(s.get("id")) for s in skeleton.get("sections") or []
               if s.get("same_as")}
    seen_text: dict[str, dict] = {}
    hints: list[str] = []
    for rec in line_records:
        key = normalized_lyric_text(rec.get("text") or "")
        if not key:
            continue
        first = seen_text.get(key)
        if first is None:
            seen_text[key] = rec
        elif first["section"] != rec["section"] and rec["section"] not in same_as:
            hints.append(f"REUSE HINT {rec['id']} repeats {first['id']}")
    for line in hints[:6]:
        print(line)

    if args.reviewer:
        if reference:
            flat = [f"{k}={v}" for k, v in reference.items()
                    if not isinstance(v, (dict, list))]
            print("REFERENCE " + " ".join(flat))
            if reference.get("top_forms"):
                print("REFERENCE forms=" + " | ".join(reference["top_forms"]))
        if target and target_reference.get("form"):
            form = " ".join(f"{k} {v}" for k, v in target_reference["form"].items())
            print(f"\n  target form (n={target_reference.get('n')}, "
                  f"{target_reference.get('status')}): {form}")
            print("  reviewer context only; the shape owns the form")
        if args.seeds > 0:
            bank_path = args.phrase_bank or os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "..", "assets",
                "phrase_bank.json")
            bank = load_phrase_bank(bank_path)
            if bank:
                for line in build_seed_block(out, bank.get("phrases") or [],
                                             args.seeds):
                    print(line)
    return 1 if density.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
