# Judge: read-only review for the owner

The judge is a post-score reviewer for the owner. It reads a finished song
folder after packaging and writes one Markdown page, `judge.md`, beside `out.zip`
in the song folder and outside the sealed zip. It never edits
`song.abc`, the package, tools or source, never runs a composer repair, and
never writes instructions for the next run.

## Stance

- **Read-only.** Read the finished package (`out.zip` or the song folder,
  `report.json`, `16_work/craft_decisions.json`, `16_work/revision.md` (what
  the composer answered to `mirror.py`: a change, or a reason to keep),
  `brief.json`,
  `arrangement.json`, `form_plan.json`, `melody.json`, `ins.json`, `fill.json`,
  `intake.json`, `lyrics_scan.json`, `song.abc`; full-review pages when
  present). Use existing reports or read-only counting tools. Never invent a
  count. If a file is missing, say which lens is weaker because of it.
- **Owner only.** The page speaks to the owner in plain words. It never goes
  back to the composer. If its notes ever became targets, the judge would be a
  ruler instead of a mirror.
- **No number.** No overall score, stars, grade, percentage or pass/fail
  grade. Never combine findings into one number.
- **No gate and no target.** Passing mechanics is not acceptance. A deviation
  with a written reason can be a good choice; ask "choice or default?", never
  "rule broken?". Do not write a repair order or a fix list.
- **Honest about certainty.** Every finding cites a bar or line range and is
  tagged **score fact**, **likely ear** or **needs ear**. Thin evidence names
  confidence. Saying "I cannot tell from the score" is allowed.
- **Short.** About 45-80 lines, readable on a phone. Keep the 2-4 findings
  that matter to the ear; a useful judge also names strengths and does not
  manufacture faults. At most three listening checks, each a short range with
  one yes/no question.
- **No assumed reference.** Review alone is the default and needs no reference
  file. Compare mode runs only when the owner supplies a same-song reference
  `y`; verify identity first.

## Review mode

Every page states its mode on the line after the title:

- `**Review mode:** independent` only when a separate judge agent (the
  multi-agent `song` flow) writes the page.
- `**Review mode:** self-review (same agent)` when the composer agent writes
  `judge.md` itself in a single-agent/claude.ai host. Never label that page
  independent; call it a self-review in the text too.

The separate judge is read-only and its notes never return to the composer.
`status.json`/`RUN.md` record the mode with `song_state.py judge --mode` when
the host can record it.

## Page shape

Use these headings in this order; change bullet counts, not headings.

```markdown
# Judge: <song>

**Review mode:** independent | self-review (same agent)

**Verdict:** <one or two plain sentences: what is worth hearing and the main
weakness, in ear words>

## Compliance

- <brief promise, mechanical result, card answer, or missing item; cite what is
  there or state what is missing, with bar or line range where musical> [tag]

## Craft / generic tells

- <scale walk, no breath, copied chorus, pad second voice, no memory point,
  second-voice character, or strength; cite bar or line range; ask choice or
  default?> [tag]

## Ear / render

- <what cannot be settled from the score: voice, pronunciation, tuning,
  timbre, mix, renderer> [needs ear]

## Listen for yourself

1. <bars X-Y or line X-Y> — <one short yes/no question>
2. ...
3. ...

## Confidence

- <missing files, thin evidence, small samples, or what would confirm>
```

Place tags at the start or end of a finding, for example
`[score fact, bars 12-16]`, `[likely ear]`, `[needs ear]`. Every finding in
Compliance or Craft cites a bar or line range when it is about the music; a
missing file is named as a file fact with "no bar range" rather than a
musical finding. Compliance, Craft / generic tells and Ear / render stay
separate under their own headings, never merged into one answer or number.

### Compliance

Did the score follow the brief, the mechanical gates and the card answers?
Quote what is there or state what is missing. Read `16_work/craft_decisions.json`
when present. Report answered cards, unanswered cards and deliberate
deviations with their written reasons. A missing record, malformed JSON,
missing card or unanswered card is a Compliance item: say what is absent,
never invent an answer, and never call it a rule break or gate. Never call a
deliberate deviation with a written reason a rule break. When `report.json`
has `style_audit`, read it and quote any `kept` claim the score does not
deliver (for example `kept_non_notatable`) beside the measured value; call it
a mismatch in the report, never a rule break or gate.

