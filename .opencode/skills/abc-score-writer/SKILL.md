---
name: abc-score-writer
metadata:
  version: "0.3.21"
description: >-
  Compose a two-voice Arabic song from lyrics and deliver the ABC score,
  validation report and zip package. Use when asked to write or package a
  lyric-driven song, melody or .abc score. Not for SheetSage2 transcription
  or audio.
---

# ABC Score Writer

Compose one sung bayt at a time, not a scale walked up and down. You choose;
Python counts, expands and packages. Never hand-write ABC or edit `song.abc`.

Roles: the model chooses and explains; Python counts, budgets, formats and
checks; the independent judge reports after packaging. Craft cards are
expected standards, not gates or templates. `mirror.py` shows the
composer's effect on the words; no target; blocks nothing. Python cannot hear.

<!-- environment:start -->
The `song` agent owns the unattended run; this is the composer’s loop at
`.opencode/skills/abc-score-writer`. Run scripts as
`python3 <skill>/scripts/paper.py ...`.
<!-- environment:end -->

## Default loop

Every song lives in one folder. Run in order.

1. Save the source words verbatim:
   `python3 <skill>/scripts/save_lyrics.py <song-dir> --from <song-dir>/input.txt`.
   Never retype `lyrics.txt`.

2. Scan the working words, check the room table, write `brief.json`:

   ```bash
   python3 <skill>/scripts/intake_lyrics.py --scan <song-dir>/lyrics_working.txt \
     -o <song-dir>/lyrics_scan.json
   python3 <skill>/scripts/song_budget.py --lyrics <song-dir>/lyrics.txt \
     --scan <song-dir>/lyrics_scan.json --tempo <owner-tempo> \
     --meter <owner-meter> --max-seconds <owner-max-seconds> \
     --tempo-min <owner-min> --tempo-max <owner-max> --step 1 \
     --out <song-dir>/budget.json
   ```

   Use the owner's numbers (e.g. 2/4, 72 BPM, 60–150).
   `brief.json`: `parameters` (`key`, `maqam`, `meter`, `tempo`), `duration`
   (`min_seconds`, `max_seconds`, `ceiling_seconds`, `natural_seconds`,
   `bar_budget`), `spine`, `lines` (`id`, `role`, `text`), `targets`,
   `style_terms` rows (`term`/`terms`, `status` kept/adapted/scheduled/dropped,
   `target`, `where`, `why`, `replaced_by`; name every `style.txt` phrase,
   never mark `kept` to pass a gate), `assumed` + `assumptions` (`field`,
   `value`, `why`; give `maqam`/`key` a musical reason from poem and style).
   Choose meter/tempo from poem and style (2/4 normal, 4/4 valid; `meter`,
   never `metre`). `ceiling_seconds` is the one hard ceiling; a failed fit
   prints one `TRADE` card: widen range, longer ceiling, or priced lines.

3. `arrange.py options` writes the fit table; it picks no default:

   ```bash
   python3 <skill>/scripts/arrange.py options --song-dir <song-dir> \
     --tempo-min <owner-min> --tempo-max <owner-max> \
     --max-seconds <owner-max-seconds>
   ```

   Run `craft_cards.py init --song-dir <song-dir>` and
   `craft_cards.py show meter_tempo_choice small_chorus_lift breath_and_answer`;
   answer in `16_work/craft_decisions.json` before writing or give one
   departure reason. `arrangement_options.json` lists `poem`,
   `poem_interludes`, `poem_breath` and `--air-policy couplet|line` prices
   full-bar `answer_bars` after lines; write `arrangement.json`: `sections`
   (`id`, `name`, `kind`, `cue`, `lines` as
   `[first,last]` + `line_bars` map keyed by every line id, optional
   `answer_bars` map, or `bars`), `meter`, `tempo`, `tempo_min`, `tempo_max`,
   `step`, `max_seconds`. A line below its floor needs `"trade": {"kind":
   "shorter_line", "reason": "...", "line_bars": {...}, "cost":
   {"beats_per_syllable": ...}}`; prefer no trade. Then:

   ```bash
   python3 <skill>/scripts/arrange.py apply --song-dir <song-dir> --engine <skill-folder>
   ```

   `apply` validates, re-tags `lyrics_working.txt`, writes `form_plan.json`,
   `budget.json`, `intake.json`, `blueprint_skeleton.json`, trade and tempo;
   update `style_terms`/targets. Fallback: `intake_lyrics.py ...
   --default-form`.

4. Write the melody and rhythm. `sketch_melody.py --song-dir <song-dir>`
   prints an options card only (degrees, boxes, prosody weights, word ends,
   breaths, cell example, return advice); writes no `melody.json`. A box
   counts syllables, not a rhythm. Write each bar's durations from its own
   words: stressed syllables and word endings may take more time; a rest of
   1-3 quarter beats may sit at any word end. `rhythm_menu.py` lists corpus
   shapes by syllable count; memory only. Run
   `craft_cards.py show bar_rhythm changed_return short_syllabic_values
   pitch_motion`; answer before writing. Optional:
   `rhythm_menu.py --skeleton <song-dir>/blueprint_skeleton.json`,
   `sketch_melody.py --song-dir <song-dir> --seeds`.
   Write `melody.json` (`schema: "melody/2"`): `rhythm_cells` map name -> cell
   string (one duration per sung pitch group, `|` between bars, `r:<beats>`
   rest; bars sum to meter); each bar makes its own rhythm; returned lines
   change something; a cell covers the line's bars or a divisor; `lines` map
   line id -> `{"rhythm": cell_name, "pitches": [...]}` (one pitch per scanned
   syllable; nested list = melisma; quarters split equally, remainder first).
   No `A`/`B`/`C` labels or default length, breath or ending. Dry-run:
   `python3 <skill>/scripts/author_fill.py --skeleton <song-dir>/blueprint_skeleton.json --melody <song-dir>/melody.json --intake <song-dir>/intake.json --check`.
   Read report-only `[phrase review]` and `[mirror]`; keep the hook, vary the
   tail.

