"""Shared answer types, [S#] citation parsing/validation and source attribution objects.

Shared with the keyword assistant: must not import rag_assistant.grounding or .retrieval.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from langchain_core.documents import Document

from .prompts import NOT_FOUND_SENTINEL

if TYPE_CHECKING:  # type-only import; no runtime dependency on grounding
    from .grounding.types import VerificationResult

EXCERPT_MAX = 300

# [S1]  [S1][S3]  [S1, S3]  [S1,S3]
_CITE_GROUP_RE = re.compile(r"\[\s*(S\d+(?:\s*[,;]\s*S\d+)*)\s*\]")
_LABEL_RE = re.compile(r"S\d+")


@dataclass
class RetrievedChunk:
    label: str  # "S1".. in rank order
    doc: Document
    score: float

    @property
    def chunk_id(self) -> str:
        return self.doc.metadata["chunk_id"]


def label_chunks(pairs: list[tuple[Document, float]]) -> list[RetrievedChunk]:
    """Sort by score (desc, stable) and label S1..Sk."""
    ranked = sorted(pairs, key=lambda p: -p[1])
    return [RetrievedChunk(f"S{i + 1}", d, float(s)) for i, (d, s) in enumerate(ranked)]


@dataclass
class SourceAttribution:
    label: str
    chunk_id: str
    filename: str
    source: str
    page: int | None
    start_line: int | None
    end_line: int | None
    score: float
    excerpt: str
    cited: bool
    text: str = ""  # full chunk text (for the "show full chunk" toggle and the judges)
    section: str | None = None

    @property
    def location(self) -> str:
        if self.page is not None:
            return f"page {self.page}"
        if self.start_line is not None:
            return f"lines {self.start_line}–{self.end_line}"
        return ""


@dataclass
class Answer:
    question: str
    text: str
    raw_text: str
    status: Literal["answered", "answered_flagged", "not_found", "abstained_unverified", "error"]
    sources: list[SourceAttribution]
    invalid_citations: list[str]
    verification: "VerificationResult | None"
    timings_ms: dict[str, float]
    retried: bool
    system: str
    dropped_chunks: list[str] = field(default_factory=list)  # removed by the prompt-overflow guard
    notes: list[str] = field(default_factory=list)  # user-facing notes (e.g. "parts were removed")
    tokens_out: int | None = None
    attempts: list[dict] = field(default_factory=list)  # per generation: raw_text, risk, action


def _norm(s: str) -> str:
    s = s.strip().strip("\"'`*_ ").strip()
    s = re.sub(r"\s+", " ", s).lower()
    return s.rstrip(".! ")


_SENTINEL_NORM = _norm(NOT_FOUND_SENTINEL)


def is_not_found(text: str) -> bool:
    """True if the model answered with the not-found sentinel (case/whitespace-insensitive)."""
    t = _CITE_GROUP_RE.sub("", text or "")
    return _norm(t) == _SENTINEL_NORM


def parse_labels(text: str) -> list[str]:
    """All cited labels in order of first appearance (deduplicated)."""
    seen: dict[str, None] = {}
    for m in _CITE_GROUP_RE.finditer(text or ""):
        for lab in _LABEL_RE.findall(m.group(1)):
            seen.setdefault(lab, None)
    return list(seen)


def all_label_mentions(text: str) -> list[str]:
    """Every cited label occurrence (with repeats), for citation-validity metrics."""
    out = []
    for m in _CITE_GROUP_RE.finditer(text or ""):
        out.extend(_LABEL_RE.findall(m.group(1)))
    return out


def invalid_labels(text: str, valid: set[str]) -> list[str]:
    return [lab for lab in parse_labels(text) if lab not in valid]


def remove_labels(text: str, labels: set[str]) -> str:
    """Drop the given labels from citation groups; drop groups that become empty."""
    def repl(m: re.Match) -> str:
        keep = [lab for lab in _LABEL_RE.findall(m.group(1)) if lab not in labels]
        return "".join(f"[{lab}]" for lab in keep)

    return tidy_punctuation(_CITE_GROUP_RE.sub(repl, text))


def tidy_punctuation(text: str) -> str:
    """Fix spacing / duplicate periods left after markers are removed ('retry. .' -> 'retry.')."""
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)
    return re.sub(r"(?<![.])([.!?])\.(?!\.)", r"\1", out)


def normalize_citation_groups(text: str) -> str:
    """Rewrite [S1, S3] as [S1][S3] so every displayed marker has the same form."""
    return _CITE_GROUP_RE.sub(lambda m: "".join(f"[{lab}]" for lab in _LABEL_RE.findall(m.group(1))), text)


def default_excerpt(text: str) -> str:
    """Start of the chunk, ≤ EXCERPT_MAX chars (verbatim prefix)."""
    return text[:EXCERPT_MAX]


def make_source(rc: RetrievedChunk, cited: bool, excerpt: str | None = None) -> SourceAttribution:
    md = rc.doc.metadata
    return SourceAttribution(
        label=rc.label, chunk_id=md["chunk_id"], filename=md["filename"], source=md["source"],
        page=md.get("page"), start_line=md.get("start_line"), end_line=md.get("end_line"),
        score=rc.score, excerpt=excerpt if excerpt is not None else default_excerpt(rc.doc.page_content),
        cited=cited, text=rc.doc.page_content, section=md.get("section"),
    )


def build_sources(chunks: list[RetrievedChunk], display_text: str) -> list[SourceAttribution]:
    cited = set(parse_labels(display_text))
    return [make_source(c, c.label in cited) for c in chunks]
