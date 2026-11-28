"""Runs checks C1 (citation integrity), C2 (answer vs cited text) and C3 (answer vs all
retrieved chunks), builds per-sentence verdicts, re-attributes mis-cited sentences, and
computes the risk score (PRD §7.4)."""

from __future__ import annotations

import logging
import re
import time

from langchain_core.embeddings import Embeddings

from ..citations import RetrievedChunk, is_not_found, remove_labels, tidy_punctuation
from ..config import GroundingCfg
from .heuristics import SemanticSupport, literal_check
from .lettuce import Detector
from .sentences import PreparedSentence, prepare
from .types import SentenceCheck, Span, VerificationResult

log = logging.getLogger(__name__)

_CITE_RE = re.compile(r"\[\s*S\d+(?:\s*[,;]\s*S\d+)*\s*\]")


def _counts(sp: Span, min_conf: float) -> bool:
    """A detector span counts if it is confident enough AND contains a letter or digit:
    spans of bare punctuation (a quote, a backtick, a bracket) cannot be a factual claim."""
    return sp.confidence >= min_conf and bool(re.search(r"[A-Za-z0-9]", sp.text or ""))


def _overlaps(sp: Span, s: PreparedSentence) -> bool:
    return sp.start < s.clean_end and sp.end > s.clean_start


def with_labels(text: str, labels: list[str]) -> str:
    """Remove all markers from a sentence and put `labels` before its final punctuation."""
    base = tidy_punctuation(_CITE_RE.sub("", text)).rstrip()
    if not labels:
        return base
    marks = "".join(f"[{lab}]" for lab in labels)
    if base.rstrip().endswith("```"):
        return f"{base} {marks}"
    m = re.search(r"([.!?;:]+)$", base)
    if m:
        return f"{base[:m.start()].rstrip()} {marks}{m.group(1)}"
    return f"{base} {marks}"


