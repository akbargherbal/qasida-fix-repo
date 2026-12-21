# Inputs: what `melody.json`, `fill.json` and `plan.json` accept

This is the page to open when you are about to type a melody, a fill or a
full-review plan. The structural examples stay in `references/paper.md` and
`references/blueprint_schema.md`; this page lists the accepted values in one
place. The default loop writes `melody.json`; `plan.json` is full review only.

## 1. Plan enums

`paper.py plan` writes every section and line. Fill the fields below. A value
that is not listed here fails `paper.py check --require-plan`.

| Field | Accepted | Notes |
|---|---|---|
| `sections[].id` | a section id from `shape.json` | every shape section must appear |
| `sections[].mean_pitch` | integer MIDI 0–127, or `null` | optional; when stated it is the arithmetic mean of the vocal-note MIDI values in the section, tolerance ±2 semitones |
| `sections[].texture` | any non-empty text | free text, not an enum |
| `sections[].voices` | non-empty list of strings | e.g. `["voc", "oud"]` |
| `sections[].second_voice` | `answer`, `silent`, `pedal` | exactly one |
| `lines[].id` | a line id from `lyrics_scan.json` | e.g. `verse_1.L1` |
| `lines[].cadence` | any non-empty text | free text, not an enum |
| `lines[].end_degree` | `1`–`7` with optional `b`/`#` and `+`/`-` | e.g. `5`, `b2`, `1+` |
| `hook.bars` | integers inside `1..total_bars` | at least one |
| `hook.statements[].bar` | an integer inside `1..total_bars` | no duplicate bars |
| `hook.statements[].change` | any non-empty text | e.g. `tail` |
| `climax.bar` | an integer inside `1..total_bars` | |
| `climax.prepared_by` | a plan section id | the section that prepares the peak |

`paper.py plan` writes `plan.json` with these fields empty. Fill them before a
note; `paper.py check --require-plan` refuses an empty field, except
`mean_pitch`, which may stay `null`. A section that states a mean promises it;
a section that leaves it `null` makes no pitch promise.

**The hook check.** `hook.statements` must start at distinct bars. The plan
check compares the last two vocal bars of each statement by rhythm only — the
note/rest types and their durations. A pitch-only change does not pass. The
craft variation report is a different check: it accepts a returning cell with a
changed tail or a different pitch sequence.

## 2. The fill envelope

`fill.json` is three top-level keys:

```json
{
  "meta": {},
  "motifs": {"R1": {"ins": "1:.25 b2:.25 1:.25 b7-:.25 1:1"}},
  "fill": {
    "verse_1": [
      ["1:.5 b2:.5 1:1", "R1"],
      ["5:.5 4:.5 3:1", "rest"]
    ]
  }
}
```

- `meta` and `motifs` are optional.
- `fill` is required: one key per section, one row per skeleton bar, in order.
- A `same_as` section is filled through its source and must not appear.
- An unknown section name is an error that names the known sections.

Each row is one of:

| Form | Meaning |
|---|---|
| `["voc", "ins"]` | the two voices |
| `["voc", "ins", "ch", "syl"]` | plus a chord and a syllable range |
| `{"voc": "...", "ins": "...", "ch": "...", "syl": "..."}` | the same, by name |

`ch` and `syl` override the skeleton; omitted ones are kept.

## 3. Rest bars and the line box

- A **full-bar rest** is the string `rest`. In the skeleton the bar has
  `syl: ""` (for example `{"ch": "Gm", "syl": ""}`); in the fill the row is
  `["rest", "..."]`.
- An **in-bar rest** is `r:<beats>` inside a voice string, e.g. `r:1 5:1`.

A line's box is the number of skeleton bars that carry its `@line` syllable
references. Intake builds those bars from `form_plan.line_bars` (or the scan's
`est_bars` for an old plan, or the accepted `shorter_line` trade's `line_bars`
when `--default-form` or `arrange.py apply` builds the plan) and records the
same count in `intake.json` under `line_bars`; a 5-bar line stays five bars. A
line is shortened below its scan floor only by a recorded
`duration.trade.kind == "shorter_line"` with its exact `line_bars` and
`cost.beats_per_syllable`; an unmatched short line is an error. There is no
density waiver, and no line is shortened silently or for an answer bar.

`answer_bars` is separate from `line_bars`: a sung section may map a line id to
a positive number of full-bar vocal rests after that line (for example
`{"verse_2.L2": 1}`). Intake inserts that many **empty** skeleton bars (no
`@line` reference) immediately after the line's sung bars. Those bars do not
count in `line_bars`; they are filled by an `on: "instrumental"` rule in
`ins.json`, and `arrange.py options --air-policy couplet|line` prices them in
advance. `form_plan.json` carries both maps at section level and at top level;
scan, budget and skeleton copy them for inspection.

`sketch_melody.py` shows per-line breath opportunities (word boundary, bar box
and beats that fit), one current `melody/2` cell example with explicit rests,
and returned-line advice; it writes no file. Write `melody.json` (`schema:
melody/2`) with named `rhythm_cells` and one pitch per scanned syllable per
line. A nested list is one syllable with a melisma. A cell gives one duration
per sung pitch group, `|` between bars, and `r:<beats>` for an explicit rest
or breath:

```json
{"schema":"melody/2",
 "rhythm_cells":{"verse_a":"3/4 3/4 1/2 | 3/4 3/4 1/2"},
 "lines":{"verse_1.L1":{"rhythm":"verse_a",
   "pitches":["1","2","b3",["4","3"],"5","4","3","2"]}}}
```

