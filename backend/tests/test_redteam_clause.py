"""Red-team: a clause number that isn't in the spec is reported as not found, never swapped for a near one.

lookup_spec(clause="26 99 99 §2.3.C") (no such section) used to return 26 24 13 §2.3.C at 0.8, and "26 24 13 §2.3.D"
(no such clause) returned §1.1.A at 0.8, both with needs_human false. The closest clauses may still be listed, but
labelled as not the clause asked for, with low confidence and needs_human.
"""

import pytest

from amber_site import services as S
from amber_site.rag.search import missing_clause_refs, reset_index_cache


@pytest.fixture(autouse=True)
def _fresh_index():
    reset_index_cache()


@pytest.mark.parametrize("ref", ["26 99 99 §2.3.C", "26 24 13 §2.3.D", "26 24 13 §9.9", "§7.7.Q"])
def test_a_clause_that_does_not_exist_is_not_found(app, ref):
    r = S.lookup_spec("alpha-l3", clause=ref)
    res = r["result"]
    assert r["needs_human"] and r["needs_human_reason"] == "not_found" and r["confidence"] <= 0.3
    assert res["abstained"] and "not in the spec" in res["reason"] and ref.split("§")[-1] in res["reason"]
    for c in res["clauses"]:  # anything listed is the closest, never presented as the one asked for
        assert c["clause"] != f"Spec {ref}"
        assert any(x.startswith("not the clause asked for") for x in c["reasons"])


@pytest.mark.parametrize("kw", [dict(clause="26 24 13 §2.3.D", element="SB-2"),
                                dict(question="what fault rating does 26 24 13 §2.3.D require for SB-2?")])
def test_a_missing_clause_with_an_element_is_still_not_confident(app, kw):
    r = S.lookup_spec("alpha-l3", **kw)
    assert r["needs_human"] and r["confidence"] <= 0.5
    s = S.search("alpha-l3", "26 24 13 §2.3.D SB-2")
    assert s["needs_human"] and s["needs_human_reason"] == "not_found" and s["confidence"] <= 0.3


def test_an_existing_clause_is_still_exact_and_confident(app):
    r = S.lookup_spec("alpha-l3", clause="26 24 13 §2.3.C")
    assert r["result"]["clauses"][0]["clause"] == "Spec 26 24 13 §2.3.C"
    assert not r["needs_human"] and r["confidence"] >= 0.9 and not r["result"]["abstained"]
    art = S.lookup_spec("alpha-l3", clause="26 24 13 §2.3")  # an article that exists
    assert not art["needs_human"] and not art["result"]["abstained"]


def test_missing_clause_refs(conn):
    assert missing_clause_refs(conn, "alpha-l3", "26 24 13 §2.3.C") == []
    assert missing_clause_refs(conn, "alpha-l3", "what does 26 24 13 §2.3.D say?") == ["26 24 13 §2.3.D"]
    assert missing_clause_refs(conn, "alpha-l3", "26 99 99 §2.3.C") == ["26 99 99 §2.3.C"]
    assert missing_clause_refs(conn, "alpha-l3", "what fault rating does SB-2 need?") == []
    assert missing_clause_refs(conn, "alpha-l3", "clause 2.3.C") == []
