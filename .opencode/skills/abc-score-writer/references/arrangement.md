# Arrangement: form, melody options, second voice and audit

The default loop keeps arithmetic and checking in code and the small creative
choices in the model. The lyric tags are where the words were, not the shape
the song must take.

| Tool | Input | Output |
|---|---|---|
| `arrange.py options` | `lyrics.txt`, `brief.json`, time limit | `arrangement_options.json`: fit table and options; no choice is made |
| model writes `arrangement.json` | options table, brief, lyric lines | chosen form, tempo, per-line `line_bars` map per section, optional `answer_bars` map and cues, optional shorter-line trade |
| `arrange.py apply` | `arrangement.json`, `lyrics.txt`, `brief.json` | re-tagged `lyrics_working.txt`, `lyrics_scan.json`, `budget.json`, updated `brief.json`, `form_plan.json`, `intake.json`, `blueprint_skeleton.json` (same per-line maps in each; previous files copied under `16_work/history/before_arrange/`) |
| `sketch_melody.py` | `lyrics_scan.json`, `blueprint_skeleton.json`, `brief.json` | printed options card only; writes no `melody.json` |
| model writes `melody.json` | card, blank boxes | `melody/2`: pitches, named rhythm cells, explicit rests |
| `author_fill.py` | skeleton, `melody.json`, intake (optional `--check` dry run) | exact vocal bar cells in `fill.json`; `--check` writes nothing |
| model writes `ins.json` | skeleton, brief | `ins/2`: named `cells`, rules per section, optional `vocal_gaps` |
| `write_ins.py` | `ins.json`, skeleton, `fill.json`, brief | the `ins` cells of `fill.json`; previous fill copied to `16_work/history/fill.before_ins.json` |
| `audit_score.py` | one or more `.abc` files and optional `--brief`/`--profile` | HARD rows and `OBSERVATIONS (not targets)` plain numbers; optional `--json` |

## Arrange: options then model choice

```bash
python3 scripts/arrange.py options --song-dir song \
  --tempo-min 90 --tempo-max 110 --max-seconds 300
# read song/arrangement_options.json; write song/arrangement.json yourself
python3 scripts/arrange.py apply --song-dir song --engine <skill-folder>
```

`options` builds every fitting combination from the poem's own section tags and
line map (not a fixed preset or chorus recipe), with per-line `line_bars` maps
and the actual seconds at each tempo. It writes `arrangement_options.json`
with `poem_sections`, real line floors, candidate sections, total bars
including instrumental interludes and answer bars, the tempo table, and
shorter-line prices per line. It includes at least one no-trade option whenever
one fits the hard ceiling, writes no `arrangement.json` and selects no default.
Use `--form` as a filter (`all` is the default, `poem`, `poem_interludes` or
`poem_breath`). `poem_breath` keeps the poem's sections and adds one priced bar
(`tail_bars: 1`) after every verse/chorus section whose sung line bars sum to 8
or more; the extra bar is a full-bar vocal rest for the instrument to answer,
and its cost is in `total_bars` and the tempo table. `breath_bars` in the option
row names how many were added. `lead_bars`/`tail_bars` stay in `sections` and
become `instrumental_before`/`instrumental_after` in `form_plan.json` and the
skeleton after `apply`. The composer may use the breathing bar, write explicit
`r:<beats>` rests in a cell (for example `r:2` in 2/4, or a whole-bar `rest`),
or choose another form and write one reason; no tool forces a rest.

For air **between lyric lines**, add `--air-policy couplet` or `--air-policy
line` (default `none` keeps the old options unchanged). `couplet` adds one
answer bar after every second line in a sung section and after the last line
when the section has an odd line count; `line` adds one after every line.
These options are named `<base>_air_<policy>` (for example
`poem_air_couplet`). Each option row carries `air_policy`, `answer_bars`
(total), `answer_gap_median_s`, `ceiling_use_pct` and a `ceiling_use_pct` on
every tempo row. `answer_bars` counts as instrumental in `instrumental_bars`;
`sung_bars` is still only the sum of `line_bars`. The row's seconds include the
answer bars. `--engine` is the skill folder containing `scripts/` (use `.` only
when the current folder is that skill folder); a wrong path stops with one
named error.

