# Package: default delivery and full review

`package_out.py` zips one song folder into `out.zip`. The default `mode` is
`delivery`; a brief may set `"mode": "full_review"` and the CLI flag
`--full-review` overrides it. Every archive name carries a two-digit slot
prefix so the zip lists in pipeline order.

## Default delivery slots

Required:

- `lyrics.txt`, `source.json`, `lyrics_working.txt`
- `brief.json`, `budget.json`
- `lyrics_scan.json`, `form_plan.json`, `intake.json`,
  `blueprint_skeleton.json`
- `melody.json`, `fill.json`
- `song.abc`, `song.validation.abc`
- `report.json`, `provenance.json`
- `15_trace.jsonl` and any `16_work/` files

Optional in delivery: `song.report.json`, `craft.json`, `lines.json`,
`arrangement.json`, `arrangement_options.json`, `ins.json`, `16_work/revision.md`,
`16_work/craft_decisions.json`, history copies under `16_work/history/` and
other helper files; they travel under `16_work/`. No new required slot was
added for the model-written choices.
Host session/token logs and `status.json`/`RUN.md` stay outside the zip.
Retry archives (any `*.zip` file left in the song folder) are not packed; keep
retries in the folder or outside it, and only the target `-o` archive is
written. Delivery does not write or require `brief.md`,
`shape.json`, `shape.md`, `plan.json`, `record.json`, `record.md`,
`read_back.json` or `read_back.md`; paper files that happen to sit in the
folder are left out of a delivery zip. `audit_score.py` writes no file; its
HARD rows and observation values are a report and are not a package slot.

Archive order:

```text
00_lyrics.txt            00_source.json
01_lyrics_working.txt
02_brief.json            02_budget.json
04_form_plan.json
05_lyrics_scan.json
06_intake.json
07_blueprint_skeleton.json
08_melody.json           08_fill.json
09_song.abc
10_song.report.json      10_craft.json          (when present)
11_song.validation.abc
12_report.json
14_provenance.json
15_trace.jsonl
16_work/...
```

## Compact report

`validate_and_inspect.py` writes `report.json` by default beside a song folder's
report, or wherever `--compact-out PATH` names it. It carries:

- `skill_version`, `mode`, `source.sha256` and `source_sha256`;
- mechanical `ok`, `errors`, `warnings`;
- `duration`, `tempo`, `meter`, `bars` / `bar_count`, `file_bars` (written bars including the native stop bar);
- `lines` and `syllables` totals beside the scan totals, plus `line_totals`;
- the real `word_table` rows and `word_table_summary`;
- the five `craft` rows as `pass` / `below` (or `waived`);
- declared style targets as observation rows (the four behavior keys have no
  default target and no `below` verdict), plus `style_audit` and
  `style_audit_summary` beside measured behavior (report only);
- the scan's `prosody` summary;
- `leap_report` (leaps, suspected octave markers, locations), `observations`
  (rests, bar rhythms, repeated-line pairs, second-voice cells, interlude
  blocks, under-vocal share), `behavior` (repeat/step/leap, notes/beat,
  median note length, rests, bar rhythms, verse/chorus medians and density),
  and `call_response_breakdown` (full-bar rest answers and in-bar gap answers
  separately);
- `review` (ceiling use, within-line melodic counts, instrument repetition,
  line-gap air and final-line peak) and `review_questions` (plain questions
  for the composer; report only, never read by `package_out.py`);
- `waivers`, `notes` and the required `package_slots`.

The full `song.report.json` and `craft.json` remain available for verbose and
full-review inspection.

## Full review slots

`mode: "full_review"` or `package_out.py --full-review` requires the delivery
payload plus the paper slots:

- `brief.md`, `shape.json`, `shape.md`, `plan.json`
- `record.json`, `record.md`, `read_back.json`, `read_back.md`
- `craft.json`, `song.report.json`

It runs both `check_lyrics.py` and `paper.py check`. Paper commands stay
available for full review; they are not part of the default loop. Owner pages
are rendered only in full review. A full-review zip uses the historical slots,
including `04_plan.json`, `10_craft.json`, `12_record.json`, `12_record.md`,
`13_read_back.json` and `13_read_back.md`.

## Gates and provenance

Delivery requires the fixed files and a `report.json` whose mechanical `ok` is
not false and whose `errors` list is empty. Every package (delivery and full
review) runs `paper.py check-brief <song-dir> --require-parameters
--require-duration --require-style`; full review also requires `paper.py
check` to pass. It runs the source-word check (`check_lyrics.py`), requires
`source.json` and `provenance.json`, and refuses an empty-file `{}` provenance.
The loop creates `provenance.json` with `corpus_use.py init <song-dir>` (`[]`
when nothing was reused; `import`/`record --out` appends receipts). Content is
never judged; a missing slot fails naming the file and the exact fix. A missing
file, broken words, incomplete brief, broken mechanical report or broken
full-review check writes no zip and prints one line.

`song_state.py verify` checks hashes, not just presence: every zip member must
match its manifest entry in `15_trace.jsonl` (bytes and sha256), the packed
`09_song.abc` and `12_report.json` must equal the folder files, and
`report.json` must have `ok` true with no errors. A tampered package fails and
names the member. Craft and reference rows remain reports and never fail
verify.

## Judge page (outside the zip)

After packaging, the `song` agent spawns the read-only `judge` subagent (or a
single-agent/claude.ai host follows the `SKILL.md` step and reads
`references/judge.md`). The judge writes one page, `judge.md`, beside
`out.zip` in the song folder. It is never a slot and never a zip member:
`package_out.py` leaves `judge.md` out, and `song_state.py verify` and `done`
pass with or without it. The judge reads `report.json`,
`16_work/craft_decisions.json` and the package files, never edits the score,
package, tools or source, and never feeds notes back to the composer. A judge
failure is recorded in `status.json`/`RUN.md` (`judge: failed` or `missing`)
and never blocks delivery. Passing mechanics is not acceptance.

`--allow-craft` and `--require-craft` are accepted no-ops for old callers and
print one deprecation line. Craft rows and style targets are reports; a
`below` row never blocks a package. When `16_work/craft_decisions.json`
exists, packaging checks only JSON syntax and list `answers`/`deviations` and
refuses malformed JSON; missing answers or cards are left to the judge.

`15_trace.jsonl` records the mode, skill version, input hashes, gate results
(`check_lyrics`, `check_brief`, `report`), every slot's size and sha256, and
every `16_work/` file. `16_work/` holds every other agent-written file that is
not a slot, including history snapshots under `16_work/history/`.

## 0.3.21

- Housekeeping release only: no package slot, gate, target or music behavior
  changed.
- The installed runtime pack carries runtime files only (54 skill files plus
  four agent cards); the legacy scaffold, vocabulary builder, test fixtures and
  provenance notes stay in the source checkout.
- The default and full-review slots, the judge page outside the zip and the
  report-only craft/style policy are unchanged.
