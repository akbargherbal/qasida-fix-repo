# Paper

Four artifacts carry the composer's thinking in **full review**. Each has a
JSON source that the tools read and a Markdown page that the owner reads.
`scripts/paper.py` owns the format; agents never hand-format a page.

The default delivery loop writes none of these pages. It uses `brief.json`,
`form_plan.json`, `intake.json`, `melody.json`, `fill.json` and the compact
`report.json`; see `references/package.md`. Set `"mode": "full_review"` in
`brief.json` or pass `--full-review` to `package_out.py` to require the paper
slots and run `paper.py check`. The plan is a record of intent in that review;
plan agreement is a consistency check, not a claim that the plan predicted the notes.

| Artifact | Source | Page | Written by |
|---|---|---|---|
| Brief | `brief.json` | `brief.md` | interpreter |
| Shape | `shape.json` | `shape.md` | composer |
| Record | `record.json` | `record.md` | composer |
| Read-back | `read_back.json` | `read_back.md` | composer |

## Commands

```bash
paper.py init <song-dir>

# The song folder is the working directory, or pass --song-dir.
paper.py add brief "text" [--role spine|exclusion|example] [--checkable "..."]
paper.py add shape --section "Warning" --id warning --bars 8 --kind intro \
    --vocal_bars 8 --instrumental_before 0 --instrumental_after 0 \
    --job "state the warning"
paper.py add shape --relation "the return answers the opening"
paper.py add shape --anchor opening --bar 1
paper.py add shape --anchor peak --bar 57
paper.py add shape --anchor return --bar 121 --change tail
paper.py add record --bar 96 --what "tail changed, head kept" \
    --serves R4 --alternative "copy the chorus"
paper.py add readback --question stop --text "voice stops at bar 48" --bar 48

paper.py check-brief <song-dir> [--require-parameters] [--require-duration]
                          [--allow-long REASON]
paper.py render-brief <song-dir>
paper.py set-param <song-dir> key=Dm maqam=kurd meter=2/4 tempo=80
paper.py scan-lyrics <song-dir>

paper.py render <song-dir>
paper.py check <song-dir>
paper.py form-plan <song-dir>
```

`paper.py add` works on the current folder by default. `--song-dir DIR` points
it at a song folder elsewhere. `init`, `check-brief`, `render-brief`,
`set-param`, `render`, `check`, `scan-lyrics` and `form-plan` take the folder
as a positional argument. `render-brief` writes only `brief.md`; `render`
writes all four pages.

## The brief

```json
{"schema": "brief/1",
 "spine": "a warrior cannot cry for his horse, so the song cries for him",
 "parameters": {"key": "Dm", "maqam": "hijaz", "meter": "2/4", "tempo": 72},
 "duration": {"min_seconds": 210, "max_seconds": 270,
              "ceiling_seconds": 300, "natural_seconds": 240,
              "bar_budget": 90},
 "assumed": ["maqam"],
 "assumptions": [
   {"field": "maqam", "value": "hijaz",
    "why": "the style names Maqam Hijaz"}],
 "lines": [
   {"id": "B1", "role": "spine", "text": "..."},
   {"id": "B2", "role": "example", "text": "...", "checkable": "..."}],
 "style_terms": [
   {"term": "melismatic", "status": "kept", "target": "melisma",
    "why": "the long vowels open into turns"},
   {"terms": ["massive choir", "symphonic metal"], "status": "adapted",
    "target": "call_response",
    "why": "two voices cannot carry a choir; the answer line does"},
   {"term": "operatic intro", "status": "dropped",
    "why": "the poem opens on a wound, not a stage",
    "replaced_by": "a bare oud bar"}],
 "targets": {},
 "waivers": [
   {"kind": "test", "name": "tessitura", "why": "a qasida stays low"}],
 "style_decisions": [
   {"kept": "...", "dropped": "...", "why": "..."}]}
```

`spine` is one sentence: the thing the negotiation cannot spend. Everything
else in the style is currency. `style_terms` is the machine ledger; each row
has a `status` of `kept`, `adapted`, `scheduled` or `dropped`. A row names one
`term` or a `terms` list when several words share the same fate; the group is
marked together, not one row each.

