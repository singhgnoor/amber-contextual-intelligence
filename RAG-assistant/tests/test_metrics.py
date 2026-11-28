"""PRD §8.8 metric definitions, checked on hand-computed examples."""

import hashlib
import json
import re
from pathlib import Path

import pytest

from eval.metrics import (
    citation_precision, citation_validity, fact_present, hit_at_k, key_fact_accuracy, matches_gold, mrr,
    normalize, recall_at_k, relative_reduction,
)

ROOT = Path(__file__).resolve().parents[1]

R = [  # a ranked retrieval result
    {"source": "a.md", "page": None},
    {"source": "b.pdf", "page": 3},
    {"source": "c.md", "page": None},
    {"source": "b.pdf", "page": 4},
]


def test_normalize():
    assert normalize("  Run  `uv sync --no-dev`,\nthen DONE. ") == "run uv sync --no-dev then done"
    assert normalize("requires = [\"uv_build>=0.13.0,<0.14\"]") == 'requires = uv_build>=0.13.0,<0.14'
    assert normalize("it's _never_ safe") == "it's never safe"
    assert normalize("2048–8192 bit") == "2048-8192 bit"


@pytest.mark.parametrize("fact,text,expected", [
    ("3.11", "requires Python 3.11 or newer", True),
    ("3.1", "requires Python 3.11", False),
    ("13", "uv 0.13.0 is out", False),
    ("13", "macOS 13+ (Ventura)", True),
    ("1.5", "a CycloneDX v1.5 document", True),
    ("0.12", "Prior to v0.12, uv did not", True),
    ("--no-dev", "use `--no-dev` to exclude", True),
    ("--no-dev", "use --no-devices", True),  # left boundary only (plural/suffix allowed)
    ("dev", "use --no-dev", False),          # not inside a hyphenated token
    ("shell profile", "modify your shell profiles", True),
    ("UV_CACHE_DIR", "set `UV_CACHE_DIR=/opt/cache`", True),
    ("never", "it's _never_ safe", True),
    ("5 min", "a 5 minute timeout", True),
])
def test_fact_present(fact, text, expected):
    assert fact_present(fact, text) is expected


def test_key_fact_accuracy():
    assert key_fact_accuracy("Use `uv cache clean ruff`; never edit the cache.", ["uv cache clean", "never"]) == 1
    assert key_fact_accuracy("Use uv cache clean.", ["uv cache clean", "never"]) == 0
    assert key_fact_accuracy("anything", []) is None


def test_hit_recall_mrr():
    gold = [{"source": "b.pdf", "page": 4}, {"source": "z.md"}]
    assert hit_at_k(R, gold) == 1
    assert recall_at_k(R, gold) == 0.5          # 1 of 2 gold sources covered
    assert mrr(R, gold) == pytest.approx(1 / 4)  # first match at rank 4
    assert mrr(R, [{"source": "b.pdf"}]) == pytest.approx(1 / 2)  # no page given: any page matches
    assert hit_at_k(R, [{"source": "z.md"}]) == 0 and mrr(R, [{"source": "z.md"}]) == 0.0
    assert hit_at_k(R, []) is None and recall_at_k(R, []) is None and mrr(R, []) is None
    assert matches_gold({"source": "b.pdf", "page": 3}, {"source": "b.pdf", "page": 3})
    assert not matches_gold({"source": "b.pdf", "page": 3}, {"source": "b.pdf", "page": 4})


def test_citation_metrics():
    # mentions S1, S2, S7, S1 with 4 retrieved -> 3 of 4 valid
    assert citation_validity(["S1", "S2", "S7", "S1"], ["S1", "S2", "S3", "S4"]) == 0.75
    assert citation_validity([], ["S1"]) is None
    cited = [{"source": "a.md"}, {"source": "b.pdf", "page": 3}]
    assert citation_precision(cited, [{"source": "b.pdf", "page": 3}]) == 0.5
    assert citation_precision([], [{"source": "a.md"}]) is None


def test_relative_reduction():
    assert relative_reduction(14 / 60, 8 / 60) == pytest.approx(6 / 14)  # PRD example: -43%
    assert relative_reduction(0.0, 0.0) is None


def test_frozen_question_set_matches_approval():
    q = ROOT / "eval" / "questions.jsonl"
    approved = re.search(r"sha256 \| `([0-9a-f]{64})`", (ROOT / "eval" / "APPROVAL.md").read_text(encoding="utf-8")).group(1)
    assert hashlib.sha256(q.read_bytes()).hexdigest() == approved, "questions.jsonl changed after approval"
    rows = [json.loads(line) for line in q.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 100
    assert sum(r["split"] == "dev" for r in rows) == 40 and sum(r["split"] == "test" for r in rows) == 60


def test_question_set_validates():
    from eval.build_questions import validate

    rows = [json.loads(line) for line in (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert validate(rows) == []
