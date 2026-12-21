# Vocal craft: setting a bayt, not a scale

The corpus tells you what a finished Arabic pop transcription looks like. It
cannot tell you whether the tune follows the words, because the corpus has no
lyrics. These notes cover the missing layer. They are written in Blueprint
language: scale degrees, beats, bar counts and lyric-line ids. Nothing here
asks you to write ABC.

The failure this prevents has a name in both traditions:

| Arabic | English | What it sounds like |
|---|---|---|
| التصييم اللحني | prosodic text-setting | the melody is cut to the words |
| الصدر / العجز | sadr / ajuz (antecedent / consequent) | two halves that answer each other |
| الجملة الدورية | periodic phrasing | a question phrase, then a closed answer |
| الموتيف | motif | a short cell the ear can follow |
| التسلسل اللحني | melodic sequence | the cell repeated a step higher or lower |
| التضاد الإيقاعي | rhythmic contrast | short notes; a hold only on a heavy syllable |
| القوس الطبقي | register arc | the verse climbs before the chorus |
| التجوال السلمي | aimless scalar noodling | notes move, nothing arrives |

The line plan and prosody card

Intake prints a `LINE PLAN` card with `--line-plan plan` (including the
arranged build). It groups each line's words, marks heavy syllables and
suggests a start, an inner breath and an ending. `sketch_melody.py` shows the
breath opportunities by default (word boundary, bar and beats that fit) on its
melody card. These are advice, not hidden defaults: `author_fill.py` does not
insert a breath or ending rest; write explicit `r:<beats>` rests in your
`melody/2` rhythm cells where the line needs them. When the form returns a
lyric line, vary its register, rhythm, ending or second-voice answer. The scan and line plan also print a `PROSODY` card: the weight
string (`H` heavy, `L` light), the guessed classical metre or `free`, the foot
cuts, any irregular syllable position, and the offered `A`/`B`/`C` rhythm
settings with their heavy/light beat values. It is a report, never a gate. Use
the card to see foot cuts and heavy syllables, then write named `rhythm_cells`
in `melody.json` (`melody/2`) with explicit durations and rests; a cell gives
one duration per sung pitch group, with `|` between bars. `author_fill.py`
checks the count and bar sums and keeps the model's lengths exactly. Never add
notes to raise a melisma number. The score is still the sum of your rows:

| line | role | bars | close | motif | register |
|---|---|---:|---|---|---|
| `verse_1.L1` | sadr | 4 | an open degree or the maqam's colour note | open with the cell | low |
| `verse_1.L2` | ajuz | 4 | `5`, or `1` at a section end | same cell, varied ending | higher |

`intake_lyrics.py` infers `role`, `bayt` and an estimated bar budget from the
trailing `...` mark (or alternates when the mark is absent). That estimate is
the line's floor: extra bars are allowed, fewer are not. A form plan records
the actual per-line counts in `line_bars`; let the form plan set section
lengths.

A short passage can be an interlude or a bridge; a section kind is not a
quality judgement.

## Examples (behavior, not templates)

These short shapes are raw material for `melody/2` cells; copy, bend or ignore
them. None is a required template, and none sets a bar count for the song.

- **Rest and breath (2/4):** `"3/4 3/4 r:1/2 | 1 1"` — the first bar carries
  the words and leaves a short breath at the end; a full-bar breath is `r:2`.
- **Dotted value (2/4):** `"3/4 1/4 1/2 1/2 | 1/2 1/2 1"` — one syllable
  longer, then two short ones; the bar still sums to two beats.
- **Syncopation (2/4):** `"1/2 1 1/2 | 1/2 3/4 3/4"` — the long note crosses
  the middle of the bar instead of landing only on the beat.
- **Changed return (2/4):** chorus 1 `"1/2 1/2 1/2 1/2 | 1 1"`; chorus 2
  `"1/2 1/2 1/2 1/2 | 3/4 1/4 1"` — recognizable, with a changed ending.
- **Ajam phrase shape (4/4, 3 bars):**
  `"1:1 1:1 2:1 3:1 | 4:1 4:1/2 3:1/2 2:1 r:1 | 1:1 2:1 1:2"` — speak on a
  repeated note, rise, return through 2, close on 1. This is a direction from
  transcription-level evidence (SheetSage2; maqam spelling unverified), not a
  pitch list to copy, and it needs no reference file.

`sketch_melody.py --song-dir <song-dir> --seeds` can print up to two
`major-like` phrases from `assets/phrase_bank.json` with that same caveat.
`rhythm_menu.py --skeleton <song-dir>/blueprint_skeleton.json` lists corpus
bar rhythms that fit each sung bar's syllable count (2/4 and 4/4); it writes
only the printed menu unless `-o` is given. Both are optional.

### Phrase review: hook first, then vary the tail

