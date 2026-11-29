"""Small-sample statistics for eval reports (ported from RAG-assistant eval/stats.py, without SciPy)."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

DEFAULT_RESAMPLES = 2000
DEFAULT_SEED = 1234


def rate_ci(x: Sequence[float], resamples: int = DEFAULT_RESAMPLES, seed: int = DEFAULT_SEED,
            alpha: float = 0.05) -> dict | None:
    """Mean of 0/1 (or [0,1]) outcomes with a percentile bootstrap confidence interval."""
    a = np.asarray([v for v in x if v is not None], dtype=float)
    if a.size == 0:
        return None
    rng = np.random.default_rng(seed)
    means = a[rng.integers(0, a.size, size=(resamples, a.size))].mean(axis=1)
    return {"mean": round(float(a.mean()), 4), "lo": round(float(np.quantile(means, alpha / 2)), 4),
            "hi": round(float(np.quantile(means, 1 - alpha / 2)), 4), "n": int(a.size)}


def paired_diff_ci(a: Sequence[float], b: Sequence[float], resamples: int = DEFAULT_RESAMPLES,
                   seed: int = DEFAULT_SEED, alpha: float = 0.05) -> dict | None:
    """Mean of (a - b) over paired items with a bootstrap interval; > 0 means a is better."""
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if not pairs:
        return None
    d = np.asarray([x - y for x, y in pairs], dtype=float)
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, d.size, size=(resamples, d.size))].mean(axis=1)
    return {"mean_diff": round(float(d.mean()), 4), "lo": round(float(np.quantile(means, alpha / 2)), 4),
            "hi": round(float(np.quantile(means, 1 - alpha / 2)), 4), "n": int(d.size)}


def mcnemar_exact(a: Sequence[int], b: Sequence[int]) -> dict:
    """Exact two-sided McNemar test on paired 0/1 outcomes (binomial on the discordant pairs)."""
    n01 = sum(1 for x, y in zip(a, b) if x == 0 and y == 1)
    n10 = sum(1 for x, y in zip(a, b) if x == 1 and y == 0)
    n = n01 + n10
    if n == 0:
        return {"n01": 0, "n10": 0, "p_value": 1.0}
    k = min(n01, n10)
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
    return {"n01": n01, "n10": n10, "p_value": round(p, 4)}
