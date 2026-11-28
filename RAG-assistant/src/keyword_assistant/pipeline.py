"""BM25 → same prompt → same LLM → citations. No pre-gate, no grounding checks, no retry,
no citation correction: the raw answer is shown with its citations and sources."""

from __future__ import annotations

import logging
import re
import time
from typing import Callable

from rag_assistant.attribution import select_excerpt
from rag_assistant.citations import (
    Answer, RetrievedChunk, invalid_labels, is_not_found, label_chunks, make_source, parse_labels,
)
from rag_assistant.config import AppConfig
from rag_assistant.llm import call_llm, fit_context, friendly_error, make_llm
from rag_assistant.prompts import NOT_FOUND_SENTINEL, build_messages

from . import __version__
from .bm25_index import KeywordIndex, get_or_build

log = logging.getLogger(__name__)

SYSTEM_ID = f"keyword_assistant@{__version__}"
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


class BM25Retriever:
    def __init__(self, index: KeywordIndex):
        self.index = index

    def retrieve(self, question: str, k: int) -> tuple[list[RetrievedChunk], dict[str, float]]:
        t = time.perf_counter()
        hits = self.index.search(question, k)
        return label_chunks(hits), {"bm25_search": (time.perf_counter() - t) * 1000.0}


def _sources(chunks: list[RetrievedChunk], text: str):
    """Sources with excerpts chosen by lexical similarity to the sentences citing each chunk."""
    citing: dict[str, list[str]] = {}
    for s in _SENT_SPLIT.split(text or ""):
        for lab in parse_labels(s):
            citing.setdefault(lab, []).append(re.sub(r"\[\s*S\d+[^\]]*\]", "", s).strip())
    cited = set(parse_labels(text or ""))
    return [make_source(c, c.label in cited, select_excerpt(c.doc.page_content, citing.get(c.label, [])))
            for c in chunks]


class KeywordPipeline:
    def __init__(self, cfg: AppConfig, retriever, llm, system: str = SYSTEM_ID):
        self.cfg = cfg
        self.retriever = retriever
        self.llm = llm
        self.system = system

    def ask(self, question: str, on_token: Callable[[str], None] | None = None, top_k: int | None = None,
            **_ignored) -> Answer:
        t0 = time.perf_counter()
        timings: dict[str, float] = {}
        k = top_k or self.cfg.retrieval.top_k
        try:
            chunks, rt = self.retriever.retrieve(question, k)
            timings.update(rt)
            timings["search"] = rt.get("bm25_search", 0.0)
            kept, dropped = fit_context(question, chunks, self.cfg.llm.active.num_ctx, self.cfg.llm.num_predict)
            res = call_llm(self.llm, build_messages(question, kept), on_token)
            timings["ttft"] = res.ttft_ms
            timings["generate"] = res.generate_ms
        except Exception as e:  # noqa: BLE001
            log.exception("keyword pipeline error")
            timings["total"] = (time.perf_counter() - t0) * 1000.0
            return Answer(question, friendly_error(e, self.cfg.llm.active.model), "", "error", [], [], None,
                          timings, False, self.system)
        raw = res.text
        timings["total"] = (time.perf_counter() - t0) * 1000.0
        common = dict(question=question, raw_text=raw, invalid_citations=invalid_labels(raw, {c.label for c in kept}),
                      verification=None, timings_ms=timings, retried=False, system=self.system,
                      dropped_chunks=[c.chunk_id for c in dropped], tokens_out=res.tokens_out)
        if is_not_found(raw):
            return Answer(text=NOT_FOUND_SENTINEL, status="not_found", sources=_sources(kept, ""), **common)
        return Answer(text=raw, status="answered", sources=_sources(kept, raw), **common)


def build_keyword_pipeline(cfg: AppConfig, llm=None, force: bool = False) -> KeywordPipeline:
    index, _, _ = get_or_build(cfg, force=force)
    return KeywordPipeline(cfg, BM25Retriever(index), llm or make_llm(cfg))
