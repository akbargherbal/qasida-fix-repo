# Reusable Fix Playbook — Arabic Qasida ABC Repair

Use this when given another faulty, repetitive, or incomplete ABC score plus different Arabic lyrics.

## 0. Ground rules

- The Arabic lyrics are the source of truth. The English bracketed tags in `lyrics.txt` are low-priority Suno hints, not score instructions. Preserve them in `tagged.txt` where they exist; do not let them override prosody or form.
- The old score is evidence, not a model to copy. Keep its frame (`M`, `L`, `Q`, voice names) and any genuine motif worth preserving; replace material that causes the diagnosed defects.
- Never edit `lyrics.txt` or `old.abc`. Work from copies in the new repo.
- If no separate Suno style is given, write one low-priority suggestion after the score, not before it.

## 1. Ingest

Create a repo with:

```
lyrics/lyrics.txt       # original text, untouched
source/old.abc          # faulty score, untouched
tools/                  # check_score.py, syllables.py, build_score.py
score/new.abc
lyrics/tagged.txt
styles/suno_style.txt   # optional suggestion
reports/validation.txt
```

## 2. Analyze the poem before touching notes

1. Identify the meter/bahr and read the poem for purpose and emotional turns.
2. Count syllables **by connected bayt**, matching `check_score.py --lyrics`: lines are joined until `...` or `…`, then cleaned and counted.
3. Run `syllables.py` on each line as a first draft, but do not sum line counts blindly. Cross-line hamzat al-wasl can reduce the bayt total by one (for example a line ending in a vowel followed by `الْ...`). Record the bayt totals and mark every elided syllable.
4. Check the warnings: pronoun-hā lengthening, ألف «أنا», unvocalized letters. If vocalization is too ambiguous to determine weight/meaning, ask the user; do not add diacritics yourself.
5. Note whether `[Intro]` and `[Outro]` blocks actually contain Arabic lines. Any Arabic line in the file is sung text and must be counted unless the user explicitly says to drop it.

## 3. Diagnose the old score

Run:

```bash
python tools/check_score.py source/old.abc
python tools/syllables.py lyrics/lyrics.txt
```

Record, by section and bar where possible:

- missing/empty vocal bars, dropped words, wrong note counts;
- odd durations (`odd`), copied bars (`max_repeat`), sudden long holds;
- repetitive melody, missing climax, weak or identical second chorus;
- wrong or monotonous maqam colour;
- instrument loops, crowding, or near-silence;
- wrong bar counts, mismatched voice lengths, unsupported syntax, over-length.

A structural `OK` on the old score is not proof of quality; it only means the bars parse.

## 4. Budget time and form before composing

Use the meter-correct duration formula:

```
seconds_per_bar = beats_per_bar × 60 / BPM
max_bars = floor(max_seconds × BPM / (beats_per_bar × 60))
```

For 2/4 at 85 BPM: 1.4118 s/bar; 300 s allows 212 bars; plan for a margin (for example 208 bars = 293.6 s).

Allocate bars per section before writing a melody. Suggested default:

- Intro: 8–10 bars; include its text if present.
- Short opening verse: 9–10 bars.
- Interlude: 2–4 bars, used for a key/colour change.
- Chorus: about 18 bars, with replies after each bayt.
- Long verse bayts: 9 bars each = 4-bar line + 4-bar line + 1-bar instrument reply, unless the syllable density requires another split.
- Outro: 12–14 bars including a 3–4 bar instrumental tail on the tonic.

## 5. Choose maqamat and roles

- Ajam (`K:Bb`): pride, clarity, refrain, repose.
- Nahawand (`K:Gm`): seriousness, lyric tenderness, elegy.
- Hijaz (`K:D phr ^F`): tension, battle, fire.
- Kurd (`K:Dphr`): lament; do not use quarter tones unless asked.
- For a long qasida, use at least two colours and return to the opening colour for the final refrain/outro. Put `[K:...]` at the start of both voices in each section and make every section's two voices agree.
- Voice ranges: keep the melody in a comfortable middle register; make chorus 2 higher than chorus 1 by a third or fourth and give it a new final phrase.

## 6. Set the words

