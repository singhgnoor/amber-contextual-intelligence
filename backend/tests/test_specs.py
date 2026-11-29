"""Specs are split by clause; rules are checked against their clause before they are used."""

from __future__ import annotations

import json
import shutil

import pytest

from amber_site.checks import check_against_requirements, requirements_for, Outcome
from amber_site.db import connect, init_schema, one, rows
from amber_site.rag.loader import SourceFile
from amber_site.rag.rules import check_rule, op_in_quote
from amber_site.rag.spec_parser import SpecParseError, parse_spec
from amber_site.seed import seed_all
from tests.conftest import PROJECTS

SAMPLE = """# SECTION 26 24 13 - SWITCHBOARDS

Preamble line that is not a clause.

## PART 2 - PRODUCTS

### 2.3 RATINGS

A. Ratings on a nameplate.

B. Shop drawings, including:
   1. One-line diagram showing the short-circuit
      current rating.
      a. Show it in kA.
   2. Nameplate schedule.

D. Switchboards shall be rated not less than 50 kA, and the working
space shall be 1.2 m clear in front.

2.4 m is not an article heading because it is not in capitals.

END OF SECTION 26 24 13
"""


def _src(text: str, name: str = "docs/specs/x.md") -> SourceFile:
    return SourceFile(name, text, "0" * 64)


def test_parser_numbering_lines_and_lead_in():
    res = parse_spec(_src(SAMPLE))
    locs = [c.locator for c in res.clauses]
    assert locs == ["26 24 13 §2.3.A", "26 24 13 §2.3.B", "26 24 13 §2.3.B.1", "26 24 13 §2.3.B.1.a",
                    "26 24 13 §2.3.B.2", "26 24 13 §2.3.D"]
    by = {c.locator: c for c in res.clauses}
    sub = by["26 24 13 §2.3.B.1"]
    assert sub.text == "One-line diagram showing the short-circuit current rating."
    assert (sub.start_line, sub.end_line) == (12, 13) and sub.parent_locator == "26 24 13 §2.3.B"
    assert by["26 24 13 §2.3.B.1.a"].lead_in == ["Shop drawings, including:", sub.text]
    d = by["26 24 13 §2.3.D"]
    assert d.text.endswith("2.4 m is not an article heading because it is not in capitals.")  # prose stays in the clause
    assert d.citation_label == "Spec 26 24 13 §2.3.D"
    assert d.search_text.startswith("Spec 26 24 13 Switchboards > Part 2 Products > 2.3 Ratings > D.")
    assert any("paragraph 2.3.D follows 2.3.B" in i for i in res.issues)


def test_parser_errors():
    with pytest.raises(SpecParseError, match="duplicate clause"):
        parse_spec(_src("SECTION 26 24 13 - X\nPART 2 - P\n2.3 RATINGS\nA. one\nA. two\n"))
    with pytest.raises(SpecParseError, match="no 'SECTION"):
        parse_spec(_src("PART 2 - P\n"))
    with pytest.raises(SpecParseError, match="before a SECTION"):
        parse_spec(_src("SECTION 26 24 13 - X\nA. orphan\n"))


def test_op_detection_and_rule_check():
    q = "Switchboards shall have a short-circuit current rating of not less than 50 kA symmetrical at 480 V."
    assert (op_in_quote(q, "50 kA"), op_in_quote(q, "480 V")) == ("gte", "eq")
    assert op_in_quote("loads not to exceed 80 kW", "80 kW") == "lte"
    assert op_in_quote("10 min or more", "10 min") == "gte"
    types = {"switchboard", "panelboard"}
    good = {"applies_types": ["switchboard"], "attribute": "sccr_kA", "op": "gte", "value": 50, "unit": "kA", "quote": "not less than 50 kA"}
    assert check_rule(good, q, "SWITCHBOARDS", types, set()).ok
    bad_op = {**good, "op": "lte"}
    assert "the quote says 'gte'" in check_rule(bad_op, q, "SWITCHBOARDS", types, set()).problems[0]
    wrong_type = {**good, "applies_types": ["panelboard"]}
    assert "not named in the clause" in check_rule(wrong_type, q, "SWITCHBOARDS", types, set()).problems[0]
    invented = {**good, "quote": "not less than 65 kA"}
    assert "not in the clause text" in check_rule(invented, q, "SWITCHBOARDS", types, set()).problems[0]
    unknown_attr = {**good, "attribute": "ip_rating"}
    assert not check_rule(unknown_attr, q, "SWITCHBOARDS", types, set()).ok


