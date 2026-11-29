"""Model-free literal check (ported from RAG-assistant grounding/heuristics.py, extended for site data).

Every number, date, site code, value-with-unit, comparison and equipment type in an answer sentence must be
supported by the text it cites:
- values with units: '50 kA' needs a cited value that converts to it ('1200 mm' supports '1.2 m'; '50 kA' never
  supports '50 kV')
- comparisons: 'at least' / 'at most' next to a value must match the source's wording for that value
  ('not less than 50 kA' never supports 'at most 50 kA'); a sentence without comparison words isn't held to one
- equipment types: 'chillers' in the sentence must be named in what it cites
  (measured on corrupted answers: LettuceDetect alone misses most flipped comparisons, wrong units and wrong
  equipment in one-line site claims; these checks catch them deterministically)
- site codes: tags (SB-2, DB-3C), model numbers (VLX-SB3000-50), PO / delivery / task / decision IDs,
  clause numbers (26 24 13 §2.3.C). Compared after removing punctuation and spacing, token-aligned, so
  'SB 2' in a transcript supports 'SB-2', but 'SB-1' never supports 'SB-2' and 'SB-2' never matches inside 'SB-20'.
- numbers: verbatim with boundaries, so 3.1 does not match 3.11 and 35 does not match 350.
A code or number that is not in the cited text is the most common way a fluent answer goes wrong on
site data, and LettuceDetect alone is weakest exactly there.
"""

from __future__ import annotations

import re

from ...normalize import norm_code, parse_values, values_equal, words_to_numbers
from ...vocab import TYPE_NAMES, convert, type_pattern

_BULLET_PREFIX = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_CLAUSE = re.compile(r"\b\d{2}\s?\d{2}\s?\d{2}(?:\s*§\s*\d+(?:\.[0-9A-Za-z]+)*)?")
_SECTION_SIGN = re.compile(r"§\s*\d+(?:\.[0-9A-Za-z]+)*")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_HYPHEN_CODE = re.compile(r"\b[A-Z][A-Z0-9]{0,7}(?:-[A-Z0-9]+)+\b")
_MIXED_CODE = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{2,}\b")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w])")
_MAX_GRAM = 6


def _strip_codes(sentence: str) -> tuple[list[str], str]:
    s = _BULLET_PREFIX.sub("", sentence)
    codes: list[str] = []
    for rx in (_CLAUSE, _SECTION_SIGN, _DATE, _HYPHEN_CODE, _MIXED_CODE):
        for m in rx.findall(s):
            m = m.strip()
            if m and m not in codes:
                codes.append(m)
        s = rx.sub(" ", s)
    return codes, s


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


def _values(text: str) -> list[tuple[float, str, str, str]]:
    """(value, unit, raw, comparison) for every number-with-unit in a text (codes removed first)."""
    from ..rules import op_in_quote
    _, rest = _strip_codes(text)
    rest = words_to_numbers(rest)
    return [(pv.value, pv.unit, pv.raw, op_in_quote(rest, pv.raw) or "?") for pv in parse_values(rest) if pv.unit]


def _same_value(a: tuple[float, str], b: tuple[float, str]) -> bool:
    conv = convert(a[0], a[1], b[1])
    return conv is not None and values_equal(conv, b[0])


def literal_check(sentence: str, texts: list[str]) -> tuple[bool, list[str]]:
    """(ok, problems). Each literal must be supported by at least one of the texts."""
    codes, _ = extract_literals(sentence)
    problems = [c for c in codes if not any(code_in(c, t) for t in texts)]

    # values with units, and the comparison words around them
    mine = _values(sentence)
    theirs = [v for t in texts for v in _values(t)]
    consumed: set[str] = set()
    for value, unit, raw, op in mine:
        consumed.add(raw)
        same = [v for v in theirs if _same_value((value, unit), (v[0], v[1]))]
        if not same:
            problems.append(raw)
        elif op in ("gte", "lte") and not any(v[3] == op for v in same):
            words = {"gte": "at least", "lte": "at most"}[op]
            said = {"gte": "at least", "lte": "at most", "eq": "exactly"}.get(same[0][3], "something else")
            problems.append(f"'{words} {raw}' (the source says {said})")

    # bare numbers (not part of a value with a unit)
    _, rest = _strip_codes(sentence)
    rest = words_to_numbers(rest)
    for raw in consumed:
        rest = rest.replace(raw, " ")
    for n in dict.fromkeys(x.rstrip(".,") for x in _NUMBER.findall(rest)):
        if n and not any(number_in(n, t) for t in texts):
            problems.append(n)

    # equipment types named in the sentence must be named in what it cites
    for t, _names in TYPE_NAMES.items():
        m = type_pattern(t).search(sentence)
        if m and not any(type_pattern(t).search(x) for x in texts):
            problems.append(f"'{m.group(0)}'")
    return not problems, problems
