"""Confidence built from evidence, never from the model's opinion of itself.

Components (0..1, None = not applicable):
  id_match      how well the element/record matched (exact 1.0, normalised 0.95, alias 0.8, ambiguous 0.4, none 0)
  grounding     share of filled fields whose quote (and value) verified against the evidence
  completeness  required fields present for this kind of decision/observation
  agreement     field agreement between two independent extraction passes / two photo readings
  location      how the subject location was found (element 1.0, named room 0.85, capture spot 0.6, none 0)
  detector      local detector score for a repeated camera sighting

Hard gates cap the score whatever the average says: an ungrounded key field, an ambiguous match or an
unreadable critical value can never come out as confident.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

WEIGHTS = {"id_match": 0.30, "grounding": 0.25, "completeness": 0.15, "agreement": 0.20, "location": 0.10,
           "detector": 1.0}

REASON_PRIORITY = ["illegible", "ambiguous", "unlinked", "unplaced", "needs_info", "low_confidence", "contradiction",
                   "target_conflict", "approval_required", "mismatch"]


@dataclass
class Score:
    confidence: float
    breakdown: dict[str, Any]
    needs_human: bool
    reason: str | None
    status_hint: str  # confident | review


@dataclass
class ScoreInput:
    components: dict[str, float | None]
    gates: list[tuple[str, float, str]] = field(default_factory=list)  # (name, cap, reason)
    approval_required: bool = False
    extra_reasons: list[str] = field(default_factory=list)


def score(inp: ScoreInput, confirm_threshold: float = 0.85) -> Score:
    used = {k: v for k, v in inp.components.items() if v is not None and k in WEIGHTS}
    total_w = sum(WEIGHTS[k] for k in used) or 1.0
    raw = sum(WEIGHTS[k] * max(0.0, min(1.0, v)) for k, v in used.items()) / total_w
    conf = raw
    applied = []
    reasons = list(inp.extra_reasons)
    for name, cap, reason in inp.gates:
        if conf > cap:
            conf = cap
        applied.append({"gate": name, "cap": cap})
        reasons.append(reason)
    conf = round(conf, 3)
    if conf < confirm_threshold:
        reasons.append("low_confidence")
    if inp.approval_required:
        reasons.append("approval_required")
    reason = next((r for r in REASON_PRIORITY if r in reasons), None)
    breakdown = {"components": {k: (round(v, 3) if v is not None else None) for k, v in inp.components.items()},
                 "weights": {k: WEIGHTS[k] for k in used}, "weighted_mean": round(raw, 3), "gates": applied,
                 "threshold": confirm_threshold}
    return Score(conf, breakdown, bool(reasons), reason, "confident" if conf >= confirm_threshold else "review")


def method_score(method: str | None) -> float:
    return {"exact": 1.0, "normalized": 0.95, "qr": 1.0, "ocr": 0.85, "alias": 0.8, "model": 0.8, "tap": 0.7,
            "fuzzy": 0.5, "ambiguous": 0.4}.get(method or "none", 0.0)
