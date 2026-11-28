"""Guard for PRD §0 rule 9: the frozen product must not change after the freeze.
Any change requires a version bump, a new freeze record and a full re-run of the evaluation."""

import hashlib
import json
from pathlib import Path

import pytest

import rag_assistant

ROOT = Path(__file__).resolve().parents[1]
FREEZE = ROOT / "results" / "product_freeze.json"


def _tree_hash() -> str:
    files = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted((ROOT / "src" / "rag_assistant").rglob("*.py"))}
    return hashlib.sha256("".join(f"{k}:{v}\n" for k, v in files.items()).encode()).hexdigest()


@pytest.mark.skipif(not FREEZE.exists(), reason="product not frozen yet")
def test_frozen_product_unchanged():
    f = json.loads(FREEZE.read_text(encoding="utf-8"))
    assert rag_assistant.__version__ == f["version"]
    assert hashlib.sha256((ROOT / "config.yaml").read_bytes()).hexdigest() == f["config_yaml_sha256"], \
        "config.yaml changed after the freeze: bump the version, re-freeze and re-run the evaluation"
    assert _tree_hash() == f["source_tree_sha256"], \
        "src/rag_assistant changed after the freeze: bump the version, re-freeze and re-run the evaluation"
