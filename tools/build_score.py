#!/usr/bin/env python3
"""Build score/new.abc for the qasida.

Design goals (see PLAN.md):
- 2/4, L:1/16, Q:1/4=85, 208 bars = 293.6 s.
- one vocal note onset per sung syllable, counted per connected bayt;
- complete 8-unit bars, ties only where a note really crosses a barline;
- instrument replies in full rest bars and chord support at section starts.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
BAR = 8  # 2/4 with L:1/16


def auto(pitches, pat, total):
    """Durations from prosodic pattern (long=4, short=2); lengthen only the final syllable."""
    assert len(pitches) == len(pat), (len(pitches), len(pat), pitches, pat)
    durs = [4 if c == '–' else 2 for c in pat]
    durs[-1] += total - sum(durs)
    assert durs[-1] >= 4 and durs[-1] % 2 == 0, (pitches, durs)
    return list(zip(pitches, durs))


def rest(n):
    return [('z', n)]


def make_bars(events):
    """Split (token, duration) events into bars of 8 sixteenths, tying notes over barlines."""
    bars, cur, rem = [], [], BAR
    for token, dur in events:
        assert dur > 0
        if token == 'z':
            left = dur
            while left > 0:
                take = min(left, rem)
                cur.append(('z', take))
                rem -= take
                left -= take
                if rem == 0:
                    bars.append(cur); cur, rem = [], BAR
            continue
        left = dur
        while left > 0:
            take = min(left, rem)
            left -= take
            rem -= take
            tie = '-' if left > 0 else ''
            cur.append((f'{token}{take}{tie}', None))
            if rem == 0:
                bars.append(cur); cur, rem = [], BAR
    assert rem == BAR, f'incomplete final bar, {rem} units left'
    out = []
    for bar in bars:
        if len(bar) == 1 and bar[0] == ('z', BAR):
            out.append('Z')
        else:
            out.append(' '.join(t if d is None else f'z{d}' for t, d in bar))
    return out


INS_TOKEN = re.compile(r"(?:\[[^\]]+\]|(?:\^\^|\^|__|_|=)?[A-Ga-gz][,']*)(\d*)")


def assert_ins_bars(bars, label):
    """Every instrument bar must consist only of notes/chords/rests or Z and total 8 units."""
    for idx, bar in enumerate(bars, 1):
        if bar == 'Z':
            continue
        pos, total = 0, 0
        for m in INS_TOKEN.finditer(bar):
            assert m.start() == pos, (label, idx, bar, 'unparsed text at', pos)
            pos = m.end()
            total += int(m.group(1) or 1)
        assert pos == len(bar), (label, idx, bar, 'leftover text')
        assert total == BAR, (label, idx, bar, f'{total} units, expected {BAR}')


# Prosodic patterns from syllables.py, checked by hand against the bayts.
P8    = '––⏑–––⏑–'
P8b   = '–⏑–––⏑––'
P9a   = '––⏑–⏑⏑–⏑–'
P9b   = '––⏑–––⏑––'
P9c   = '⏑–⏑–––⏑––'
P9d   = '–⏑–⏑⏑–⏑––'
P9e   = '––⏑–⏑⏑⏑⏑–'
P10a  = '––⏑–⏑⏑–⏑––'
P10b  = '⏑⏑–⏑–––⏑––'
P10c  = '⏑–⏑–⏑⏑–⏑––'
P10d  = '⏑⏑–⏑–⏑⏑–⏑–'
P11   = '––⏑–⏑⏑–⏑–⏑–'
P11b  = '⏑⏑–⏑–⏑⏑–⏑––'
P12   = '––⏑–⏑⏑–⏑–⏑⏑–'
P7    = '⏑–––⏑––'

SECTIONS = []

# 1. intro: Bb Ajam, 9 bars: two sung lines over clean-guitar arpeggios + 1-bar answer.
intro = []
intro += auto(['D','F','G','F','E','D','E','F'], P8, 32)
intro += auto(['D','D','E','F','G','F','E','D','E','D'], P10a, 32) + rest(8)
SECTIONS.append(dict(
    label='intro', key='Bb', vocal=intro,
    ins=['[Bdf]2f2e2d2', '[Bdf]2f2g2a2', '[Bdf]4e2d2', 'c2d2e2f2',
         '[Bdf]2f2e2d2', '[Bdf]2f2g2a2', '[CEG]2g2f2e2', 'd2c2B2D2',
         'f2g2f2e2'],
))

# 2. verse 1: Bb Ajam, 9 bars: 4 + 4 + 1 guitar reply.
v1 = []
v1 += auto(['F','F','G','F','E','F','G','F'], P8, 32)
v1 += auto(['D','D','E','F','E','D','F','E','E','D'], P10a, 32) + rest(8)
SECTIONS.append(dict(label='verse_1', key='Bb', vocal=v1))

# 3. interlude 1: D Hijaz, 3 bars, guitar modulates to the battle colour.
SECTIONS.append(dict(
    label='interlude_1', key='D phr ^F', vocal=None,
    ins=['d2e2^f2g2', 'a2g2^f4', 'e2d2d4'],
))

# 4. chorus 1: Bb Ajam, 18 bars: 4 + reply + 4 + 4 + reply + 4.
c1 = []
c1 += auto(['D','F','G','F','D','F','G','A','G'], P9a, 32) + rest(8)
c1 += auto(['F','G','F','D','F','G','A','G','F'], P9b, 32)
c1 += auto(['F','G','A','G','F','G','A','G','F'], P9a, 32) + rest(8)
c1 += auto(['G','A','B','A','G','F','G','A','G','B'], P10b, 32)
SECTIONS.append(dict(label='chorus_1', key='Bb', vocal=c1))

# 5. verse 2: D Hijaz, 45 bars: five 9-bar bayts (4 + 4 + 1 reply).
#    Bayt 2 has 18 sung syllables in connected recitation: the wasl of الْبِيضَ is elided.
v2 = []
v2 += auto(['D','D','E','^F','G','G','A','G','^F','G','A','D'], P12, 40)
v2 += auto(['A','A','B','A','G','^F','D'], P7, 24) + rest(8)
v2 += auto(['D','D','E','^F','G','G','A','G','^F','D'], P10a, 32)
v2 += auto(['A','G','^F','G','A','G','^F','D'], P8b, 32) + rest(8)
v2 += auto(['G','A','B','A','G','^F','G','A','G','^F'], P10b, 32)
v2 += auto(['D','A','G','^F','G','A','G','^F','D'], P9c, 32) + rest(8)
v2 += auto(['A','A','G','^F','G','A','B','A','G','D'], P10a, 32)   # varied opening
v2 += auto(['A','G','A','B','A','G','^F','G','^F','D'], P10c, 32) + rest(8)
v2 += auto(['D','D','E','^F','G','A','G','^F'], P8, 32)
v2 += auto(['G','A','G','^F','G','A','B','A','G','D'], P10a, 32) + rest(8)
SECTIONS.append(dict(label='verse_2', key='D phr ^F', vocal=v2))

# 6. verse 3: G Nahawand, 44 bars: 9 + 9 + 9 + 8 + 9.
#    L5 and L6 are deliberately varied from the earlier lines with the same patterns.
v3 = []
v3 += auto(['G','G','A','B','A','G','A','B','G'], P9a, 32)
v3 += auto(['G','A','B','A','G','A','B','A','G'], P9b, 32) + rest(8)
v3 += auto(['D','D','G','A','B','A','G','A','B','G'], P10d, 32)
v3 += auto(['G','A','B','A','G','A','B','A','G','A'], P10a, 32) + rest(8)
v3 += auto(['G','F','G','A','B','A','G','A','B','G'], P10d, 32)
v3 += auto(['D','G','A','G','F','G','A','B','G'], P9b, 32) + rest(8)
v3 += auto(['G','A','B','A','G','A','G','A','G'], P9e, 32)
v3 += auto(['D','D','G','A','B','A','G','A','G','D'], P10b, 32)
v3 += auto(['G','A','B','A','G','A','B','A','G','A','G'], P11, 40)
v3 += auto(['A','G','A','B','A','G','A','G','D'], P9d, 32)
SECTIONS.append(dict(label='verse_3', key='Gm', vocal=v3))

# 7. interlude 2: Bb Ajam, 2 bars.
SECTIONS.append(dict(
    label='interlude_2', key='Bb', vocal=None,
    ins=['f2g2a2g2', 'f2d2B4'],
))

# 8. chorus 2: Bb Ajam, 18 bars, higher register and a new final line (C5 peak).
c2 = []
c2 += auto(['F','A','B','A','F','G','A','B','c'], P9a, 32) + rest(8)
c2 += auto(['G','A','G','F','A','B','c','B','A'], P9b, 32)
c2 += auto(['A','B','c','B','A','B','c','B','c'], P9a, 32) + rest(8)
c2 += auto(['A','B','c','B','A','G','A','B','c','B'], P10b, 32)
SECTIONS.append(dict(label='chorus_2', key='Bb', vocal=c2))

# 9. verse 4: G Nahawand, 45 bars: five 9-bar elegiac bayts.
v4 = []
v4 += auto(['D','D','E','F','G','F','E','D','D'], P9a, 32)
v4 += auto(['G','A','B','A','G','A','B','A','G','G'], P10a, 32) + rest(8)
v4 += auto(['D','D','E','F','G','F','E','D','E','F'], P10a, 32)
v4 += auto(['D','G','F','A','G','F','E','D','D','D'], P10c, 32) + rest(8)
v4 += auto(['D','D','E','F','G','F','E','D'], P8, 32)
v4 += auto(['G','F','G','A','B','A','G','A','B','A','G'], P11b, 32) + rest(8)
v4 += auto(['D','G','F','E','D','E','F','G','G'], P9b, 32)
v4 += auto(['D','G','F','A','B','A','G','F','D'], P9c, 32) + rest(8)
v4 += auto(['D','D','E','F','G','F','E','F','G','D'], P10d, 32)
v4 += auto(['G','F','G','A','B','A','G','A','G','G'], P10a, 32) + rest(8)
SECTIONS.append(dict(label='verse_4', key='Gm', vocal=v4))

# 10. interlude 3: Bb Ajam, 2 bars.
SECTIONS.append(dict(
    label='interlude_3', key='Bb', vocal=None,
    ins=['f2g2f2e2', 'd2c2B4'],
))

# 11. outro: Bb Ajam, 13 bars: 4 + reply + 4 + 4-bar clean-guitar tail on Bb.
out = []
out += auto(['D','D','F','E','F','E','D','F','E','D'], P10d, 32) + rest(8)
out += auto(['F','E','F','G','A','G','F','G','F','B'], P10b, 32)
SECTIONS.append(dict(label='outro', key='Bb', vocal=out))

# Instrumental support/replies for vocal sections (1-based bar index -> bar).
# The instrument is silent in all bars not listed here.
FILLS = {
    'verse_1': {1: '[Bdf]8', 5: '[Bdf]8', 9: 'f2g2a2g2'},
    'chorus_1': {1: '[Bdf]8', 5: '[dfb]2f2e2d2', 6: '[Bdf]8', 10: '[Bdf]8',
                 14: '[fgb]2a2g2f2', 15: '[Bdf]8', 18: '[Bdf]8'},
    'verse_2': {1: '[D^Fa]8', 9: 'a2g2^f2d2', 10: '[GBd]8', 18: 'd2e2^f2g2',
                19: '[D^Fa]8', 27: '^f2g2a2^f2', 28: '[GBd]8', 36: 'a2g2^f2d2',
                37: '[D^Fa]8', 45: '[D^Fa]8'},
    'verse_3': {1: '[GBd]8', 9: 'g2a2b2a2', 10: '[Bdf]8', 18: 'd2g2a2b2',
                19: '[GBd]8', 27: 'g2a2b2g2', 28: '[Bdf]8', 36: '[GBd]8',
                44: '[GBd]8'},
    'chorus_2': {1: '[Bdfb]8', 5: '[faf]2a2g2f2', 6: '[Bdfb]8', 10: '[Bdfb]8',
                 14: '[gbd]2b2a2g2', 15: '[Bdfb]8', 18: '[Bdfb]8'},
    'verse_4': {1: '[GBd]8', 9: 'g2f2e2d2', 10: '[Bdf]8', 18: 'b2a2g2f2',
                19: '[GBd]8', 27: 'a2g2f2e2', 28: '[Bdf]8', 36: 'g2f2e2d2',
                37: '[GBd]8', 45: '[GBd]8'},
    'outro': {1: '[Bdf]8', 5: 'd2c2B4', 6: '[Bdf]8'},
}

# Connected-bayt vocal note counts (see PLAN.md and check_score.py --lyrics).
EXPECTED_VOCAL_NOTES = {
    'intro': 18, 'verse_1': 18, 'chorus_1': 37, 'verse_2': 94,
    'verse_3': 96, 'chorus_2': 37, 'verse_4': 96, 'outro': 20,
}
EXPECTED_BARS = {
    'intro': 9, 'verse_1': 9, 'interlude_1': 3, 'chorus_1': 18,
    'verse_2': 45, 'verse_3': 44, 'interlude_2': 2, 'chorus_2': 18,
    'verse_4': 45, 'interlude_3': 2, 'outro': 13,
}


def render():
    lines = ['X:1', 'T:ليس الجمال بمئزر', 'M:2/4', 'L:1/16', 'Q:1/4=85',
             'V: Vocal clef=treble name="Vocal Melody" snm="Vocal"',
             'V: Ins clef=treble name="Ins Melody" snm="Inst."',
             'K:Bb']
    total_bars = 0
    for sec in SECTIONS:
        label = sec['label']
        assert label in EXPECTED_BARS, label
        lines.append(f'% {label}')
        if sec['vocal'] is not None:
            onsets = sum(1 for token, _ in sec['vocal'] if token != 'z')
            assert onsets == EXPECTED_VOCAL_NOTES[label], (label, onsets, EXPECTED_VOCAL_NOTES[label])
            vb = make_bars(sec['vocal'])
            if sec.get('ins') is not None:
                ib = sec['ins']
            else:
                fills = FILLS[label]
                assert all(1 <= k <= len(vb) for k in fills), (label, len(vb), sorted(fills))
                ib = [fills.get(i, 'Z') for i in range(1, len(vb) + 1)]
                if label == 'outro':
                    vb += ['Z'] * 4
                    ib += ['f2g2f2e2', 'd2c2B4', '[Bdf]4e2d2', '[Bdf]8']
            assert len(vb) == len(ib), (label, len(vb), len(ib))
        else:
            ib = sec['ins']
            vb = ['Z'] * len(ib)
        assert_ins_bars(ib, label)
        assert len(vb) == EXPECTED_BARS[label], (label, len(vb), EXPECTED_BARS[label])
        total_bars += len(vb)
        lines.append('V: Vocal')
        lines.append(f"[K:{sec['key']}]" + '|'.join(vb) + '|')
        lines.append('V: Ins')
        lines.append(f"[K:{sec['key']}]" + '|'.join(ib) + '|')
    assert total_bars == 208, total_bars
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    out = render()
    out_path = ROOT / 'score' / 'new.abc'
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out, encoding='utf-8')
    print(f'wrote {out_path} ({out.count("%") - 0} section labels)')
