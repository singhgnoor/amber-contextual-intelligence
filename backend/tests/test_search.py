"""Label-aware search: site labels first (tags, codes, clause numbers, attributes), then keywords and meaning.
Tables are answered from SQL and cited by key; prose comes from clause-level chunks; weak matches abstain."""

from __future__ import annotations

import pytest

from amber_site import services as S
from amber_site.db import one, rows
from amber_site.rag.labels import extract_labels, find_attributes
from amber_site.rag.search import SearchConfig, ensure_vectors, reset_index_cache, search
from tests.fakes import ScriptedLLM


@pytest.fixture()
def llm():
    reset_index_cache()
    return ScriptedLLM()


def _run(conn, llm, q, **kw):
    return search(conn, llm, "alpha-l3", q, SearchConfig(**kw))


def _labels(conn, q):
    return {(l["kind"], l["value"]) for l in extract_labels(conn, "alpha-l3", q, query=True).summary()}


# ------------------------------------------------------------------ labels

def test_labels_read_codes_attributes_values_and_clauses(conn):
    assert ("tag", "alpha-l3:SB-2") in _labels(conn, "thirty five K A for S B two")
    assert ("value", "kA:35") in _labels(conn, "thirty five K A for S B two")
    assert ("tag", "alpha-l3:SB-2") in _labels(conn, "the VLX-SB3000-50 board")
    assert ("tag", "alpha-l3:DB-3C") in _labels(conn, "the corridor panel")
    assert not any(k == "zone" for k, _ in _labels(conn, "the corridor panel"))  # 'corridor' is part of the alias
    assert ("spec", "alpha-l3:26 24 13 §2.3.C") in _labels(conn, "what does 262413 2.3.C say")
    assert ("spec", "alpha-l3:26 24 13 §2.3.C") in _labels(conn, "section 26 24 13 clause 2.3.c")
    assert ("article", "26 24 13 §2.3") in _labels(conn, "26 24 13 §2.3")
    assert ("clause", "2.3.C") in _labels(conn, "what is in §2.3.C")
    assert ("value", "m:1.2") in _labels(conn, "1200 mm in front")
    assert ("order_line", "alpha-l3:PO-1042/1") in _labels(conn, "PO 1042")
    assert ("zone", "alpha-l3:Z304") in _labels(conn, "room 304")


def test_longest_attribute_phrase_wins():
    assert find_attributes("Switchboards shall have a short-circuit current rating of 50 kA", query=False) == {"sccr_kA": "short circuit current rating"}
    assert "rated_current_A" in find_attributes("what is the current rating of SB-2", query=True)
    assert find_attributes("model", query=False) == {}  # generic words only count in questions
    assert find_attributes("model", query=True) == {"model_no": "model"}


def test_tables_never_enter_the_index(conn):
    assert {r["kind"] for r in rows(conn, "SELECT DISTINCT kind FROM chunks")} <= {"spec", "transcript"}
    assert one(conn, "SELECT COUNT(*) AS n FROM chunk_labels")["n"] > 100


# ------------------------------------------------------------------ ranking

@pytest.mark.parametrize("dense", [True, False])
def test_attribute_question_finds_the_rule_clause(conn, llm, dense):
    llm.embed_enabled = dense
    r = _run(conn, llm, "what fault rating does SB-2 need?")
    assert not r.abstained
    top = r.hits[0]
    assert top.locator == "Spec 26 24 13 §2.3.C"
    assert any("sccr_kA" in x and "fault rating" in x for x in top.reasons)
    assert any(x.startswith("holds the rule sccr_kA ≥ 50 kA") for x in top.reasons)
    assert top.citation["lines"] == "46" and top.citation["doc"].endswith("26-24-13-switchboards.md")
    rule = r.records["rules"][0]
    assert rule["clause"] == "Spec 26 24 13 §2.3.C" and rule["applies_because"] == ["SB-2 is a switchboard"]
    assert [o["citation"]["locator"] for o in r.records["order_lines"]] == ["PO-1042 line 1"]
    assert r.channels["dense"].startswith("on" if dense else "unavailable")