Run `author_fill.py --skeleton blueprint_skeleton.json --melody melody.json
--intake intake.json --out fill.json`. With `--check`, the same command first
prints a `[phrase review]` block (report only): within-line repeated-note,
step and leap shares, up to ten lines flagged as `step-walk` (at least five
notes, no repeated note and no leap of five semitones or more), and the pitch
similarity of every pair of lines whose lyric text repeats. A returning pair
below `0.35` is flagged as `return changed too far; keep the hook, vary the
tail`. These flags never change the exit code; `--check` still succeeds when
the cell counts and bar sums are valid. It checks the pitch count against the
intake syllables, the duration count against each bar's sung groups, and every
bar sum before writing; it fills the skeleton's per-line bars with exact
`degree:beats` cells and writes `@line:a-b` ranges for every bar. It inserts no
breath, ending or note length. A missing or old `melody/1` file with `A`/`B`/`C`
labels is refused with a migration message. A helper script must read those
bars from the skeleton; never hardcode a fixed bar count. `--legacy-lines
lines.json` (alias `--lines`) takes old `{"line": "1:1 2:1 | ..."}` strings for
explicit overrides; a 5-bar line needs five cells. `--derive-syl` still
rewrites each bar's range from written groups and leaves an empty `syl` only on
a bar where no syllable is sung.

With `--intake`, default compile requires every intake line referenced and the
total used syllables to equal the scan total. Literal syllables fail with the
bar and line unless `--allow-literal-syl` is passed for legacy override; that
report says `line_map: false`.

`line_plan` is advice, not a hidden default: the `melody/2` path does not
insert a planned inner breath or ending rest. Write explicit `r:<beats>` rests
in the rhythm cell where the line should breathe or end; `author_fill.py`
checks they fit the bar. A rest with no room fails naming the line and bar, and
leaves the previous fill untouched. `--breath` and `line_plan` application
remain legacy only for the `--legacy-lines` override. The second voice is
`ins.json` (`schema: ins/2`): named `cells` map (at least two), each cell one
to eight bars, and section rules; see `references/arrangement.md`. `line_ends`
means the whole last sung bar; `vocal_gaps` answers inside a real explicit rest
span and never over a sung syllable, with optional `gap_min`/`gap_max` beats
to select spans by length. `write_ins.py` ends with an instrument repetition
summary on both a real run and `--dry-run`.

## 4. Key, octave and range

`1` is the tonic in octave 4. In Dm that is D4 (MIDI 62); `1+` is D5 (74), and
`b2` is Eb4 (63). Accidentals go before the degree, octave marks after it.

`meta.vocal_range` is `[low, high]` in MIDI, default `[51, 91]` (Eb3 to G6). A
low degree in a high key can fall under the low bound. Example: in Dm, `5-` is
A3 (57), inside the range; in Gm, `5-` is D3 (50), one semitone under it. Pick
the key that keeps the written degrees inside the range, or transpose the
line.

## 5. Command names

Both are real and do different jobs:

- `compile_abc.py ... --check-fill` checks the fill only. Use it while writing.
- `compile_abc.py ... --check` compiles the score in memory and reports every
  error. Use it before the full build.

## 6. Behavior observations, cards and the decision record

The melisma rate is total vocal notes ÷ total syllables. The four style
behavior keys (`melisma`, `chorus_lift`, `call_response`, `ins_under_vocal`)
are observation-only since 0.3.17: there is no default number and the report
never marks them `below`. A declared number is measured and printed as an
observation. Do not add notes to raise a number; see `references/style_targets.md`.

Every `style.txt` phrase needs one honest row in `style_terms`; use
`adapted` with `why` or `dropped` with `why` and `replaced_by` when the score
does not deliver the word literally, and never mark `kept` to pass the gate.
After the score, `report.json` `style_audit` places each row beside measured
behavior; see `references/style_targets.md`.

Craft cards are short behavior standards: eight cards in
`assets/craft_cards.json` print with `craft_cards.py show <id>` (melody cards
also print in `sketch_melody.py`). Each has a 2-4 bar witness, what to notice,
what not to copy (SheetSage2 caveat) and one question. `craft_cards.py init
--song-dir <dir>` creates the record with all eight empty answer slots;
read and answer the cards before writing the file they shape. Answer the
question or write one departure reason in `16_work/craft_decisions.json`, the
expected work file:

```json
{"answers": [{"card": "breath_and_answer", "question": "...",
              "answer": "...", "where": "verse_1 bar 4; melody.json"}],
 "deviations": [{"card": "bar_rhythm",
                 "reason": "the poem is a litany and repeats its cell on purpose"}]}
```

No tool gates a missing answer or a deviation. When the file exists,
`package_out.py` checks only that it is valid JSON with list `answers` and
list `deviations`; it never demands an answer or judges a reason. The
read-only judge reads the record and reports what is answered, missing or
deliberately departed. `breath_and_answer` is shown before `arrangement.json` with the form cards;
it is not repeated in `sketch_melody.py`, and `arrange.py options --form
poem_breath` prices one full-bar vocal rest per long verse/chorus. The cards
and answers are expected craft standards, not gates or note templates.

## 7. Merged verses

The phrasing test runs per compiled section. If two verses are merged into one
section, one full-bar rest between them satisfies the test; you do not need one
rest for each verse.

## 8. The plan is optional full review

`plan.json` belongs to full review, not the default review loop. When full
review uses it, write the plan before `melody.json`; `paper.py check
--require-plan` checks that every section and line appears. Agreement between
the plan and the measured score is a consistency check of the full-review
package, not a claim that the plan predicted the notes.

The fields cover the peak, hook, cadences, form and order. `mean_pitch` is
optional: state it when you mean it, leave it `null` when you do not. A stated
mean is checked within ±2 semitones, and the ordering check uses the means you
stated. The chorus-lift ear test is separate and uses section medians.