class GroundingChecker:
    def __init__(self, cfg: GroundingCfg, detector: Detector, embeddings: Embeddings):
        self.cfg = cfg
        self.detector = detector
        self.semantic = SemanticSupport(embeddings)

    # -- LettuceDetect calls with the PRD's long-input rule ---------------------------
    def _fit(self, chunks: list[RetrievedChunk], question: str, answer: str) -> tuple[list[RetrievedChunk], bool]:
        """Drop lowest-scored chunks until context + answer fit the detector window."""
        kept = sorted(chunks, key=lambda c: -c.score)
        truncated = False
        while len(kept) > 1 and self.detector.count_tokens(
                [c.doc.page_content for c in kept], question, answer) > self.detector.max_length:
            kept.pop()
            truncated = True
        if kept and self.detector.count_tokens([c.doc.page_content for c in kept], question, answer) > \
                self.detector.max_length:
            truncated = True  # a single chunk is still too long; the detector truncates it
        return kept, truncated

    def _detect(self, chunks, question, clean) -> tuple[list[Span], bool]:
        ctx, truncated = self._fit(chunks, question, clean)
        spans = self.detector.predict_spans([c.doc.page_content for c in ctx], question, clean)
        return spans, truncated

    # -- main ----------------------------------------------------------------------------
    def check(self, question: str, answer: str, chunks: list[RetrievedChunk]) -> VerificationResult:
        lat = {"heuristics": 0.0, "lettuce_cited": 0.0, "lettuce_retrieved": 0.0}
        sents, clean = prepare(answer)
        by_label = {c.label: c for c in chunks}
        factual = [s for s in sents if s.is_factual]
        tau = self.cfg.sim_threshold
        min_conf = self.cfg.span_min_confidence
        truncated = False

        if factual:
            t = time.perf_counter()
            self.semantic.warm([s.clean for s in factual], [c.doc.page_content for c in chunks])
            lat["heuristics"] += (time.perf_counter() - t) * 1000.0

        # C1: citation integrity
        c1 ={s.index: bool(s.labels) and all(lab in by_label for lab in s.labels) for s in factual}

        # C2a: LettuceDetect call A, context = all chunks cited by the answer
        cited = [lab for lab in dict.fromkeys(lab for s in factual for lab in s.labels) if lab in by_label]
        spans_a: list[Span] = []
        if factual and cited:
            t = time.perf_counter()
            spans_a, tr = self._detect([by_label[lab] for lab in cited], question, clean)
            truncated |= tr
            lat["lettuce_cited"] = (time.perf_counter() - t) * 1000.0
        strong_a = [sp for sp in spans_a if _counts(sp, min_conf)]

        reasons: dict[int, list[str]] = {s.index: [] for s in sents}
        c2: dict[int, bool] = {}
        t = time.perf_counter()
        for s in factual:
            r = reasons[s.index]
            if not s.labels:
                r.append("no citation")
            bad = [lab for lab in s.labels if lab not in by_label]
            if bad:
                r.append(f"invalid citation {', '.join(bad)}")
            if not c1[s.index]:
                c2[s.index] = False
                continue
            own = [by_label[lab].doc.page_content for lab in s.labels]
            lit_ok, missing = literal_check(s.clean, own)
            for m in missing:
                r.append(f"'{m}' not in cited text")
            sem = self.semantic.max_similarity(s.clean, own)
            sem_ok = sem.best >= tau
            if not sem_ok:
                r.append(f"low similarity to cited text ({sem.best:.2f} < {tau:.2f})")
            hits = [sp for sp in strong_a if _overlaps(sp, s)]
            for sp in hits:
                r.append(f"lettuce span vs cited '{sp.text.strip()}' {sp.confidence:.2f}")
            c2[s.index] = lit_ok and sem_ok and not hits
        lat["heuristics"] += (time.perf_counter() - t) * 1000.0

        # C3: LettuceDetect call B, context = all retrieved chunks
        all_pass = all(c2.values())
        skip_b = all_pass and self.cfg.skip_retrieved_check_if_cited_clean
        spans_b: list[Span] = []
        c3: dict[int, bool | None] = {s.index: None for s in factual}
        corrected: dict[int, list[str] | None] = {s.index: None for s in factual}
        if factual and not skip_b and chunks:
            t = time.perf_counter()
            spans_b, tr = self._detect(chunks, question, clean)
            truncated |= tr
            lat["lettuce_retrieved"] = (time.perf_counter() - t) * 1000.0
            strong_b = [sp for sp in spans_b if _counts(sp, min_conf)]
            texts = [c.doc.page_content for c in chunks]
            t = time.perf_counter()
            for s in factual:
                r = reasons[s.index]
                hits = [sp for sp in strong_b if _overlaps(sp, s)]
                for sp in hits:
                    r.append(f"lettuce span vs retrieved '{sp.text.strip()}' {sp.confidence:.2f}")
                if c2[s.index]:
                    c3[s.index] = not hits
                    continue
                lit_ok, missing = literal_check(s.clean, texts)
                if not lit_ok:
                    r.append("literal(s) not in any retrieved chunk: " + ", ".join(missing))
                sims = self.semantic.per_chunk(s.clean, texts)
                sem_ok = max(sims, default=0.0) >= tau
                if not sem_ok:
                    r.append(f"low similarity to all retrieved ({max(sims, default=0.0):.2f})")
                c3[s.index] = lit_ok and sem_ok and not hits
                if c3[s.index]:
                    # re-attribution: best single chunk with literal check passing and sim ≥ τ
                    cands = [(sim, c.label) for sim, c in zip(sims, chunks)
                             if sim >= tau and literal_check(s.clean, [c.doc.page_content])[0]]
                    best = max(cands)[1] if cands else None
                    if best is not None and c1[s.index] and best in s.labels:
                        # The best source is one the sentence already cites, so C2 failed against
                        # its own source (detector disagreement between call A and call B), not
                        # because of a wrong citation. Conservative: treat as unsupported.
                        c3[s.index] = False
                        r.append(f"inconsistent: failed against its own cited source {best}; "
                                 "no better source among retrieved chunks")
                    elif best is not None:
                        corrected[s.index] = [best]
                        r.append(f"re-attributed to {best}")
                    else:
                        r.append("supported by retrieved chunks but no single source found")
            lat["heuristics"] += (time.perf_counter() - t) * 1000.0

        # verdicts
        checks: list[SentenceCheck] = []
        for s in sents:
            if not s.is_factual:
                disp = remove_labels(s.text, {lab for lab in s.labels if lab not in by_label})
                checks.append(SentenceCheck(s.index, s.text, False, s.labels, all(lab in by_label for lab in s.labels),
                                            False, None, "non_factual", None, reasons[s.index], disp))
                continue
            p2, p3 = c2[s.index], c3[s.index]
            if p2 and p3 is not False:
                verdict, disp = "supported", with_labels(s.text, s.labels) if s.kind != "code" else s.text
            elif not p2 and p3:
                verdict = "mis_cited"
                disp = with_labels(s.text, corrected[s.index] or [])
            else:
                verdict = "unsupported"
                if p2 and p3 is False:
                    log.info("inconsistent grounding result (C2 pass, C3 fail) for sentence %d", s.index)
                    reasons[s.index].append("inconsistent: passed cited check, failed retrieved check")
                disp = remove_labels(s.text, {lab for lab in s.labels if lab not in by_label})
            checks.append(SentenceCheck(s.index, s.text, True, s.labels, c1[s.index], p2, p3, verdict,
                                        corrected[s.index], reasons[s.index], disp))

        # risk
        fact_checks = [c for c in checks if c.is_factual]
        unsupported = {c.index for c in fact_checks if c.verdict == "unsupported"}
        by_idx = {s.index: s for s in sents}
        model_risk = max((sp.confidence for sp in strong_a + [x for x in spans_b if _counts(x, min_conf)]
                          for i in unsupported if _overlaps(sp, by_idx[i])), default=0.0)
        heuristic_risk = len(unsupported) / len(fact_checks) if fact_checks else 0.0
        risk = max(model_risk, heuristic_risk)
        n_valid = sum(1 for c in fact_checks if c.citation_valid or c.corrected_labels)
        if n_valid == 0 and not is_not_found(answer):
            risk = 1.0
        return VerificationResult(risk=float(risk), sentences=checks, spans_vs_cited=spans_a,
                                  spans_vs_retrieved=spans_b, truncated=truncated, latency_ms=lat,
                                  retrieved_check_skipped=bool(factual) and skip_b)
