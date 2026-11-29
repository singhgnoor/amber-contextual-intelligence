"""Model-free literal check (ported from RAG-assistant grounding/heuristics.py, extended for site data).

Every number, date and site code in an answer sentence must occur in the text it cites:
- site codes: tags (SB-2, DB-3C), model numbers (VLX-SB3000-50), PO / delivery / task / decision IDs,
  clause numbers (26 24 13 §2.3.C). Compared after removing punctuation and spacing, token-aligned, so
  'SB 2' in a transcript supports 'SB-2', but 'SB-1' never supports 'SB-2' and 'SB-2' never matches inside 'SB-20'.
- numbers: verbatim with boundaries, so 3.1 does not match 3.11 and 35 does not match 350.
A code or number that is not in the cited text is the most common way a fluent answer goes wrong on
site data, and LettuceDetect alone is weakest exactly there.
"""

from __future__ import annotations

import re

from ...normalize import norm_code

_BULLET_PREFIX = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_CLAUSE = re.compile(r"\b\d{2}\s?\d{2}\s?\d{2}(?:\s*§\s*\d+(?:\.[0-9A-Za-z]+)*)?")
_SECTION_SIGN = re.compile(r"§\s*\d+(?:\.[0-9A-Za-z]+)*")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_HYPHEN_CODE = re.compile(r"\b[A-Z][A-Z0-9]{0,7}(?:-[A-Z0-9]+)+\b")
_MIXED_CODE = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{2,}\b")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w])")
_MAX_GRAM = 6


def extract_literals(sentence: str) -> tuple[list[str], list[str]]:
    """(codes, numbers) that must be supported. Codes are removed before numbers are read, so the '2' in
    'SB-2' is checked as part of the code, not as a free-floating number."""
    s = _BULLET_PREFIX.sub("", sentence)
    codes: list[str] = []
    for rx in (_CLAUSE, _SECTION_SIGN, _DATE, _HYPHEN_CODE, _MIXED_CODE):
        for m in rx.findall(s):
            m = m.strip()
            if m and m not in codes:
                codes.append(m)
        s = rx.sub(" ", s)
    numbers: list[str] = []
    for n in _NUMBER.findall(s):
        n = n.rstrip(".,")
        if n and n not in numbers:
            numbers.append(n)
    return codes, numbers


def _grams(text: str) -> set[str]:
    toks = re.findall(r"[A-Za-z0-9]+", text)
    out: set[str] = set()
    for n in range(1, _MAX_GRAM + 1):
        for i in range(len(toks) - n + 1):
            out.add(norm_code("".join(toks[i:i + n])))
    return out


def code_in(code: str, text: str) -> bool:
    c = norm_code(code)
    return bool(c) and c in _grams(text)


def number_in(num: str, text: str) -> bool:
    t = re.sub(r"\s+", " ", text)
    return re.search(rf"(?<![\w.]){re.escape(num)}(?![\w]|[.,]\d)", t) is not None


def literal_check(sentence: str, texts: list[str]) -> tuple[bool, list[str]]:
    """(ok, missing). Each literal must occur in at least one of the texts."""
    codes, numbers = extract_literals(sentence)
    missing = [c for c in codes if not any(code_in(c, t) for t in texts)]
    missing += [n for n in numbers if not any(number_in(n, t) for t in texts)]
    return not missing, missing
