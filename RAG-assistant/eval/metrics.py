"""Retrieval / answer metrics (PRD §8.8). Pure functions, unit-tested on hand-computed examples."""

from __future__ import annotations

import re
from typing import Iterable, Mapping

_SURROUND = ".,;:!?()[]{}\"'`*_“”‘’"
_NUM_RE = re.compile(r"v?\d+(?:\.\d+)*")


def normalize(text: str) -> str:
    """Lowercase, collapse whitespace, strip punctuation around tokens but keep it inside
    code-like tokens (e.g. `uv_build>=0.13.0,<0.14`, `--no-dev`, `~/.local/bin`)."""
    text = (text or "").replace("–", "-").replace("—", "-").replace(" ", " ").lower()
    toks = []
    for tok in text.split():
        t = tok.strip(_SURROUND)
        if t:
            toks.append(t)
    return " ".join(toks)


def _pattern(fact: str) -> re.Pattern:
    f = normalize(fact)
    pat = re.escape(f)
    if _NUM_RE.fullmatch(f):
        # numbers: not part of a longer number (3.1 must not match 3.11; 13 not inside 0.13.0)
        return re.compile(rf"(?<![\d.]){pat}(?!\d|\.\d)")
    if re.match(r"\w", f):
        pat = r"(?<![\w-])" + pat  # left boundary only: "shell profile" matches "shell profiles"
    return re.compile(pat)


def fact_present(fact: str, text: str) -> bool:
    return _pattern(fact).search(normalize(text)) is not None


def key_fact_accuracy(answer: str, key_facts: Iterable[str]) -> int | None:
    """1 if every key fact appears in the answer after normalisation, else 0 (None if no facts)."""
    facts = list(key_facts)
    if not facts:
        return None
    return int(all(fact_present(f, answer) for f in facts))


# -- retrieval ---------------------------------------------------------------------------------
def matches_gold(chunk: Mapping, gold: Mapping) -> bool:
    """Same `source`, and the same `page` if the gold source specifies one."""
    if chunk.get("source") != gold.get("source"):
        return False
    return gold.get("page") is None or chunk.get("page") == gold.get("page")


def hit_at_k(retrieved: list[Mapping], gold: list[Mapping]) -> int | None:
    if not gold:
        return None
    return int(any(matches_gold(c, g) for c in retrieved for g in gold))


def recall_at_k(retrieved: list[Mapping], gold: list[Mapping]) -> float | None:
    if not gold:
        return None
    covered = sum(1 for g in gold if any(matches_gold(c, g) for c in retrieved))
    return covered / len(gold)


def mrr(retrieved: list[Mapping], gold: list[Mapping]) -> float | None:
    if not gold:
        return None
    for rank, c in enumerate(retrieved, 1):
        if any(matches_gold(c, g) for g in gold):
            return 1.0 / rank
    return 0.0


# -- citations ---------------------------------------------------------------------------------
def citation_validity(cited_labels: list[str], retrieved_labels: list[str]) -> float | None:
    """Fraction of citation mentions in the raw answer that map to retrieved chunks."""
    if not cited_labels:
        return None
    valid = set(retrieved_labels)
    return sum(1 for lab in cited_labels if lab in valid) / len(cited_labels)


def citation_precision(cited_chunks: list[Mapping], gold: list[Mapping]) -> float | None:
    """Fraction of (valid, distinct) cited chunks that match a gold source."""
    if not cited_chunks or not gold:
        return None
    return sum(1 for c in cited_chunks if any(matches_gold(c, g) for g in gold)) / len(cited_chunks)


# -- rates ---------------------------------------------------------------------------------------
def relative_reduction(rate_baseline: float, rate_system: float) -> float | None:
    """(rate_KW - rate_PROD) / rate_KW; None when the baseline rate is 0."""
    if rate_baseline == 0:
        return None
    return (rate_baseline - rate_system) / rate_baseline
