#!/usr/bin/env python3
"""Build lyrics/tagged.txt from lyrics/lyrics.txt.

One tag per score section, in score order:
Intro, Verse 1, Interlude 1, Chorus, Verse 2, Verse 3, Interlude 2,
Chorus, Verse 4, Interlude 3, Outro.

The user's original tags are preserved for existing blocks (the bracketed
English text is a low-priority Suno hint). Neutral tags are added for the
three interludes that exist in the score but not in the lyric file.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
raw = (ROOT / 'lyrics' / 'lyrics.txt').read_text(encoding='utf-8')
blocks = []
cur = None
for line in raw.splitlines():
    s = line.strip()
    if not s:
        continue
    if s.startswith('['):
        cur = [s, []]
        blocks.append(cur)
    elif cur is not None:
        cur[1].append(s)
assert len(blocks) == 8, f'expected 8 original blocks, got {len(blocks)}'
intro, v1, chorus, v2, v3, chorus_b, v4, outro = blocks

out = []


def add(block=None, tag=None):
    out.append(tag if tag is not None else block[0])
    if block is not None:
        out.extend(block[1])
    out.append('')


add(intro)
add(v1)
add(None, '[Interlude 1 | instrumental]')
add(chorus)
add(v2)
add(v3)
add(None, '[Interlude 2 | instrumental]')
add(chorus_b)
add(v4)
add(None, '[Interlude 3 | instrumental]')
add(outro)

target = ROOT / 'lyrics' / 'tagged.txt'
target.write_text('\n'.join(out), encoding='utf-8')
print(f'wrote {target} ({sum(1 for x in out if x.startswith("["))} tags)')
