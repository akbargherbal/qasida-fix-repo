#!/usr/bin/env python3
"""Check an ABC score: bar lengths, voice bar counts, duration, habits, lyrics fit."""
import argparse, re, sys
from fractions import Fraction
from collections import Counter
from pathlib import Path
sys.dont_write_bytecode = True
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')
sys.path.insert(0, str(Path(__file__).parent))
from syllables import phonemes, pattern, clean

SEMI = dict(C=0, D=2, E=4, F=5, G=7, A=9, B=11)
FIFTHS = dict(C=0, G=1, D=2, A=3, E=4, B=5, F=-1)
MODES = {'': 0, 'maj': 0, 'ion': 0, 'm': -3, 'min': -3, 'aeo': -3, 'dor': -2,
         'phr': -4, 'lyd': 1, 'mix': -1, 'loc': -5, 'exp': 0}
ACC = {'^^': 2, '^': 1, '=': 0, '_': -1, '__': -2}
PITCH = r"(?:\^\^|\^|__|_|=)?[A-Ga-g][,']*"
TOKEN = re.compile(rf"(\(3)|(<+|>+)|(\[[^\]]*\]|{PITCH}|[zx])(\d*)(/*)(\d*)(-?)")
SINGER = re.compile(r'(voc|voice|sing|صوت|غنا|مغن)', re.I)

def key_signature(text):
    """'Bb', 'Gm', 'D phr ^f' -> {letter: semitone shift}"""
    text = re.sub(r'\w+=\S+', '', text).strip()
    if text in ('', 'none'): return {}
    m = re.fullmatch(r'([A-G])([#b]?)\s*([A-Za-z]*)((?:\s*(?:\^\^|\^|__|_|=)[A-Ga-g])*)', text)
    mode = m[3].lower() if m else None
    if mode is not None and mode != 'm': mode = mode[:3]
    if mode not in MODES: sys.exit(f'unsupported key signature: K:{text}')
    n = FIFTHS[m[1]] + {'#': 7, 'b': -7, '': 0}[m[2]] + MODES[mode]
    if mode == 'exp': n = 0
    key = {c: 1 for c in 'FCGDAEB'[:max(n, 0)]} | {c: -1 for c in 'BEADGCF'[:max(-n, 0)]}
    for acc, letter in re.findall(r'(\^\^|\^|__|_|=)([A-Ga-g])', m[4]): key[letter.upper()] = ACC[acc]
    return key

def parse(path):
    head, data, names = {}, {}, {}      # data[section][voice] = [(bar, key), ...]
    keys, voice, label, seen, in_body = {}, None, 'start', {}, False
    mark, default_key = 0, {}
    for raw in open(path, encoding='utf-8-sig'):
        line = raw.strip()
        if not line or line.startswith('%%'): continue
        if line.startswith('%'):
            if in_body: label, mark = line.lstrip('% ') or label, mark + 1
            continue
        line = line.split('%')[0].strip()
        m = re.match(r'([A-Za-z]):(?![|:])(.*)', line)
        if m:
            f, val = m[1], m[2].strip()
            if f == 'V' and val:
                voice = val.split()[0]
                name = re.search(r'(?:name|nm)="?([^"]*)', val)
                names.setdefault(voice, name[1] if name else '')
            elif not in_body:
                head.setdefault(f, val)
                if f == 'K':
                    in_body, default_key, voice = True, key_signature(val), next(iter(names), '1')
            elif f == 'K': default_key, keys = key_signature(val), {}
            elif f in 'MLQ': sys.exit(f'unsupported: {f}: change inside the tune: {line}')
            continue
        in_body = True
        line = re.sub(r'"[^"]*"|![^!]*!|\+[^+]*\+|\{[^}]*\}|\\$', '', line)
        for part in re.split(r'(\[[A-Za-z]:[^\]]*\])', line):
            field = re.fullmatch(r'\[([A-Za-z]):\s*(.*?)\s*\]', part)
            if field:
                if field[1] == 'V': voice = field[2].split()[0]
                elif field[1] == 'K': keys[voice] = key_signature(field[2])
                elif field[1] in 'MLQ': sys.exit(f'unsupported: {part} change inside the tune')
                continue
            if re.search(r'\|:|:\||::|\|\s*[1-9]|\[[1-9]', part):
                sys.exit(f'unsupported: repeats are not expanded, write them out: {line}')
            part = part.replace('|]', '|').replace('[|', '|')
            for bar in filter(None, (b.strip() for b in part.split('|'))):
                v = voice or '1'
                # the same %label used again is a new section, not more of the first one
                marks = seen.setdefault((v, label), [])
                if mark not in marks: marks.append(mark)
                k = marks.index(mark) + 1
                sec = label if k == 1 else f'{label} ({k})'
                data.setdefault(sec, {}).setdefault(v, []).append((bar, keys.get(v, default_key)))
    return head, data, names

