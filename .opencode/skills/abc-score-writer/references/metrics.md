# Metrics: one definition, one number, one source

This page is the single source of truth for every number the inspector can
print. Other documents link here instead of repeating a band. If a number here
and a number in the JSON disagree, the JSON wins and the source repository's
test suite fails; change both in the same commit.

The inspector keeps every measurement in the JSON and under `--verbose`. The
default card prints only the hard-gate result, the lyric `DURATION` result and
the measured vocal range. A measurement never becomes a repair order.

Two files supply the numbers:

- `assets/target_profile.json` — reference bands measured on the owner's four
  SheetSage2 LoRA transcriptions (`n = 4`, provisional) and on the 177 liked
  SheetSage2 scores where noted. These are references, not targets. The
  inspector loads this file only when `--target-profile` is passed with
  `--reviewer`; the default run measures the score without printing a profile
  comparison.
- `assets/craft_thresholds.json` — the structural thresholds used by the
  advisory craft checks (line/bayt shape, breath, long notes, variety).
- `assets/benchmark_profile.json` — the audit's HARD-row defaults (duration
  margin and maqam fit). It is loaded by `audit_score.py`; it is not a gate or
  a target list.

Every reference comes from one transcriber (SheetSage2), so the distributions
may be narrower than actual practice. `assets/corpus_profile.json` is context
only: it is printed with `--verbose` under `BAND (info)` with `--reviewer` and
never appears among things to fix.

The **Band** column below is machine-checked against the **Source** column.
Read `min`/`max` as the inclusive range; `value` as the exact threshold.

## Native stop bar (0.2.22)

The compiler writes `song.abc` in the YuE2 native layout and appends a final
full-bar rest (`Z|`) to both voices when the last bar is not already a rest.
That bar is a **technical stop signal**, not music.

The inspector trims one trailing full-bar rest in both voices before measuring:
it is excluded from `bars`, `rest_ratio`, `rest_ratio_sung`, `bars_with_vocal`,
`bars_with_ins`, `vocal_active_ratio`, `ins_active_ratio`, section lengths and
the craft checks. The JSON records it as `native.stop_bar_trimmed`. The
compiler report records `native.stop_bars`, `native.file_bars` and
`native.file_seconds`; `bars` and `predicted_seconds` stay the musical values.
The file may therefore be one bar longer than the measured score.

## Duration: one hard ceiling and an informational window

The owner maximum is the one hard clock ceiling. `song_budget.py
--max-seconds N` (default 300 s) stores it once in `budget.json` as
`ceiling_seconds` and `max_seconds`; the brief copies the same numbers and
`paper.py check-brief` compares with `budget.json` and refuses a higher number.
`compile_abc.py` fails `duration_over` when the finished file is longer than
the brief ceiling; the inspector reads the same number. The lyric-derived
natural window (`reference_window` in `budget.json` and intake) is stamped
`informational_reference` and is never a second ceiling or a warning band.

The tempo table fits against the hard ceiling. The way past a conflict is a
recorded trade: widen the tempo range, accept an explicitly longer ceiling
with a reason, or accept an explicitly shorter line (`shorter_line`) with its
per-line `line_bars` and beats-per-syllable cost. Never cut a line silently
below its scan floor. The song may be shorter; the maximum is not a target.

The lyric window's arithmetic (p95 fit rounded to ten seconds; max five seconds
under it) remains documentation of the reference calculation only:

| Metric | What it measures | Formula | Band | Source | Note |
|---|---|---|---|---|---|
| `quantile` | Fit used for the window cap. | p95 of the letter/duration fit | value 0.95 | target_profile.duration_window.quantile | Definition only. |
| `cap_round_s` | Rounding step for the cap. | seconds | value 10 | target_profile.duration_window.cap_round_s | Definition only. |
| `max_margin_s` | Distance from cap to max. | seconds | value 5 | target_profile.duration_window.max_margin_s | Definition only. |
| `min_floor_frac` | Distance from cap to min. | fraction of cap | value 0.20 | target_profile.duration_window.min_floor_frac | Definition only. |
| `letters_min` | Lower edge of the full-confidence window. | Arabic `Lo` letters | value 400 | target_profile.duration_window.letters_min | Definition only. |
| `letters_max` | Upper edge of the full-confidence window. | Arabic `Lo` letters | value 800 | target_profile.duration_window.letters_max | Definition only. |
| `notice_letters_min` | Lower edge of the thin-data window. | Arabic `Lo` letters | value 328 | target_profile.duration_window.notice_letters_min | The window applies with a notice. |
| `notice_letters_max` | Upper edge of the thin-data window. | Arabic `Lo` letters | value 829 | target_profile.duration_window.notice_letters_max | The window applies with a notice. |