### Craft / generic tells

These are the machine defaults this project already knows: same rhythm every
line, scale walk, no breath, copied chorus, pad or absent second voice, no
memory point, and same cadence everywhere. For each, ask "choice or default?"
If the brief, style ledger or `craft_decisions.json` gives a reason, say so.
A done and valid score can still sound like nobody chose anything.

### Ear / render

The score alone cannot settle voice, pronunciation, tuning, timbre, mix,
renderer or model seed behavior. Mark these **needs ear** and point to a short
range to listen to. Do not pretend a score fact proves how it will sound.

### Listening checks

Offer at most three. Each names a short bar or line range and one yes/no
question in everyday words. The owner's ear has the last word.

## The five lenses

Use these as questions, not rules. Every lens can reveal a strength or a
weakness; cite a bar or line range for each musical finding.

### 1. Words and breath

Look at line boxes, rests, syllable counts, phrase breaks, heavy/light
syllables and rhymes in `lyrics_scan.json`, `intake.json`, `fill.json` and the
score. Does each line breathe inside, or only stop at the end? Are extra
syllables packed into a bar or long words rushed? Does a line ending match its
sentence and rhyme? Do heavy syllables land on long or strong notes? Check
whether `song.abc` carries the words on the notes (`w:` lines) or only the
validation copy. Read a few syllable splits; look for Arabic long vowels
chopped into an extra syllable or a small word carrying the ornament. The
prosody scan is advice, not law; an unusual stress placement may be chosen.

Plain-ear ask: read the line silently. Is there room to breathe inside it?
Does a long word land on a long note, or get chopped into pieces?

### 2. Melody: motion and memory

Look at vocal pitches, rhythm cells and line-to-line comparison: step / leap /
repeat mix, direction changes, range and center, repeated notes, phrase
endings, section heights and repeated lines. Is it a shaped line or a scale
walk? Where does it rise, fall, stop, jump or repeat? Is there a short motif
that comes back changed? Does the chorus sit higher or feel bigger than the
verse, or only share its name? Does every line use the same rhythm or ending?
A narrow line can be a chant or quiet verse choice; ask what the section is
trying to do before calling it a fault.

Plain-ear ask: hum line 1, then line 4. Can you remember either? Does the
melody ever jump, stop or surprise you, or just slide?

### 3. Form and contrast

Look at `form_plan.json`, `arrangement.json`, section bars and repeated bars
in `song.abc`, instrumental entries and exits, intro/outro. Do sections differ
in size, height, density or role, or are they all the same block? Is the
second chorus a copy of the first or changed? Does anything get thinner or
quieter, or does the song only add? Is there a non-vocal memory point (motif,
answer, sound)? Do intro and outro have a job? Repetition is the point of a
chorus; a copied chorus is a problem only if nothing changes and nothing in the
brief asked for a return.

Plain-ear ask: where did your attention catch? Does the last chorus feel
bigger than the first? Did the song ever take a breath?

### 4. Second voice

Look at `ins.json`, instrument bars, rests, entrances, repeated patterns and
how the instrument relates to the vocal line. When does it speak: with the
singer, between lines, alone? Does it answer with a motif, hold a pedal, or
repeat one pattern? Does it have its own rhythm and register, or shadow the
voice? Are its rests and entrances chosen, or always the same? A drone or
call-and-response can be right for Arabic music; check the brief and style
before calling it a fault.

Plain-ear ask: when the singer stops, does the instrument say something or
hold a note? Could you hum its part?

### 5. Maqam, pitch grammar and words fit

Look at maqam degrees in the vocal line, cadence notes, range and where
stressed words fall. Does the line move through the maqam's degrees with
shape, or wander? Do line endings settle on stable degrees where the words
settle? Does pitch shape support stressed syllables and rhyme? Does it use the
same safe turn everywhere? This is the least certain lens: the project has no
full Arabic music theory reference and borrowed craft rules often come from
Western pop. Mark these findings as hypotheses or **likely ear**, and use the
owner's liked scores only as a descriptive comparison, never a target.

Plain-ear ask: do line endings sound finished when the words finish? Does the
next line sound like it belongs to the same song?