- `kept` names a behavior key. A number in `targets` is optional: the four
  behavior keys (`melisma`, `chorus_lift`, `call_response`,
  `ins_under_vocal`) are observation-only since 0.3.17, so a supplied number is
  measured and reported as an observation, never a pass/below verdict or a
  default. Example: `melismatic` is kept as `melisma`; the craft card and the
  score's actual motion are what the judge reads.
- `adapted` carries a `why`; it may also name a target. Example: `massive
  choir` becomes a two-voice answer line. Without a target, the reason must say
  what is delivered instead, because the score cannot measure the original
  word: `massive choir` becomes "the two-voice answer line carries the choir".
- `scheduled` names a `where` section and a `why`, and may name a target. It is
  a real commitment only when the named section makes the sound; a quality
  word applied to the whole song is `kept` or `adapted`, not `scheduled`.
  Example: `symphonic metal` is scheduled in `verse_2`.
- `dropped` carries a `why` and a `replaced_by`. Example: `operatic intro` is
  dropped for a bare oud bar.

A target key is from `references/style_targets.md`, its value is in range, and
its direction is fixed in the code table. `waivers` is an optional full-review
note naming one craft test or one declared target; it is never needed to
package because craft rows and targets are reports. A test waiver has
`kind: test` and one of the five test names. A target waiver has `kind:
target`, a target key declared in `targets`, and a reason. A target waiver
cannot name a target that a `kept` row already claims; change that row to
`adapted` first. `style_decisions` keeps its old meaning: the owner-facing note
about a real choice. The ledger is complete without it.

The parameters block is a field, not a numbered line. Its keys are exactly
`key`, `maqam`, `meter` and `tempo`; the metre key is `meter`, never `metre`.
B1 is the spine. The tool numbers each added line B1, B2, ... and never
renumbers.

`duration` is the interpreter's time block for the finished song, in seconds.
It is optional so an older brief still loads, but a live run writes it. The
numbers come from `scripts/song_budget.py --max-seconds <owner max>`: the owner
maximum is the one hard `ceiling_seconds`, copied to `max_seconds`; the
lyric-derived natural window is an informational reference, never a second
ceiling. `min_seconds` and `max_seconds` are written only when the owner gave a
length; do not invent them. `natural_seconds` is the lyric at the measured
pace, and `bar_budget` is the bars at the brief's tempo and meter.
`budget.json` always carries the scan's `bars_needed`, `recommended_tempo`,
`chosen_tempo_fits` and the `tempo_table`: one row per tempo with bars,
seconds, fit, syllables per bar, beats per syllable and whether it is the
recommended row. The table always holds `bars_needed`; there is no planned-bar
option. The table chooses nothing; the interpreter writes the chosen tempo and
its reason in `assumptions`.

If the chosen tempo does not fit, `song_budget.py` still writes `budget.json`,
prints all tempo rows and one `TRADE` card, and exits 2. The card gives all
three choices with numbers: widen the tempo range (naming the slowest fitting
tempo), accept a longer ceiling in seconds and minutes, or cut line bars to a
stated bars-per-line count with its beats-per-syllable cost. The interpreter
may choose `widen_tempo` and record the old range, new range, chosen tempo and
reason in `assumptions`; or record a `duration.trade`. In an interactive run
the owner chooses from the card. In an unattended run the chosen trade records
`accepted_by: "assumption"`. A line is never cut silently: `shorter_line`
requires exact `line_bars` and `cost.beats_per_syllable`. The composer builds
to the accepted line bars and cannot change the tempo to make the arithmetic
fit. A song under `min_seconds` is fine; a song over `ceiling_seconds` is not
accepted without a recorded `longer_ceiling` trade.

In an unattended run every parameter is present. `assumed` names the values the
interpreter chose; `assumptions` gives the field, the matching value and the
reason. `check-brief --require-parameters` makes all four mandatory.
`--require-duration` makes the duration block mandatory for a live run.

`check-brief` rules:

- `schema` is `brief/1`; `parameters` is an object with no unknown keys and no
  `metre`;
- `key` and `maqam` are non-empty strings; `meter` is `N/D`; `tempo` is an
  integer from 20 to 300;
