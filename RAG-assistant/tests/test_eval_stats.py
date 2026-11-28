"""eval/stats.py against hand-computed values and SciPy / scikit-learn references."""

import math

import numpy as np
import pytest
from scipy.stats import binomtest, wilcoxon
from sklearn.metrics import cohen_kappa_score

from eval.stats import agreement, cohen_kappa, mcnemar_exact, paired_diff_ci, rate_ci, relative_reduction, wilcoxon_paired


def test_rate_ci_deterministic_and_contains_rate():
    x = [1] * 14 + [0] * 46  # 14/60
    a, b = rate_ci(x, seed=1234), rate_ci(x, seed=1234)
    assert a == b
    assert a["count"] == 14 and a["n"] == 60 and a["rate"] == pytest.approx(14 / 60)
    assert a["ci_low"] < a["rate"] < a["ci_high"]
    # normal approximation sanity check: half-width ≈ 1.96*sqrt(p(1-p)/n) ≈ 0.107
    assert (a["ci_high"] - a["ci_low"]) / 2 == pytest.approx(1.96 * math.sqrt(14 / 60 * 46 / 60 / 60), abs=0.03)
    assert rate_ci([])["rate"] is None
    assert rate_ci([0, 0, 0]) == {"count": 0, "n": 3, "rate": 0.0, "ci_low": 0.0, "ci_high": 0.0}


def test_mcnemar_hand_computed():
    # 6 pairs where only a hallucinates, 1 where only b does, 3 concordant
    a = [1] * 6 + [0] + [1, 0, 0]
    b = [0] * 6 + [1] + [1, 0, 0]
    r = mcnemar_exact(a, b)
    assert (r["a_only"], r["b_only"], r["discordant"]) == (6, 1, 7)
    # exact two-sided binomial p for 6 of 7: 2 * (C(7,6)+C(7,7)) / 2^7 = 16/128 = 0.125
    assert r["p_value"] == pytest.approx(0.125)
    assert r["p_value"] == pytest.approx(binomtest(6, 7, 0.5).pvalue)
    assert mcnemar_exact([0, 1], [0, 1])["p_value"] == 1.0


def test_wilcoxon_matches_scipy():
    a = [1.0, 0.8, 0.5, 1.0, 0.2, 0.9, 0.75, float("nan")]
    b = [0.5, 0.8, 0.1, 0.6, 0.3, 0.4, 0.25, 0.3]
    r = wilcoxon_paired(a, b)
    ref = wilcoxon(a[:7], b[:7], zero_method="wilcox")
    assert r["n_pairs"] == 7 and r["n_nonzero"] == 6
    assert r["statistic"] == pytest.approx(ref.statistic) and r["p_value"] == pytest.approx(ref.pvalue)
    assert wilcoxon_paired([1, 1], [1, 1])["p_value"] is None


def test_paired_diff_ci():
    kw = [1] * 14 + [0] * 46
    prod = [0] * 6 + [1] * 8 + [0] * 46  # 8/60, nested in KW's errors
    r = paired_diff_ci(kw, prod)
    assert r["diff"] == pytest.approx(6 / 60)
    assert r["ci_low"] > 0 and r["excludes_zero"]
    same = paired_diff_ci(kw, kw)
    assert same["diff"] == 0 and not same["excludes_zero"]
    with pytest.raises(ValueError):
        paired_diff_ci([1], [1, 0])


def test_kappa_matches_sklearn_and_hand():
    a = ["faithful", "hallucinated", "faithful", "correct_abstention", "hallucinated", "faithful"]
    b = ["faithful", "hallucinated", "hallucinated", "correct_abstention", "faithful", "faithful"]
    assert cohen_kappa(a, b) == pytest.approx(cohen_kappa_score(a, b))
    # hand: po = 4/6; pe = (3*3 + 2*2 + 1*1)/36 = 14/36 -> κ = (24/36 - 14/36) / (22/36) = 10/22
    assert cohen_kappa(a, b) == pytest.approx(10 / 22)
    assert cohen_kappa(["x", "x"], ["x", "x"]) == 1.0


def test_agreement():
    judge = ["hallucinated", "hallucinated", "faithful", "faithful"]
    human = ["hallucinated", "faithful", "faithful", "hallucinated"]
    r = agreement(judge, human)
    assert r["accuracy"] == 0.5 and r["precision_hallucinated"] == 0.5 and r["recall_hallucinated"] == 0.5
    assert r["kappa"] == pytest.approx(0.0) and r["reliable"] is False


def test_relative_reduction():
    assert relative_reduction(14 / 60, 8 / 60) == pytest.approx(0.4286, abs=1e-4)
    assert relative_reduction(0, 0.1) is None


def test_bootstrap_uses_numpy_default_rng():
    # guard: identical results across calls and independent of global numpy state
    np.random.seed(0)
    r1 = rate_ci([1, 0, 1, 1, 0], seed=7)
    np.random.seed(99)
    assert rate_ci([1, 0, 1, 1, 0], seed=7) == r1