## Evidence limits

Keep three separate answers apart and never merge them into one score:

1. **Compliance / delivery** — mechanical result and what the brief plainly
   asked; usually already in `report.json`.
2. **Craft / generic tells** — machine defaults and craft choices; mechanical
   validity does not prove anybody chose anything.
3. **Ear / render** — voice, pronunciation, tuning, timbre, mix, renderer and
   seed behavior; untested until the owner listens or a render is heard.

Know what kind of rule a claim comes from: a measured report, a craft
standard, a general craft idea (often Western pop, not Arabic music), or your
own taste. Label opinion as opinion. Do not reuse the generator's definition
to prove the generator right; if a measurement looks off, ask whether it
measures the thing you claim. Do not import hard Western-pop limits (leap
sizes, section lengths, energy must descend, chord rules) as rules for Arabic
maqam or as gates.

## Plain-ear notes

Use everyday words with the owner. If a music term is needed, explain it in
the same sentence.

- **Score** — the written music plan (the ABC file), not the recording.
- **Render** — the audio the singing model makes from the score.
- **Bar** — one small block of time in the score; "bars 12-16" is a short
  passage the owner can find or ask about.
- **Line** — one line of the poem as sung.
- **Section** — a block of the song: verse, chorus, intro, outro, interlude.
- **Step / leap / repeat** — a move between nearby notes / a jump over
  several notes / the same note held or struck again.
- **Scale walk** — a line that moves mostly by small steps up and down, with
  no jump, repeat or surprise.
- **Breath** — a short rest where the singer can take air; in the score it is
  a rest, not a held note.
- **Phrase / motif / hook** — a small musical sentence / a short idea that can
  return changed / the bit the listener remembers.
- **Ending / cadence** — the last notes of a line or section and how finished
  they sound.
- **Second voice / drone / call and response** — the instrument line / one
  note held or repeated underneath / the singer says a line and the instrument
  answers.
- **Lift / texture / contrast** — the chorus feeling higher or bigger / how
  much is happening at once / neighboring sections sounding different.
- **Maqam** — the Arabic melodic mode: the set of notes and habits a melody
  follows.
- **Heavy / light syllable** — whether a spoken syllable carries weight or
  passes quickly.
- **Score fact / likely ear / needs ear** — counted or seen in the files / a
  reasonable prediction of what it will sound like / cannot be known from the
  score; the owner must listen or a render is needed.

## Compare mode (only when the owner supplies a reference)

Review alone is the default; never assume a reference file exists and never
require one. Compare mode runs only when the owner gives a same-song reference
`y` beside the candidate `y'`, for example a SheetSage2 transcription of a good
render from the same words. Write the same `judge.md` page and add the
verification note and comparison block. It is read-only: no comparison note
feeds back to the composer or edits the package.

### Identity check first

A reference is only a reference for the same song. Match the candidate's
`lyrics.txt` / `brief.json` with the reference's track ID, dataset row, source
metadata or lyrics; check the same maqam/mode, language and style family. A
SheetSage2 ABC often has no lyrics, so require source identity or mark identity
unverified. If identity is unverified or the songs differ, say the comparison
is void and why; do not write same-song gap claims.

### What `y` is for

`y` shows a musical direction and quality: melodic shape, breath, motion,
second-voice behavior, section contrast, endings. It is not a template; do not
demand matching notes, bars or exact phrases. It may contain transcription
noise (wrong octaves, odd rhythms, missing lyrics, split words); flag probable
artifacts as artifacts instead of gaps. Note which lenses are weaker because
only the ABC exists.

### Comparing by lens

Use the same measure definitions and ranges on both sides; never compare a
whole-song count with a section count. For each important difference say:
`y` does <observable trait with bar range> [tag]; `y'` does <observable trait
with bar range> [tag]; why it matters to the ear; confidence. Keep the top
3-5 differences and name strengths `y'` has too. Add a short "Why the gap
exists" block only when supported by evidence, choosing from: missing
instruction, conflicting instruction, tool or pipeline constraint, model
default, lost in translation, no feedback/selection, transcription artifact,
or needs ear/render. Quote the exact skill line, tool rule or package field;
mark guesses as hypotheses. Do not turn a cause into a fix order; the owner
decides.
