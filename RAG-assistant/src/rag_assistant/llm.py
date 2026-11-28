"""LLM factory, streamed call with TTFT timing, prompt-overflow guard, friendly errors.

Shared with the keyword assistant (same model, same settings).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from langchain_core.messages import BaseMessage

from .citations import RetrievedChunk
from .config import AppConfig
from .prompts import build_messages, estimate_tokens

OLLAMA_DOWN_MSG = "Ollama isn't running. Start it (open the Ollama app or run `ollama serve`) and retry."


def make_llm(cfg: AppConfig, profile: str | None = None):
    from langchain_ollama import ChatOllama

    p = cfg.llm.profiles[profile or cfg.llm.profile]
    return ChatOllama(
        model=p.model, temperature=cfg.llm.temperature, seed=cfg.llm.seed, num_ctx=p.num_ctx,
        num_predict=cfg.llm.num_predict, keep_alive=cfg.llm.keep_alive, base_url=cfg.llm.base_url,
    )


@dataclass
class LLMResult:
    text: str
    ttft_ms: float | None
    generate_ms: float
    tokens_out: int | None


def call_llm(llm, messages: list[BaseMessage], on_token: Callable[[str], None] | None = None) -> LLMResult:
    """Stream the response; measure time to first token and total generation time."""
    t0 = time.perf_counter()
    ttft = None
    parts: list[str] = []
    tokens_out = None
    for chunk in llm.stream(messages):
        piece = chunk.content if isinstance(chunk.content, str) else str(chunk.content)
        if piece and ttft is None:
            ttft = (time.perf_counter() - t0) * 1000.0
        if piece:
            parts.append(piece)
            if on_token:
                on_token(piece)
        usage = getattr(chunk, "usage_metadata", None)
        if usage and usage.get("output_tokens"):
            tokens_out = int(usage["output_tokens"])
    return LLMResult("".join(parts), ttft, (time.perf_counter() - t0) * 1000.0, tokens_out)


def fit_context(question: str, chunks: list[RetrievedChunk], num_ctx: int, num_predict: int,
                strict: bool = False) -> tuple[list[RetrievedChunk], list[RetrievedChunk]]:
    """Drop the lowest-scored chunks until the estimated prompt fits num_ctx - num_predict."""
    budget = num_ctx - num_predict
    kept = sorted(chunks, key=lambda c: -c.score)
    dropped: list[RetrievedChunk] = []
    while kept and estimate_tokens(build_messages(question, kept, strict)) > budget:
        dropped.append(kept.pop())
    return kept, dropped


def friendly_error(exc: BaseException, model: str) -> str:
    """Map connection / missing-model errors to the UI messages from PRD §7.6."""
    name = type(exc).__name__
    msg = str(exc)
    low = msg.lower()
    if isinstance(exc, ConnectionError) or name in {"ConnectError", "ConnectTimeout"} or \
            "connection refused" in low or "failed to connect" in low or "actively refused" in low:
        return OLLAMA_DOWN_MSG
    if name == "ResponseError" and ("not found" in low or "pull" in low):
        m = model
        if "model" in low and "'" in msg:
            m = msg.split("'")[1] or model
        return f"Model `{m}` isn't installed. Run: `ollama pull {m}`."
    return f"Something went wrong while generating the answer ({name}). See the console log for details."
