import time

import numpy as np
import pytest

from rag_assistant.timing import StageTimer, percentile, summarize


def test_stage_timer_accumulates():
    t = StageTimer()
    with t.stage("a"):
        time.sleep(0.01)
    with t.stage("a"):
        time.sleep(0.01)
    t.add("b", 5.0)
    assert t.ms["a"] >= 15.0 and t.ms["b"] == 5.0
    assert t.total() >= t.ms["a"]


def test_stage_timer_records_on_exception():
    t = StageTimer()
    with pytest.raises(ValueError):
        with t.stage("boom"):
            raise ValueError
    assert "boom" in t.ms


@pytest.mark.parametrize("p", [0, 25, 50, 90, 95, 100])
def test_percentile_matches_numpy(p):
    xs = [12.0, 3.5, 7.25, 100.0, 42.0, 8.0, 9.5]
    assert percentile(xs, p) == pytest.approx(float(np.percentile(xs, p)))


def test_percentile_edge_cases():
    assert percentile([], 50) is None
    assert percentile([4.2], 95) == 4.2
    assert percentile([1, 2, 3, 4], 50) == 2.5  # hand-computed


def test_summarize():
    s = summarize([1.0, 2.0, 3.0, 4.0, None])
    assert s == {"n": 4, "p50": 2.5, "p95": pytest.approx(3.85), "mean": 2.5, "max": 4.0}
    assert summarize([])["n"] == 0