The model writes `arrangement.json`. It may pick one option or write another
valid section map and tempo inside the shown range. Every sung section needs
`id`, `name`, `kind`, `cue`, `lines` and a `line_bars` object mapping every
line id in that section to its own bar count; an instrumental section needs
`bars`. The top level needs `meter`, `tempo`, `tempo_min`, `tempo_max`,
`max_seconds` and `step`. A section-wide integer `line_bars` is refused;
missing lines, unknown line ids and overlap each fail naming the field or
line. If any line in a `line_bars` map is below `line_floors`, include the
explicit trade naming every cut line and its exact beats-per-syllable cost:

```json
"trade": {"kind": "shorter_line", "reason": "the model chose shorter chorus lines for this poem",
          "line_bars": {"chorus_1.L1": 4, "chorus_1.L2": 4},
          "cost": {"beats_per_syllable": 1.02}}
```

`apply` refuses a missing choice, a tempo outside the stated range, a gap or
reorder of lyric lines, a missing section field, or a shorter line without that
trade. It writes the form plan, budget, intake and skeleton, re-tags only the
working copy, checks the words, and records any tempo assumption and the exact
`shorter_line` bars and cost. `intake_lyrics.py --default-form` stays as the
literal-tag fallback.

### `arrangement.json`

```json
{"schema": "arrangement/1", "form": "poem", "meter": "2/4",
 "tempo": 104, "tempo_min": 90, "tempo_max": 110, "step": 1,
 "max_seconds": 300,
 "sections": [
   {"kind": "intro", "name": "Intro", "id": "intro",
    "lines": [1, 2], "line_bars": {"intro.L1": 5, "intro.L2": 5},
    "lead_bars": 4,
    "cue": "single clean oud | close-mic'd, plate reverb, short decay"},
   {"kind": "chorus", "name": "Chorus 1", "id": "chorus_1",
    "lines": [9, 12],
    "line_bars": {"chorus_1.L1": 4, "chorus_1.L2": 4,
                  "chorus_1.L3": 4, "chorus_1.L4": 4},
    "answer_bars": {"chorus_1.L2": 1, "chorus_1.L4": 1},
    "cue": "..."},
   {"kind": "interlude", "name": "Interlude 1", "id": "interlude_1",
    "bars": 4, "cue": "..."}]}
```

- `lines` is a 1-based inclusive pair of sung lyric lines. Every lyric line
  must appear once, in order; `apply` refuses a gap or a reorder.
- `line_bars` is an object keyed by line id, one positive integer per line in
  the section, with exact coverage and no unknown ids. It counts **sung bars
  only**. A value below the scan floor needs the explicit `trade` with
  `line_bars` naming that line and its cost; `apply` keeps the chosen bars,
  never clips them silently, and records the exact bars and beats-per-syllable
  cost.
- `answer_bars` (optional) is an object keyed by a line id from the same
  section, one positive integer per chosen line. Each value books that many
  full-bar vocal rests immediately after the line; the skeleton bars are empty
  (no `@line` reference), so `author_fill` writes vocal `rest` and
  `write_ins` can fill them with an `on: "instrumental"` rule. Keys outside the
  section, zero, negative, non-integer or non-object values are refused naming
  the field. `section.bars = sum(line_bars) + sum(answer_bars) + lead_bars +
  tail_bars`; `vocal_bars` is still only `sum(line_bars)`. The maps are copied
  into `form_plan.json` (section and top level), scan, budget and skeleton.
- `lead_bars` / `tail_bars` add instrumental bars to a sung section; `bars`
  sizes an instrumental section. The section `id` must match the scan's section
  key (for example `chorus_1.L1`), or `apply` names the mismatch.
- `apply` re-tags only `lyrics_working.txt`; `lyrics.txt` and `source.json`
  are never touched, and `check_lyrics.py` must pass.

### Length and the brief

`apply` writes `parameters.meter` and `parameters.tempo`, records the tempo in
`assumptions` when it changed, and puts the arranged form's bars in
`duration.bar_budget`. The owner maximum is the one hard ceiling: `song_budget.py
--max-seconds` stores it in `budget.json` as `ceiling_seconds` and `max_seconds`;
the brief copies the same number and `paper.py check-brief` compares it with
`budget.json` and refuses a higher number. The lyric-derived natural window is
informational only, never a second ceiling. Instrumental bars count in the form
total; no silent cut is allowed. `arrange.py apply` regenerates `budget.json`
with the hard ceiling, the arranged `line_bars` and any `answer_bars`, copies
the same maps into the scan, form plan, intake and skeleton, and records a
shorter-line trade with the exact line bars, per-line costs and
`cost.beats_per_syllable` (answer bars are not sung bars and do not change the
trade cost).

