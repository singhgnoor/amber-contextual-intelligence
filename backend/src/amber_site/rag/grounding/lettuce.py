"""LettuceDetect wrapper (process-wide cache, CPU) and a StubDetector for tests
(ported from RAG-assistant grounding/lettuce.py).

LettuceDetect is a ModernBERT token classifier: given the context passages, the question and an answer,
it marks the answer spans the context does not support. First use downloads the model from HuggingFace
(~600 MB) and loads it (~25 s on CPU); after that a check takes ~0.1-0.3 s.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Protocol

from .types import Span

log = logging.getLogger(__name__)

DEFAULT_MODEL = "KRLabsOrg/lettucedect-base-modernbert-en-v1"
MAX_LENGTH = 4096  # ModernBERT LettuceDetect context window (tokens)


class LettuceUnavailable(RuntimeError):
    pass


class Detector(Protocol):
    max_length: int

    def predict_spans(self, context: list[str], question: str, answer: str) -> list[Span]: ...

    def count_tokens(self, context: list[str], question: str, answer: str) -> int: ...


class LettuceDetector:
    """Thin wrapper around lettucedetect.HallucinationDetector (transformer method)."""

    def __init__(self, model_path: str = DEFAULT_MODEL, device: str = "cpu", max_length: int = MAX_LENGTH):
        try:
            from lettucedetect.models.inference import HallucinationDetector
        except Exception as exc:  # noqa: BLE001
            raise LettuceUnavailable(f"lettucedetect could not be imported ({exc})") from exc
        try:
            self._hd = HallucinationDetector(method="transformer", model_path=model_path, device=device,
                                             max_length=max_length)
        except Exception as exc:  # noqa: BLE001 - OSError (not downloaded / offline), torch errors
            raise LettuceUnavailable(f"could not load {model_path}: {type(exc).__name__}: {exc}") from exc
        self.model_path = model_path
        self.device = device
        self.max_length = max_length
        self._tok = self._hd.detector.tokenizer
        self._lock = threading.Lock()

    def count_tokens(self, context: list[str], question: str, answer: str) -> int:
        from lettucedetect.detectors.prompt_utils import PromptUtils

        prompt = PromptUtils.format_context(context, question, "en")
        n = len(self._tok(prompt, add_special_tokens=False)["input_ids"])
        n += len(self._tok(answer, add_special_tokens=False)["input_ids"])
        return n + 3

    def predict_spans(self, context: list[str], question: str, answer: str) -> list[Span]:
        with self._lock:  # the torch model is not re-entrant across request threads
            raw = self._hd.predict(context=context, question=question, answer=answer, output_format="spans",
                                   min_confidence=0.0)
        return [Span(int(s["start"]), int(s["end"]), float(s["confidence"]), s.get("text", "")) for s in raw]


_CACHE: dict[tuple[str, str], LettuceDetector] = {}
_FAILED: dict[tuple[str, str], str] = {}
_CACHE_LOCK = threading.Lock()


def get_detector(model_path: str = DEFAULT_MODEL, device: str = "cpu") -> LettuceDetector:
    """Process-wide cached detector. A failed load is remembered so every request doesn't retry it."""
    key = (model_path, device)
    with _CACHE_LOCK:
        if key in _CACHE:
            return _CACHE[key]
        if key in _FAILED:
            raise LettuceUnavailable(_FAILED[key])
        try:
            _CACHE[key] = LettuceDetector(model_path, device)
        except LettuceUnavailable as exc:
            _FAILED[key] = str(exc)
            raise
        return _CACHE[key]


def reset_detector_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
        _FAILED.clear()


class StubDetector:
    """Returns fixed spans (or spans computed by a function) and records every call."""

    def __init__(self, spans: list[Span] | Callable[[list[str], str, str], list[Span]] | None = None,
                 max_length: int = MAX_LENGTH):
        self._spans = spans or []
        self.calls: list[dict] = []
        self.max_length = max_length

    def count_tokens(self, context: list[str], question: str, answer: str) -> int:
        return (sum(len(c) for c in context) + len(question) + len(answer)) // 4 + 3

    def predict_spans(self, context: list[str], question: str, answer: str) -> list[Span]:
        self.calls.append({"context": list(context), "question": question, "answer": answer})
        return self._spans(context, question, answer) if callable(self._spans) else list(self._spans)


def spans_for_phrases(*phrases: str, confidence: float = 0.9):
    """Stub helper: flag each phrase of the answer that does not occur in the context."""
    def fn(context: list[str], question: str, answer: str) -> list[Span]:
        ctx = "\n".join(context)
        out = []
        for p in phrases:
            i = answer.find(p)
            if i >= 0 and p not in ctx:
                out.append(Span(i, i + len(p), confidence, p))
        return out
    return fn
