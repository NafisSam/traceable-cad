"""Text normalisation for Persian / Finglish / English matching, with index maps back to the original text
so every extracted span stays verbatim."""
from __future__ import annotations

import re

ZW = {"‌", "‍", "‎", "‏", "﻿"}
CHAR_MAP = {"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "أ": "ا", "إ": "ا", "آ": "ا", "ؤ": "و", "ـ": ""}
FA_DIGITS = {**{c: str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")}, **{c: str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}}
_SQUASH_SKIP = ZW | {" ", "\t", "\n", "\r", "-", "'", "’"}
_PERSIAN_RE = re.compile(r"[؀-ۿ]")


def norm_char(c: str) -> str:
    c = FA_DIGITS.get(c, c)
    c = CHAR_MAP.get(c, c)
    return c.lower()


def normalize(text: str) -> str:
    """Character-normalised text, ZWNJ -> nothing (so 'می‌کنم' == 'میکنم')."""
    return "".join(norm_char(c) for c in text if c not in ZW)


def squash(text: str) -> tuple[str, list[int]]:
    """Normalised text without whitespace/ZWNJ/hyphens plus a map squashed-index -> original-index."""
    out, idx = [], []
    for i, c in enumerate(text):
        if c in _SQUASH_SKIP:
            continue
        n = norm_char(c)
        for ch in n:
            out.append(ch)
            idx.append(i)
    return "".join(out), idx


def find_all(text: str, phrase: str) -> list[tuple[int, int]]:
    """All (start, end) spans in the ORIGINAL text where `phrase` occurs modulo normalisation."""
    s, m = squash(text)
    p, _ = squash(phrase)
    if not p:
        return []
    out, k = [], s.find(p)
    while k != -1:
        out.append((m[k], m[k + len(p) - 1] + 1))
        k = s.find(p, k + 1)
    return out


def contains(text: str, phrase: str) -> bool:
    return bool(find_all(text, phrase))


def tokens(text: str) -> list[str]:
    return re.findall(r"\w+", normalize(text))


def has_persian(text: str) -> bool:
    return bool(_PERSIAN_RE.search(text))


def to_ascii_digits(text: str) -> str:
    return "".join(FA_DIGITS.get(c, c) for c in text).replace("٫", ".")
