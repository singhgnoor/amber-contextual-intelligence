"""The eval files must refer to clauses and records that exist, so they can't silently drift from the documents."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from amber_site.db import rows

EVAL = Path(__file__).resolve().parents[1] / "eval"


def test_eval_cases_point_at_real_clauses(conn):
    clauses = {f"Spec {r['locator']}" for r in rows(conn, "SELECT locator FROM spec_clauses")}
    cases = yaml.safe_load((EVAL / "rag_cases.yaml").read_text(encoding="utf-8"))
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        assert set(c.get("gold") or []) <= clauses, c["id"]
        assert bool(c.get("gold")) or c.get("abstain") or c.get("records") or c.get("no_label"), c["id"]
    exp = yaml.safe_load((EVAL / "rules_cases.yaml").read_text(encoding="utf-8"))
    assert {f"Spec {k}" for k in exp["rules"]} | {f"Spec {k}" for k in exp["none"]} <= clauses


def test_grounding_items_are_built_from_the_spec():
    sys.path.insert(0, str(EVAL))
    import rag_eval
    items = rag_eval.grounding_items()
    assert len(items) == 35 and sum(not i["should_flag"] for i in items) == 7
    assert all(i["answer"] != items[0]["answer"] for i in items[1:5])  # every corruption changes the answer


def test_site_cases_are_well_formed():
    sys.path.insert(0, str(EVAL))
    import site_eval
    cases = site_eval.load_cases()
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        inp = c["input"]
        assert inp["kind"] in {"install_check", "rfi"}, c["id"]
        for p in inp.get("photos", []):
            assert (site_eval.BACKEND / "projects" / site_eval.PROJECT / p).is_file(), (c["id"], p)
        for step in c.get("setup") or []:
            assert step in ("seed_captures", "seed_captures_and_photos") or set(step) == {"approve", "element"}, c["id"]
        assert c["expect"].get("status"), c["id"]