The melody mirror is `author_fill.py --check`. It prints `[phrase review]`
after validating the cells (report only, exit 0):

- within-line moves: repeated note, step and leap shares, plus big leaps;
- `step-walk` lines: at least five notes, no repeated note and no leap of five
  semitones or more;
- returning lyric pairs: positional pitch similarity, with pairs below `0.35`
  flagged `return changed too far; keep the hook, vary the tail`.

Write the small hook before filling every line. A short shape with a repeated
note, a deliberate jump and a clear landing is easier to remember than a long
walk through the scale. When a lyric line returns, keep its opening/head
recognizable and change the tail, ornament or cadence. A different tune for
the returning stanza breaks the memory point as surely as a photocopy.

## Gates and measures

The gate policy is in `references/gates.md`; the craft measures are in
`references/metrics.md`. This page is text-setting guidance, not a second rule
list. The motif grammar is in `references/blueprint_schema.md`.

## Worked bayt: eight bars (notation demo)

This bayt is a notation demo. The rests are written by the composer, not
inserted by the compiler. `verse_1.L1` is the sadr (16 syllables),
`verse_1.L2` the ajuz (12). The cell is `1 b2 1 b2`; the ajuz lifts the same
intervals to `1+ b2+ 1+ b2+`.

```json
{"ch": "Dm", "syl": "@verse_1.L1:1-4",
 "voc": "(1:.25 b2:.25) (1:.25 b2:.25) 1:.5 b2:.5", "ins": "rest"}
{"ch": "Gm", "syl": "@verse_1.L1:5-8",
 "voc": "b3:.5 (1:.25 b7-:.25) b2:.5 1:.5", "ins": "1:2"}
{"ch": "Bb", "syl": "@verse_1.L1:9-12",
 "voc": "b7-:.5 (1:.25 b7-:.25) (b2:.25 1:.25) b7-:.5", "ins": "rest"}
{"ch": "A", "syl": "@verse_1.L1:13-16",
 "voc": "b2:.25 1:.25 b2:.25 b3:.25 r:1", "ins": "r:1 5:1"}
{"ch": "Dm", "syl": "@verse_1.L2:1-3",
 "voc": "(1+:.25 b2+:.25) (1+:.25 b2+:.25) 1+:1", "ins": "rest"}
{"ch": "Gm", "syl": "@verse_1.L2:4-6",
 "voc": "(b2+:.25 1+:.25) (b2+:.25 1+:.25) b2+:1", "ins": "1:2"}
{"ch": "Bb", "syl": "@verse_1.L2:7-9",
 "voc": "(b2+:.25 1+:.25) (b2+:.25 1+:.25) b2+:1", "ins": "rest"}
{"ch": "A", "syl": "@verse_1.L2:10-12",
 "voc": "b2+:.25 1+:.25 5:.5 r:1", "ins": "r:1 5:1"}
```

What the ear gets:

- a `pickup` bar is instrumental only; it is not a vocal anacrusis;
- bars 1–4: the cell low, a mid-phrase turn, a `b3` close, then `r:1`;
- bars 5–8: the same intervals an octave higher, a `b2+` sequence, and a `5`
  close with `r:1`;
- every bar sums to 2 beats (2/4); the composer's rests decide which lines end
  with a gap.

The matching intro, chorus and outro are in
`assets/example_blueprint.json`; the compiled result is
`assets/example_song.abc`. That file teaches the fill grammar; it is not the
craft model.

The craft model is `assets/example_craft_blueprint_skeleton.json` with
`assets/example_craft_fill.json`: it passes all five craft rows, carries a
returning cell with a changed tail, has one full-bar answer bar per sung
section, rises to a prepared climax, and passes the audit HARD maqam/tonic and
duration rows. Use it when a bar needs an example of a score that passes the
card; the reference bands remain observations, not promises.

The `ins` line here demonstrates bar-filling grammar, not the reference
texture; see **Instrument texture** below.

## Instrument texture (reference)

The second voice carries at least one phrase of three or more distinct pitches
in every non-final section where it has a written line — an answer, a
counter-melody or an interlude line. You write the second voice as `ins.json`
(`schema: "ins/2"`): a `cells` map of at least two named cells and one rule or
rule list per skeleton section choosing where they play (`write_ins.py` expands
and checks it; see `references/arrangement.md`). There are no built-in
patterns. It is not a continuous accompaniment under every syllable; a pad is
a named choice. A held note over one bar is a pedal, marked in the plan.
"Subtract notes that only decorate" applies to the phrase, not to every note.

`line_ends` plays the whole last sung bar. To answer a breath inside a sung
bar, write the rest explicitly in `melody/2` and give the section a
`vocal_gaps` rule with a short one-bar cell:

