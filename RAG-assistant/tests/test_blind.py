"""Blinding hides system identity (PRD §8.5 stage 2, PROTOCOL §4)."""

import json
from pathlib import Path

import pytest

import eval.blind as blind_mod

from eval_fixtures import write_fake_run

ROOT = Path(__file__).resolve().parents[1]
SYSTEM_STRINGS = ["rag_assistant@", "keyword_assistant@", "ABL-1", "ABL-2", "PROD", "KW", "BM25", "grounding off"]


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(blind_mod, "RESULTS", tmp_path)
    write_fake_run(tmp_path, "t1", statuses={("PROD", 1): "abstained_unverified", ("KW", 2): "not_found"})
    info = blind_mod.blind("t1")
    return tmp_path, info


def test_blind_file_has_no_system_identity(run):
    d, info = run
    text = (d / "blind_t1.jsonl").read_text(encoding="utf-8")
    for s in SYSTEM_STRINGS:
        assert s not in text, s
    for line in text.splitlines():
        it = json.loads(line)
        assert "system" not in it and "status" not in it and "system_id" not in it
        assert set(it) == {"blind_id", "question_id", "question", "answerable", "reference_answer", "context",
                           "answer", "abstention", "system_error"}


def test_abstention_texts_are_neutralised(run):
    d, _ = run
    items = [json.loads(line) for line in (d / "blind_t1.jsonl").read_text(encoding="utf-8").splitlines()]
    abst = [it for it in items if it["abstention"]]
    assert len(abst) == 2
    assert {it["answer"] for it in abst} == {blind_mod.NEUTRAL_ABSTENTION}
    assert "verify" not in "".join(it["answer"] for it in items)


def test_key_and_queue(run):
    d, info = run
    key = json.loads((d / "blind_key_t1.json").read_text(encoding="utf-8"))
    q = json.loads((d / "label_queue_t1.json").read_text(encoding="utf-8"))
    assert info["n_items"] == len(key) == 24
    assert len(q["A1"]) == 12 and all(key[b]["system"] in ("PROD", "KW") for b in q["A1"])
    assert set(q["A2_overlap"]) <= set(q["A1"]) and len(q["A2_overlap"]) == 12  # min(30, queue)
    # shuffled: not grouped by system
    order = [key[json.loads(l)["blind_id"]]["system"] for l in (d / "blind_t1.jsonl").read_text().splitlines()]
    assert order != sorted(order, key=["KW", "PROD", "ABL-1", "ABL-2"].index)


def test_blinding_is_reproducible(tmp_path, monkeypatch):
    monkeypatch.setattr(blind_mod, "RESULTS", tmp_path)
    write_fake_run(tmp_path, "t2")
    blind_mod.blind("t2")
    a = (tmp_path / "blind_t2.jsonl").read_text()
    blind_mod.blind("t2")
    assert (tmp_path / "blind_t2.jsonl").read_text() == a


def test_judges_and_label_app_never_read_the_key():
    files = list((ROOT / "eval" / "judges").glob("*.py")) + [ROOT / "eval" / "judge.py", ROOT / "eval" / "label_app.py"]
    for f in files:
        assert "blind_key" not in f.read_text(encoding="utf-8"), f.name