def read(bars, unit_full, where):
    """-> notes (pitch, length in units), bar count, syntax errors, length errors"""
    notes, total, tied, bad, short = [], 0, None, [], []
    for i, (bar, key) in enumerate(bars, 1):
        z = re.fullmatch(r'[ZX](\d*)', bar)
        if z: total += int(z[1] or 1); tied = None; continue
        total += 1
        body = re.sub(r'\((?!\d)|\)|[.~\s]|(?<![A-Za-z])[HLMOPSTuv](?=[\^_=A-Ga-g\[])', '', bar)
        if ''.join(m.group(0) for m in TOKEN.finditer(body)) != body:
            bad.append(f'{where} bar {i}: unsupported syntax (check by hand): {bar}'); continue
        state, events, triplet, broken = {}, [], 0, None
        for trip, arrow, tok, num, slash, den, tie in TOKEN.findall(body):
            if trip: triplet = 3; continue
            if arrow: broken = arrow; continue
            chord = re.findall(rf'({PITCH})(\d*)(/*)(\d*)', tok) if tok.startswith('[') else []
            v = Fraction(int(num or 1))
            if slash: v /= int(den) if den else 2 ** len(slash)
            if chord:                                  # inner length multiplies the outer one
                _, n2, s2, d2 = chord[0]
                v *= Fraction(int(n2 or 1))
                if s2: v /= int(d2) if d2 else 2 ** len(s2)
            if triplet: v *= Fraction(2, 3); triplet -= 1
            if broken and events:
                cut = Fraction(1, 2 ** len(broken))
                long, brief = 2 - cut, cut
                events[-1][1] *= long if broken[0] == '>' else brief
                v *= brief if broken[0] == '>' else long
                broken = None
            where_played, pitches = [], []
            for p in ([c[0] for c in chord] if tok.startswith('[') else [] if tok in 'zx' else [tok]):
                acc, letter, marks = re.fullmatch(r"([_^=]*)([A-Ga-g])([,']*)", p).groups()
                pos = (letter.upper(),
                       (5 if letter.islower() else 4) + marks.count("'") - marks.count(','))
                if acc: state[pos] = ACC[acc]
                where_played.append(pos)
                pitches.append(12 * (pos[1] + 1) + SEMI[pos[0]] + state.get(pos, key.get(pos[0], 0)))
            events.append([tuple(pitches), v, tuple(where_played), tie])
        for pitches, v, pos, tie in events:
            if not pitches: tied = None; continue
            if tied and tied == pos: notes[-1][1] += v
            else:
                if tied: bad.append(f'{where} bar {i}: tie joins different notes')
                notes.append([pitches, v])
            tied = pos if tie else None
        length = sum((e[1] for e in events), Fraction(0))
        if length != unit_full: short.append(f'{where} bar {i}: {length} units, expected {unit_full}')
    return notes, total, bad, short

def timing(head):
    meter = head.get('M', '4/4').strip()
    meter = Fraction({'C': '4/4', 'C|': '2/2'}.get(meter, meter))
    unit = Fraction(head.get('L', '1/8'))
    return meter, unit

def vocal_voice(data, names, asked):
    voices = sorted({v for s in data.values() for v in s})
    hits = [v for v in voices if (v == asked if asked else SINGER.match(v) or SINGER.match(names.get(v, '')))]
    if not hits and not asked and len(voices) == 1: hits = voices
    if len(hits) != 1:
        sys.exit(f'cannot tell which voice sings (voices: {", ".join(voices)}); use --vocal NAME')
    return hits[0]

