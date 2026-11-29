"""Retrieval and answer metrics (ported from RAG-assistant eval/metrics.py). Pure functions.

Gold sources here are clause citations ('Spec 26 24 13 §2.3.C') rather than file/page pairs: a retrieved
hit matches a gold item when its citation key is equal.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_SURROUND = ".,;:!?()[]{}\"'`*_“”‘’"
_NUM_RE = re.compile(r"v?\d+(?:\.\d+)*")


def normalize(text: str) -> str:
    """Lowercase, collapse whitespace, strip punctuation around tokens but keep it inside code-like tokens."""
    text = (text or "").replace("–", "-").replace("—", "-").replace(" ", " ").lower()
    return " ".join(t for t in (tok.strip(_SURROUND) for tok in text.split()) if t)


def _pattern(fact: str) -> re.Pattern:
    f = normalize(fact)
    pat = re.escape(f)
    if _NUM_RE.fullmatch(f):  # numbers: not part of a longer number (3.1 must not match 3.11)
        return re.compile(rf"(?<![\d.]){pat}(?!\d|\.\d)")
    if re.match(r"\w", f):
        pat = r"(?<![\w-])" + pat
    return re.compile(pat)


def fact_present(fact: str, text: str) -> bool:
    return _pattern(fact).search(normalize(text)) is not None


def key_fact_accuracy(answer: str, key_facts: Iterable[str]) -> int | None:
    """1 if every key fact appears in the answer, else 0 (None if there are no facts)."""
    facts = list(key_facts)
    if not facts:
        return None
    return int(all(fact_present(f, answer) for f in facts))


def hit_at_k(retrieved: list[str], gold: list[str], k: int) -> int | None:
    if not gold:
        return None
    return int(any(r in gold for r in retrieved[:k]))


def recall_at_k(retrieved: list[str], gold: list[str], k: int) -> float | None:
    if not gold:
        return None
    return sum(1 for g in gold if g in retrieved[:k]) / len(gold)


def mrr(retrieved: list[str], gold: list[str]) -> float | None:
    if not gold:
        return None
    for i, r in enumerate(retrieved, start=1):
        if r in gold:
            return 1.0 / i
    return 0.0


def citation_validity(cited: list[str], available: list[str]) -> float | None:
    """Share of cited labels that point at a source that exists."""
    if not cited:
        return None
    return sum(1 for c in cited if c in available) / len(cited)


def citation_precision(cited: list[str], gold: list[str]) -> float | None:
    """Share of cited sources that are gold sources."""
    if not cited:
        return None
    return sum(1 for c in cited if c in gold) / len(cited)


def relative_reduction(rate_baseline: float | None, rate_system: float | None) -> float | None:
    if rate_baseline is None or rate_system is None or rate_baseline == 0:
        return None
    return (rate_baseline - rate_system) / rate_baseline
