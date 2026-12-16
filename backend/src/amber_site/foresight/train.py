"""Generate synthetic site histories, train the world model (model.py), check it against two baselines, save it.

Split by SITE, never by row: train, validation and test use different synthetic sites (different seeds), so a day of a
task in the test set never has its own yesterday in the training set. A row split would leak each task's hidden
productivity into training and make the model look better than it is.

Baselines it must beat on held-out sites:
(a) "plan is right": progress moves exactly at the planned rate; material arrives exactly on its ETA;
(b) "trade average": the average rate each trade achieved in training; the average delivery chance once overdue.

Runs in a few minutes on a laptop CPU with fixed seeds (same seeds, same model).
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import simulator as S
from .features import TRADES, from_observations
from .model import MEMBERS, MODEL_DIR, WorldModel, versions

log = logging.getLogger("amber_site.foresight.train")

SEED = 7
SPLITS = {"train": (10_000, 360), "val": (20_000, 80), "test": (30_000, 80)}  # (first seed, number of sites)
ACTIONS = ("expedite_material", "add_crew", "hold_cover")


def simulate_history(seed: int) -> list[dict[str, Any]]:
    """One synthetic site, simulated to the end with some random actions (so the data shows what actions do)."""
    site = S.generate_site(seed)
    rng = np.random.default_rng(seed + 1)
    actions = []
    for _, covering in site.covers:
        if rng.random() < 0.25:
            start = site.tasks[covering].start
            actions.append((int(max(0, start - rng.integers(0, 11))), str(rng.choice(ACTIONS)), covering, 0))
    horizon = max(t.start + t.duration for t in site.tasks.values()) + 40
    S.run(site, horizon, record=True, actions=actions)
    for r in site.log:
        r["site"] = seed
    return site.log


def dataset(split: str) -> dict[str, Any]:
    first, n = SPLITS[split]
    rows = [r for s in range(first, first + n) for r in simulate_history(s)]
    work = [r for r in rows if r["started"] and r["material_on_site"] and r["inc"] is not None]
    wait = [r for r in rows if not r["material_on_site"] and r["arrived"] is not None]
    return {
        "Xp": from_observations(work), "yp": np.array([r["inc"] * r["duration"] for r in work]),
        "gp": np.array([r["site"] for r in work]), "taskp": np.array([f"{r['site']}:{r['code']}" for r in work]),
        "Xa": from_observations(wait), "ya": np.array([int(r["arrived"]) for r in wait]),
        "ga": np.array([r["site"] for r in wait]), "rows": len(rows),
    }


def _fit_members(X, y, groups, make, seed: int) -> list[Any]:
    rng = np.random.default_rng(seed)
    sites = np.unique(groups)
    members = []
    for i in range(MEMBERS):
        pick = rng.choice(sites, size=len(sites), replace=True)
        idx = np.concatenate([np.flatnonzero(groups == s) for s in pick])
        m = make(seed + i)
        m.fit(X[idx], y[idx])
        members.append(m)
    return members


def _regressor(seed: int):
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(max_iter=150, learning_rate=0.08, max_leaf_nodes=31, min_samples_leaf=40,
                                         l2_regularization=0.1, categorical_features=[0], early_stopping=False,
                                         random_state=seed)


def _classifier(seed: int):
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_iter=100, learning_rate=0.08, max_leaf_nodes=15, min_samples_leaf=40,
                                          categorical_features=[0], early_stopping=False, random_state=seed)


def _trade_avg(X, y) -> dict[str, float]:
    return {t: float(y[X[:, 0] == i].mean()) if (X[:, 0] == i).any() else 1.0 for i, t in enumerate(TRADES)}


def one_step_metrics(model: WorldModel, data: dict[str, Any]) -> dict[str, Any]:
    """Next-day progress MAE (progress units, 0..1) and delivery Brier score, model vs both baselines."""
    Xp, yp, Xa, ya = data["Xp"], data["yp"], data["Xa"], data["ya"]
    rate = Xp[:, 1]
    actual = yp * rate
    pred = {"world_model": model.progress_mean(Xp) * rate, "plan": rate,
            "trade_average": np.array([model.trade_avg[TRADES[int(i)]] for i in Xp[:, 0]]) * rate}
    overdue = Xa[:, 9] <= 0
    pa = {"world_model": model.arrival_mean(Xa), "plan": overdue.astype(float), "trade_average": overdue * model.arrival_avg}
    return {"progress_next_day_mae": {k: float(np.mean(np.abs(v - actual))) for k, v in pred.items()},
            "delivery_next_day_brier": {k: float(np.mean((v - ya) ** 2)) for k, v in pa.items()},
            "rows": {"progress": int(len(yp)), "delivery": int(len(ya))}}


def train(folder: Path = MODEL_DIR, results: Path | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    data = {k: dataset(k) for k in SPLITS}
    tr, va = data["train"], data["val"]
    progress = _fit_members(tr["Xp"], tr["yp"], tr["gp"], _regressor, SEED)
    arrival = _fit_members(tr["Xa"], tr["ya"], tr["ga"], _classifier, SEED + 100)
    trade_avg = _trade_avg(tr["Xp"], tr["yp"])
    overdue = tr["Xa"][:, 9] <= 0
    arrival_avg = float(tr["ya"][overdue].mean()) if overdue.any() else 0.5
    model = WorldModel(progress, arrival, np.zeros(1), np.zeros(1), trade_avg, arrival_avg)
    # residual noise from VALIDATION sites, split into a per-task persistent part and a day-to-day part
    # residuals of each MEMBER (not of the ensemble mean): a rollout adds the noise to one member's prediction, so the
    # noise must be measured the same way, or the members' spread would be counted twice
    members = model.progress_members(va["Xp"])
    resid = np.concatenate([va["yp"] - m for m in members])
    tasks = np.concatenate([np.char.add(f"{i}:", va["taskp"].astype(str)) for i in range(len(members))])
    uniq, inv = np.unique(tasks, return_inverse=True)
    task_mean = np.bincount(inv, weights=resid) / np.bincount(inv)
    counts = np.bincount(inv)
    shrink = counts / (counts + 3.0)  # a task seen for 2 days says little about its own speed
    persistent = task_mean * shrink
    transient = resid - persistent[inv]
    q = np.linspace(0, 1, 101)
    model.persistent, model.transient = np.quantile(persistent, q), np.quantile(transient, q)
    metrics = {"test": one_step_metrics(model, data["test"]), "validation": one_step_metrics(model, va)}
    model.meta = {"seed": SEED, "splits": {k: {"first_seed": v[0], "sites": v[1]} for k, v in SPLITS.items()},
                  "members": MEMBERS, "versions": versions(), "metrics": metrics,
                  "train_rows": {"progress": int(len(tr["yp"])), "delivery": int(len(tr["ya"]))},
                  "train_seconds": round(time.perf_counter() - t0, 1)}
    model.save(folder)
    if results:
        results.mkdir(parents=True, exist_ok=True)
        (results / "train_metrics.json").write_text(json.dumps(model.meta, indent=1), encoding="utf-8")
    from . import model as M
    M._CACHE.pop(str(folder), None)
    return model.meta
