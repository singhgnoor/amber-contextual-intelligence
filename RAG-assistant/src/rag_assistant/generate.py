"""QA pipeline: retrieve → pre-gate → prompt → LLM → citations → grounding checks → policy."""

from __future__ import annotations

import logging
import time
from typing import Callable, Protocol

from . import __version__
from .citations import (
    Answer, RetrievedChunk, invalid_labels, is_not_found, normalize_citation_groups, remove_labels,
)
from .config import AppConfig
from .llm import call_llm, fit_context, friendly_error
from .prompts import NOT_FOUND_SENTINEL, build_messages

log = logging.getLogger(__name__)

SYSTEM_ID = f"rag_assistant@{__version__}"


class Retriever(Protocol):
    def retrieve(self, question: str, k: int) -> tuple[list[RetrievedChunk], dict[str, float]]: ...


class RAGPipeline:
    """The main product. With grounding.enabled=false (evaluation ablation ABL-1 only) the
    checks and the policy are skipped; otherwise a checker is mandatory."""

    def __init__(self, cfg: AppConfig, retriever: Retriever, llm, checker=None, system: str = SYSTEM_ID):
        if cfg.grounding.enabled and checker is None:
            raise ValueError("grounding.enabled=true requires a grounding checker (LettuceDetect)")
        self.cfg = cfg
        self.retriever = retriever
        self.llm = llm
        self.checker = checker
        self.system = system

    def _num_ctx(self) -> int:
        return self.cfg.llm.active.num_ctx

    def _answer(self, question, text, raw, status, chunks, timings, **kw) -> Answer:
        from .attribution import build_attributions

        verification = kw.pop("verification", None)
        shown = text if status not in ("not_found", "abstained_unverified", "error") else ""
        semantic = self.checker.semantic if self.checker is not None else None
        sources = build_attributions(chunks, shown, verification, semantic)
        return Answer(question=question, text=text, raw_text=raw, status=status, sources=sources,
                      invalid_citations=kw.pop("invalid", []), verification=verification,
                      timings_ms=timings, retried=kw.pop("retried", False), system=self.system, **kw)

    def _generate(self, question, chunks, timings, strict=False, on_token=None):
        kept, dropped = fit_context(question, chunks, self._num_ctx(), self.cfg.llm.num_predict, strict)
        res = call_llm(self.llm, build_messages(question, kept, strict), on_token)
        if timings.get("ttft") is None:  # TTFT of the first generation (a retry doesn't reset it)
            timings["ttft"] = res.ttft_ms
        timings["generate"] = timings.get("generate", 0.0) + res.generate_ms
        return res, kept, [c.chunk_id for c in dropped]

    def _verify(self, question, raw, kept, timings):
        t = time.perf_counter()
        ver = self.checker.check(question, raw, kept)
        timings["verify"] = timings.get("verify", 0.0) + (time.perf_counter() - t) * 1000.0
        for k, v in ver.latency_ms.items():
            timings[f"check_{k}"] = timings.get(f"check_{k}", 0.0) + v
        return ver

    def ask(self, question: str, on_token: Callable[[str], None] | None = None, top_k: int | None = None,
            on_status: Callable[[str], None] | None = None) -> Answer:
        from .grounding.policy import decide, finalize

        t_start = time.perf_counter()
        timings: dict[str, float] = {}
        k = top_k or self.cfg.retrieval.top_k
        model = self.cfg.llm.active.model

        def done() -> None:
            timings["total"] = (time.perf_counter() - t_start) * 1000.0

        try:
            chunks, rt = self.retriever.retrieve(question, k)
            timings.update(rt)
            # PRE-GATE: no LLM call when nothing relevant was retrieved
            if not chunks or max(c.score for c in chunks) < self.cfg.retrieval.min_relevance:
                done()
                return self._answer(question, NOT_FOUND_SENTINEL, "", "not_found", chunks, timings)
            res, kept, dropped = self._generate(question, chunks, timings, on_token=on_token)
            raw = res.text
            if is_not_found(raw):
                done()
                return self._answer(question, NOT_FOUND_SENTINEL, raw, "not_found", kept, timings,
                                    dropped_chunks=dropped, tokens_out=res.tokens_out)
            if not self.cfg.grounding.enabled:  # ablation: dense + pre-gate only
                done()
                invalid = invalid_labels(raw, {c.label for c in kept})
                text = remove_labels(normalize_citation_groups(raw), set(invalid))  # FR-4: no dangling [S#]
                return self._answer(question, text, raw, "answered", kept, timings, invalid=invalid,
                                    dropped_chunks=dropped, tokens_out=res.tokens_out)

            invalid = invalid_labels(raw, {c.label for c in kept})
            ver = self._verify(question, raw, kept, timings)
            thr, max_r = self.cfg.grounding.thresholds, self.cfg.grounding.max_retries
            retries = 0
            action = decide(ver.risk, thr, retries, max_r)
            attempts = [{"raw_text": raw, "risk": ver.risk, "action": action}]
            tokens_out = res.tokens_out or 0
            while action == "retry":
                retries += 1
                if on_status:
                    on_status("Re-checking against sources…")
                chunks2, rt2 = self.retriever.retrieve(question, k + 2)
                for key, v in rt2.items():
                    timings[key] = timings.get(key, 0.0) + v
                res, kept, dropped = self._generate(question, chunks2, timings, strict=True)
                tokens_out += res.tokens_out or 0
                raw = res.text
                if is_not_found(raw):
                    attempts.append({"raw_text": raw, "risk": None, "action": "not_found"})
                    done()
                    return self._answer(question, NOT_FOUND_SENTINEL, raw, "not_found", kept, timings,
                                        retried=True, dropped_chunks=dropped, tokens_out=tokens_out,
                                        attempts=attempts)
                invalid = invalid_labels(raw, {c.label for c in kept})
                ver = self._verify(question, raw, kept, timings)
                action = decide(ver.risk, thr, retries, max_r)
                attempts.append({"raw_text": raw, "risk": ver.risk, "action": action})
            out = finalize(raw, ver, action)
        except Exception as e:  # noqa: BLE001 - surfaced as a friendly message, logged in full
            log.exception("pipeline error")
            done()
            return Answer(question, friendly_error(e, model), "", "error", [], [], None, timings, False, self.system)

        done()
        return self._answer(question, out.text, raw, out.status, kept, timings, invalid=invalid,
                            verification=ver, retried=retries > 0, dropped_chunks=dropped,
                            notes=out.notes, tokens_out=tokens_out or None, attempts=attempts)
