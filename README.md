# Qasida Fix — `09_song.abc` + `lyrics.txt`

A reproducible repair of a faulty two-voice ABC score for the poem beginning `لَيْسَ الْجَمَالُ بِمِئْزَرٍ`.

## Contents

```
lyrics/lyrics.txt      original user lyrics, unchanged
lyrics/tagged.txt      one Suno-style tag per score section, Arabic text unchanged
source/old.abc         original faulty score, unchanged
score/new.abc          repaired two-voice score
styles/suno_style.txt  suggested Suno style prompt (low-priority hint)
tools/build_score.py   deterministic score generator with built-in checks
tools/make_tagged.py   builds lyrics/tagged.txt from lyrics.txt
tools/check_score.py   syllable/bar/duration validator
tools/syllables.py     prosodic helper used by check_score.py
tools/validate.sh      regenerate and validate everything
reports/validation.txt saved validation output
PLAN.md                the fix plan written before implementation
PLAYBOOK.md            reusable plan for the next faulty score + new lyrics
AGENTS.md              song-workspace instructions installed by abc-score-writer's install.sh
opencode.json          sets `song` as the default OpenCode agent
.opencode/skills/abc-score-writer/  installed abc-score-writer skill (v0.3.21)
.opencode/agents/     song, interpreter, composer, judge agents
```

## Installed composer skill

This repo is also a song workspace created with `install.sh --project` from
[`akbargherbal/abc_score_composer`](https://github.com/akbargherbal/abc_score_composer)
(v0.3.21). The runtime skill and its four agents live under `.opencode/`.
Songs written with it go under `songs/<run>/` and finish with
`songs/<run>/out.zip`.

## What changed

- Every sung Arabic syllable has exactly one vocal note onset, counted per connected bayt.
- The empty vocal bars and dropped words in the old score are gone.
- Odd durations are gone (`odd=0` in every section).
- The form is 208 bars in 2/4 at 85 BPM = **293.6 s** (under the 300 s limit with 6.4 s margin).
- Maqam plan:
  - **Bb Ajam** — intro, verse 1, both choruses, outro.
  - **D Hijaz** — interlude 1 and verse 2.
  - **G Nahawand** — verse 3, interlude 2, verse 4.
- Chorus 2 is raised (`C5` peak) and has a new final phrase instead of repeating chorus 1.
- Verse 3 varies the lines that share the same prosodic pattern, avoiding literal copy loops.
- The instrument voice supports phrase starts with chords, replies in each full vocal-rest bar, plays complete 2–3 bar interludes, and ends on a tonic chord.
- Intro and outro Arabic lines are sung; the outro finishes with a 4-bar clean-guitar tail on Bb.

## Form

| Section | Bars | Key | Vocal notes |
|---|---:|---|---:|
| intro | 9 | Bb Ajam | 18 |
| verse_1 | 9 | Bb Ajam | 18 |
| interlude_1 | 3 | D Hijaz | 0 |
| chorus_1 | 18 | Bb Ajam | 37 |
| verse_2 | 45 | D Hijaz | 94 |
| verse_3 | 44 | G Nahawand | 96 |
| interlude_2 | 2 | Bb Ajam | 0 |
| chorus_2 | 18 | Bb Ajam | 37 |
| verse_4 | 45 | G Nahawand | 96 |
| interlude_3 | 2 | Bb Ajam | 0 |
| outro | 13 | Bb Ajam | 20 |

Verse 2 has 94 sung syllables in connected recitation although the ten lines sum to 95 when counted separately; the hamzat al-wasl of `الْبِيضَ` is elided after `يَقُدُّ`.

## Tag policy

The English text in square brackets in `lyrics/lyrics.txt` is low-priority Suno guidance, not a score instruction. The original eight tags are preserved in `lyrics/tagged.txt`; only neutral `[Interlude N | instrumental]` tags were added for the three score interludes that have no lyric block.

## Reproduce validation

```bash
./tools/validate.sh                 # default target: 300 s
MAX_SECONDS=210 ./tools/validate.sh # override per song requirement (seconds)
```

Current result: `check_score.py` returns **OK**; 208 bars, 293.6 s, all vocal counts match syllables, both voices have equal bar counts in every section, and `abc2midi` renders without warnings. The only messages are three pronoun-hā lengthening notes in verse 4 (`بَوَّأْتُهُ`, `أَلْبَسْتُهُ`, `أَثْوَابَهُ`), accepted as normal classical singing.

## Caveat

The score was validated by scripts, not auditioned. A listening pass is still needed for tuning, diction, vocal comfort, and balance.
