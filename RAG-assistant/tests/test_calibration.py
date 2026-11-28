"""AC-4.7: results/grounding_calibration.json exists, was made on the dev split, and config.yaml matches it."""

import json
from pathlib import Path

import pytest

from rag_assistant.config import load_config

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / "results" / "grounding_calibration.json"


def test_calibration_file_matches_config():
    assert CAL.exists(), "run: python -m eval.calibrate --write-config"
    cal = json.loads(CAL.read_text(encoding="utf-8"))
    assert cal["split"] == "dev"
    chosen = cal["chosen"]
    cfg = load_config()
    assert cfg.grounding.sim_threshold == pytest.approx(chosen["sim_threshold"])
    assert cfg.grounding.thresholds.flag == pytest.approx(chosen["flag"])
    assert cfg.grounding.thresholds.reject == pytest.approx(chosen["reject"])
    assert cfg.retrieval.min_relevance == pytest.approx(chosen["min_relevance"])
    assert cfg.grounding.thresholds.flag <= cfg.grounding.thresholds.reject


def test_calibration_never_used_test_split():
    rows = [json.loads(line) for line in (ROOT / "eval" / "verifier_set.jsonl").read_text(encoding="utf-8").splitlines()]
    qs = {json.loads(line)["id"]: json.loads(line)["split"]
          for line in (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()}
    assert rows and all(qs[r["question_id"]] == "dev" for r in rows)
    ret = json.loads((ROOT / "results" / "retrieval_dev.json").read_text(encoding="utf-8"))
    for v in ret["variants"].values():
        assert all(qs[r["id"]] == "dev" for r in v["per_question"])