## Line card (optional)

`--line-plan plan` prints a `LINE PLAN` card and writes `line_plan` into
`intake.json`. `sketch_melody.py` shows the inner-breath opportunities by
default on its melody card: word boundary, bar box and beats that fit. It is
advice, not a hidden default: the `melody/2` path does not insert its inner
breaths or endings, and the model writes explicit `r:<beats>` rests in its
rhythm cells; `compile_abc.py` reports which planned rests are present or
missing. The legacy `--legacy-lines` override still applies the plan.
`--breath` is legacy for `--legacy-lines` only. Its defaults are measured on
the four favourites, not validated targets: starts with a rest 18–23%, inner
rest 21–40%, ends with a rest 11–20%; at line level, ends in rest or hold 41%,
repeat 0.38, leap 0.09. It never enters `ok`, `--strict` or the fix-me list.
The default intake does not build or print the full card.

## Compact report (delivery)

`validate_and_inspect.py` writes `report.json` (or `--compact-out PATH`) with
the skill version, source sha256, mechanical `ok`/`errors`, duration and tempo,
bar count, line and syllable totals beside the scan, the real `word_table`,
the five craft rows as `pass`/`below`, declared style targets as observation
rows (no default target or `below` verdict on the four behavior keys),
`style_audit`/`style_audit_summary` (each style row beside measured behavior
values, with a `kept_non_notatable` note when a kept word cannot be represented;
report only), the
scan's `prosody` summary, `leap_report`, `observations`, `behavior`
(repeat/step/leap shares, notes per beat, median note length, rests, bar
rhythms, under-vocal share, verse/chorus medians and density), and the
`call_response_breakdown` (full-bar rest answers and in-bar gap answers
separately), a `review` block and `review_questions`, waivers/notes and the
package slots. The full `song.report.json` and `craft.json` remain for verbose
and full review. A `below` row is a report and never a gate.

### Review block (report only)

`review` carries mirror numbers for the composer, and `review_questions`
turns them into plain questions (nothing changes `ok`, `--strict` or
packaging):

| Field | What it measures |
|---|---|
| `ceiling_use_pct` | `actual_seconds / ceiling_seconds` from the duration block; a question appears below 85%. |
| `melodic.within_line` | repeat, step (`1-2 st`), leap (`>2 st`) and big-leap (`>=5 st`) counts inside each lyric line; lines are separate, unlike the whole-song `behavior` shares. |
| `melodic.step_walk_lines` | lines with at least five notes, at least four moves, zero repeated notes, zero leaps of five semitones or more. |
| `instrument` | active instrument bars, distinct bar strings, most repeated count/share, longest consecutive active run. |
| `air` | full-bar gaps between consecutive sung line boxes: median, maximum and median in seconds (using the tempo and meter). |
| `final` | last sung line id, bars/seconds, bars after it, the global vocal peak bar/midi and whether that peak is in the last line. |
| `review_questions` | plain questions for ceiling use, line-gap air, returning-line similarity below `0.35`, step-walk lines, instrument repetition at `40%` or more, a vocal peak outside the last line, and dropped style rows (compact report only). |

`audit_score.py` also appends a short `REVIEW (questions, not gates)` list
(ceiling use, chorus lift above `7 st`, instrument-only bar share below `15%`,
and answering every gap) to text output and `review_questions` to `--json`;
its HARD rows and exit code do not change.

### Leap report and observation rows (report only)

`validate_and_inspect.py` and the compiler report measure vocal intervals
without changing `ok`/`--strict`:

| Field | What it measures |
|---|---|
| `largest_leap_semitones` | largest vocal move above a whole step, 0 when stepwise |
| `leaps_ge_8_count` | vocal moves of 8 semitones or more |
| `suspected_octave_count` | leaps whose pitch classes match `b7<->1` (10 st) or `b2- -> 1` (11 st), likely missing or extra octave markers |
| `locations[]` | `line`, `bar`, `from`, `to`, `interval`, `direction`, `cross_line`, `suspected_marker`; computed across the whole line and line changes |

The compact report also carries observation rows, all report-only: inner rest
beats/share, full-bar vocal rest count, distinct bar rhythms, repeated
lyric-line pitch-pair similarity, second-voice cells used, distinct interlude
blocks and under-vocal share, plus a compact `behavior` object with the same
tone and breath measures. The audit prints HARD rows and an `OBSERVATIONS (not
targets)` block; it prints no pass certificate and no reference-band score.
Craft `below`, style observations, leaps, rests, full-bar answers and
in-bar gap answers are observations: they never change `ok`, `--strict`,
`verify` or packaging.