Before overwriting generated files, `apply` copies the previous versions that
exist into `16_work/history/before_arrange/`. History files travel under
`16_work/`; no new required package slot is added. Host session/token logs and
`status.json`/`RUN.md` stay outside the zip.

After `apply`, update `brief.json` style rows so `scheduled` and `adapted`
rows name the real arranged sections and the declared targets match what the
arrangement can deliver. `check-brief` checks the interpreter's own source
text against the ledger it wrote (required parameters, non-empty style rows,
every comma-separated source style phrase, scheduled sections, anchored line
ids, ledger `where`/`why`, and assumptions), compares the brief ceiling with
`budget.json`, and validates the trade. It is a mechanical memory check, never
a style judgement. `audit_score.py --brief` prints a `STYLE` warning for a
dropped word or a row with no recorded delivery.

## Melody options, pitches and rhythm cells

```bash
python3 scripts/sketch_melody.py --song-dir song
```

The card prints the maqam degrees, each line's syllable count and bar boxes,
the line-plan inner-breath opportunities (word boundary, bar and beats that
fit), one current `melody/2` cell example with explicit `r:<beats>`, returned
line advice, and register/cadence choices to use or ignore. It writes no
`melody.json` and picks no contour. Rests are model-written: `author_fill.py`
inserts none. The model writes `melody.json`:

```json
{"schema": "melody/2",
 "rhythm_cells": {
   "verse_a": "3/4 3/4 1/2 | 3/4 3/4 1/2",
   "chorus_a": "1/2 1/2 1/2 1/2 | 1/2 1/2 1/2 1/2"},
 "lines": {
   "verse_1.L1": {"rhythm": "verse_a",
     "pitches": ["1", "2", "b3", ["4", "3"], "2", "1"]}}}
```

- A cell is a bar-separated list of durations. Each duration is one sung pitch
  group, including a melisma group; `r:<beats>` is an explicit rest or breath.
- Each bar makes its own rhythm where the words allow; a returned phrase
  changes something so the listener recognizes it without hearing a copy (a
  deliberate repeat needs a written reason in `16_work/craft_decisions.json`);
  a multi-bar cell needs the same number of bars or a divisor of the line's bars.
- `author_fill.py` checks the pitch count against the intake syllables, the
  duration count against each bar's sung groups, and every bar sum. It inserts
  no rest, breath, ending or note length. A melisma's duration is split into
  equal quarter-beat units (remainder units go to earlier pitches; more pitches
  than grid units fails). A cell may cover the line's bars or a divisor of
  them. `author_fill.py --check` runs the same checks and prints one line per
  line/bar without writing `fill.json`, after a report-only `[phrase review]`
  block (within-line repeat/step/leap shares, step-walk lines, and pitch
  similarity for returning lyric lines); run it before the real write. A rest
  with no room fails naming the line and bar and leaves `fill.json` untouched.
  A mismatch names the line, bar and required count; fix your cell or line map
  and rerun. `--breath` and line-plan application are legacy for
  `--legacy-lines` only.
- Old `melody/1` files with `A`/`B`/`C` labels are refused; there is no silent
  conversion. The scan prosody card and `line_plan` remain advice, not hidden
  defaults. Optional raw material: `rhythm_menu.py --skeleton
  <song-dir>/blueprint_skeleton.json` lists corpus bar rhythms matching each
  bar's syllable count (copy, bend or ignore); `sketch_melody.py --song-dir
  <song-dir> --seeds` prints up to two labeled `major-like` phrase seeds with
  the transcription-level caveat. Neither changes `provenance.json`, which
  stays a reuse receipt only when material is imported.

## Second voice: `ins.json`

Write `ins.json` (`schema: "ins/2"`) after `author_fill.py`:

```json
{"schema": "ins/2",
 "cells": {
   "motif": ["5:1 b6:.5 5:.5 4:1 b3:1", "4:.5 b3:.5 2:1 1:2"],
   "answer": ["b3:.5 4:.5 5:1 4:.5 b3:.5 b3:1"],
   "turn": ["5:.5 b6:.5 4:.5 b3:.5"]
 },
 "sections": {
   "intro": [
     {"cell": "motif", "on": "instrumental", "density": 4},
     {"cell": "answer", "on": "line_ends", "density": 1}],
   "verse_1": [
     {"cell": "answer", "on": "line_ends", "density": 1},
     {"cell": "turn", "on": "vocal_gaps", "density": 2}],
   "interlude_1": {"cell": "motif", "on": "all", "density": 4},
   "outro": {"cell": "motif", "on": "all", "density": 4,
             "rest_bars": [12]}}}
