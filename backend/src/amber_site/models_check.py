"""`amber-site models-check`: which configured models this key can actually use, with one tiny real call per role.

Prints, per role: the model, whether the key lists it, and a live call result (structured JSON, vision, embedding,
transcription when an audio file is given). `--download` also fetches and loads the LettuceDetect model.
Costs a fraction of a cent. Nothing is cached or recorded.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from .config import Settings


class _Ping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value_kA: float
    unit: str


def _row(role: str, model: str, listed: bool | None, ok: bool | None, note: str) -> dict[str, Any]:
    return {"role": role, "model": model, "listed": listed, "ok": ok, "note": note}


def run(settings: Settings, audio: Path | None = None, download: bool = False, photo: Path | None = None) -> list[dict[str, Any]]:
    from .llm import LLM

    out: list[dict[str, Any]] = []
    roles = {"extract": settings.model_extract, "vision": settings.model_vision, "answer": settings.model_answer,
             "rules": settings.model_rules, "labels": settings.model_labels, "embed": settings.model_embed,
             "transcribe": settings.model_transcribe}
    if not os.environ.get("OPENAI_API_KEY"):
        out += [_row(r, m, None, None, "OPENAI_API_KEY not set") for r, m in roles.items()]
    else:
        llm = LLM(mode="openai", models=roles, replay_dir=Path("/nonexistent"), record=False)
        client = llm.client()
        try:
            available = {m.id for m in client.models.list()}
        except Exception as exc:  # noqa: BLE001
            available, err = None, str(exc)
        for role, model in roles.items():
            listed = None if available is None else model in available
            t0 = time.perf_counter()
            try:
                if role in {"extract", "answer", "rules", "labels"}:
                    r = llm.structured(_Ping, system="Extract the value.", user="The board is rated 35 kA.",
                                       purpose="models_check", model_role=role)
                    ok, note = (r.value_kA == 35), f"structured output: {r.value_kA:g} {r.unit}"
                elif role == "vision":
                    if photo is None or not photo.is_file():
                        ok, note = None, "skipped (no photo given)"
                    else:
                        text = llm.vision_text(photo, system="Transcribe.", prompt="Write the visible text.", purpose="models_check")
                        ok, note = bool(text.strip()), f"read {len(text)} characters"
                elif role == "embed":
                    v = llm.embed(["switchboard short-circuit rating"], purpose="models_check")[0]
                    ok, note = len(v) > 0, f"{len(v)} dimensions"
                else:
                    if audio is None or not audio.is_file():
                        ok, note = None, "skipped (pass --audio FILE to test)"
                    else:
                        t = llm.transcribe(audio, purpose="models_check")
                        ok, note = bool(t.segments), f"{len(t.segments)} timed segments"
            except Exception as exc:  # noqa: BLE001
                ok, note = False, f"{type(exc).__name__}: {str(exc)[:160]}"
            out.append(_row(role, model, listed, ok, f"{note} ({int((time.perf_counter() - t0) * 1000)} ms)"))
        if available is None:
            out.append(_row("list", "-", None, False, f"could not list models: {err[:160]}"))
    if download or settings.grounding == "lettucedetect":
        from .rag.grounding.lettuce import LettuceUnavailable, get_detector
        t0 = time.perf_counter()
        try:
            if not download:
                from huggingface_hub import try_to_load_from_cache
                if not isinstance(try_to_load_from_cache(settings.lettuce_model, "config.json"), str):
                    raise LettuceUnavailable("not downloaded yet (run with --download)")
            det = get_detector(settings.lettuce_model)
            spans = det.predict_spans(["Switchboards shall be rated not less than 50 kA."], "What rating?",
                                      "Switchboards need 35 kA.")
            out.append(_row("grounding", settings.lettuce_model, None, bool(spans),
                            f"flags a changed value: {bool(spans)} ({int((time.perf_counter() - t0) * 1000)} ms incl. load)"))
        except LettuceUnavailable as exc:
            out.append(_row("grounding", settings.lettuce_model, None, False, str(exc)[:200]))
    return out
