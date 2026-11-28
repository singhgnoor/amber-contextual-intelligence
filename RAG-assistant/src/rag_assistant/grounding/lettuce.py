"""LettuceDetect wrapper (cached, CPU by default) and a StubDetector for tests."""

from __future__ import annotations

import logging
import threading
from typing import Callable, Protocol

from .types import Span

log = logging.getLogger(__name__)

LETTUCE_MISSING_MSG = ("The grounding-check model isn't downloaded. "
                       "Run: `python scripts/check_env.py --download`.")
MAX_LENGTH = 4096  # ModernBERT LettuceDetect context window (tokens)


class LettuceUnavailable(RuntimeError):
    pass


class Detector(Protocol):
    max_length: int

    def predict_spans(self, context: list[str], question: str, answer: str) -> list[Span]: ...

    def count_tokens(self, context: list[str], question: str, answer: str) -> int: ...


class LettuceDetector:
    """Thin wrapper around lettucedetect.HallucinationDetector (transformer method)."""

    def __init__(self, model_path: str, device: str = "cpu", max_length: int = MAX_LENGTH):
        try:
            from lettucedetect.models.inference import HallucinationDetector
        except Exception as e:  # noqa: BLE001
            raise LettuceUnavailable(f"lettucedetect is not installed ({e})") from e
        try:
            self._hd = HallucinationDetector(method="transformer", model_path=model_path,
                                             device=device, max_length=max_length)
        except OSError as e:
            raise LettuceUnavailable(LETTUCE_MISSING_MSG) from e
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
        with self._lock:  # the torch model is not re-entrant across Streamlit threads
            raw = self._hd.predict(context=context, question=question, answer=answer,
                                   output_format="spans", min_confidence=0.0)
        return [Span(int(s["start"]), int(s["end"]), float(s["confidence"]), s.get("text", "")) for s in raw]


_CACHE: dict[tuple[str, str], LettuceDetector] = {}
_CACHE_LOCK = threading.Lock()


def get_detector(model_path: str, device: str = "cpu") -> LettuceDetector:
    """Process-wide cached detector (loading takes several seconds)."""
    key = (model_path, device)
    with _CACHE_LOCK:
        if key not in _CACHE:
            _CACHE[key] = LettuceDetector(model_path, device)
        return _CACHE[key]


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


def spans_for_phrases(*phrases: str, confidence: float = 0.9, when_context_lacks: bool = True):
    """Stub helper: flag each phrase in the answer if it does not occur in the context."""
    def fn(context: list[str], question: str, answer: str) -> list[Span]:
        ctx = "\n".join(context)
        out = []
        for p in phrases:
            i = answer.find(p)
            if i >= 0 and (not when_context_lacks or p not in ctx):
                out.append(Span(i, i + len(p), confidence, p))
        return out
    return fn
