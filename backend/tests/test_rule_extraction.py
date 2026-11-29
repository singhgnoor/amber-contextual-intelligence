"""The LLM extracts spec rules; code checks every one; the comparison is made (and recorded) by code."""

from __future__ import annotations

import shutil

import pytest

from amber_site import services as S
from amber_site.db import connect, init_schema, one, rows
from amber_site.llm import LLMUnavailable
from amber_site.rag.rules import extract_project_rules, save_rules
from amber_site.rag.search import ensure_vectors, reset_index_cache
from amber_site.seed import seed_all, seed_project
from tests.conftest import PROJECTS
from tests.fakes import ScriptedLLM


def _rule(types, attr, op, value, unit, quote):
    return {"applies_types": types, "applies_tags": [], "attribute": attr, "op": op, "value": value, "unit": unit, "quote": quote}


ANSWERS = {  # what a model returns per clause; anything not listed has no rules
    "26 24 13 §2.3.C": {"rules": [_rule(["switchboard"], "sccr_kA", "gte", 50, "kA", "not less than 50 kA symmetrical"),
                                  _rule(["switchboard"], "voltage_V", "eq", 480, "V", "at 480 V")], "unclear": None},
    "26 24 16 §2.2.B": {"rules": [_rule(["panelboard"], "sccr_kA", "gte", 65, "kA", "not less than 22 kA")], "unclear": None},  # misread
    "26 05 19 §1.1.A": {"rules": [], "unclear": "Voltage class of conductors; conductors are not an equipment type."},
}


class RuleLLM(ScriptedLLM):
    def __init__(self, fail=False):
        super().__init__()
        self.fail = fail
        self.rule_calls: list[str] = []

    def structured(self, schema, *, system, user, purpose, model_role="extract", variant="a"):
        if schema.__name__ != "ClauseRules":
            return super().structured(schema, system=system, user=user, purpose=purpose, model_role=model_role, variant=variant)
        if self.fail:
            raise LLMUnavailable("quota")
        loc = user.split("\nClause ", 1)[1].split(":\n", 1)[0]
        self.rule_calls.append(loc)
        return schema.model_validate(ANSWERS.get(loc, {"rules": [], "unclear": None}))


@pytest.fixture()
def project(tmp_path):
    dst = tmp_path / "projects"
    shutil.copytree(PROJECTS, dst, ignore=shutil.ignore_patterns("captures", "photos"))
    conn = connect(tmp_path / "app.db")
    init_schema(conn)
    seed_all(conn, dst)
    yield conn, dst / "alpha-l3"
    conn.close()


def test_extraction_checks_every_rule(project):
    conn, folder = project
    llm = RuleLLM()
    rf, report = extract_project_rules(conn, llm, "alpha-l3", folder)
    by = rf.by_locator()
    assert by["26 24 13 §2.3.C"].status == "rules" and len(by["26 24 13 §2.3.C"].rules) == 2
    assert "65 kA is not in the quote" in by["26 24 16 §2.2.B"].note
    assert by["26 05 19 §1.1.A"].status == "unclear"
    no_number = [c for c in rf.clauses if c.note == "no number in the clause"]
    assert no_number and all(c.locator not in llm.rule_calls for c in no_number)  # no model call without a number
    assert report["rules"] == 2 and len(report["rejected"]) == 1 and len(report["unclear"]) == 1
    assert rf.extracted_by["method"] == "llm"

    save_rules(folder, rf)
    res = seed_project(conn, folder, force=True)
    assert any("26 24 16 §2.2.B#1" in r for r in res["spec"]["rejected"])
    codes = sorted(f["code"] + " " + f["subject_id"].split(":")[1] for f in rows(conn, "SELECT * FROM flags WHERE subject_type = 'spec_clause'"))
    assert codes == ["SPEC_RULE_UNCLEAR 26 05 19 §1.1.A", "SPEC_RULE_UNCLEAR 26 24 16 §2.2.B"]
    assert one(conn, "SELECT COUNT(*) AS n FROM requirements WHERE status = 'active'")["n"] == 2

    llm2 = RuleLLM()  # unchanged clauses are reused, not paid for again
    _, report2 = extract_project_rules(conn, llm2, "alpha-l3", folder)
    assert llm2.rule_calls == [] and report2["model_calls"] == 0
    _, report3 = extract_project_rules(conn, llm2, "alpha-l3", folder, force=True)
    assert report3["model_calls"] > 0


def test_service_writes_nothing_when_the_model_fails(app, tmp_path, monkeypatch):
    dst = tmp_path / "p2"
    shutil.copytree(PROJECTS, dst, ignore=shutil.ignore_patterns("captures", "photos"))
    object.__setattr__(app.settings, "projects_dir", dst)
    before = (dst / "alpha-l3" / "spec_rules.json").read_text(encoding="utf-8")
    app.llm = RuleLLM(fail=True)
    with pytest.raises(S.ServiceError, match="nothing was written"):
        S.extract_rules("alpha-l3")
    assert (dst / "alpha-l3" / "spec_rules.json").read_text(encoding="utf-8") == before
    app.llm = RuleLLM()
    res = S.extract_rules("alpha-l3", dry_run=True)
    assert res["result"]["written"] is None and res["needs_human"]
    assert (dst / "alpha-l3" / "spec_rules.json").read_text(encoding="utf-8") == before


def test_decision_records_the_code_comparison(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    sub = one(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND to_value = '35 kA'")
    comp = sub["confidence_breakdown"]["comparisons"]
    sccr = next(c for c in comp if c["attribute"] == "sccr_kA")
    assert sccr["element"] == "SB-2" and sccr["from"] == "50 kA" and sccr["to"] == 35 and sccr["unit"] == "kA"
    assert sccr["rule"] == {"op": "gte", "value": 50, "unit": "kA", "source": "Spec 26 24 13 §2.3.C",
                            "requirement_id": "alpha-l3:26 24 13 §2.3.C#1", "quote": "not less than 50 kA symmetrical"}
    assert sccr["result"] == "CONFLICT" and sccr["explanation"] == "35 kA ≥ 50 kA? no → CONFLICT"
    act = one(app.conn, "SELECT * FROM actions WHERE decision_id = ? AND type = 'deviation_request'", (sub["id"],))
    assert act["payload"]["comparison"][0]["result"] == "CONFLICT"


def test_reseed_keeps_vectors_of_unchanged_clauses(project):
    conn, folder = project
    reset_index_cache()
    llm = ScriptedLLM()
    ensure_vectors(conn, llm, "alpha-l3")
    n = len(llm.embedded)
    f = folder / "docs" / "specs" / "26-24-16-panelboards.md"
    f.write_text(f.read_text(encoding="utf-8").replace("door-in-door trims", "hinged trims"), encoding="utf-8")
    seed_project(conn, folder)
    llm.embedded.clear()
    ensure_vectors(conn, llm, "alpha-l3")
    assert len(llm.embedded) == 1 and "hinged trims" in llm.embedded[0] and n > 40
