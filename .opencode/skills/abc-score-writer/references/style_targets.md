# Style targets

A style word becomes a promise the score can prove. The interpreter keeps the
word, adapts it to the nearest deliverable thing, schedules it in a named
section, or drops it with a reason and a replacement. The code table in
`scripts/style_targets.py` is the source; this page is its readable copy.

| Style word | Behavior key | Default | Direction | What it measures |
|---|---|---:|---|---|
| melismatic | `melisma` | — | observation | vocal notes per syllable over the whole song |
| belting / soaring chorus | `chorus_lift` | — | observation | chorus mean minus verse mean |
| call and response | `call_response` | — | observation | script helper: full-bar answer and in-bar gap answer ratios are reported separately |
| tender / sparse | `ins_under_vocal` | — | observation | share of sung bars where the instrument also plays |
| backing vocals / choir | — | — | — | two voices cannot carry it; schedule, adapt or drop it and say why |
| microtonal | — | — | — | the score is 12-tone; adapt or drop it and say why |

These four behavior keys are **observation-only** since 0.3.17: there is no default
number and the report never marks them `below`. Every `style.txt` phrase needs
one honest row; `adapted` or `dropped` with what is delivered is normal, and do
not mark a word `kept` just to satisfy the coverage gate. Minimal honest rows:

```json
{"term": "massive choir", "status": "dropped",
 "why": "two voices cannot carry a choir", "replaced_by": "instrument answer line"}
{"term": "melismatic", "status": "adapted", "target": "melisma",
 "why": "short turns on line endings carry the ornament"}
```

After the score, `report.json` carries `style_audit`: each row beside the
measured `melisma_rate`, `chorus_lift`, `call_response` ratios and
`ins_under_vocal`, with `claim_note: "kept_non_notatable"` for a kept word the
score cannot represent. It is a mirror for the judge and owner, not a gate. A `kept` row may name a
behavior key without a number in `targets`; if a number is supplied it is still
measured and reported as an observation. The model is never asked to add notes
to raise a target. `check-brief` rejects an unknown key, a value outside the
table's range, and a `kept` term with neither a behavior key nor a number.

An `adapted` row may name a target, or none. When there is no number to measure,
the `why` must say what is delivered instead: `massive choir` becomes "the
two-voice answer line carries the choir". A word with no number is never
waived; it has a row that says what the score does instead.

When a behavior key has a number it is measured and reported as an observation
(never a `below` verdict for the four observation keys; a `below` row elsewhere
is advice, never a gate and never a reason to refuse delivery). See
`references/gates.md`.
