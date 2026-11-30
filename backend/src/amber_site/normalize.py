"""Code and value normalisation. Pure functions, no I/O.

- Codes: 'DB-3C', 'db 3c', 'DB3C' all become 'DB3C'. FTS5 would split these, so exact lookup uses this.
- OCR skeletons: 0/O/Q, 1/I/L, 5/S, 8/B, 2/Z, 6/G collapse together so a misread nameplate can still be
  matched, at a lower confidence and never silently.
- Spoken values: 'thirty-five K A', '35kA', '35 kay' all parse to (35.0, 'kA').
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .vocab import canonical_unit


def norm_code(text: str | None) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[^A-Z0-9]", "", text.upper())


_SKELETON = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


def ocr_skeleton(code: str) -> str:
    """Collapse characters OCR commonly confuses. Compare skeletons only *after* exact match fails."""
    return norm_code(code).translate(_SKELETON)


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


@dataclass(frozen=True)
class CodeMatch:
    method: str  # exact | normalized | ocr | fuzzy | none
    score: float
    distance: int


def compare_codes(observed: str | None, expected: str | None) -> CodeMatch:
    """How well an observed code (spoken/OCR) matches an expected one."""
    if not observed or not expected:
        return CodeMatch("none", 0.0, 99)
    if observed.strip() == expected.strip():
        return CodeMatch("exact", 1.0, 0)
    o, e = norm_code(observed), norm_code(expected)
    if o == e:
        return CodeMatch("normalized", 0.95, 0)
    if ocr_skeleton(o) == ocr_skeleton(e):
        return CodeMatch("ocr", 0.85, edit_distance(o, e))
    d = edit_distance(o, e)
    if d == 1:
        return CodeMatch("fuzzy", 0.6, d)
    if d == 2:
        return CodeMatch("fuzzy", 0.35, d)
    return CodeMatch("none", 0.0, d)


# ------------------------------------------------------------------ number words

_UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
          "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "a": 1, "an": 1}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1000}
_NUMBER_WORD = set(_UNITS) | set(_TENS) | set(_SCALES) | {"and", "point", "half"}


def words_to_numbers(text: str) -> str:
    """'twenty metres', 'thirty-five kA', 'one point two metre' -> '20 metres', '35 kA', '1.2 metre'.
    Words 'a'/'an' only count when followed by a scale word ('a hundred')."""
    tokens = re.findall(r"[A-Za-z]+|[^A-Za-z]+", text.replace("-", " - "))
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        starts = low in _UNITS or low in _TENS
        if low in {"a", "an"}:
            nxt = _next_word(tokens, i)
            starts = nxt in _SCALES
        if not starts:
            out.append(tok)
            i += 1
            continue
        total, current, j, last_word_idx = 0, 0, i, i
        decimal: list[str] | None = None
        while j < len(tokens):
            t = tokens[j].lower()
            if t.strip() in {"", "-"}:
                j += 1
                continue
            if decimal is not None and t in _UNITS and _UNITS[t] < 10 and t not in {"a", "an"}:
                decimal.append(str(_UNITS[t]))
            elif t in _UNITS:
                current += _UNITS[t]
            elif t in _TENS:
                current += _TENS[t]
            elif t in _SCALES:
                current = max(current, 1) * _SCALES[t]
                if _SCALES[t] >= 1000:
                    total, current = total + current, 0
            elif t == "and" and j > i:
                pass
            elif t == "point" and decimal is None:
                decimal = []
            elif t == "half" and j > i:
                current += 0.5
            else:
                break
            last_word_idx = j
            j += 1
        value = total + current
        text_val = (f"{int(value)}" if float(value).is_integer() else f"{value}")
        if decimal:
            text_val = f"{int(value)}.{''.join(decimal)}"
        out.append(text_val)
        # keep the whitespace that followed the last number word
        i = last_word_idx + 1
    return re.sub(r"(\d) - (\d)", r"\1-\2", "".join(out)).replace(" - ", "-")


def _next_word(tokens: list[str], i: int) -> str | None:
    for t in tokens[i + 1:]:
        if t.strip():
            return t.lower() if t.isalpha() else None
    return None


# ------------------------------------------------------------------ values with units

_UNIT_PATTERN = (r"kilo\s?watts?|k\s?v\s?a|kva|k\s?w|kw|mw|k\s?a\b|ka\b|kay\b|kilo\s?amps?|amps?\b|amperes?|a\b|kv\b|volts?|v\b|"
                 r"millimet(?:re|er)s?|mm\b|cm\b|met(?:re|er)s?|mtrs?|m\b|feet|foot|ft\b|minutes?|mins?\b|each\b|ea\b|nos?\b|pcs\b|units?\b")
_VALUE_RE = re.compile(rf"(?<![\w.])(\d+(?:\.\d+)?)\s*({_UNIT_PATTERN})?", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedValue:
    value: float
    unit: str | None
    raw: str


def parse_values(text: str) -> list[ParsedValue]:
    """All number(+unit) mentions in a quote, after turning number words into digits."""
    clean = words_to_numbers(text)
    out = []
    for m in _VALUE_RE.finditer(clean):
        unit = canonical_unit(re.sub(r"\s+", " ", m.group(2)).strip()) if m.group(2) else None
        out.append(ParsedValue(float(m.group(1)), unit, m.group(0).strip()))
    return out


def parse_value(text: str, expect_unit: str | None = None, allow_unitless: bool = False) -> ParsedValue | None:
    """The value in a quote whose unit matches `expect_unit`. A bare number ('three weeks') is never
    read as a kA value unless the caller allows unitless values and it is the only number."""
    vals = parse_values(text)
    if not vals:
        return None
    if expect_unit:
        want = canonical_unit(expect_unit)
        for v in vals:
            if v.unit == want:
                return v
        unitless = [v for v in vals if v.unit is None]
        if allow_unitless and len(unitless) == 1 and len(vals) == 1:
            return ParsedValue(unitless[0].value, want, unitless[0].raw)
        return None
    return vals[0]


def values_equal(a: float | None, b: float | None, tol: float = 1e-6) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def simplify_text(text: str) -> str:
    """Lowercase, numbers-as-digits, punctuation stripped, spaces collapsed. Used for fuzzy quote checks."""
    t = words_to_numbers(unicodedata.normalize("NFKC", text)).lower()
    t = re.sub(r"(\d)\s*k\s*a\b", r"\1ka", t)
    t = re.sub(r"[^a-z0-9.]+", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    return re.sub(r"\s+", " ", t).strip()