def test_wrong_element_type_is_pushed_down(conn, llm):
    r = _run(conn, llm, "kA rating of the corridor panel", k=5)
    assert r.hits[0].locator == "Spec 26 24 16 §2.2.B"
    sw = next(h for h in r.hits if h.locator == "Spec 26 24 13 §2.3.C")
    assert any(x.startswith("pushed down: about switchboard") for x in sw.reasons)
    assert r.records["rules"][0]["rule"] == "sccr_kA ≥ 22 kA"


def test_exact_clause_number_comes_first_and_alone(conn, llm):
    r = _run(conn, llm, "26 24 13 §2.3.C")
    assert r.hits[0].locator == "Spec 26 24 13 §2.3.C" and r.hits[0].score > 1.0
    assert all(h.label_score > 0 for h in r.hits)


def test_synonym_question_without_codes(conn, llm):
    r = _run(conn, llm, "how much clear space in front of the UPS?")
    assert r.hits[0].locator == "Spec 26 05 00 §3.4.D"
    assert [x["rule"] for x in r.records["rules"]] == ["front_clearance_m ≥ 1.2 m"]


def test_unanswerable_question_abstains(conn, llm):
    for dense in (True, False):
        llm.embed_enabled = dense
        r = _run(conn, llm, "who approved the pizza order for the site party?")
        assert r.abstained and r.hits == [] and r.reason


def test_table_question_returns_sql_rows_not_prose(conn, llm):
    r = _run(conn, llm, "PO-1042")
    assert [o["citation"]["locator"] for o in r.records["order_lines"]] == ["PO-1042 line 1"]
    assert r.records["order_lines"][0]["citation"]["doc"] == "order_lines.csv"


def test_channel_ablation_switches(conn, llm):
    only_labels = _run(conn, llm, "minimum SCCR for panelboards", use_bm25=False, use_dense=False)
    assert only_labels.hits[0].locator == "Spec 26 24 16 §2.2.B"
    assert only_labels.channels == {"labels": "on", "bm25": "off", "dense": "off"}


# ------------------------------------------------------------------ vectors

def test_vectors_are_stored_and_only_new_text_is_embedded(conn, llm):
    idx = ensure_vectors(conn, llm, "alpha-l3")
    n = one(conn, "SELECT COUNT(*) AS n FROM chunks")["n"]
    assert len(idx) == n and len(llm.embedded) == n
    assert one(conn, "SELECT COUNT(*) AS n FROM chunks WHERE embedding_model = 'fake-model'")["n"] == n
    llm.embedded.clear()
    assert ensure_vectors(conn, llm, "alpha-l3") is idx and llm.embedded == []
    llm.models = {**llm.models, "embed": "other-model"}  # a model change re-embeds everything
    assert len(ensure_vectors(conn, llm, "alpha-l3")) == n and len(llm.embedded) == n


# ------------------------------------------------------------------ transcripts + service

def test_transcripts_are_searchable_with_recording_citations(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    res = S.search("alpha-l3", "why did SB-2 change to 35 kA?")
    hits = res["result"]["hits"]
    rec = [h for h in hits if h["kind"] == "transcript"]
    assert rec and rec[0]["citation"]["source_type"] == "span" and rec[0]["citation"]["t_start_ms"] is not None
    assert any("names SB-2" in x for x in rec[0]["reasons"])
    assert res["confidence"] >= 0.8 and not res["needs_human"]
    assert any(s["locator"] == "PO-1042 line 1" for s in res["sources"])


def test_service_search_says_not_found(app):
    res = S.search("alpha-l3", "who approved the pizza order for the site party?")
    assert res["result"]["abstained"] and res["needs_human"] and res["needs_human_reason"] == "not_found"