## Prosody card (report only)

`intake_lyrics.py --scan` writes a `prosody` block per line and a top-level
`prosody` summary. A line carries `tokens`, `weights` (H/L), `meter` or null,
`scans`, `feet` with 1-based syllable boundaries and any licence `cut`,
`foot_cuts`, `irregular` positions, `fallback: "free"` or null, `flagged`, and
rhythm settings `A`/`B`/`C`. Each setting lists `heavy` and `light` beat
values, per-bar `durations` that fill the bar exactly, and matching corpus
shape counts when available. The summary holds `meter_guess`, `meters` counts,
`scanned`, `free`, `flagged_lines`, `irregular_lines`, `free_lines` and
`section_variation` (`varied` and each section's suggested setting). The line
plan carries the same fields and prints them on the `LINE PLAN` card. Unknown
metres, irregular lines and free fallback are flags for the composer and
owner, never gates.

## Per-line read-back accounting

These four fields are a mirror for the reviewer, not a gate and not a target.
`compile_abc.py` writes them on each `line_map` row from the line's own bars;
`read_back.json` carries the list under `stop.measured.line_accounting` and
`read_back.md` prints the table.

| Metric | What it measures | Formula | Band | Source | Note |
|---|---|---|---|---|---|
| `syllables` | Sung syllable groups in the line's bars. | count of group-first vocal notes | — | derived | Per line; mirror only. |
| `sung_beats` | Beats the vocal line actually sings. | sum of vocal note durations in the line's bars | — | derived | Per line; rests are excluded. |
| `box_beats` | Beats the line's box provides. | sum of beats of the line's own bars | — | derived | Per line; from the skeleton's line bars. |
| `leftover_beats` | Beats left after the sung notes, including rests inside and after the line. | `box_beats - sung_beats` | — | derived | Per line; a mirror, never called a breath and never a gate. |

## Reference bands

These numbers are measurements on the cited sample, not goals. The inspector
keeps them in `target_compare`, `band_flags` and the craft/variety objects; the
default card shows none of them.

| Metric | What it measures | Formula | Band | Source | Note |
|---|---|---|---|---|---|
| `seconds_per_lyric_line` | Pace of the words: how long the singer takes per lyric line. | sung span seconds ÷ lyric lines | min 6.52 / max 8.57 | target_profile.bands.seconds_per_lyric_line | n=4 SheetSage2 takes; verbose/JSON only. |
| `syllables_per_second` | How fast syllables pass in the sung span. | syllables ÷ sung span seconds | min 1.51 / max 2.51 | target_profile.bands.syllables_per_second | n=4 SheetSage2 takes; verbose/JSON only. |
| `vocal_span` | Distance between the lowest and highest sung pitch. | highest MIDI − lowest MIDI | max 24 | target_profile.bands.vocal_span_max | n=4; the liked 177 median is also 24. Verbose/JSON only; no order. |
| `ins_active` | Share of all bars where the instrument sounds. | bars with an Ins note ÷ all bars | max 0.50 | target_profile.bands.ins_active_max | n=4 SheetSage2 takes; verbose/JSON only. |
| `ins_under_vocal` | Share of **sung** bars where the instrument also plays. | bars with both vocal and Ins ÷ bars with vocal | — | derived observation | Report-only; no default maximum or band. |
| `full_bar_answer_ratio` | Share of full-bar vocal rests answered by the instrument. | answered full-bar rests ÷ full-bar vocal rests | — | derived observation | Null when there are no full-bar rests; reported separately from in-bar gaps. |
| `in_bar_gap_answer_ratio` | Share of in-bar vocal rest spans with an instrument onset inside. | answered gap spans ÷ gap spans | — | derived observation | Null when there are no gap spans; never hidden by full-bar answers. |
| `chord_distinct` | Size of the chord vocabulary. | distinct chord symbols | min 4.5 | target_profile.bands.chord_distinct_min | n=4 SheetSage2 takes; verbose/JSON only. |
| `leap_ratio` | Share of vocal moves larger than a whole step. | leaps ÷ vocal moves | max 0.21 | target_profile.bands.leap_ratio_max | n=4 SheetSage2 takes; verbose/JSON only. |
| `step_ratio` | Share of vocal moves of a whole step or less. | steps ÷ vocal moves | max 0.69 | target_profile.bands.step_ratio_max | n=22 rated fixtures; verbose/JSON only. |
| `repeat_ratio` | Share of vocal moves that repeat the pitch. | repeats ÷ vocal moves | min 0.25 | target_profile.bands.repeat_ratio_min | n=4 SheetSage2 takes; verbose/JSON only. |
| `rest_ratio` | Share of all beats in the Vocal voice that are rest, including whole-bar rests in instrumental-only bars. | vocal rest beats ÷ all beats in the Vocal voice | min 0.23 | target_profile.bands.rest_ratio_min | n=4 SheetSage2 takes; verbose/JSON only. |
| `rest_ratio_sung` | Share of beats that are rest in bars that carry at least one vocal note. | rest beats in sung bars ÷ beats in sung bars | — | derived | Information only; no band and no target. |
| `onsets_per_beat` | How busy the vocal line is. | vocal notes ÷ vocal beats | max 2.17 | target_profile.bands.onsets_per_beat_max | n=4 SheetSage2 takes; verbose/JSON only. |
| `long_note_share` | Share of vocal notes held for at least one second. | notes ≥ 1 s ÷ vocal notes | max 0.10 | target_profile.bands.long_note_share_max | n=4 SheetSage2 takes; verbose/JSON only. |
| `rhythm_variety` | How many different bar rhythms the song uses. | distinct `(type, duration)` bar patterns ÷ sung bars | min 0.28 | target_profile.bands.rhythm_variety_min | n=4 SheetSage2 takes; verbose/JSON only. |
| `seconds_per_syllable` | How much time each sung syllable gets. | total seconds ÷ lyric syllables | — | derived | Above the natural 0.371 s/letter pace, the words are being held. |
| `syllables_per_sung_bar` | How dense the vocal line is. | lyric syllables ÷ bars that carry a vocal note | — | derived | A report; the corpus vocabulary is optional material, never a target. |
| `ceiling_seconds` | The owner maximum, the one hard clock ceiling. | `song_budget.py --max-seconds` copied to the brief | — | derived | The lyric `reference_window` is informational only. |
| `bars_needed` | Bars the lyric's form needs. | sum of `lyrics_scan.json` line `est_bars` | — | derived | The tempo table holds these bars while it moves the tempo. |
| `beats_per_syllable` | Room a syllable has at a tempo. | bars × beats per bar ÷ scan syllables | — | derived | The honest melisma room; higher means more space. |
| `recommended_tempo` | The slowest tempo in the range that fits the ceiling at `bars_needed`. | first fitting `tempo_table` row | — | derived | The clock is paid by tempo, never by cutting bars; null means widen the range with a recorded reason. |
| `chosen_tempo_fits` | Whether the brief's tempo fits the ceiling at `bars_needed`. | `bars_needed × beats/bar × 60 ÷ tempo ≤ ceiling` | — | derived | False exits 2; the brief must change tempo or record a widened range. |
| `tempo_table` | Every tempo in the requested range at `bars_needed` with its cost. | bars, seconds, fit, syllables/bar, beats/syllable, recommended | — | derived | The slowest fitting tempo is marked recommended; it never changes the words or the ceiling. |

## Structural thresholds

These thresholds are **owner/judge reference mirrors**, not composer writing
goals. The default composer card prints plain measured counts and words without
the threshold numbers; the JSON report keeps the detailed rows for the owner
and judge. Do not re-edit notes to raise a measured row.

| Threshold | What it measures | Formula | Band | Source | Note |
|---|---|---|---|---|---|
| `long_note_seconds` | Duration that counts as a long note. | seconds (`dur_beats × 60 / tempo`) | value 1.0 | craft_thresholds.thresholds.long_note_seconds | Definition only. |
| `long_note_share` | Same as the reference row, used by the craft check. | long notes ÷ vocal notes | value 0.10 | craft_thresholds.thresholds.long_note_share_max | Verbose/JSON only; no order. |
| `long_note_share_max_melismatic` | Ceiling selected by `meta.hold_band: melismatic`; ships equal to the default. | notes ≥ 1 s share | value 0.10 | craft_thresholds.thresholds.long_note_share_max_melismatic | Verbose/JSON only; no order. |
| `line_bars_allowed` | Allowed bars per hemistich. | bars | values 2, 4, 5 | craft_thresholds.thresholds.line_bars_allowed | Use the skeleton's `syl` ranges; a form plan may set another budget. |
| `bayt_bars` | Bars in one bayt (two hemistichs). | sadr bars + ajuz bars | values 8, 10 | craft_thresholds.thresholds.bayt_bars | 4+4 or 5+5, decided per bayt by syllable count; a form plan may set another budget. |
| `breath_rest_min` | Shortest rest that counts as a breath. | beats | value 0.5 | craft_thresholds.thresholds.breath_rest_min | A rest you write of at least this length counts as a breath. |
| `very_short_note_seconds` | Note length below which a note is counted (info only). | `dur_beats × 60 / tempo` | value 0.15 | craft_thresholds.thresholds.very_short_note_seconds | No flag and no gate; the count is printed only under `--verbose`. |
| `phrase_break_beats` | Rest that separates two phrases. | beats | value 1.5 | craft_thresholds.thresholds.phrase_break_beats | Definition only; it scales with the bar in 2/4. |
| `min_phrase_notes` | Notes needed to call a phrase a phrase. | notes | value 2 | craft_thresholds.thresholds.min_phrase_notes | Definition only. |
| `verse_register_range_min` | Fallback range for a verse with no target profile. | semitones | value 12 | craft_thresholds.thresholds.verse_register_range_min | Verbose/JSON only; no order. |
| `rhythm_variety` | Same as the reference row, used by the variety check. | distinct bar rhythms ÷ sung bars | value 0.28 | craft_thresholds.thresholds.rhythm_variety_min | Verbose/JSON only; no order. |
| `contour_overlap` | How alike two lines' melodic contours are; used by the variety check. | mean Jaccard overlap | value 0.80 | craft_thresholds.thresholds.contour_overlap_max | Verbose/JSON only; no order. Low confidence (n=1 sectioned file). |
| `phrasing` | Full-bar vocal rests a sung section needs. | rests per sung section | value 1 | craft_thresholds.thresholds.phrasing | Report only: `pass` / `below`; never blocks delivery. |
| `tessitura_chorus` | Height move a chorus must carry. | chorus mean − verse mean, semitones | value 3.0 | craft_thresholds.thresholds.tessitura_chorus | Report only: `pass` / `below`; never blocks delivery. |
| `tessitura_outer` | Height move the first and last sections may carry instead. | last mean − first mean, semitones, either direction | value 2.0 | craft_thresholds.thresholds.tessitura_outer | Report only: `pass` / `below`; never blocks delivery. |
| `variation_bars` | Distinct bar patterns a score needs. | distinct (type, duration) patterns ÷ sung bars | value 0.28 | craft_thresholds.thresholds.variation_bars | Report only: `pass` / `below`; never blocks delivery. |
| `variation_cadences` | Distinct cadence types a score needs. | distinct (end degree, end rhythm) pairs | value 3 | craft_thresholds.thresholds.variation_cadences | Report only: `pass` / `below`; never blocks delivery. |
| `counterpoint_pitches` | Pitches that make an instrument phrase. | distinct pitches in one run | value 3 | craft_thresholds.thresholds.counterpoint_pitches | Report only: `pass` / `below`; never blocks delivery. |
| `climax_margin` | How far the peak must stand above the next bar. | semitones | value 2.0 | craft_thresholds.thresholds.climax_margin | Report only: `pass` / `below`; never blocks delivery. |

## `rhythm_variety` is pitch-blind

The pattern is the sequence of event types and durations in a sung bar:
`(note, 0.5), (note, 0.5), (note, 1.0)`. Pitches are deliberately excluded.
The ratio is distinct patterns ÷ sung bars. A copied chorus counts once, so a
verbatim repeat neither raises nor lowers it. With fixed group counts the
ceiling is **not** about 0.2: varying how each bar is split raises the ratio,
and a run of copied bar templates lowers it. This is a pitch-blind craft
observation: it reports the distinct-pattern share and whether one cell
returns with a changed tail or pitch. It is a report, not a delivery gate;
0.28 is a craft threshold, never a pass/fail gate. Reuse is wanted in that one
return and bounded everywhere else. A return is counted per cell, and a cell
is two sung bars.

The plan's hook check is separate. It compares the last two vocal bars of each
hook statement by rhythm only; a pitch-only change fails its full-review check.
The craft variation observation accepts a changed tail or a different pitch
sequence.

## Mechanical gates and context

Mechanical gates are listed once in `references/gates.md`. The owner maximum
carried in the brief as `ceiling_seconds` is the one hard clock gate via
`compile_abc.py`'s `duration_over`; the lyric reference window is never a
second ceiling.

Craft tests, style observations, `TARGET edited`, target edits and waivers are
reports. They never change `ok` or `--strict` and never block a package. A
`below` row stays in the JSON and card with its measured number and detail.
A declared trait may be listed in `meta.flag_exceptions` with a reason; the
JSON prints `ACCEPTED` instead of asking again. That never hides a hard error
and never changes a measured number.

The technical card (default and `--verbose`) shows the section table and shape
evidence. The reviewer card (`--reviewer`) adds corpus bands, p50s and the
target comparison.