```

- `cells` is a map of at least two named cells; each cell is **one to eight
  bar strings** of `degree:beats` tokens (or `r:<beats>` rests). For full-bar
  placement every bar must sum to the meter's bar length and every degree must
  be in the brief's maqam. An 8-bar cell with `on: "all"` and density 4 fills
  an 8-bar interlude as one through-composed phrase; a ninth bar is refused
  naming the eight-bar limit. A short cell may sum to less than one bar only
  when used with `on: "vocal_gaps"`.
- `sections` needs one entry for every skeleton section id. An entry is a rule
  or a non-empty list of rules. Each rule needs `cell` (a name from `cells`),
  `on`, and `density` (1-4: eligible bars in each four-bar block for
  `all`/`instrumental`, consecutive line-edge bars for
  `line_ends`/`line_heads`, or gap spans per four-bar block for `vocal_gaps`).
  Optional `rest_bars` are 1-based bar numbers left as full-bar rests.
- `line_ends` means the **whole last sung bar** of each lyric line, not only
  the rest inside it. `vocal_gaps` reads the vocal column of `fill.json`, finds
  explicit rest spans inside sung bars, and places the short cell only inside
  one span with padding rests so the instrument bar sums; it never places an
  instrument note over a sung syllable. A `vocal_gaps` rule may add `gap_min`
  and/or `gap_max` in positive beats: spans outside that range are skipped
  before density selection, so a 1-beat cell can answer a 1-beat gap while a
  0.5-beat gap stays silent or takes a shorter cell. Bounds on another `on`
  mode are refused. A cell longer than the chosen gap fails naming section,
  line, bar, gap beats and cell beats; a section with no eligible sung-bar rest
  span fails naming the remedy (write explicit `r:<beats>` rests, widen the
  bounds, or choose another `on` mode).
- Old `ins/1` files are refused with one migration message naming `cells` and
  `ins/2`.
- `write_ins.py` expands the cells into the selected bars, checks maqam
  degrees, full-bar sums or gap fit, every section covered and the final outro
  rest bar, then copies the previous fill to
  `16_work/history/fill.before_ins.json` and writes only the `ins` cells of
  `fill.json`. It prints an instrument summary at the end (active bars,
  distinct bar strings, most repeated share, longest active run); `--dry-run`
  prints the same summary after the placement lines, without writing. It has
  no built-in pattern library and picks no default. A missing
  file/section, unknown cell/key/mode, bad degree, bad sum, too-long gap cell,
  non-rest final outro bar exits non-zero naming the section/bar and writes
  nothing. It is idempotent.

## Audit

```bash
python3 scripts/audit_score.py song/song.abc --max-seconds 300 \
  --maqam kurd --brief song/brief.json
```

`audit_score.py` prints one column per score so a new score can sit beside a
reference. It reads `assets/benchmark_profile.json` for its HARD-row defaults
(duration margin and maqam fit); those are report thresholds, not gates or
targets. The old benchmark bands came from a different song and are removed;
the asset keeps only a `legacy_note` saying they are not a verdict or target.
`--profile` may override the HARD thresholds; `--json` prints the measurements.

HARD rows describe the brief's core promises: duration within the owner limit
(the 1.0 s margin is named), vocal maqam fit (flat second present, natural
second absent for Kurd/Bayati), and ending on the tonic. An `OBSERVATIONS (not
targets)` block prints the duration, bars, average notes/beat, instrumental
share, under-vocal share, full-bar answer ratio, in-bar gap answer ratio and
chorus lift as plain numbers, with the warning that they are observations, not
laws or a quality verdict. There is no pass certificate, no matched/unmatched
band score, and no reference band blocks a score.

The audit is a report tool. `package_out.py` does not read it; delivery still
follows the mechanical gates in `references/gates.md`. Exit code 1 means any
input failed a HARD row. No similarity or taste row is added as a gate.
