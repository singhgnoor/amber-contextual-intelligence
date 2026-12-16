"""Layer 2, the learned world model: "given today's state of a task (and the action taken), what happens tomorrow?"

Two heads, each an ensemble of 5 gradient-boosted models (scikit-learn HistGradientBoosting), each member trained on a
bootstrap sample of SITES (not rows, so a member never sees half a site):
- progress head: tomorrow's progress as a multiple of the planned daily rate, for a task that is working;
- delivery head: the chance the late material arrives tomorrow, for a task waiting for it.

Uncertainty, two kinds, both used by the rollouts (rollout.py):
- epistemic: which ensemble member is sampled at each step; their disagreement is the model's "I'm not sure";
- aleatoric: residual noise learned on validation sites, split RSSM-style into a persistent per-task part (sampled once
  per imagined future, like the stochastic latent z: "this one is a slow job") and a day-to-day part.

This is a simplified, RSSM-inspired transition model over decision-relevant variables, not an RSSM: there is no learned
latent state or decoder. The roadmap to a real RSSM trained on company logs is in docs/site-foresight/ARCHITECTURE.md.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .features import FEATURES, TRADES

log = logging.getLogger("amber_site.foresight.model")
MODEL_DIR = Path(__file__).resolve().parent / "models"
MEMBERS = 5


@dataclass
class WorldModel:
    progress: list[Any]
    arrival: list[Any]
    persistent: np.ndarray          # quantiles of the per-task residual (rate units)
    transient: np.ndarray           # quantiles of the day-to-day residual
    trade_avg: dict[str, float]     # baseline (b): average rate per trade in training
    arrival_avg: float              # baseline: average daily delivery chance once overdue
    meta: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ prediction

    def progress_members(self, X: np.ndarray) -> np.ndarray:
        """(members, n) predicted rate multiples."""
        return np.stack([m.predict(X) for m in self.progress])

    def arrival_members(self, X: np.ndarray) -> np.ndarray:
        """(members, n) predicted delivery chances."""
        return np.stack([m.predict_proba(X)[:, 1] for m in self.arrival])

    def progress_mean(self, X: np.ndarray) -> np.ndarray:
        return self.progress_members(X).mean(axis=0)

    def arrival_mean(self, X: np.ndarray) -> np.ndarray:
        return self.arrival_members(X).mean(axis=0)

    def predict_next(self, x: np.ndarray, waiting_for_material: bool) -> dict[str, float]:
        """One task, one day: the readable single-step view (the rollouts use the batched members directly)."""
        X = np.atleast_2d(x)
        if waiting_for_material:
            p = self.arrival_members(X)[:, 0]
            return {"p_arrive_tomorrow": float(p.mean()), "spread": float(p.std())}
        r = self.progress_members(X)[:, 0]
        return {"rate_vs_plan": float(r.mean()), "spread": float(r.std()), "progress_tomorrow": float(r.mean() * X[0, 1])}

    # ------------------------------------------------------------------ persistence

    def save(self, folder: Path = MODEL_DIR) -> None:
        import joblib
        folder.mkdir(parents=True, exist_ok=True)
        joblib.dump({"progress": self.progress, "arrival": self.arrival}, folder / "world_model.joblib", compress=3)
        meta = dict(self.meta)
        meta.update({"features": FEATURES, "trades": TRADES, "trade_avg": self.trade_avg, "arrival_avg": self.arrival_avg,
                     "persistent_quantiles": self.persistent.round(5).tolist(),
                     "transient_quantiles": self.transient.round(5).tolist()})
        (folder / "world_model.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")


def versions() -> dict[str, str]:
    import sklearn
    return {"scikit-learn": sklearn.__version__, "numpy": np.__version__}


def load(folder: Path = MODEL_DIR) -> WorldModel:
    """Load the saved model. Raises FileNotFoundError / ValueError if it is missing or was trained with another
    scikit-learn version or feature list (pickled trees are not portable across versions); `get_model` then retrains."""
    import joblib
    meta_path, bin_path = folder / "world_model.json", folder / "world_model.joblib"
    if not meta_path.is_file() or not bin_path.is_file():
        raise FileNotFoundError(f"no trained world model in {folder}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("features") != FEATURES or meta.get("trades") != TRADES:
        raise ValueError("saved model was trained on a different feature list")
    if meta.get("versions", {}).get("scikit-learn") != versions()["scikit-learn"]:
        raise ValueError(f"saved model needs scikit-learn {meta.get('versions', {}).get('scikit-learn')}, "
                         f"this environment has {versions()['scikit-learn']}")
    bins = joblib.load(bin_path)
    return WorldModel(bins["progress"], bins["arrival"], np.array(meta["persistent_quantiles"]),
                      np.array(meta["transient_quantiles"]), meta["trade_avg"], meta["arrival_avg"], meta)


_CACHE: dict[str, WorldModel] = {}


def get_model(folder: Path = MODEL_DIR, train_if_missing: bool = True) -> WorldModel:
    key = str(folder)
    if key not in _CACHE:
        try:
            _CACHE[key] = load(folder)
        except (FileNotFoundError, ValueError) as exc:
            if not train_if_missing:
                raise
            # never overwrite the committed model in the source tree: retrain into the var dir and use that copy
            target = folder
            if folder == MODEL_DIR:
                from ..config import get_settings
                target = get_settings().var_dir / "foresight" / "models"
            try:
                _CACHE[key] = load(target)
            except (FileNotFoundError, ValueError):
                log.warning("world model not usable (%s); training it into %s now (about 15 minutes on a laptop, "
                            "fixed seed)", exc, target)
                from .train import train
                train(folder=target)
                _CACHE[key] = load(target)
    return _CACHE[key]
