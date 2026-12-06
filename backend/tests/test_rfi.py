"""RFIs: Amber answers from the records when it can show where the answer comes from; otherwise a person does.

Escalation is an RFI_OPEN flag raised to the site manager through the outbox; answering the RFI resolves the flag,
which closes the raise. "Not found", "not verified" and "no model" stay distinguishable.
"""

import re

import pytest

from amber_site import services as S
from amber_site.db import one
from amber_site.rag.grounding.lettuce import StubDetector
from amber_site.rag.search import reset_index_cache


@pytest.fixture(autouse=True)
def _fresh_index():
    reset_index_cache()


def _num_of(user: str, needle: str) -> int:
    for line in user.split("\n"):
        m = re.match(r"\[(\d+)\] ", line)
        if m and needle in line:
            return int(m.group(1))
    raise AssertionError(f"{needle} not among the sources")


def ask(question, **kw):
    kw.setdefault("project_id", "alpha-l3")
    kw.setdefault("raised_by_role", "SITE_ENGINEER")
    return S.raise_rfi(question=question, **kw)


def test_spec_question_is_answered_by_code_with_the_clause(app):
    r = ask("What is the minimum fault rating for SB-2?")
    rfi = r["result"]["rfi"]
    assert rfi["status"] == "answered" and rfi["answered_by"] == "AMBER" and rfi["amber_answer_by"] == "code"
    assert "26 24 13 §2.3.C" in rfi["final_answer"] and "50 kA" in rfi["final_answer"]
    assert rfi["element"] == "SB-2"  # the question names exactly one element
    assert not r["needs_human"] and r["confidence"] >= 0.85
    assert any(s.get("locator") == "Spec 26 24 13 §2.3.C" for s in r["sources"])
    assert rfi["flag"] is None and not rfi["raises"]


def test_a_value_in_the_question_is_checked_against_the_rule(app):
    rfi = ask("Can we use a 35 kA switchboard for SB-2?")["result"]["rfi"]
    assert rfi["status"] == "answered" and "35 kA would not meet it" in rfi["final_answer"]


