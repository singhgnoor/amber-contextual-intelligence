"""One provider module for every model call: structured extraction, transcription, vision, embeddings.

Every call is logged (model, purpose, tokens, audio seconds, cost, latency) to `model_calls` with the
current run_id, so "cost per run" is a SQL SUM. Modes (AMBER_LLM_MODE):

- openai : live calls (needs OPENAI_API_KEY). With AMBER_RECORD=1 responses are also saved to replay/.
- replay : answers only from recorded responses (no key needed). A request that was never recorded
           raises LLMUnavailable, and the pipeline flags it for a human instead of guessing.
- off    : no model calls at all.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import mimetypes
import os
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel

log = logging.getLogger("amber_site.llm")

T = TypeVar("T", bound=BaseModel)

current_run: ContextVar[str | None] = ContextVar("current_run", default=None)
current_node: ContextVar[str | None] = ContextVar("current_node", default=None)
_NO_TEMPERATURE: set[str] = set()  # models that rejected the temperature parameter in this process


# Whisper's prompt: style only. Its example deliberately shares no words with any eval case.
TRANSCRIBE_HINT = ("Construction site memo. Speakers may mix English and Hindi; write Hindi words in Latin letters, "
                   "as spoken: 'Panel ko yahan shift karna hai, cable tray ka order badhao.' Write equipment tags "
                   "as letters and digits.")


class LLMUnavailable(RuntimeError):
    """No model answer is available (mode off, replay miss, missing key, API error)."""


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class Transcript:
    text: str
    segments: list[Segment]
    duration: float


@lru_cache(maxsize=1)
def pricing() -> dict[str, Any]:
    return yaml.safe_load((Path(__file__).parent / "pricing.yaml").read_text(encoding="utf-8"))


def cost_usd(model: str, input_tokens: int = 0, output_tokens: int = 0, audio_seconds: float = 0.0) -> float:
    p = pricing()
    text = p.get("text_per_1m_tokens", {})
    base = next((k for k in sorted(text, key=len, reverse=True) if model == k or model.startswith(k + "-")), None)
    cost = 0.0
    if base:
        cin, cout = text[base]
        cost += input_tokens / 1e6 * cin + output_tokens / 1e6 * cout
    audio = p.get("audio_per_minute", {})
    if model in audio:
        cost += audio_seconds / 60.0 * audio[model]
    if not base and model not in audio:
        log.warning("No price for model %s; logging cost 0", model)
    return round(cost, 6)


def _sha(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass
class LLM:
    mode: str
    models: dict[str, str]
    replay_dir: Path
    sink: Callable[[dict[str, Any]], None] | None = None
    record: bool = field(default_factory=lambda: os.environ.get("AMBER_RECORD") == "1")
    _client: Any = None

    # ------------------------------------------------------------------ plumbing

    @property
    def available(self) -> bool:
        if self.mode == "openai":
            return bool(os.environ.get("OPENAI_API_KEY"))
        return self.mode == "replay"

    def client(self):
        if self._client is None:
            if not os.environ.get("OPENAI_API_KEY"):
                raise LLMUnavailable("OPENAI_API_KEY is not set")
            from openai import OpenAI
            self._client = OpenAI(timeout=90, max_retries=2)
        return self._client

    def _log(self, *, model: str, purpose: str, input_tokens: int = 0, output_tokens: int = 0,
             audio_seconds: float = 0.0, latency_ms: int = 0, cached: bool = False) -> None:
        row = {"run_id": current_run.get(), "node": current_node.get(), "provider": "openai", "model": model,
               "purpose": purpose, "input_tokens": input_tokens, "output_tokens": output_tokens,
               "audio_seconds": audio_seconds,
               "cost_usd": cost_usd(model, input_tokens, output_tokens, audio_seconds),
               "latency_ms": latency_ms, "cached": cached}
        if self.sink:
            try:
                self.sink(row)
            except Exception:  # logging must never break a run
                log.exception("model call log failed")

    def _replay(self, key: str, purpose: str, live: Callable[[], tuple[Any, dict[str, Any]]]) -> Any:
        """Serve from the replay store or call live. Recorded usage is re-logged with cached=True, so a
        replayed run still reports what the live run cost."""
        path = self.replay_dir / f"{key}.json"
        if self.mode == "off":
            raise LLMUnavailable("model calls are turned off (AMBER_LLM_MODE=off)")
        if self.mode == "replay":
            if not path.exists():
                raise LLMUnavailable(f"no recorded response for this {purpose} call (replay mode)")
            rec = json.loads(path.read_text(encoding="utf-8"))
            self._log(**rec["usage"], purpose=purpose, cached=True)
            return rec["response"]
        t0 = time.perf_counter()
        try:
            response, usage = live()
        except LLMUnavailable:
            raise
        except Exception as exc:  # network, quota, refusal: surface as unavailable, never as an answer
            raise LLMUnavailable(f"{type(exc).__name__}: {exc}") from exc
        usage["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        self._log(**usage, purpose=purpose)
        if self.record:
            self.replay_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"purpose": purpose, "usage": usage, "response": response}, ensure_ascii=False,
                                       indent=1), encoding="utf-8")
        return response

    def _with_temperature(self, model: str, temperature: float, call: Callable[..., Any]) -> Any:
        """Send `temperature` unless this model rejects it (reasoning models such as gpt-5/gpt-6 do). The first
        rejection is remembered for the process, so it costs one failed request at most."""
        if model not in _NO_TEMPERATURE:
            try:
                return call(temperature=temperature)
            except Exception as exc:  # noqa: BLE001 - openai.BadRequestError; checked by message below
                msg = str(exc).lower()
                if "temperature" not in msg or not any(w in msg for w in ("unsupported", "not support", "does not support",
                                                                          "only the default", "invalid")):
                    raise
                log.info("%s does not accept temperature; retrying without it", model)
                _NO_TEMPERATURE.add(model)
        return call()

    # ------------------------------------------------------------------ calls

    def structured(self, schema: type[T], *, system: str, user: str, purpose: str, model_role: str = "extract",
                   variant: str = "a") -> T:
        """JSON-schema-forced output parsed into `schema`. `variant` keeps two extraction passes distinct."""
        model = self.models[model_role]
        key = _sha({"k": "structured", "m": model, "s": schema.model_json_schema(), "sys": system, "u": user, "v": variant})

        def live():
            resp = self._with_temperature(model, 0 if variant == "a" else 0.4, lambda **kw: self.client().chat.completions.parse(
                model=model, response_format=schema,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}], **kw))
            msg = resp.choices[0].message
            if getattr(msg, "refusal", None) or msg.parsed is None:
                raise LLMUnavailable(f"model refused or returned nothing: {getattr(msg, 'refusal', None)}")
            usage = {"model": model, "input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens}
            return msg.parsed.model_dump(mode="json"), usage

        return schema.model_validate(self._replay(key, purpose, live))

    def transcribe(self, audio_path: Path, *, purpose: str = "transcribe") -> Transcript:
        """Segment-timestamped transcript (whisper-1 verbose_json)."""
        model = self.models["transcribe"]
        key = _sha({"k": "transcribe", "m": model, "f": _file_sha(audio_path), "p": TRANSCRIBE_HINT})

        def live():
            # no language="en": forcing English made Whisper translate Hinglish into English (voice eval V09), so
            # the quote cited was a translation, not what was said. The hint keeps Hindi words in Latin letters.
            with open(audio_path, "rb") as fh:
                resp = self.client().audio.transcriptions.create(
                    model=model, file=fh, response_format="verbose_json", timestamp_granularities=["segment"],
                    prompt=TRANSCRIBE_HINT)
            data = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
            segs = [{"start": float(s["start"]), "end": float(s["end"]), "text": s["text"].strip()}
                    for s in (data.get("segments") or [])]
            if not segs:
                raise LLMUnavailable(f"{model} returned no segment timestamps; pick a model that does")
            duration = float(data.get("duration") or (segs[-1]["end"] if segs else 0))
            return {"text": data.get("text", ""), "segments": segs, "duration": duration}, \
                {"model": model, "audio_seconds": duration}

        r = self._replay(key, purpose, live)
        return Transcript(r["text"], [Segment(**s) for s in r["segments"]], r["duration"])

    def vision_text(self, image_path: Path, *, system: str, prompt: str, purpose: str, variant: str = "a") -> str:
        model = self.models["vision"]
        key = _sha({"k": "vision", "m": model, "f": _file_sha(image_path), "sys": system, "p": prompt, "v": variant})

        def live():
            mime = mimetypes.guess_type(str(image_path))[0] or "image/jpeg"
            b64 = base64.b64encode(Path(image_path).read_bytes()).decode()
            resp = self._with_temperature(model, 0, lambda **kw: self.client().chat.completions.create(model=model, messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": [{"type": "text", "text": prompt},
                                             {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "high"}}]}],
                **kw))
            return resp.choices[0].message.content or "", \
                {"model": model, "input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens}

        return self._replay(key, purpose, live)

    def vision_structured(self, schema: type[T], image_path: Path, *, system: str, prompt: str, purpose: str,
                          variant: str = "a") -> T:
        """One image in, JSON-schema-forced output parsed into `schema` (used for CCTV keyframes)."""
        model = self.models["vision"]
        key = _sha({"k": "vision_structured", "m": model, "f": _file_sha(image_path), "s": schema.model_json_schema(),
                    "sys": system, "p": prompt, "v": variant})

        def live():
            mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
            b64 = base64.b64encode(Path(image_path).read_bytes()).decode()
            resp = self._with_temperature(model, 0, lambda **kw: self.client().chat.completions.parse(
                model=model, response_format=schema, messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": [{"type": "text", "text": prompt},
                                                 {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}",
                                                                                     "detail": "high"}}]}], **kw))
            msg = resp.choices[0].message
            if getattr(msg, "refusal", None) or msg.parsed is None:
                raise LLMUnavailable(f"model refused or returned nothing: {getattr(msg, 'refusal', None)}")
            return msg.parsed.model_dump(mode="json"), \
                {"model": model, "input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens}

        return schema.model_validate(self._replay(key, purpose, live))

    def embed(self, texts: list[str], *, purpose: str = "embed") -> list[list[float]]:
        model = self.models["embed"]
        key = _sha({"k": "embed", "m": model, "t": texts})

        def live():
            resp = self.client().embeddings.create(model=model, input=texts)
            return [d.embedding for d in resp.data], {"model": model, "input_tokens": resp.usage.prompt_tokens}

        return self._replay(key, purpose, live)


def build_llm(settings, sink: Callable[[dict[str, Any]], None] | None = None) -> LLM:
    return LLM(mode=settings.llm_mode,
               models={"extract": settings.model_extract, "vision": settings.model_vision, "answer": settings.model_answer,
                       "transcribe": settings.model_transcribe, "embed": settings.model_embed, "rules": settings.model_rules,
                       "labels": settings.model_labels},
               replay_dir=settings.replay_dir, sink=sink)