def check_lyrics(path, sung, melisma, errors):
    """One [tag] per score section, same order. '...' or a blank line ends a verse."""
    blocks = []
    for line in open(path, encoding='utf-8-sig'):
        line = line.strip()
        tag = re.match(r'(\[[^\]]*\])(.*)', line)
        if tag: blocks.append([tag[1], tag[2]])
        elif blocks: blocks[-1][1] += ' ' + (line or '...')
        elif re.search(r'[\u0621-\u064a]', line):
            errors.append(f'lyrics before the first [tag] are not counted: {line}')
    if len(blocks) != len(sung):
        errors.append(f'lyrics have {len(blocks)} [sections], score has {len(sung)}: {", ".join(sung)}')
        return
    for (tag, text), sec in zip(blocks, sung):
        count = 0
        for verse in re.split(r'\.{2,}|…', text):
            verse = clean(verse)
            if not verse: continue
            s, warn = phonemes(verse)
            count += len(pattern(s))
            for w in warn: print(f'  ! {sec}: {w}')
        notes = len(sung[sec])
        print(f'{sec}: syllables={count} vocal notes={notes}')
        if notes < count or (notes > count and not melisma):
            errors.append(f'{sec}: {count} syllables but {notes} vocal notes')

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('score'); ap.add_argument('--old'); ap.add_argument('--lyrics')
    ap.add_argument('--vocal', help='name of the sung voice, if not Vocal/Voice/Singer')
    ap.add_argument('--allow-melisma', action='store_true')
    ap.add_argument('--max-seconds', type=float)
    a = ap.parse_args()
    head, data, names = parse(a.score)
    if not data: sys.exit('no music found in the score')
    meter, unit = timing(head)
    errors, bars_total, parsed = [], 0, {}
    if 'K' not in head: errors.append('no K: header line')
    voices = sorted({v for s in data.values() for v in s})
    for sec, vs in data.items():
        counts = {}
        for v in voices:
            notes, counts[v], bad, short = read(vs.get(v, []), meter / unit, f'{sec}/{v}')
            parsed[sec, v] = notes; errors += bad + short
            rep = Counter(b for b, _ in vs.get(v, []) if not b.startswith('Z')).most_common(1)
            print(f'{sec:12} {v:6} bars={counts[v]:3} notes={len(notes):4} '
                  f'odd={sum(x % 2 == 1 for _, x in notes)} max_repeat={rep[0][1] if rep else 0}')
        if len(set(counts.values())) > 1: errors.append(f'{sec}: bar counts differ {counts}')
        if len({tuple(sorted(b[0][1].items())) for b in vs.values()}) > 1:
            errors.append(f'{sec}: voices are in different keys (missing [K:] in one voice?)')
        bars_total += max(counts.values(), default=0)
    tempo = re.sub(r'"[^"]*"', '', head.get('Q', '')).replace(' ', '')
    q = re.fullmatch(r'(?:(\d+/\d+)=)?(\d+)', tempo)
    if q:
        if not q[1]: print(f'note: Q:{q[2]} has no beat unit, assuming quarter notes (write Q:1/4={q[2]})')
        sec_len = float(bars_total * meter / Fraction(q[1] or '1/4')) * 60 / int(q[2])
        print(f'total bars={bars_total} duration={sec_len:.1f}s')
        if a.max_seconds and sec_len > a.max_seconds: errors.append(f'too long: over {a.max_seconds}s')
    else: errors.append('no readable Q: tempo, duration unknown')
    if a.old:
        old_head, old, _ = parse(a.old)
        old_meter, old_unit = timing(old_head)
        seen = {}
        for sec, vs in old.items():
            for v, bars in vs.items():
                notes, _, bad, _ = read(bars, old_meter / old_unit, f'old {sec}/{v}')
                seen[sec, v] = notes; errors += bad      # a skipped bar would fake a match
        for k in dict.fromkeys([*seen, *parsed]):
            x, y = seen.get(k), parsed.get(k)
            name = '/'.join(k)
            if not x and not y: continue
            if x is None or y is None:
                print(f'{name}: {"added" if x is None else "REMOVED"}'); continue
            p, q_ = [n[0] for n in x], [n[0] for n in y]
            if p != q_:
                i = next((i for i, (b, c) in enumerate(zip(p, q_)) if b != c), min(len(p), len(q_)))
                print(f'{name}: pitches CHANGED from note {i + 1} (notes {len(p)} -> {len(q_)})')
            elif [n[1] * old_unit for n in x] != [n[1] * unit for n in y]:
                print(f'{name}: pitches unchanged, rhythm CHANGED')
            else: print(f'{name}: unchanged')
    if a.lyrics:
        singer = vocal_voice(data, names, a.vocal)
        check_lyrics(a.lyrics, {sec: parsed[sec, singer] for sec in data}, a.allow_melisma, errors)
    print('\n'.join(errors) if errors else 'OK')
    sys.exit(1 if errors else 0)

if __name__ == '__main__': main()
