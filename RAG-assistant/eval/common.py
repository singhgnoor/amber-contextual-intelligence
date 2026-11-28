"""Shared helpers for the evaluation scripts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
PROJECT = EVAL_DIR.parent
DOCS_DIR = EVAL_DIR / "corpus" / "docs"
QUESTIONS = EVAL_DIR / "questions.jsonl"
RESULTS = PROJECT / "results"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_questions(split: str | None = None) -> list[dict]:
    """Load the frozen question set. split='dev' | 'test' | None (all)."""
    rows = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if split is None or r["split"] == split]