def test_model_answer_is_used_only_when_verified(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.detector = StubDetector()
    app.llm.answer = lambda user: {"answer": f"DB-3C was moved to the spine corridor because the new cable tray clashes "
                                             f"with it [{_num_of(user, 'clashes with DB-3C')}].",
                                   "used_sources": [], "insufficient": False}
    # a why with what changed ("why did DB-3C move?") is answered by code from the trail (test_rfi_why.py); this one
    # names no change, so it goes to the model
    r = ask("What did the site walk say about DB-3C and the electrical room?", element="DB-3C")
    rfi = r["result"]["rfi"]
    assert rfi["status"] == "answered" and rfi["amber_answer_by"] == "model" and "cable tray" in rfi["final_answer"]
    n = int(re.search(r"\[(\d+)\]", rfi["final_answer"]).group(1))
    assert "clashes with DB-3C" in r["sources"][n - 1]["quote"]  # [n] is source n of the response


def test_unanswerable_question_goes_to_the_site_manager(app):
    app.llm.answer = lambda user: {"answer": "", "used_sources": [], "insufficient": True}
    r = ask("Can the riser door open outwards onto the corridor?", zone="310")
    rfi = r["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["answered_by"] is None and rfi["final_answer"] is None
    assert rfi["amber_status"] in {"not_found", "insufficient"} and r["needs_human"] and r["needs_human_reason"] == "rfi_open"
    assert rfi["flag"]["code"] == "RFI_OPEN" and rfi["flag"]["status"] == "open"
    raise_ = rfi["raises"][0]
    assert raise_["to_role"] == "SITE_MANAGER" and raise_["kind"] == "request" and raise_["status"] == "queued"
    full = S.get_raise(raise_["id"])["result"]
    assert rfi["id"] in full["subject"] or rfi["id"] in full["body"]
    assert full["subject"].startswith("Request for information")
    # the person's answer closes the loop: flag resolved, raise closed, RFI answered with the role
    done = S.answer_rfi(rfi["id"], "Yes, outwards is fine; keep 1.2 m clear in front of it.", "SITE_MANAGER")
    d = done["result"]["rfi"]
    assert d["status"] == "answered" and d["answered_by"] == "SITE_MANAGER" and d["final_answer"].startswith("Yes")
    assert not done["needs_human"] and done["sources"][0]["source_type"] == "rfi_answer"
    assert one(app.conn, "SELECT status FROM flags WHERE id = ?", (rfi["flag_id"],))["status"] == "resolved"
    assert S.get_raise(raise_["id"])["result"]["status"] == "closed"
    # repeating the same answer is safe; a different answer from someone else is refused
    assert S.answer_rfi(rfi["id"], "Yes, outwards is fine; keep 1.2 m clear in front of it.", "SITE_MANAGER")["result"]["already_answered"]
    with pytest.raises(S.ServiceError, match="already answered"):
        S.answer_rfi(rfi["id"], "No.", "ENGINEER_OF_RECORD")


def test_no_model_is_reported_as_no_model_not_as_not_found(app):
    app.llm.answer = None  # the scripted model has no answer: LLMUnavailable
    rfi = ask("Why was DB-3C moved?", element="DB-3C")["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["amber_status"] == "unavailable"


def test_asking_for_a_person_skips_amber_and_escalation_works_after_an_answer(app):
    rfi = ask("What is the minimum fault rating for SB-2?", ask_person=True)["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["amber_status"] == "asked_for_person"
    answered = ask("What is the minimum fault rating for SB-1?", client_rfi_id="rfi-sb1")["result"]["rfi"]
    assert answered["status"] == "answered"
    esc = S.escalate_rfi(answered["id"], "SITE_ENGINEER", "need the EOR to confirm for the new board")["result"]["rfi"]
    assert esc["status"] == "open" and esc["flag"]["code"] == "RFI_OPEN" and esc["raises"][0]["status"] == "queued"
    assert esc["amber_answer"]  # Amber's earlier answer stays on record


def test_rfis_are_idempotent_and_listed(app):
    a = ask("What is the minimum fault rating for SB-2?", client_rfi_id="rfi-1")
    b = ask("What is the minimum fault rating for SB-2?", client_rfi_id="rfi-1")
    assert b["result"]["duplicate"] and a["result"]["rfi"]["id"] == b["result"]["rfi"]["id"]
    ask("Can the riser door open outwards onto the corridor?", ask_person=True)
    lst = S.list_rfis("alpha-l3")["result"]
    assert lst["counts"] == {"answered": 1, "open": 1} and lst["count"] == 2
    assert [r["status"] for r in S.list_rfis("alpha-l3", status="open")["result"]["rfis"]] == ["open"]


@pytest.mark.parametrize("kw, msg", [
    ({"question": "Why?"}, "Write the question"),
    ({"question": "What is the fault rating for SB-2?", "raised_by_role": None}, "raised_by_role is required"),
    ({"question": "What is the fault rating for SB-2?", "raised_by_role": "Priya"}, "role label"),
    ({"question": "What is the fault rating for XX-9?", "element": "XX-9"}, "No element matches"),
])
def test_bad_rfis_are_refused(app, kw, msg):
    kw.setdefault("raised_by_role", "SITE_ENGINEER")
    with pytest.raises(S.ServiceError, match=msg):
        S.raise_rfi(project_id="alpha-l3", **kw)


def test_mcp_tools_and_rest_routes(app):
    import asyncio

    from fastapi.testclient import TestClient

    from amber_site.api import app as api
    from amber_site.mcp_server import build_mcp
    tools = {t.name: t for t in asyncio.run(build_mcp().list_tools())}
    assert {"raise_rfi", "list_rfis", "get_rfi", "log_install_check", "install_status"} <= set(tools)
    assert tools["install_status"].annotations.read_only_hint and tools["list_rfis"].annotations.read_only_hint
    assert not any("answer" in t or "approve" in t for t in tools)  # people answer RFIs and approve in the portal

    c = TestClient(api)
    r = c.post("/api/projects/alpha-l3/rfis", json={"question": "Can the riser door open outwards onto the corridor?",
                                                     "raised_by_role": "SITE_ENGINEER", "zone": "310", "ask_person": True}).json()
    rid = r["result"]["rfi"]["id"]
    assert r["result"]["rfi"]["status"] == "open"
    assert c.post(f"/api/rfis/{rid}/answer", json={"answer": "Yes.", "role": "Bob"}).status_code == 400  # roles, not names
    done = c.post(f"/api/rfis/{rid}/answer", json={"answer": "Yes, outwards.", "role": "SITE_MANAGER"}).json()
    assert done["result"]["rfi"]["status"] == "answered"
    assert c.get("/api/projects/alpha-l3/rfis", params={"status": "answered"}).json()["result"]["count"] == 1
    assert c.get(f"/api/rfis/{rid}").json()["result"]["rfi"]["answered_by"] == "SITE_MANAGER"
    assert c.get("/api/projects/alpha-l3/installs").json()["result"]["elements"] == []


@pytest.mark.parametrize("question", ["Who approved the 35 kA switchboard for SB-2, and why?",
                                      "Why was SB-2 changed to a 35 kA board?",
                                      "When did we decide the 35 kA board for SB-2?"])
def test_a_rule_never_answers_who_why_or_when(app, question):
    """The question names SB-2 and 35 kA, so the spec rule is found, but the rule doesn't say who approved it or why.
    Amber must not close it with the rule; the rule travels to the person as a closest record instead. The plain why is
    answered from SB-2's decision trail, with the reason given (N3), never from the rule."""
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.llm.answer = None
    r = ask(question)
    rfi = r["result"]["rfi"]
    if question.startswith("Why"):
        assert rfi["status"] == "answered" and rfi["amber_answer_by"] == "code"
        assert rfi["final_answer"].startswith("From SB-2's decision trail:") and "Reason given" in rfi["final_answer"]
        assert "requires" not in rfi["final_answer"]  # not the spec rule's sentence
        return
    assert rfi["status"] == "open" and rfi["amber_answer_by"] is None and rfi["final_answer"] is None
    assert any(s.get("locator") == "Spec 26 24 13 §2.3.C" for s in rfi["amber_sources"])