5. Fill, write the second voice, compile, inspect and audit:

   ```bash
   python3 <skill>/scripts/author_fill.py \
     --skeleton <song-dir>/blueprint_skeleton.json \
     --melody <song-dir>/melody.json --intake <song-dir>/intake.json \
     --out <song-dir>/fill.json
   ```

   `author_fill.py` expands cells, checks counts/sums, adds no rest, writes
   `@line:a-b`.

   Run `craft_cards.py show second_voice_character`; answer in
   `16_work/craft_decisions.json` before writing or give a departure reason.
   Write `ins.json` (`schema: "ins/2"`): `cells` (at least two, 1-8 bars) and
   `sections` rules (`cell`, `on`: `all`, `instrumental`, `line_ends`,
   `line_heads`, `none`, `vocal_gaps`; `density` 1–4; optional `rest_bars`;
   `gap_min`/`gap_max` for `vocal_gaps`). `write_ins.py` checks maqam, bar
   sums and outro rest; `--dry-run` previews placement and repetition. Run:

   ```bash
   python3 <skill>/scripts/write_ins.py --song-dir <song-dir>
   python3 <skill>/scripts/compile_abc.py \
     --skeleton <song-dir>/blueprint_skeleton.json \
     --fill <song-dir>/fill.json --intake <song-dir>/intake.json \
     -o <song-dir>/song.abc --report <song-dir>/song.report.json \
     --validation-out <song-dir>/song.validation.abc --strict
   python3 <skill>/scripts/validate_and_inspect.py <song-dir>/song.abc \
     --report <song-dir>/song.report.json \
     --validation <song-dir>/song.validation.abc --strict
   python3 <skill>/scripts/audit_score.py <song-dir>/song.abc \
     --max-seconds 300 --maqam <maqam> --brief <song-dir>/brief.json
   ```

   `validate_and_inspect.py` writes compact `report.json` (leaps, observations,
   `bars`, `file_bars`, `style_audit`); `audit_score.py` prints HARD rows and
   advice (fix HARD).

6. Review before packaging. Fix hard errors from
   compile/`validate_and_inspect.py --strict`. Run
   `python3 <skill>/scripts/mirror.py --song-dir <song-dir>`. It lists what
   the fill does to the words (section/bar or line/syllable), one question
   each. Answer every item in `16_work/revision.md`: change the
   music (reopen step 4 or 5, at most two rounds) or give a musical reason to
   keep it. It prints no total and no target; never add notes or move a
   duration only to hide an item. It cannot hear; an empty list is not proof
the song is good.
   Answer `review_questions` from report and audit too; questions, not gates.
   Do not re-edit notes to raise a numeric row; craft and style rows are
   owner/judge mirrors. Never blocks packaging; no report row is a gate.

7. Write `provenance.json` (`corpus_use.py init <song-dir>` writes `[]`;
   `import`/`record --out` appends), then
   `python3 <skill>/scripts/package_out.py --song-dir <song-dir> -o <song-dir>/out.zip`
   and report its absolute path. After packaging, use `references/judge.md`;
   write `judge.md` beside `out.zip` with
   `**Review mode:** self-review (same agent)`. Never call it independent.
   Passing mechanics is not acceptance; never blocks delivery or done, never
   passed to composer.

## Worked half-line

`verse_1.L1` owns two 2/4 bars. `melody.json` uses a named cell:
`{"schema":"melody/2","rhythm_cells":{"half_line":"3/4 3/4 1/2 | 3/4 3/4 1/2"},"lines":{"verse_1.L1":{"rhythm":"half_line","pitches":["1","2","b3","2","1","5-"]}}}`.
`author_fill.py` writes:

`{"fill":{"verse_1":[["1:3/4 2:3/4 b3:1/2","rest",null,"@verse_1.L1:1-3"],["2:3/4 1:3/4 5-:1/2","rest",null,"@verse_1.L1:4-6"]]}}`

Each bar sums to 2 beats. Prosody reports weights, free fallback and
heavy syllables; it is a report, never a gate; never add notes to raise a
melisma number. `references/vocal_craft.md`.

## Gates

Mechanical facts block delivery: fix the source, then rerun the tool. Craft,
style, behavior, prosody and reference rows are reports; `below` never
blocks `--strict` or packaging, and neither does `mirror.py`. Gate list:
`references/gates.md`.

## Full review

Set `"mode": "full_review"` in `brief.json` or pass `--full-review` to
`package_out.py`; adds owner pages and runs `paper.py check`, `form-plan`,
`plan`, `render`. Schemas: `references/inputs.md`, `references/paper.md`,
`references/blueprint_schema.md`, `references/metrics.md`.

## Ground rules

- You write form/tempo, pitches, named rhythm cells, rests and the second-voice
  map; tools count, expand, format and check. Missing fields stop named.
- Brief owns parameters, form plan owns form; never edit `song.abc`.
- `write_ins.py` expands `ins.json`; the second voice must play. Audit and
  similarity are reports, not gates.
- `source.json` owns saved words; `provenance.json` records reuse;
  source material may be copied, adapted, recorded.
- Stdlib only. `abc2midi` is optional: present gates notation; absent prints
  `NOTATION not checked (abc2midi missing)`.

**References:** `references/package.md`, `references/arrangement.md`,
`references/inputs.md`, `references/paper.md`, `references/vocal_craft.md`,
`references/metrics.md`, `references/blueprint_schema.md`, `references/maqam.md`,
`references/corpus.md`.