```json
{"schema": "ins/2",
 "cells": {
   "motif": ["1:1 b2:1 1:1 b7-:1"],
   "answer": ["5:.5 b6:.5 b3:.5 4:.5"]
 },
 "sections": {
   "verse_1": [
     {"cell": "answer", "on": "vocal_gaps", "density": 2}],
   "interlude": {"cell": "motif", "on": "all", "density": 4},
   "outro": {"cell": "motif", "on": "all", "density": 4,
             "rest_bars": [8]}}}
```

With the vocal cell `5:.5 b6:.5 r:1` in a 2/4 bar, `vocal_gaps` places the
half-bar `answer` cell only inside the explicit one-beat rest span, pads the
instrument bar with rests so it sums to 2 beats, and never writes a note over
a sung syllable. If the cell is longer than the gap, `write_ins.py` stops and
names the section, line, bar, gap beats and cell beats. Add `gap_min` or
`gap_max` (beats) to a `vocal_gaps` rule to skip gaps outside that range; a
section with no eligible span fails naming the bounds.

A cell can hold up to eight bars: `{"cell": "feature", "on": "all",
"density": 4}` on an 8-bar interlude plays that whole phrase once instead of
looping a two-bar cell. `write_ins.py` prints an instrument summary at the end
(active bars, distinct bar strings, most repeated share, longest active run);
use it to see a repeated answer before compiling.

The inspector reports full-bar rest answers and in-bar gap answers separately
(`full_bar_answer_ratio`, `in_bar_gap_answer_ratio`) plus `ins_under_vocal`;
these are observations, not orders. The owner's ear decides whether a bar wants
a pad, a counterline or silence.

### New worked line: pickup, inner rest, run-on ending (synthetic)

An optional line card for `verse_2.L1` (12 syllables, weights
`LHHHLLHHLLHL`) suggests `start pickup 0.5 | breath after 7 (1.0) | end run`.
A fill that takes the suggestion:

```json
{"syl": "@verse_2.L1:1-3", "voc": "r:0.5 1:.5 1:.5 2:.5"}
{"syl": "@verse_2.L1:4-6", "voc": "2:.5 b3:.5 b3:.5 r:.5"}
{"syl": "@verse_2.L1:7-9", "voc": "2:.5 r:1 1:.25 5:.25"}
{"syl": "@verse_2.L1:10-12", "voc": "5:.5 4:.5 1:1"}
```

Bar 1 starts after the 0.5-beat pickup; bar 3 takes the inner breath after
syllable 7; bar 4 runs on with no trailing rest. The repeated `1` and `b3` are
the repeated notes.

## What the inspector shows

The technical card (default) is the hard-gate result plus the lyric `DURATION`
result and the measured vocal range. Every other style measurement is in the
JSON and under `--verbose`, and `references/metrics.md` is the single source for
its definition. `--reviewer` adds corpus bands, p50s and the target comparison
for the owner. A measurement is a question, not a repair order. Fix a hard gate;
treat `TARGET edited`, `DURATION` and the rest as reports for the review.
After compile, validate and audit, the composer may read the compact report and
these observations and write an optional plain `16_work/revision.md`: what it
saw, what it changed in `melody.json` or `ins.json`, and what it left alone and
why. It reruns affected tools only for hard mechanical errors, never to raise
a numeric row; the note never blocks packaging and no report row is a required
repair.

## Sanctioned overrides

The Blueprint, not `song.abc`, is the editable file. These are the legal
overrides inside it:

- `syl` (a literal token list or an `@line` range) when the skeleton's split
  does not match the words;
- `meta.allow_1_32` when a sub-1/16 value falls outside a melisma;
- the form plan (or `--recompose <section>`) for a different section budget or
  a varied repeat;
- `meta.flag_exceptions` for a declared trait the owner accepts, with a reason.

Everything else is a normal fill or skeleton edit. A hard error is never
accepted away.


## Craft cards and the decision record

The short pattern cards live in `assets/craft_cards.json` and print with
`craft_cards.py show <id>` (sketch_melody prints the melody cards; SKILL.md
points to the meter/tempo, chorus-lift and breath-and-answer cards before
arrangement.json and to `second_voice_character` before ins.json). Cards are expected craft standards,
not gates or note templates: each gives a 2-4 bar behavioral witness, what to
notice, what not to copy (SheetSage2 caveat), and one decision question.

`craft_cards.py init --song-dir <dir>` creates the record with all eight
cards; read and answer each card before writing the file it shapes. Write
answers and departure reasons in `16_work/craft_decisions.json`; the record
shape is in `references/inputs.md` §6. No tool gates a missing card answer or
a deviation; `package_out.py` checks JSON syntax and top-level list shape when
the record exists. The independent judge reads this record and reports what is
answered, missing or deliberately departed. Dataset witnesses are behavior
only, never proof of maqam, key, meter or exact pitch.
