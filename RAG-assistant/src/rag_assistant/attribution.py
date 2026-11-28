"""Source attribution: supporting excerpts (verbatim, ≤300 chars) and display helpers (PRD §7.5)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .citations import EXCERPT_MAX, RetrievedChunk, SourceAttribution, make_source, parse_labels

if TYPE_CHECKING:
    from .grounding.heuristics import SemanticSupport
    from .grounding.types import VerificationResult

_WORD = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_SENT_END = re.compile(r"(?<=[.!?])\s+|\n+")

MARKERS = {"supported": "✅", "mis_cited": "🔁", "unsupported": "⚠️", "non_factual": ""}


def chunk_units(text: str) -> list[tuple[int, int]]:
    """(start, end) ranges of sentences and adjacent sentence pairs; all verbatim substrings."""
    sents: list[tuple[int, int]] = []
    pos = 0
    for m in list(_SENT_END.finditer(text)) + [None]:
        end = m.start() if m else len(text)
        seg = text[pos:end]
        if seg.strip():
            a = pos + (len(seg) - len(seg.lstrip()))
            b = pos + len(seg.rstrip())
            sents.append((a, b))
        pos = m.end() if m else len(text)
    pairs = [(a[0], b[1]) for a, b in zip(sents, sents[1:])]
    return sents + pairs


def _clip(text: str, a: int, b: int) -> str:
    """Verbatim substring text[a:b], at most EXCERPT_MAX chars (cut at a word boundary if possible)."""
    if b - a <= EXCERPT_MAX:
        return text[a:b]
    cut = text[a:a + EXCERPT_MAX]
    sp = cut.rfind(" ")
    return cut[:sp] if sp > EXCERPT_MAX // 2 else cut


def _lexical(a: str, b: str) -> float:
    wa, wb = set(_WORD.findall(a.lower())), set(_WORD.findall(b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / (len(wa) ** 0.5 * len(wb) ** 0.5)


def select_excerpt(chunk_text: str, citing_sentences: list[str],
                   semantic: "SemanticSupport | None" = None) -> str:
    """The chunk sentence(s) most similar to the answer sentences citing this chunk.
    Falls back to the start of the chunk when nothing cites it. Always a verbatim substring."""
    if not citing_sentences:
        return _clip(chunk_text, 0, len(chunk_text))
    units = [(a, b) for a, b in chunk_units(chunk_text) if b > a]
    if not units:
        return _clip(chunk_text, 0, len(chunk_text))
    texts = [chunk_text[a:b] for a, b in units]
    scores = [0.0] * len(units)
    if semantic is not None:
        try:
            for s in citing_sentences:
                vecs = semantic._embed([s] + texts)
                q = vecs[0]
                for i, v in enumerate(vecs[1:]):
                    scores[i] = max(scores[i], float((q * v).sum()))
        except Exception:  # noqa: BLE001 - excerpt selection must never break an answer
            semantic = None
    if semantic is None:
        for s in citing_sentences:
            for i, t in enumerate(texts):
                scores[i] = max(scores[i], _lexical(s, t))
    # prefer the shorter unit on ties (a single sentence over a pair)
    best = max(range(len(units)), key=lambda i: (round(scores[i], 6), -(units[i][1] - units[i][0])))
    a, b = units[best]
    return _clip(chunk_text, a, b)


def _citing_sentences(display_text: str, verification: "VerificationResult | None") -> dict[str, list[str]]:
    """label -> answer sentences (clean text) that cite it in the displayed answer."""
    from .grounding.sentences import prepare

    out: dict[str, list[str]] = {}
    if verification is not None:
        for c in verification.sentences:
            if not c.is_factual or c.verdict == "unsupported":
                continue
            for lab in parse_labels(c.display):
                out.setdefault(lab, []).append(re.sub(r"\[S\d+\]", "", c.display).strip())
        # sentences dropped by the policy are not in display_text; keep only labels still shown
        shown = set(parse_labels(display_text))
        return {k: v for k, v in out.items() if k in shown}
    sents, _ = prepare(display_text)
    for s in sents:
        for lab in s.labels:
            out.setdefault(lab, []).append(s.clean)
    return out


def build_attributions(chunks: list[RetrievedChunk], display_text: str,
                       verification: "VerificationResult | None" = None,
                       semantic: "SemanticSupport | None" = None) -> list[SourceAttribution]:
    citing = _citing_sentences(display_text, verification) if display_text else {}
    cited = set(parse_labels(display_text))
    return [make_source(c, c.label in cited,
                        select_excerpt(c.doc.page_content, citing.get(c.label, []), semantic))
            for c in chunks]


# -- display helpers -------------------------------------------------------------------------
def format_location(src: SourceAttribution) -> str:
    if src.page is not None:
        return f"page {src.page}"
    if src.start_line is not None:
        return f"lines {src.start_line}–{src.end_line}"
    return ""


def source_title(src: SourceAttribution) -> str:
    loc = format_location(src)
    cited = " · cited ✓" if src.cited else ""
    return f"[{src.label}] {src.filename}" + (f" · {loc}" if loc else "") + f" · score {src.score:.2f}{cited}"


def sentence_marker(verdict: str) -> str:
    return MARKERS.get(verdict, "")
