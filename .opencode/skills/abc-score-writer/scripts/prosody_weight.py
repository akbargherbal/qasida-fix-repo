#!/usr/bin/env python3
"""Approximate syllable weight (heavy/light) for an Arabic lyric line.

This is a hint for the line plan, not a validated target.  The tokens are the
ones ``intake_lyrics.syllabify_word`` already produces, so a weight array lines
up one-to-one with ``syl`` and with the ``@line:range`` annotation.  The rules
are lifted from the session-9 prosody probe: a long vowel makes the preceding
syllable heavy, a sukun or tanween makes its own syllable heavy, and a shadda
closes the previous syllable.

Word-level evidence exists on one poem only (Hijaz 1.53, Kurd 1.11, Nahawand
1.38 heavy/light duration ratio), so nothing here is gated.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from intake_lyrics import (  # noqa: E402
    SHADDA, SUKUN, TANWIN, VOWEL_MARKS, WORD_RE, syllabify_word,
)

MARKS = set(VOWEL_MARKS | {SHADDA, SUKUN})
MADD = "اوىي"


def weights(text: str) -> tuple[list[str], list[bool]]:
    """Return ``(tokens, heavy)`` for every syllable in ``text``.

    ``tokens`` is the concatenation of ``syllabify_word`` output in reading
    order; ``heavy[i]`` says whether token ``i`` is heavy.  The token strings
    are returned unchanged so callers can align them with the syllable count.
    """
    tokens: list[str] = []
    heavy: list[bool] = []
    for word in WORD_RE.findall(text):
        word_tokens, _estimated = syllabify_word(word)
        word_tokens = list(word_tokens)
        word_heavy = [False] * len(word_tokens)
        for i, token in enumerate(word_tokens):
            original = token
            if (i > 0 and token and token[0] in MADD
                    and (len(token) == 1 or token[1] not in MARKS)):
                word_heavy[i - 1] = True
                token = token[1:]
            if SUKUN in token or any(ch in TANWIN for ch in token):
                word_heavy[i] = True
            if SHADDA in token and i > 0:
                word_heavy[i - 1] = True
            # Letters after the last diacritic are a coda or a long vowel.
            last = max((k for k, ch in enumerate(token) if ch in MARKS),
                       default=-1)
            if last >= 0 and any(ch.isalpha() for ch in token[last + 1:]):
                word_heavy[i] = True
            word_tokens[i] = original
        tokens += word_tokens
        heavy += word_heavy
    return tokens, heavy


def weight_string(heavy: list[bool]) -> str:
    """Compact ``H``/``L`` form for the line card."""
    return "".join("H" if value else "L" for value in heavy)


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or "قَالَتْ"
    toks, hv = weights(text)
    print(" ".join(toks))
    print(weight_string(hv))
