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

from .normalize import compare_codes, norm_code, parse_value, simplify_text, values_equal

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
    claimed = parse_value(value_text, unit, allow_unitless=True)
    in_quote = parse_value(g.quote or "", unit or (claimed.unit if claimed else None), allow_unitless=unit is None)
    if claimed is None or in_quote is None:
        return Grounded(False, g.span_id, g.quote, g.score, "value could not be parsed from the quote"), None
    if not values_equal(claimed.value, in_quote.value):
        return Grounded(False, g.span_id, g.quote, g.score,
                        f"value {claimed.value:g} does not match the quote ({in_quote.value:g})"), None
    return g, in_quote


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
