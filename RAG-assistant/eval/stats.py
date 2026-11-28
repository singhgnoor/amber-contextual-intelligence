"""Statistics for the evaluation (PRD §8.6): bootstrap CIs, McNemar exact, Wilcoxon, Cohen's κ."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

DEFAULT_RESAMPLES = 2000
DEFAULT_SEED = 1234


def rate_ci(x: Sequence[int], resamples: int = DEFAULT_RESAMPLES, seed: int = DEFAULT_SEED,
            alpha: float = 0.05) -> dict:
    """Count, rate and percentile bootstrap CI of a 0/1 vector (resampling questions)."""
    a = np.asarray(x, dtype=float)
    n = len(a)
    if n == 0:
        return {"count": 0, "n": 0, "rate": None, "ci_low": None, "ci_high": None}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(resamples, n))
    boots = a[idx].mean(axis=1)
    lo, hi = np.quantile(boots, [alpha / 2, 1 - alpha / 2])
    return {"count": int(a.sum()), "n": n, "rate": float(a.mean()), "ci_low": float(lo), "ci_high": float(hi)}


def paired_diff_ci(a: Sequence[int], b: Sequence[int], resamples: int = DEFAULT_RESAMPLES,
                   seed: int = DEFAULT_SEED, alpha: float = 0.05) -> dict:
    """Paired bootstrap CI of mean(a) - mean(b) (same questions resampled for both)."""
    x, y = np.asarray(a, float), np.asarray(b, float)
    if len(x) != len(y) or len(x) == 0:
        raise ValueError("paired vectors must have equal, non-zero length")
    n = len(x)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(resamples, n))
    d = x[idx].mean(axis=1) - y[idx].mean(axis=1)
    lo, hi = np.quantile(d, [alpha / 2, 1 - alpha / 2])
    return {"diff": float(x.mean() - y.mean()), "ci_low": float(lo), "ci_high": float(hi),
            "excludes_zero": bool(lo > 0 or hi < 0), "n": n}


def mcnemar_exact(a: Sequence[int], b: Sequence[int]) -> dict:
    """Exact (binomial) McNemar test, two-sided. a, b: paired 0/1 outcomes."""
    from scipy.stats import binomtest

    x, y = list(map(int, a)), list(map(int, b))
    if len(x) != len(y):
        raise ValueError("paired vectors must have equal length")
    b01 = sum(1 for i, j in zip(x, y) if i == 1 and j == 0)  # a yes, b no
    b10 = sum(1 for i, j in zip(x, y) if i == 0 and j == 1)
    nd = b01 + b10
    p = 1.0 if nd == 0 else float(binomtest(b01, nd, 0.5, alternative="two-sided").pvalue)
    return {"a_only": b01, "b_only": b10, "discordant": nd, "p_value": p}


def wilcoxon_paired(a: Sequence[float], b: Sequence[float]) -> dict:
    """Two-sided Wilcoxon signed-rank test (zero differences dropped). NaN pairs are removed."""
    from scipy.stats import wilcoxon

    pairs = [(float(i), float(j)) for i, j in zip(a, b)
             if i is not None and j is not None and not (math.isnan(float(i)) or math.isnan(float(j)))]
    diffs = [i - j for i, j in pairs if i != j]
    if len(diffs) < 1:
        return {"n_pairs": len(pairs), "n_nonzero": 0, "statistic": None, "p_value": None,
                "median_diff": 0.0 if pairs else None}
    res = wilcoxon([i for i, _ in pairs], [j for _, j in pairs], zero_method="wilcox", alternative="two-sided")
    return {"n_pairs": len(pairs), "n_nonzero": len(diffs), "statistic": float(res.statistic),
            "p_value": float(res.pvalue), "median_diff": float(np.median([i - j for i, j in pairs]))}


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float | None:
    """Cohen's κ between two label sequences (unweighted)."""
    from sklearn.metrics import cohen_kappa_score

    if len(a) != len(b) or not a:
        return None
    if len(set(a) | set(b)) == 1:
        return 1.0  # perfect agreement on a single class (sklearn would return NaN)
    return float(cohen_kappa_score(list(a), list(b)))


def agreement(judge: Sequence[str], human: Sequence[str], positive: str = "hallucinated") -> dict:
    """Accuracy, κ and precision/recall for `positive` of a judge against human labels."""
    n = len(judge)
    if n == 0:
        return {"n": 0}
    tp = sum(1 for j, h in zip(judge, human) if j == positive and h == positive)
    fp = sum(1 for j, h in zip(judge, human) if j == positive and h != positive)
    fn = sum(1 for j, h in zip(judge, human) if j != positive and h == positive)
    k = cohen_kappa(judge, human)
    return {"n": n, "accuracy": sum(j == h for j, h in zip(judge, human)) / n, "kappa": k,
            "precision_hallucinated": tp / (tp + fp) if tp + fp else None,
            "recall_hallucinated": tp / (tp + fn) if tp + fn else None,
            "reliable": k is not None and k >= 0.4}


def relative_reduction(rate_baseline: float | None, rate_system: float | None) -> float | None:
    if rate_baseline in (None, 0) or rate_system is None:
        return None
    return (rate_baseline - rate_system) / rate_baseline
