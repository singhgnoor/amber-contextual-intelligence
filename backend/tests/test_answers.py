"""Model-written prose is grounding-checked; lookup_spec; label suggestions; adaptive temperature."""

from __future__ import annotations

import re

import pytest

from amber_site import services as S
from amber_site.llm import _NO_TEMPERATURE, LLM
from amber_site.rag.grounding.lettuce import StubDetector, spans_for_phrases
from amber_site.rag.search import reset_index_cache


@pytest.fixture(autouse=True)
def _fresh_index():
    reset_index_cache()


def _num_of(user: str, needle: str) -> int:
    """The [n] of the first source line containing `needle` in the prompt the model was given."""
    for line in user.split("\n"):
        m = re.match(r"\[(\d+)\] ", line)
        if m and needle in line:
            return int(m.group(1))
    raise AssertionError(f"{needle} not among the sources")


def test_why_answer_is_verified_when_grounded(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.detector = StubDetector()
    app.llm.answer = lambda user: {"answer": f"SB-2 must be at least 50 kA [{_num_of(user, '§2.3.C')}][{_num_of(user, 'SB-2 on')}]. "
                                             f"The site chose a 35 kA board [{_num_of(user, '35 kA switchboard')}].",
                                   "used_sources": [], "insufficient": False}
    res = S.ask_why("alpha-l3", "SB-2")
    r = res["result"]
    assert r["answer_check"]["status"] == "verified" and r["answer"].startswith("SB-2 must be at least 50 kA")
    n = int(re.search(r"\[(\d+)\]", r["answer"]).group(1))
    assert res["sources"][n - 1]["locator"] == "Spec 26 24 13 §2.3.C"  # [n] is source n of the response


def test_why_answer_with_invented_value_is_dropped(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.detector = StubDetector(spans_for_phrases("600 V"))
    app.llm.answer = lambda user: {"answer": f"SB-2 must be rated 50 kA at 600 V [{_num_of(user, '§2.3.C')}].",
                                   "used_sources": [], "insufficient": False}
    r = S.ask_why("alpha-l3", "SB-2")["result"]
    assert r["answer"] is None and r["answer_check"]["status"] == "unverified"
    assert any("600" in x for s in r["answer_check"]["check"]["sentences"] for x in s["reasons"])
    assert "SB-2" in r["explanation"]  # the deterministic explanation is still there


def test_answer_that_cites_too_little_is_not_shown(app):
    """'SB-2 needs at least 50 kA' citing only the clause (which never names SB-2), and no single source says
    both: the answer is dropped, not silently re-cited."""
    app.detector = StubDetector()
    app.llm.answer = lambda user: {"answer": f"SB-2 needs at least 50 kA [{_num_of(user, '§2.3.C')}].",
                                   "used_sources": [], "insufficient": False}
    r = S.lookup_spec("alpha-l3", question="what fault rating does SB-2 need?", answer=True)
    chk = r["result"]["answer_check"]
    assert chk["status"] == "unverified" and r["result"]["answer"] is None and r["confidence"] <= 0.6
    assert any("'SB-2' not in cited text" == x for x in chk["check"]["sentences"][0]["reasons"])
    assert r["result"]["clauses"][0]["clause"] == "Spec 26 24 13 §2.3.C"  # the clauses are still returned


def test_without_detector_answer_is_only_flagged(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.llm.answer = lambda user: {"answer": f"SB-2 must be at least 50 kA [{_num_of(user, '§2.3.C')}][{_num_of(user, 'SB-2 on')}].",
                                   "used_sources": [], "insufficient": False}
    r = S.ask_why("alpha-l3", "SB-2")["result"]
    assert r["answer_check"]["status"] == "flagged" and r["answer_check"]["check"]["detector"].startswith("unavailable")


def test_lookup_spec_returns_clauses_rules_and_a_checked_answer(app):
    app.detector = StubDetector()
    app.llm.answer = lambda user: {"answer": f"SB-2 needs a short-circuit rating of at least 50 kA "
                                             f"[{_num_of(user, '§2.3.C')}][{_num_of(user, 'SB-2 on')}].",
                                   "used_sources": [], "insufficient": False}
    res = S.lookup_spec("alpha-l3", question="what fault rating does SB-2 need?", answer=True)
    r = res["result"]
    assert r["clauses"][0]["clause"] == "Spec 26 24 13 §2.3.C"
    assert r["clauses"][0]["citation"]["lines"] == "46"
    assert {x["status"] for x in r["clauses"][0]["rules"]} == {"active"}
    assert r["rules"][0]["rule"] == "sccr_kA ≥ 50 kA" and r["rules"][0]["applies_because"] == ["SB-2 is a switchboard"]
    assert r["answer_check"]["status"] == "verified" and "50 kA" in r["answer"]
    assert res["confidence"] >= 0.9 and not res["needs_human"]


def test_lookup_spec_by_clause_number_and_not_found(app):
    r = S.lookup_spec("alpha-l3", clause="26 05 00 §3.4.D")["result"]
    assert r["clauses"][0]["clause"] == "Spec 26 05 00 §3.4.D" and "1.2 m" in r["clauses"][0]["text"]
    nf = S.lookup_spec("alpha-l3", question="what colour should the site office be painted?")
    assert nf["result"]["abstained"] and nf["needs_human"] and nf["needs_human_reason"] == "not_found"
    with pytest.raises(S.ServiceError):
        S.lookup_spec("alpha-l3")


def test_lookup_spec_for_equipment_no_clause_covers_is_not_found(app):
    """Judge review: 'what fault rating does ATS-1 need?' came back 0.95 from switchboard clauses. A named type
    that no clause or rule covers is not_found; SB-2 (a switchboard) stays confident."""
    for q in ("what fault rating does ATS-1 need?", "what fault rating does the UPS need?"):
        res = S.lookup_spec("alpha-l3", question=q)
        r = res["result"]
        assert res["confidence"] <= 0.3 and res["needs_human"] and res["needs_human_reason"] == "not_found", q
        assert r["answer_found"] is False and r["not_covered"] and not r["rules"], q
    ok = S.lookup_spec("alpha-l3", question="what fault rating does SB-2 need?")
    assert ok["result"]["rules"][0]["rule"] == "sccr_kA ≥ 50 kA"
    assert ok["confidence"] >= 0.9 and not ok["needs_human"] and "not_covered" not in ok["result"]


def test_lookup_spec_uncovered_type_stays_not_found_even_with_a_model_answer(app):
    app.detector = StubDetector()
    app.llm.answer = lambda user: {"answer": "ATS-1 needs at least 50 kA [1].", "used_sources": [1], "insufficient": False}
    res = S.lookup_spec("alpha-l3", question="what fault rating does ATS-1 need?", answer=True)
    assert res["confidence"] <= 0.3 and res["needs_human_reason"] == "not_found"


def test_model_suggested_labels_are_marked_and_capped(app):
    app.llm.suggestion = {"tags": ["DB-3C"], "types": [], "attributes": ["sccr_kA"], "rooms": [], "nothing_fits": False}
    res = S.search("alpha-l3", "how strong does the little board near the riser have to be")
    labs = res["result"]["labels"]
    assert {(l["kind"], l["value"]) for l in labs if l.get("suggested_by_model")} >= {("tag", "alpha-l3:DB-3C"), ("attribute", "sccr_kA")}
    assert res["confidence"] <= 0.5 and res["needs_human"]
    assert res["result"]["records"]["rules"][0]["suggested_by_model"] is True
    top = res["result"]["hits"][0]
    assert top["locator"] == "Spec 26 24 16 §2.2.B" and any(x.startswith("suggested:") for x in top["reasons"])
    # a question that names something exactly never asks the model
    app.llm.suggestion = None
    assert S.search("alpha-l3", "SB-2 rating")["result"]["channels"].get("suggest") is None


class _Resp:
    class _Msg:
        refusal = None
        parsed = None
    choices = [type("C", (), {"message": _Msg})()]
    usage = type("U", (), {"prompt_tokens": 1, "completion_tokens": 1})()


def test_temperature_is_dropped_once_for_models_that_reject_it():
    calls = []

    def fake_call(**kw):
        calls.append(kw)
        if "temperature" in kw:
            raise RuntimeError("Error code: 400 - Unsupported value: 'temperature' does not support 0 with this model. "
                               "Only the default (1) value is supported.")
        return "ok"

    _NO_TEMPERATURE.discard("gpt-6.1-terra")
    llm = LLM(mode="openai", models={}, replay_dir=None)
    assert llm._with_temperature("gpt-6.1-terra", 0, fake_call) == "ok"
    assert calls == [{"temperature": 0}, {}]
    calls.clear()
    assert llm._with_temperature("gpt-6.1-terra", 0, fake_call) == "ok" and calls == [{}]  # remembered
    with pytest.raises(RuntimeError, match="quota"):
        llm._with_temperature("gpt-4.1-mini", 0, lambda **kw: (_ for _ in ()).throw(RuntimeError("quota exceeded")))
    _NO_TEMPERATURE.discard("gpt-6.1-terra")


def test_mcp_exposes_lookup_spec_read_only():
    import asyncio

    from amber_site.mcp_server import build_mcp
    tools = {t.name: t for t in asyncio.run(build_mcp().list_tools())}
    assert "lookup_spec" in tools and tools["lookup_spec"].annotations.read_only_hint is True
    assert "approve" not in " ".join(tools)  # still no approve tool


def test_spec_api_route(app):
    from fastapi.testclient import TestClient

    from amber_site.api import app as api
    c = TestClient(api)  # no lifespan: the MCP session manager may start only once per process (test_api does)
    r = c.get("/api/projects/alpha-l3/spec", params={"q": "minimum SCCR for panelboards"}).json()
    assert r["result"]["clauses"][0]["clause"] == "Spec 26 24 16 §2.2.B"
    assert r["sources"][0]["locator"] == "Spec 26 24 16 §2.2.B"


def test_lookup_spec_says_not_found_when_no_clause_answers(app):
    app.llm.answer = {"answer": "", "used_sources": [], "insufficient": True}
    r = S.lookup_spec("alpha-l3", question="what fault rating does SB-2 need?", answer=True)
    assert r["result"]["clauses"]  # clauses are found, but the model says they don't answer it
    assert r["result"]["answer"] is None and r["result"]["answer_found"] is False
    assert r["needs_human"] and r["needs_human_reason"] == "not_found" and r["confidence"] <= 0.3


@pytest.mark.parametrize("question", ["What is the warranty period for the UPS batteries?",
                                      "What refrigerant must the chillers use?",
                                      "How many spare breakers must each distribution board have?"])
def test_spec_question_it_does_not_cover_is_never_confident(app, question):
    # panel review B3: a label hit ('UPS', 'chiller') used to give 0.90-0.95 with no handoff, on the MCP default path
    app.llm.answer = lambda user: {"answer": "", "used_sources": [], "insufficient": True}
    res = S.lookup_spec("alpha-l3", question=question)
    assert res["needs_human"] and res["confidence"] <= 0.5
    assert res["needs_human_reason"] in {"not_found", "low_confidence"}
    if res["result"]["clauses"]:  # code found the gap; reading the closest clauses settles it as not in the spec
        assert res["result"]["unanswered_words"] and res["result"]["answer_found"] is False
        assert res["needs_human_reason"] == "not_found" and res["confidence"] <= 0.3


def test_gap_without_a_model_stays_unsure_not_confident(app):
    app.llm.answer = None  # like replay mode with no recording: the reading step is unavailable
    res = S.lookup_spec("alpha-l3", question="What is the warranty period for the UPS batteries?")
    assert res["needs_human"] and res["confidence"] <= 0.5 and "warranty" in res["result"]["unanswered_words"]


def test_answer_in_other_words_is_confirmed_by_reading(app):
    # 'maker' isn't in the spec ('manufacturer' is): code is unsure, the checked answer settles it
    app.detector = StubDetector()
    app.llm.answer = lambda user: {"answer": f"No. They must come from the same manufacturer [{_num_of(user, '§2.1.A')}].",
                                   "used_sources": [], "insufficient": False}
    res = S.lookup_spec("alpha-l3", question="can the panelboards come from a different maker than the switchboards")
    assert res["result"]["answer_found"] is True and res["result"]["unanswered_words"]
    assert res["confidence"] <= 0.85


def test_answerable_questions_keep_their_confidence(app):
    for q in ("what fault rating does SB-2 need?", "how much working space in front of the UPS?", "chiller cooling capacity"):
        res = S.lookup_spec("alpha-l3", question=q)
        assert not res["result"].get("unanswered_words") and res["confidence"] >= 0.8, q
