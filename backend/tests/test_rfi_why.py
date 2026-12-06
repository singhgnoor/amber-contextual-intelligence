"""'Why was DB-3C moved?' is answered from DB-3C's own decision trail (panel review N3).

Before: a why-question went through spec search and a model answer that had to pass the grounding check. Live, the
demo's own story question passed 2 of 4 runs (the search missed the walk, or the check rejected the draft), while
ask_why(DB-3C) answered every time from the decision trail. Now code answers from the decisions of the kind asked about
and the reason given on the recording, and anything else still goes to the model or a person."""

from __future__ import annotations

import pytest

from amber_site import rfi as Q
from amber_site import services as S
from amber_site.db import dumps, now_iso, tx
from amber_site.resolve import get_element

WALK = {"source_type": "span", "ref_id": "SPN-T1", "locator": "Site walk 00:24", "quote": "That keeps the tray straight"}


def _decision(app, did, tag, kind, summary, reason, status="needs_review", at="2026-12-02T10:14:00+05:30"):
    with app.lock, tx(app.conn):
        app.conn.execute("INSERT INTO decisions(id, project_id, capture_id, element_id, change_kind, reason, decided_by_role, "
                         "observed_at, status, summary, confidence, confidence_breakdown, needs_human, citations, created_at) "
                         "VALUES (?, 'alpha-l3', 'CAP-T', ?, ?, ?, 'MEP_COORDINATOR', ?, ?, ?, 0.95, '{}', 0, ?, ?)",
                         (did, f"alpha-l3:{tag}", kind, reason, at, status, summary, dumps([WALK]), now_iso()))


@pytest.fixture()
def trail(app):
    _decision(app, "DEC-T1", "DB-3C", "move", "Move DB-3C to the spine corridor.", "Keeps the tray straight.")
    _decision(app, "DEC-T2", "SB-2", "substitute", "Use the 35 kA board for SB-2.", "Avoid losing the date.", "conflicts")
    return app


def test_why_moved_is_answered_from_the_trail_with_the_recording(trail):
    a = Q.why_answer(trail.conn, get_element(trail.conn, "alpha-l3:DB-3C"), "Why was DB-3C moved?")
    assert a["by"] == "code" and a["sources"] == [WALK]
    assert a["text"] == ("From DB-3C's decision trail: DEC-T1 (2026-12-02, mep coordinator): Move DB-3C to the spine "
                         "corridor. Reason given: Keeps the tray straight. Not reviewed yet, so the drawing still shows it as drawn.")


@pytest.mark.parametrize("tag,question", [
    ("SB-2", "Why is SB-2 late?"),                     # a delivery question: never answered with rating decisions
    ("SB-2", "Why is the SB-2 delivery delayed?"),
    ("SB-2", "Why is SB-2 in room 304?"),              # doesn't say what changed
    ("DB-3C", "Why did we swap DB-3C?"),               # DB-3C has a move, not a swap
    ("DB-3C", "When was DB-3C moved?"),                # not a why
    ("DB-3C", "Who approved the DB-3C move?"),
    ("SB-2", "Who approved the 35 kA board for SB-2, and why?"),  # the trail has reasons, not approvals
])
def test_other_questions_are_not_answered_from_the_trail(trail, tag, question):
    assert Q.why_answer(trail.conn, get_element(trail.conn, f"alpha-l3:{tag}"), question) is None


def test_a_decision_without_a_reason_is_not_an_answer(app):
    _decision(app, "DEC-T3", "DB-3C", "move", "Move DB-3C to the spine corridor.", "")
    assert Q.why_answer(app.conn, get_element(app.conn, "alpha-l3:DB-3C"), "Why was DB-3C moved?") is None


def test_raise_rfi_answers_it_by_code_offline(trail):
    r = S.raise_rfi("alpha-l3", "Why was DB-3C moved out of the electrical room?", "SITE_ENGINEER", element="DB-3C")["result"]["rfi"]
    assert (r["status"], r["answered_by"], r["amber_answer_by"]) == ("answered", "AMBER", "code")
    assert "Reason given: Keeps the tray straight." in r["final_answer"] and r["flag_id"] is None
