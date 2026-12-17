"""Read a scanned or photographed drawing with a vision model. The model only transcribes: which words are
printed where, and which lines are drawn where, in image pixels. It does not decide what is a room, what the
scale is or where an item goes; autobuild.py does that with the same code it uses for vector PDFs.

Modes (AMBER_LLM_MODE, shared with the Site Memory backend):
- replay (default): recorded answers in replay/sitemap/, no network, no cost. A drawing with no recording
  is not read, and the build says so; it never guesses.
- openai: a live call. Only when set explicitly; an OPENAI_API_KEY in the environment alone never turns it on.
  With AMBER_RECORD=1 the answer is saved to replay/sitemap/ so the demo can run offline afterwards.
- off: no model calls.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from .drawing import Sheet, Word, group_phrases

REPO_ROOT = Path(__file__).resolve().parents[2]
REPLAY_DIR = Path(os.environ.get("SITEMAP_REPLAY", REPO_ROOT / "replay" / "sitemap"))
PROMPT_VERSION = "scan-v1"

SYSTEM = (
    "You transcribe architectural floor-plan drawings into geometry. You report only what is printed or drawn. "
    "You never infer, complete or correct anything."
)
INSTRUCTIONS = (
    "The image is {w} x {h} pixels, origin at the top-left, y pointing down.\n"
    "1. words: every piece of printed text (room labels such as '304 ELECTRICAL', equipment tags such as 'SB-1', "
    "dimension values such as '10 000', and title-block text such as 'A-301 rev C' or '1:200'), exactly as printed, "
    "one entry per word, each with its bounding box [x0, y0, x1, y1] in pixels.\n"
    "2. lines: every drawn straight line as a polyline of pixel points: walls and room outlines, the outlines of "
    "equipment symbols (small boxes), and dimension lines. A closed outline repeats its first point at the end.\n"
    "Skip hatching, grid dots and the paper edge. If a word is unreadable, leave it out."
)


class ScanWord(BaseModel):
    text: str
    box: list[float] = Field(description="[x0, y0, x1, y1] in image pixels")


class ScanLine(BaseModel):
    points: list[list[float]] = Field(description="polyline points [[x, y], ...] in image pixels")


class ScanReading(BaseModel):
    words: list[ScanWord]
    lines: list[ScanLine]


class VisionUnavailable(RuntimeError):
    """No reading is available (mode off, no recording for this drawing, no key, API error)."""


Reader = Callable[[bytes, tuple[int, int]], dict]


def mode() -> str:
    return (os.environ.get("AMBER_LLM_MODE") or "replay").strip().lower()


def model_name() -> str:
    # Its own setting, not the backend's AMBER_MODEL_VISION: recordings are keyed on the model, so changing the
    # backend's model must not make the map's recorded scan readings miss.
    return os.environ.get("SITEMAP_VISION_MODEL") or "gpt-6-luna"


def replay_key(source: bytes, page: int, size: tuple[int, int]) -> str:
    """Keyed on the drawing file as uploaded (not the rendered PNG, which can change with library versions)."""
    payload = {"v": PROMPT_VERSION, "m": model_name(), "file": hashlib.sha256(source).hexdigest(), "page": page, "size": list(size)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]


def _log(entry: dict) -> None:
    from . import store

    path = Path(store.RUNTIME_DIR) / "model_calls.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def openai_reader(png: bytes, size: tuple[int, int]) -> dict:
    """One live call. Returns the ScanReading as a dict."""
    from openai import OpenAI

    if not os.environ.get("OPENAI_API_KEY"):
        raise VisionUnavailable("AMBER_LLM_MODE=openai but OPENAI_API_KEY isn't set.")
    started = time.monotonic()
    url = "data:image/png;base64," + base64.b64encode(png).decode()
    try:
        resp = OpenAI().chat.completions.parse(
            model=model_name(), response_format=ScanReading,
            messages=[{"role": "system", "content": SYSTEM},
                      {"role": "user", "content": [{"type": "text", "text": INSTRUCTIONS.format(w=size[0], h=size[1])},
                                                   {"type": "image_url", "image_url": {"url": url, "detail": "high"}}]}],
        )
    except Exception as exc:  # network, auth, model access: all mean "no reading"
        raise VisionUnavailable(f"The vision call failed: {type(exc).__name__}: {exc}") from None
    msg = resp.choices[0].message
    if not msg.parsed:
        raise VisionUnavailable(f"The model returned no reading ({getattr(msg, 'refusal', None) or 'empty'}).")
    _log({"at": datetime.now(UTC).isoformat(), "purpose": "read_scan", "model": model_name(),
          "input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens,
          "latency_ms": round((time.monotonic() - started) * 1000)})
    return msg.parsed.model_dump(mode="json")


def read(png: bytes, size: tuple[int, int], reader: Reader | None = None, source: bytes | None = None, page: int = 1) -> dict:
    """The recorded or live reading of one drawing image, as a ScanReading dict."""
    if reader is not None:  # tests and callers that bring their own reader
        return ScanReading.model_validate(reader(png, size)).model_dump(mode="json")
    m = mode()
    if m == "off":
        raise VisionUnavailable("Model calls are turned off (AMBER_LLM_MODE=off).")
    path = REPLAY_DIR / f"{replay_key(source if source is not None else png, page, size)}.json"
    if m != "openai":
        if not path.is_file():
            raise VisionUnavailable("There is no recorded reading of this scan, and live reading is off "
                                    "(set AMBER_LLM_MODE=openai to read it with a model).")
        return ScanReading.model_validate(json.loads(path.read_text(encoding="utf-8"))["reading"]).model_dump(mode="json")
    reading = openai_reader(png, size)
    if os.environ.get("AMBER_RECORD") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": model_name(), "prompt_version": PROMPT_VERSION,
                                    "recorded": datetime.now(UTC).isoformat(), "reading": reading}, indent=1), encoding="utf-8")
    return reading


def read_scan(png: bytes, size: tuple[int, int], reader: Reader | None = None, source: bytes | None = None, page: int = 1) -> Sheet:
    """A scan as a Sheet in image pixels. Raises VisionUnavailable when there is no reading."""
    reading = read(png, size, reader, source, page)
    words = []
    for w in reading["words"]:
        if len(w["box"]) != 4 or not w["text"].strip():
            continue
        x0, y0, x1, y1 = (float(v) for v in w["box"])
        words.append(Word(w["text"].strip(), min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    segments = []
    for ln in reading["lines"]:
        pts = [(float(p[0]), float(p[1])) for p in ln["points"] if len(p) == 2]
        segments.extend((a, b) for a, b in zip(pts, pts[1:]) if a != b)
    return Sheet(width=float(size[0]), height=float(size[1]), units="px", source="vision",
                 phrases=group_phrases(words), segments=segments, page=page,
                 note=f"{len(segments)} lines and {len(words)} words transcribed by {model_name()} from the scan")
