"""State (and action effects) → feature vector, shared by training (train.py) and inference (rollout.py).

One function builds the matrix for both, so the model is never fed a feature computed differently at run time than in
training (a classic silent bug). Actions are not separate inputs: an action changes the state it acts on (add_crew sets
the crew level, expedite moves the ETA and sets `expedited`), and the model sees that state. This keeps the model small
and makes every imagined step readable in site terms.

Only decision-relevant variables are modelled (the JEPA / TD-MPC2 lesson): progress, material arrival, crew, slip.
Nothing else in a site log is reconstructed.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .simulator import DURATION

TRADES = sorted(DURATION)  # the categorical feature's codes; unknown trades never reach the model (graph.py)
FEATURES = ["trade", "planned_rate", "duration", "progress", "plan_gap", "days_since_start", "crew", "recent_rate",
            "material_on_site", "days_to_eta", "expedited", "days_to_cover"]
NO_ETA = 20.0
NO_COVER = 60.0


def trade_index(trade: str) -> int:
    return TRADES.index(trade)


def build(trade, duration, progress, plan_progress, days_since_start, crew, recent_rate, material_on_site, days_to_eta,
          expedited, days_to_cover) -> np.ndarray:
    """Arrays (or scalars) in, an (n, len(FEATURES)) float matrix out. `days_to_eta` / `days_to_cover` use NaN for
    "none"; they are clipped so a far-off date doesn't look different from a merely distant one."""
    duration = np.asarray(duration, dtype=float)
    progress = np.asarray(progress, dtype=float)
    eta = np.asarray(days_to_eta, dtype=float)
    cover = np.asarray(days_to_cover, dtype=float)
    cols = [np.asarray(trade, dtype=float), 1.0 / duration, duration, progress,
            np.asarray(plan_progress, dtype=float) - progress, np.asarray(days_since_start, dtype=float),
            np.asarray(crew, dtype=float), np.clip(np.asarray(recent_rate, dtype=float), 0.0, 3.0),
            np.asarray(material_on_site, dtype=float), np.clip(np.where(np.isnan(eta), NO_ETA, eta), -10, NO_ETA),
            np.asarray(expedited, dtype=float), np.clip(np.where(np.isnan(cover), NO_COVER, cover), -5, NO_COVER)]
    n = max(np.size(c) for c in cols)
    return np.column_stack([np.broadcast_to(np.asarray(c, dtype=float), (n,)) for c in cols])


def recent_rate(recent: list[float], duration: float) -> float:
    """Progress over the last (up to) 3 days relative to the planned rate; 1.0 (on plan) with no history yet."""
    return float(np.mean(recent) * duration) if recent else 1.0


def from_observations(rows: list[dict[str, Any]]) -> np.ndarray:
    """Simulator log rows (simulator.observe) → feature matrix."""
    return build([trade_index(r["trade"]) for r in rows], [r["duration"] for r in rows], [r["progress"] for r in rows],
                 [r["plan_progress"] for r in rows], [r["days_since_start"] for r in rows], [r["crew"] for r in rows],
                 [recent_rate(r["recent"], r["duration"]) for r in rows], [r["material_on_site"] for r in rows],
                 [np.nan if r["days_to_eta"] is None else r["days_to_eta"] for r in rows], [r["expedited"] for r in rows],
                 [np.nan if r["days_to_cover"] is None else r["days_to_cover"] for r in rows])
