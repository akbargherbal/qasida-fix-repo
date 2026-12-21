#!/usr/bin/env python3
"""Draft long/short syllable pattern of vocalized Arabic verse. Review by hand."""
import re, sys, unicodedata
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')
SHORT = {'\u064e': 'a', '\u064f': 'u', '\u0650': 'i'}
TANWIN = {'\u064b': 'a', '\u064c': 'u', '\u064d': 'i'}
FATHATAN, SHADDA, SUKUN, DAGGER = '\u064b', '\u0651', '\u0652', '\u0670'
MARKS = set(SHORT) | set(TANWIN) | {SHADDA, SUKUN, DAGGER}
FOREIGN = str.maketrans({'\u06cc': 'ي', '\u06a9': 'ك', '\u06c1': 'ه'})  # other keyboards
PREFIXES = set('وفبكلتأ')
# words written without their long alif: bare spelling -> letter that carries it
HIDDEN = dict.fromkeys(['هذا', 'هذه', 'هذي', 'هذان', 'هذين', 'ذلك', 'ذلكم', 'ذلكما', 'ذلكن'], 0)
HIDDEN |= dict.fromkeys(['لكن', 'لكنه', 'لكنها', 'لكنهم', 'لكني', 'لكنني', 'لكننا', 'لكنك', 'لكنكم'], 0)
HIDDEN |= {'هؤلاء': 0, 'الرحمن': 4, 'الله': 2, 'لله': 1, 'اللهم': 2, 'إله': 1, 'إلهي': 1, 'إلهنا': 1}

def letters(word):
    out = []
    for ch in word:
        if ch in MARKS:
            if out: out[-1][1].add(ch)
        elif '\u0621' <= ch <= '\u064a' and ch != '\u0640' or ch == '\u0671':
            out.append([ch, set()])
    for prev, cur in zip(out, out[1:]):       # رجلاً is رجلًا typed the other way
        if cur[0] in 'اى' and FATHATAN in cur[1] and not prev[1] & set(SHORT):
            cur[1].remove(FATHATAN); prev[1].add(FATHATAN)
    return out

def hidden_alif(ls):
    """Add the dagger alif to common words. Returns True for a stem in HIDDEN."""
    bare = ''.join(c for c, _ in ls)
    for i in range(4):
        if set(bare[:i]) <= PREFIXES and bare[i:] in HIDDEN:
            ls[i + HIDDEN[bare[i:]]][1].add(DAGGER)
            return True
    return False

def phonemes(line):
    s, warn = [], []          # items: ('C', letter) / ('v', vowel) / ('V', vowel)
    def lengthen():
        if s and s[-1][0] == 'v': s[-1] = ('V', s[-1][1]); return True
        return False
    line = unicodedata.normalize('NFKC', line).translate(FOREIGN)
    words = [(w, ls) for w in line.split() if (ls := letters(w))]
    for n, (word, ls) in enumerate(words):
        hidden_alif(ls)
        last_word = n == len(words) - 1
        ana = re.fullmatch('[وف]?أنا', ''.join(c for c, _ in ls))
        for i, (c, m) in enumerate(ls):
            nxt = ls[i + 1] if i + 1 < len(ls) else None
            prev = ls[i - 1] if i else None
            vowel = next((SHORT[x] for x in m if x in SHORT), None)
            tan = next((TANWIN[x] for x in m if x in TANWIN), None)
            prefix = i == 0 or (i == 1 and ls[0][0] in 'وفبك')
            article = c in 'اٱ' and prefix and nxt and nxt[0] == 'ل' and (
                SUKUN in nxt[1] or not (nxt[1] - {SHADDA}))
            # hamzat al-wasl: وَاسْمَعْ، وَاتَّقِ، اِسْمٌ
            after_prefix = i == 1 and ls[0][0] in 'وف' and nxt and i + 2 < len(ls) and (
                SUKUN in nxt[1] or (nxt[0] == 'ت' and SHADDA in nxt[1]))
            if c == 'ٱ' or (c == 'ا' and not (m & set(TANWIN)) and (
                    article or i == 0 or vowel or after_prefix)):
                if vowel and (n or i) and not article:
                    warn.append(f'عُدّت همزة وصل في {word}؛ إن كانت قطعًا فاكتبها أ/إ')
                if not s: s += [('C', 'ء'), ('v', vowel or 'a')]
                elif s[-1][0] == 'C': s.append(('v', 'i'))   # قُمِ اسْمَعْ
                continue
            if c == 'آ': s += [('C', 'ء'), ('V', 'a')]; continue
            bare = not (m - {DAGGER})
            open_prev = bool(prev) and s and s[-1] == ('C', prev[0]) and not (
                prev[1] - {SHADDA})           # consonant whose vowel was not typed
            if c in 'اى' and bare:
                silent = prev and (set(TANWIN) & prev[1]
                                   or (i == len(ls) - 1 and prev[0] == 'و' and not prev[1]))
                if silent: continue
                if ana and not last_word:
                    warn.append(f'ألف «أنا» عُدّت قصيرة في الوصل: {word}'); continue
                if not lengthen() and open_prev: s.append(('V', 'a'))
                continue
            if c == 'و' and bare and s and s[-1] == ('v', 'u'): lengthen(); continue
            if c == 'ي' and bare and s and s[-1] == ('v', 'i'): lengthen(); continue
            if c in 'وي' and bare and open_prev:     # في، دور typed without the vowel
                warn.append(f'{c} عُدّت حرف مد في {word}')
                s.append(('V', 'u' if c == 'و' else 'i')); continue
            if c == 'ل' and bare and nxt and SHADDA in nxt[1]: continue   # sun letter
            s.append(('C', c))
            if SHADDA in m: s.append(('C', c))
            if vowel: s.append(('v', vowel))
            if DAGGER in m and not lengthen(): s.append(('V', 'a'))
            if tan: s += [('v', tan), ('C', 'ن')]
            article_lam = c == 'ل' and i and ls[i - 1][0] in 'اٱ'
            if not m and not article_lam and (
                    nxt and nxt[0] not in 'اىوي' or not nxt and not last_word and c not in 'اىوي'):
                warn.append(f'حرف غير مشكول {c} في {word}')
        # silah of the pronoun ha: بِهِ / لَهُ before a voweled word is long
        if (len(ls) > 1 and not last_word and ls[-1][0] == 'ه' and ls[-1][1] & {'\u064f', '\u0650'}
                and ls[-2][1] & set(SHORT) and DAGGER not in ls[-2][1]
                and words[n + 1][1][0][0] not in 'اٱ'):
            if lengthen(): warn.append(f'أُشبعت هاء {word}؛ راجع إن كانت أصلية')
    return s, warn

def pattern(s):
    out = []
    for i, (kind, _) in enumerate(s):
        if kind == 'C': continue
        closed = i + 1 < len(s) and s[i + 1][0] == 'C' and (i + 2 >= len(s) or s[i + 2][0] == 'C')
        final = i == len(s) - 1          # a short vowel ending the line is sung long
        out.append('–' if kind == 'V' or closed or final else '⏑')
    return ''.join(out)

def clean(line):
    return re.sub(r'\[.*?\]|\.{2,}|…|[،؛؟!.]', ' ', line).strip()

if __name__ == '__main__':
    if len(sys.argv) != 2: sys.exit('usage: syllables.py lyrics.txt')
    for line in open(sys.argv[1], encoding='utf-8-sig'):
        line = clean(line)
        if not line: continue
        s, warn = phonemes(line)
        p = pattern(s)
        print(f'{line}\n   {p}  ({len(p)})' + (f'\n   ! {"; ".join(warn)}' if warn else ''))
