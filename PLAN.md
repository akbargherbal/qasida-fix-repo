# Fix Plan — `09_song.abc` + `lyrics.txt`

## 1. Goal and hard constraints

Fix the faulty two-voice ABC score for the qasida while preserving the user's text.

- Meter and unit: `M:2/4`, `L:1/16`, tempo `Q:1/4=85` (preserve the original frame).
- Length: at most 300 s. At 85 BPM in 2/4, one bar is `2 × 60 / 85 = 1.4118 s`; 208 bars = **293.6 s** (6.4 s margin). Budget: **208 bars**.
- Voices: `Vocal` and `Ins`; every section must have the same bar count in both voices.
- Lyrics: Arabic text unchanged; one vocal note onset per sung syllable; the three pronoun-hā lengthenings in verse 4 are accepted as normal classical singing.
- Tags: bracketed English tags in `lyrics.txt` are **low-priority Suno hints**, not score instructions. They may inform style choices; they do not override the poem or the score rules.
- `tagged.txt` must have one tag per score section, in order: 8 original lyric blocks + 3 neutral `[Interlude ... | instrumental]` tags.

## 2. Diagnosis of the old score

`check_score.py old.abc` returns structural `OK` (208 bars, 293.6 s), but that hides the real problems:

- vocal sections contain `Z` bars in the middle of verses and choruses (dropped words);
- vocal note counts do not match the sung syllables;
- many vocal sections are a single repeated contour with only the key label changing;
- odd durations (`odd=18/20/34/36/44`) make the declamation restless;
- the instrument repeats the same bars (`max_repeat=10` in verses 2–4) or is silent for long stretches;
- chorus 2 is essentially chorus 1 again, not a higher climax;
- the score never settles on a clear final tonic.

## 3. Musical plan

### Form and time budget

| # | Section | Bars | Units (16ths) | Key | Role |
|---|---|---:|---:|---|---|
| 1 | `intro` | 9 | 72 | Bb Ajam | restrained voice over clean-guitar arpeggios + 1-bar answer |
| 2 | `verse_1` | 9 | 72 | Bb Ajam | clear statement of the accusation; sparse guitar |
| 3 | `interlude_1` | 3 | 24 | D Hijaz | guitar modulation to the battle colour |
| 4 | `chorus_1` | 18 | 144 | Bb Ajam | first refrain; full chords, replies after each bayt |
| 5 | `verse_2` | 45 | 360 | D Hijaz | five 9-bar bayts: 4 + 4 + 1 guitar reply |
| 6 | `verse_3` | 44 | 352 | G Nahawand | three 9-bar bayts + 8-bar bayt 4 + 9-bar bayt 5 |
| 7 | `interlude_2` | 2 | 16 | Bb Ajam | guitar bridge back to Ajam |
| 8 | `chorus_2` | 18 | 144 | Bb Ajam | higher refrain, new final line, C5 peak |
| 9 | `verse_4` | 45 | 360 | G Nahawand | elegy; five 9-bar bayts, sparse and grave |
| 10 | `interlude_3` | 2 | 16 | Bb Ajam | clean-guitar return |
| 11 | `outro` | 13 | 104 | Bb Ajam | last two lines + 4-bar guitar tail on Bb |
| | **Total** | **208** | **1664** | | **293.6 s** |

Duration uses the meter-independent formula `seconds_per_bar = (M in whole notes / Q beat unit in whole notes) × 60 / BPM`; for `M:2/4` with `Q:1/4=85` that is `2 × 60 / 85 = 1.4118 s` per bar.

### Maqam choices

- **Bb Ajam** (`K:Bb`): declaration, refrain, and final repose.
- **D Hijaz** (`K:D phr ^F`): verse 2's martial boasting; the augmented second gives the guitar riff its edge.
- **G Nahawand** (`K:Gm`): verse 3's tenderness turning to resolve, then verse 4's elegy.
- No quarter tones.

### Prosody and line setting

- Base values: long syllable `4`, short syllable `2`; only the final syllable of a line is lengthened.
- Every line is a whole number of bars: 32 units (4 bars) unless stated.
- Standard bayt = 4-bar line 1 + 4-bar line 2 + 1-bar instrumental reply = 9 bars.
- Verse 2, bayt 2: the two hemistichs are counted as one connected bayt (94 syllables for the section, not 95): the hamzat al-wasl of `الْبِيضَ` is elided after `يَقُدُّ`. That hemistich is set with 8 notes, not 9.
- In verse 3, repeated patterns get different pitch openings (lamis / mahasin lines) so the score is not a literal copy loop.

### Melody and instrument

- Each section has a short motif that returns and varies; choruses use a clear rising–falling arch; verse 4 is lower and more stepwise.
- Chorus 2 starts higher than chorus 1 (`F`/`A`/`B`/`C5` instead of `D`/`F`/`G`/`A`/`Bb`), peaks on `C5`, and has a different final line resolving `C5 → Bb4`.
- Instrument voice:
  - one sustained chord or broken-chord gesture at phrase starts;
  - silence under most sung bars;
  - a one-bar melodic reply in each full rest bar, derived from the bayt ending;
  - full arpeggiated/riff bars in the three interludes, and chords on final cadences.
- No odd durations (`odd=0`).

## 4. Implementation steps

1. Keep `lyrics/lyrics.txt` and `source/old.abc` untouched.
2. Generate `score/new.abc` with `tools/build_score.py`:
   - section data with exact pitch lists and prosodic patterns;
   - `auto()` builds durations and asserts one pitch per syllable;
   - `make_bars()` splits into 8-unit bars and writes ties for notes crossing barlines;
   - `FILLS` maps 1-based bar numbers to instrumental replies;
   - renderer writes `[K:...]` at the first line of both voices in every section.
3. Generate `lyrics/tagged.txt` with the original 8 user tags preserved and 3 neutral instrumental tags added.
4. Write `styles/suno_style.txt` as a separate low-priority suggestion.
5. Validate:
   - `python scripts/check_score.py score/new.abc --old source/old.abc --lyrics lyrics/tagged.txt --max-seconds 300`
   - `abc2midi score/new.abc -o /tmp/new.mid`
   - save output to `reports/validation.txt`.
6. Commit the result; document the listening caveat.

## 5. Definition of done

- `check_score.py` exits 0 with `OK`.
- 208 bars, 293.6 s, both voices equal in every section.
- Every vocal section's note count equals its connected-bayt syllable count; generator confirms line-level counts.
- `abc2midi` renders without warnings/errors.
- `tagged.txt` has 11 tags in section order and unchanged Arabic text.
- `README.md` states what changed, what was kept, and that the melody was not auditioned.
