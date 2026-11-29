"""Grounding checker (ported from RAG-assistant grounding/checker.py).

For an answer that cites numbered sources ([1], [2][3]):
  C1  citation integrity: every factual sentence cites at least one source, and only sources that exist.
  C2  supported by what it cites: literal check (numbers, dates, site codes) against the cited texts, and
      no confident LettuceDetect span (call A, context = the cited sources) inside the sentence.
  C3  supported by anything retrieved: for sentences that fail C2, the same checks against all sources
      (call B). If one other source supports the sentence on its own, the citation is corrected
      ("mis_cited"); otherwise the sentence is "unsupported".
Risk = max(confidence of a LettuceDetect span inside an unsupported sentence, share of unsupported
factual sentences), and 1.0 when no sentence carries a valid citation.

Differences from the original: the embedding-similarity heuristic is not ported (its threshold was
calibrated for a different embedding model and would be a guess here); re-attribution instead requires
the literal check and a clean single-source LettuceDetect pass. If the detector can't be loaded, the
literal checks still run and the result says so (`detector = "unavailable: ..."`); the policy then never
accepts the answer as verified.
"""

from __future__ import annotations

import logging
import re
import time

from .lettuce import Detector
from .literals import literal_check
from .sentences import PreparedSentence, is_not_found, prepare, remove_labels, tidy_punctuation
from .types import SentenceCheck, Source, Span, VerificationResult

log = logging.getLogger(__name__)

_CITE_RE = re.compile(r"\[\s*\d+(?:\s*[,;]\s*\d+)*\s*\]")
SPAN_MIN_CONFIDENCE = 0.5
MAX_REATTRIBUTION_CANDIDATES = 3


def _counts(sp: Span, min_conf: float) -> bool:
    """A span counts if confident enough AND it contains a letter or digit (bare punctuation is no claim)."""
    return sp.confidence >= min_conf and bool(re.search(r"[A-Za-z0-9]", sp.text or ""))


def _overlaps(sp: Span, s: PreparedSentence) -> bool:
    return sp.start < s.clean_end and sp.end > s.clean_start


def with_labels(text: str, labels: list[str]) -> str:
    """Remove all markers from a sentence and put `labels` before its final punctuation."""
    base = tidy_punctuation(_CITE_RE.sub("", text)).rstrip()
    if not labels:
        return base
    marks = "".join(f"[{lab}]" for lab in labels)
    m = re.search(r"([.!?;:]+)$", base)
    if m:
        return f"{base[:m.start()].rstrip()} {marks}{m.group(1)}"
    return f"{base} {marks}"


