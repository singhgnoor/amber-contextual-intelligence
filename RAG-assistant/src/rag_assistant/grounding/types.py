"""Verification data types (PRD §5.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Verdict = Literal["supported", "mis_cited", "unsupported", "non_factual"]


@dataclass
class Span:
    start: int  # char offsets into the clean (marker-free) answer
    end: int
    confidence: float
    text: str = ""


@dataclass
class SentenceCheck:
    index: int
    text: str
    is_factual: bool
    cited_labels: list[str]
    citation_valid: bool
    supported_by_cited: bool
    supported_by_retrieved: bool | None
    verdict: Verdict
    corrected_labels: list[str] | None
    reasons: list[str] = field(default_factory=list)
    display: str = ""  # sentence as shown after citation fixes


@dataclass
class VerificationResult:
    risk: float
    sentences: list[SentenceCheck]
    spans_vs_cited: list[Span]
    spans_vs_retrieved: list[Span]
    truncated: bool
    latency_ms: dict[str, float]
    retrieved_check_skipped: bool = False

    @property
    def n_factual(self) -> int:
        return sum(s.is_factual for s in self.sentences)

    @property
    def n_unsupported(self) -> int:
        return sum(s.verdict == "unsupported" for s in self.sentences)