- With `L:1/16`: long syllable = `4`, short = `2`; lengthen only the final syllable of a line (or a deliberate cadence note). Avoid odd values (`3`, `5`, ...) as a default.
- Set **one vocal note onset per syllable** unless a melisma is intentional and `--allow-melisma` is used.
- Make each hemistich a multiple of 8 units when possible (usually 32 units = 4 bars). Put the extra 8-unit bar after a bayt as a full vocal rest for an instrument reply.
- If a line is too dense for its base units, do not drop syllables: add a bar or adjust the structural split.
- When a repeated pattern appears in different words, change the opening leap/contour so the section does not become a literal copy loop.
- If a tie crosses a barline, write `-` and repeat the pitch in the next bar; `check_score.py` merges tied notes before counting.

## 7. Write the instrument voice

- One sustained chord/pad or a broken-chord gesture at phrase starts; do not crowd the sung syllables.
- In full vocal-rest bars, write a one-bar reply derived from the sung phrase.
- Interludes are complete instrument statements: 2–3 bars outlining the new maqam, the last bar landing on its tonic/dominant.
- Final bar of a vocal section: tonic chord under or after the last vocal note.
- Use chord tokens like `[Bdf]8` (`Bb4 D5 F5`) and `[D^Fa]8` (`D4 F#4 A4`); verify each bar still totals 8 units.
- Avoid identical copied bars beyond cadence chords; `max_repeat` counts exact bar strings.

## 8. Implement with a generator

Do not hand-write hundreds of bars. Write `tools/build_score.py` with:

1. `auto(pitches, pattern, total)` — derives durations from the pattern, lengthens the final syllable, asserts `len(pitches) == len(pattern)`.
2. `make_bars(events)` — accumulates 8-unit bars, splits rests/notes at boundaries, ties notes over barlines, asserts no partial final bar.
3. Section table — label, key, vocal events (or `None` for instrumental sections), explicit instrument bars for instrumental sections.
4. `FILLS` map — 1-based bar index → instrument bar for vocal sections.
5. Renderer — asserts vocal and instrument bars have equal length; writes `[K:...]` first in both voices; emits `% label` before each section.
6. Generator assertions: each line's note count against its pattern; each section's expected vocal note count against the connected-bayt total.

## 9. Validate

```bash
python tools/check_score.py score/new.abc \
  --old source/old.abc \
  --lyrics lyrics/tagged.txt \
  --max-seconds 300
abc2midi score/new.abc -o /tmp/new.mid
python tools/syllables.py lyrics/lyrics.txt
```

Also verify:

- every section starts with `% label`;
- `tagged.txt` has exactly one `[...]` per score section, in order; instrumental blocks have no Arabic text;
- Arabic text in `tagged.txt` matches `lyrics.txt` exactly;
- all vocal note counts equal connected-bayt syllable counts, per bayt as well as per section;
- both voices have equal bar counts in every section;
- total duration is within the limit with margin;
- `odd=0`; repeated bars are not accidental loops;
- `abc2midi` prints no warnings/errors;
- review as singer (breath, range, word stress) and listener if audio is available. If you cannot listen, say so explicitly.

## 10. Delivery

- `score/new.abc`
- `lyrics/tagged.txt`
- `styles/suno_style.txt`
- `reports/validation.txt`
- `README.md` with: what changed and why, what was kept, validation result, and the listening caveat.

## Reusable plan template for the next song

```markdown
# Fix Plan — <song>

## Constraints
- M: <meter>, L: <unit>, Q: <tempo>, max seconds: <N>
- bars limit = floor(max_seconds * BPM / (beats_per_bar * 60)); target bars = <B> (margin <M> s)
- Arabic lines in Intro/Outro: <which are sung>
- bayt syllable totals: <section: counts>; elisions: <where>

## Old-score diagnosis
- dropped/empty vocal bars: <...>
- wrong syllable counts: <...>
- odd durations / loops: <...>
- weak form/maqam/instrument: <...>
- keep: <motifs/frame>

## Plan
| Section | Bars | Key | Vocal notes | Instrument role |
|---|---:|---|---:|---|
| intro | | | | |
| verse_1 | | | | |
| interlude_1 | | | | |
| chorus_1 | | | | |
| verse_N | | | | |
| chorus_2 | | | | |
| outro | | | | |

## Rules for this song
- one note per syllable; patterns: <...>; special elisions: <...>
- chorus 2 lift: <how high / what changes>
- instrument replies: <where>
- tag policy: preserve original user tags; add neutral interlude tags only

## Checks
- [ ] check_score.py ... --lyrics ... --max-seconds ... = OK
- [ ] abc2midi no warnings
- [ ] per-bayt counts and bar totals verified
- [ ] listening caveat stated
```