def test_seeded_clauses_cite_spec_number_file_and_lines(conn):
    c = one(conn, "SELECT * FROM spec_clauses WHERE locator = '26 24 13 §2.3.C'")
    assert c["citation"] == {"source_type": "spec", "ref_id": "alpha-l3:26 24 13 §2.3.C",
                             "doc": "docs/specs/26-24-13-switchboards.md", "lines": "46",
                             "locator": "Spec 26 24 13 §2.3.C", "quote": c["text"]}
    assert c["rule_status"] == "rules"
    n = one(conn, "SELECT COUNT(*) AS n FROM spec_clauses")["n"]
    assert n == one(conn, "SELECT COUNT(*) AS n FROM chunks WHERE kind = 'spec'")["n"] > 40
    assert one(conn, "SELECT COUNT(*) AS n FROM requirements WHERE status = 'active'")["n"] == 7
    sub = one(conn, "SELECT * FROM spec_clauses WHERE locator = '26 24 13 §1.2.B.2'")
    assert sub["level"] == "subparagraph" and sub["lead_in"] == ["Shop drawings, including:"]
    assert one(conn, "SELECT COUNT(*) AS n FROM flags WHERE subject_type = 'spec_clause'")["n"] == 0


def _project_copy(tmp_path):
    dst = tmp_path / "projects"
    shutil.copytree(PROJECTS, dst, ignore=shutil.ignore_patterns("captures", "photos"))
    return dst


def test_rejected_rule_is_flagged_and_not_used(tmp_path):
    projects = _project_copy(tmp_path)
    p = projects / "alpha-l3" / "spec_rules.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    for c in data["clauses"]:
        if c["locator"] == "26 24 13 §2.3.C":
            c["rules"][0]["value"] = 65  # the model "misread" 50 as 65
    p.write_text(json.dumps(data), encoding="utf-8")
    conn = connect(tmp_path / "app.db")
    init_schema(conn)
    res = seed_all(conn, projects)[0]
    assert any("26 24 13 §2.3.C#1" in r and "65 kA is not in the quote" in r for r in res["spec"]["rejected"])
    assert one(conn, "SELECT rule_status FROM spec_clauses WHERE locator = '26 24 13 §2.3.C'")["rule_status"] == "partial"
    flag = one(conn, "SELECT * FROM flags WHERE code = 'SPEC_RULE_UNCLEAR'")
    assert "Spec 26 24 13 §2.3.C" in flag["message"] and flag["citations"][0]["lines"] == "46"
    sb2 = one(conn, "SELECT * FROM elements WHERE tag = 'SB-2'")
    assert requirements_for(conn, sb2, "sccr_kA") == []
    out = Outcome()
    assert check_against_requirements(conn, sb2, "sccr_kA", 35, "kA", out, [], conflict_code="X", subject="t") == "needs_info"
    assert [r["locator"] for r in requirements_for(conn, sb2, "sccr_kA", status="rejected")] == ["26 24 13 §2.3.C"]
    conn.close()


def test_changed_clause_makes_its_rules_stale(tmp_path):
    projects = _project_copy(tmp_path)
    f = projects / "alpha-l3" / "docs" / "specs" / "26-24-13-switchboards.md"
    f.write_text(f.read_text(encoding="utf-8").replace("not less than 50 kA", "not less than 65 kA"), encoding="utf-8")
    conn = connect(tmp_path / "app.db")
    init_schema(conn)
    res = seed_all(conn, projects)[0]
    assert res["spec"]["stale"] == ["26 24 13 §2.3.C"]
    assert {r["status"] for r in rows(conn, "SELECT status FROM requirements WHERE clause_id LIKE '%2.3.C'")} == {"stale"}
    assert one(conn, "SELECT COUNT(*) AS n FROM flags WHERE code = 'SPEC_RULE_STALE'")["n"] == 2
    conn.close()


def test_old_database_is_migrated(tmp_path):
    conn = connect(tmp_path / "old.db")
    conn.executescript("CREATE TABLE spec_clauses (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, locator TEXT NOT NULL, "
                       "title TEXT, text TEXT NOT NULL, citation TEXT NOT NULL);"
                       "CREATE TABLE chunks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL, "
                       "ref_id TEXT NOT NULL, locator TEXT, text TEXT NOT NULL, embedding BLOB);")
    init_schema(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(spec_clauses)")}
    assert {"doc", "start_line", "clause_sha", "rule_status"} <= cols
    assert seed_all(conn, PROJECTS)[0]["seeded"] is True
    conn.close()