- `duration`, when present, has optional `min_seconds` and `max_seconds`; when
  written they are integers from 30 to 1800 and `min_seconds` is smaller than
  `max_seconds`. Omit both when the owner gave no length; adding invented
  bounds fails range checks;
- `ceiling_seconds` is required and is an integer from 30 to 1800;
  `natural_seconds`, when present, is an integer from 1 to 1800; `bar_budget`,
  when present, is a positive integer; `min_seconds < max_seconds <=
  ceiling_seconds` when present;
- when `budget.json` exists, `ceiling_seconds` must match its
  `ceiling_seconds` and `max_seconds` must not exceed it; a higher number is
  refused by name;
- every `style_terms` row needs a `where` or `why`; when `style.txt` (or the
  style part of `input.txt`) has text, `style_terms` is non-empty and every
  comma-separated style phrase is named by a ledger row after normalisation;
  `scheduled` `where` names an existing `form_plan.json` section id (or the
  brief's form map before the form is applied); anchored line ids in `lines`
  or `spine` exist in `lyrics_scan.json`;
- every field in `assumed` has a matching `assumptions` entry with the same
  value and a reason, including `meter` when assumed;
- `duration.trade` has `kind` (`widen_tempo`, `longer_ceiling` or
  `shorter_line`), a non-empty `reason`, and `accepted_by` (`owner` or
  `assumption`), with `old` and `new` describing the change. A `shorter_line`
  trade also requires `line_bars` (a map from scanned line id to a bar count at
  or below its scan floor) and `cost.beats_per_syllable` (a positive number);
- `check-brief` recomputes fit from `lyrics_scan.json`: the scan's `bars_needed`
  (or the bars left by a `shorter_line` trade's `line_bars`), the brief's meter,
  tempo and `ceiling_seconds`. It does not depend on `budget.json` existing; a
  missing budget never skips the fit. A non-fitting tempo is rejected unless a
  `longer_ceiling` trade accepts the longer song, and the message names the
  failing bars, seconds, ceiling and the trade record. On success it prints
  `ok` with the chosen trade and its cost;
- `lines` is non-empty; ids are `B1..Bn` in order; roles are `spine`,
  `exclusion` or `example`; text is non-empty; at least one line is a spine;
- `style_decisions`, when present, is a list of objects with non-empty
  `kept`, `dropped` and `why`;
- `spine` is one non-empty sentence. `check-brief --require-style` makes it and
  a non-empty `style_terms` ledger mandatory for a live run;
- `style_terms` rows follow the status rules above; a term cannot disappear,
  and a `kept` target must have its number in `targets`;
- `targets` keys come from `references/style_targets.md`, values are numbers in
  range, and the direction is in `scripts/style_targets.py`;
- `waivers` optionally names one craft test (`phrasing`, `tessitura`,
  `variation`, `counterpoint` or `climax`) with `kind: test`, or one declared
  target with `kind: target`; both need a non-empty reason. A target waiver
  needs a target key that is in `targets`. No waiver is needed to package;
- `assumed` is a list of parameter names; `assumptions` covers every assumed
  field with the same value and a reason.

`render-brief` marks an assumed parameter on its line:
`- **Maqam:** kurd (assumed: the style names Kurdish)`. A duration renders as
`- **Duration:** 3:30-4:30 (210-270 s)`, with the ceiling and the natural pace
on the line below. A recorded override renders as `- **Length override:** ...`;
a recorded trade renders as `- **Length trade:** ...` with its cost.

## The shape

```json
{"schema": "shape/1", "spine": "...",
 "sections": [
    {"id": "s1", "name": "Warning", "bars": 8,
     "vocal_bars": 8, "instrumental_before": 0, "instrumental_after": 0,
     "kind": "intro",
     "copy_from": null, "tag_from_bar": null, "meter_changes": []}],
 "relations": [{"id": "R1", "text": "..."}],
 "anchors": {"opening": {"bar": 1}, "peak": {"bar": 57},
              "return": {"bar": 121, "change": "tail"}},
 "cut": ["..."]}
```

Sections are the table. Relations are numbered R1, R2, ... by the tool. The
three anchors are a separate field: opening, peak and return. The return carries
its named change.

A section id is also the form-plan `source`, so it should match the lyric
section it takes its words from. `vocal_bars` plus the two instrumental counts
is the voice split. `meter_changes` is a list of `{"bar": 5, "meter": "1/4"}`
objects. The form plan never carries density or intensity.

## The record

```json
{"schema": "record/1", "entries": [
  {"bar": 96, "what": "tail changed, head kept",
   "serves": "R4", "alternative": "copy the chorus"}]}
```

The record is a trace, not a quota. There is no count. Sort by bar on the page.
`serves` is `-`, a B# or an R#. `-` means nobody specified that bar, and the
check accepts it.

## The read-back

```json
{"schema": "read_back/1", "answers": [
  {"question": "stop", "text": "voice stops at bar 48", "bar": 48},
  {"question": "height", "text": "median rises five semitones", "bar": 49},
  {"question": "return", "text": "chorus returns with a new tail", "bar": 97},
  {"question": "second_line", "text": "ins answers the voice at bar 64",
   "bar": 64},
  {"question": "peak", "text": "barest bar; only voice and oud", "bar": 57}]}
```

The five questions are fixed: `stop`, `height`, `return`, `second_line`,
`peak`. A `null` bar is an admission: the shape asked for something the score
did not deliver. The text must still name what happened. `check` accepts an
admission and rejects an empty answer.

A live run writes the read-back from the score instead:

```bash
python3 scripts/paper.py measure-readback <song-dir> --craft craft.json
```

Each answer then carries a `measured` block and a generated `text`, plus one
top-level `"measured": true`. The `stop` answer's `measured` block carries
`line_accounting`, one row per line with `syllables`, `sung_beats` (the line's
vocal note durations), `box_beats` (the beats of the line's own bars) and
`leftover_beats` (`box_beats - sung_beats`, including rests inside the line
and after it). `read_back.md` prints these as a per-line table under the
answers. The four fields are a mirror for the reviewer, never a gate or a
target. The stop sentence reports the first full-bar rest and points to the
table; it does not call a leftover a breath, and the phrasing craft report is
unchanged. An old unmeasured read-back still renders without the table.

```json
{"schema": "read_back/1", "measured": true, "answers": [
  {"question": "height",
   "measured": {"means": {"verse_1": 65, "verse_2": 67.1}, "chorus_lift": 6.0},
   "text": "verse_2 +2.1 st against verse_1; chorus +6.0 st above the verse mean"}]}
```

`paper.py check --craft craft.json` recomputes the numbers from the craft file
and fails when a `measured` block was edited. An `explain` is allowed only when
that question's test failed; a pass with an excuse fails the check. The old
`add readback` route remains for a song with no report.

## The form plan

`paper.py scan-lyrics` measures the words and writes `lyrics_scan.json`. It
reads `lyrics_working.txt` once that file exists, otherwise `lyrics.txt`.

`paper.py form-plan` is a dry run by default. It reads the shape's order,
bars, kinds, voice split, metre changes and copy/tag fields, re-scans the words
first, and prints the proposed changes plus the total bars and seconds. Neither
`form_plan.json` nor `shape.json` is written without `--apply`; the scan it
refreshes is measured, not a choice. The scan is always fresh, so a missing or
stale file cannot under-budget the plan.

Matching starts from the member's `source`, then `id`. A display name or `kind`
matches only when it points to one scan section, so two choruses named "Chorus"
keep separate budgets.

Each scan line's `est_bars` is its floor. `form_plan.json` carries `line_bars`,
a map from line id to bar count (`{"verse_1.L1": 5, ...}`). Without a trade, a
section whose `vocal_bars` is below the sum of its lines' scan budgets grows by
the exact deficit, adds the same delta to `bars`, and the correction is mirrored
into `shape.json` on `--apply`. A section with more vocal bars than the sum of
its lines' budgets distributes the extra bars across its lines in order and
records every result in `line_bars`. No line is budgeted below its scan floor
without a recorded trade. It warns when a section owns words but budgets zero
vocal bars, and when a vocal section matches no scan section.

A matching `duration.trade.kind == "shorter_line"` is the one way to write
lines below their scan floors. `form-plan` validates the trade against the
scan, writes the trade's exact `line_bars` into `form_plan.line_bars`, sets each
matched section's `vocal_bars` and `bars` to that total, mirrors the changes
into `shape.json` on `--apply`, and prints the trade's cost in beats per
syllable. A malformed trade, a line not in the scan, a bar count above the
floor, or missing `line_bars`/cost fails with exit 2 and writes nothing. There
is no automatic cut: without the trade, short shapes grow to the scan floor and
intake rejects any line below it.

Before writing, `--apply` computes `total_bars × beats × 60 / tempo`. If that
is over the brief's `ceiling_seconds`, it writes neither file and exits 2,
printing the bars needed, seconds at the brief tempo, the ceiling, and the
slowest tempo that fits (or the instruction to widen the tempo range). The
growth or written shape is allowed only when the brief carries a
`longer_ceiling` trade with a non-empty reason (or legacy `duration.allow_long`,
which `check-brief --allow-long "why"` writes with its matching trade). The
command never writes density or intensity.

An existing `form_plan.keep_bars` block is read as legacy data only; no new run
writes a `keep_bars` block and it never overrides a line's budget. A short shape
is refused with exit 2 and neither file is written unless the matching
`shorter_line` trade accepts those bars. There is no density waiver: intake
rejects a short line unless that trade matches. Fix the plan by hand if the
shape cannot express something; `check` then proves the plan still matches the
shape.

`arrange.py apply` is the default path's form builder: it writes
`form_plan.json` for the arranged sections and then calls intake with that
plan (see `references/arrangement.md`). `intake_lyrics.py --default-form` is
the literal-tag fallback. It reads the lyric section tags and the scan's
`est_bars` (or the accepted `shorter_line` trade's `line_bars`), writes
`form_plan.json` beside `-o`, and needs no `shape.json`. It refuses a short
line without the matching trade and stops with exit 2 before writing a
skeleton when the resulting bars exceed the brief's ceiling without a recorded
longer trade; the `shorter_line` cost is printed when the trade is used.

## The plan

`plan.json` is the optional full-review plan, written before the fill when
full review uses it. Accepted values for every field are in
`references/inputs.md`.

```json
{"schema": "plan/1", "form": "mazhab",
 "sections": [
   {"id": "verse_1", "mean_pitch": 66, "texture": "medium",
    "voices": ["voc", "oud"], "second_voice": "answer"}],
 "lines": [{"id": "verse_1.L1", "cadence": "open", "end_degree": "5"}],
 "hook": {"bars": [11, 12, 13, 14],
          "statements": [{"bar": 11, "change": "none"},
                         {"bar": 51, "change": "tail"}]},
 "climax": {"bar": 45, "prepared_by": "verse_2"}}
```

`paper.py plan <song-dir>` writes the template from `shape.json` and
`lyrics_scan.json`: every section and line is present, and each `mean_pitch`
is `null` for the composer to fill or leave. `paper.py check --require-plan`
checks the schema, that every shape section and scan line appears once, that
every required field is filled, and that the hook and climax bars fall inside
the song.

`validate_and_inspect.py --plan plan.json` measures the score against it: a
stated section mean within two semitones (the arithmetic mean of the vocal-note
MIDI values), a claimed order with the right sign, each line's end degree, the
highest vocal bar for the climax, hook statements at distinct bars with a
changed rhythm in the last two vocal bars of at least one statement, and the
promised second voice. A section with a `null` mean is skipped, not failed. A
mismatch prints the measured delta and exits 1 under `--strict`. The
chorus-lift ear test compares section medians, not these means.

## What `check` resolves

All rules are syntax:

1. Every `serves` is `-`, a B# in `brief.json`, or an R# in `shape.json`.
2. Every record and read-back bar is an integer in `1..bars` from
   `song.report.json` (or the shape's total when the report is absent).
3. Every anchor bar falls inside one section span.
4. The form plan's section order and bar counts equal the shape's.
5. The read-back has exactly the five question keys, no duplicates and no empty
   answer.

One break prints one line and exits 1:

```text
[check] record entry 3: R4 is not in brief.json or shape.json
```

The check resolves citations, not precedence. It cannot prove the shape was
written before the notes.