class GroundingChecker:
    def __init__(self, detector: Detector | None, unavailable_reason: str | None = None,
                 span_min_confidence: float = SPAN_MIN_CONFIDENCE):
        self.detector = detector
        self.unavailable_reason = unavailable_reason or ("no detector" if detector is None else None)
        self.min_conf = span_min_confidence

    # -- LettuceDetect with the long-input rule ------------------------------------------------
    def _fit(self, sources: list[Source], question: str, answer: str) -> tuple[list[Source], bool]:
        """Drop the lowest-scored sources until context + answer fit the detector window."""
        kept = sorted(sources, key=lambda s: -s.score)
        truncated = False
        while len(kept) > 1 and self.detector.count_tokens([s.text for s in kept], question, answer) > self.detector.max_length:
            kept.pop()
            truncated = True
        if kept and self.detector.count_tokens([s.text for s in kept], question, answer) > self.detector.max_length:
            truncated = True  # a single source is still too long; the detector truncates it
        return kept, truncated

    def _detect(self, sources: list[Source], question: str, text: str) -> tuple[list[Span], bool]:
        if self.detector is None or not sources:
            return [], False
        ctx, truncated = self._fit(sources, question, text)
        return self.detector.predict_spans([s.text for s in ctx], question, text), truncated

    # -- main ------------------------------------------------------------------------------------
    def check(self, question: str, answer: str, sources: list[Source]) -> VerificationResult:
        lat = {"literal": 0.0, "lettuce_cited": 0.0, "lettuce_retrieved": 0.0, "reattribution": 0.0}
        sents, clean = prepare(answer)
        by_label = {s.label: s for s in sources}
        factual = [s for s in sents if s.is_factual]
        truncated = False

        c1 = {s.index: bool(s.labels) and all(lab in by_label for lab in s.labels) for s in factual}

        # C2: call A, context = every source the answer cites
        cited = [lab for lab in dict.fromkeys(lab for s in factual for lab in s.labels) if lab in by_label]
        spans_a: list[Span] = []
        if factual and cited:
            t = time.perf_counter()
            spans_a, tr = self._detect([by_label[lab] for lab in cited], question, clean)
            truncated |= tr
            lat["lettuce_cited"] = (time.perf_counter() - t) * 1000
        strong_a = [sp for sp in spans_a if _counts(sp, self.min_conf)]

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
            ok, missing = literal_check(s.clean, [by_label[lab].text for lab in s.labels])
            for m in missing:
                r.append(f"'{m}' not in cited text")
            hits = [sp for sp in strong_a if _overlaps(sp, s)]
            for sp in hits:
                r.append(f"lettuce span vs cited '{sp.text.strip()}' {sp.confidence:.2f}")
            c2[s.index] = ok and not hits
        lat["literal"] += (time.perf_counter() - t) * 1000

        # C3: call B, context = all sources; only needed when something failed C2
        skip_b = all(c2.values())
        spans_b: list[Span] = []
        c3: dict[int, bool | None] = {s.index: None for s in factual}
        corrected: dict[int, list[str] | None] = {s.index: None for s in factual}
        if factual and not skip_b and sources:
            t = time.perf_counter()
            spans_b, tr = self._detect(sources, question, clean)
            truncated |= tr
            lat["lettuce_retrieved"] = (time.perf_counter() - t) * 1000
            strong_b = [sp for sp in spans_b if _counts(sp, self.min_conf)]
            texts = [src.text for src in sources]
            for s in factual:
                r = reasons[s.index]
                hits = [sp for sp in strong_b if _overlaps(sp, s)]
                for sp in hits:
                    r.append(f"lettuce span vs retrieved '{sp.text.strip()}' {sp.confidence:.2f}")
                if c2[s.index]:
                    c3[s.index] = not hits
                    continue
                ok, missing = literal_check(s.clean, texts)
                if not ok:
                    r.append("not in any source: " + ", ".join(missing))
                c3[s.index] = ok and not hits
                if not c3[s.index]:
                    continue
                t2 = time.perf_counter()
                best = self._best_single_source(question, s, sources)
                lat["reattribution"] += (time.perf_counter() - t2) * 1000
                if best is not None and c1[s.index] and best in s.labels:
                    # the best source is one it already cites: C2 failed against its own source, so the
                    # detector calls disagree. Conservative: unsupported.
                    c3[s.index] = False
                    r.append(f"inconsistent: failed against its own cited source {best}")
                elif best is not None:
                    corrected[s.index] = [best]
                    r.append(f"re-attributed to [{best}]")
                else:
                    c3[s.index] = False
                    r.append("supported by sources together but by no single source")

        checks: list[SentenceCheck] = []
        for s in sents:
            invalid = {lab for lab in s.labels if lab not in by_label}
            if not s.is_factual:
                checks.append(SentenceCheck(s.index, s.text, False, s.labels, not invalid, False, None, "non_factual",
                                            None, reasons[s.index], remove_labels(s.text, invalid)))
                continue
            p2, p3 = c2[s.index], c3[s.index]
            if p2 and p3 is not False:
                verdict, disp = "supported", with_labels(s.text, s.labels)
            elif not p2 and p3:
                verdict, disp = "mis_cited", with_labels(s.text, corrected[s.index] or [])
            else:
                verdict = "unsupported"
                if p2 and p3 is False:
                    reasons[s.index].append("inconsistent: passed the cited check, failed the retrieved check")
                disp = remove_labels(s.text, invalid)
            checks.append(SentenceCheck(s.index, s.text, True, s.labels, c1[s.index], p2, p3, verdict,
                                        corrected[s.index], reasons[s.index], disp))

        fact_checks = [c for c in checks if c.is_factual]
        unsupported = {c.index for c in fact_checks if c.verdict == "unsupported"}
        by_idx = {s.index: s for s in sents}
        strong_all = [sp for sp in spans_a + spans_b if _counts(sp, self.min_conf)]
        model_risk = max((sp.confidence for sp in strong_all for i in unsupported if _overlaps(sp, by_idx[i])),
                         default=0.0)
        heuristic_risk = len(unsupported) / len(fact_checks) if fact_checks else 0.0
        risk = max(model_risk, heuristic_risk)
        if fact_checks and not any(c.citation_valid or c.corrected_labels for c in fact_checks) and not is_not_found(answer):
            risk = 1.0
        detector = "lettucedetect" if self.detector is not None else f"unavailable: {self.unavailable_reason}"
        return VerificationResult(float(risk), checks, spans_a, spans_b, truncated, lat, detector,
                                  retrieved_check_skipped=bool(factual) and skip_b)

    def _best_single_source(self, question: str, s: PreparedSentence, sources: list[Source]) -> str | None:
        """The highest-scored source that supports the sentence on its own (literals present and, when the
        detector is available, no confident span)."""
        cands = [src for src in sorted(sources, key=lambda x: -x.score) if literal_check(s.clean, [src.text])[0]]
        for src in cands[:MAX_REATTRIBUTION_CANDIDATES]:
            spans, _ = self._detect([src], question, s.clean)
            if not any(_counts(sp, self.min_conf) for sp in spans):
                return src.label
        return None
