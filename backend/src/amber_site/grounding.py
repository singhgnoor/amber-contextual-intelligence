"""Check every extracted field against the evidence it claims to come from.

Speech: the quote is fuzzy-matched to the transcript after cleanup (ASR writes '35kA', '35 K A', 'thirty
five kay'), then the value is parsed back out of the quote by code. A field survives only if both pass.
Photos: extraction quotes the verbatim reading. Critical fields must also appear in a second, independent
reading, because the first reading is itself model output (checking only against it would be circular).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz

from .normalize import (ParsedValue, compare_codes, norm_code, parse_value, parse_values, simplify_text, values_equal,
                        words_to_numbers)
from .vocab import convert

QUOTE_MIN = 90.0


@dataclass
class Grounded:
    ok: bool
    span_id: str | None
    quote: str | None
    score: float
    reason: str | None = None


def quote_score(quote: str, text: str) -> float:
    q, t = simplify_text(quote), simplify_text(text)
    if not q or not t:
        return 0.0
    if q in t:
        return 100.0
    return float(fuzz.partial_ratio(q, t))


def ground_evidence(evidence: dict[str, Any] | None, spans: dict[str, dict[str, Any]]) -> Grounded:
    """The quote must be found in the cited span; if the model cited the wrong span but the quote is
    in another one, re-point to that span (the words are real, the pointer was off)."""
    if not evidence or not evidence.get("quote"):
        return Grounded(False, None, None, 0.0, "no evidence given")
    quote, sid = evidence["quote"], evidence.get("span_id")
    if sid in spans:
        s = quote_score(quote, spans[sid]["text"])
        if s >= QUOTE_MIN:
            return Grounded(True, sid, quote, s)
    best_id, best = None, 0.0
    for other_id, span in spans.items():
        s = quote_score(quote, span["text"])
        if s > best:
            best_id, best = other_id, s
    if best >= QUOTE_MIN:
        return Grounded(True, best_id, quote, best, "re-pointed to the span that contains the quote")
    return Grounded(False, sid, quote, best, "quote not found in the transcript")


def ground_value(value_text: str | None, evidence: dict[str, Any] | None, spans: dict[str, dict[str, Any]],
                 unit: str | None) -> tuple[Grounded, Any]:
    """Quote must be real AND code must parse the same value out of it. Returns (grounding, parsed)."""
    g = ground_evidence(evidence, spans)
    if not value_text:
        return Grounded(False, g.span_id, g.quote, g.score, "no value"), None
    if not g.ok:
        return g, None
    claimed = parse_value(value_text, None)  # the value with its own unit ('900 mm', '35 kA')
    if claimed is None:
        return Grounded(False, g.span_id, g.quote, g.score, "value could not be parsed"), None
    if claimed.unit is None and unit:
        claimed = ParsedValue(claimed.value, unit, claimed.raw)
    # The number must be in the real transcript text, not just in the model's quote: a fuzzy quote match
    # would accept '35 kA' against a recording that says '25 kA'. Units may differ but must convert.
    said = parse_values(spans[g.span_id]["text"])
    hit = None
    for v in sorted(said, key=lambda v: v.unit != claimed.unit):
        vu = v.unit or claimed.unit
        conv = convert(v.value, vu, claimed.unit)
        if conv is not None and values_equal(conv, claimed.value):
            hit = ParsedValue(v.value, vu, v.raw)
            break
    if hit is None:
        heard = ", ".join(v.raw for v in said) or "no number"
        return Grounded(False, g.span_id, g.quote, g.score,
                        f"value {claimed.value:g} {claimed.unit or ''} is not in the recording (it says: {heard})"), None
    return g, hit


def appears_in_reading(value: str, reading: list[dict[str, Any]]) -> tuple[bool, str]:
    """Is a critical photo value also present in an independent reading? Returns (agreed, how)."""
    target = norm_code(value)
    if not target:
        return False, "empty"
    best = "none"
    for line in reading:
        line_norm = norm_code(line["text"])
        if target in line_norm:
            return True, "exact"
        for token in line["text"].split():
            m = compare_codes(token, value)
            if m.method in {"exact", "normalized"}:
                return True, m.method
            if m.method == "ocr":
                best = "ocr"
    return (best == "ocr"), best


def code_in_text(code: str, text: str) -> bool:
    """A code-like reference ('DB-3C', 'S B two') must literally occur in the source text after cleanup."""
    c = norm_code(words_to_numbers(code))
    return bool(c) and c in norm_code(words_to_numbers(text))
