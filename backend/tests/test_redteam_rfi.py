"""Red-team: an RFI that asks for an upper limit must not be answered with the spec's minimum.

The spec sets a floor (SB-2 fault rating >= 50 kA, CRAH cooling >= 150 kW) and no ceiling. 'What is the maximum ...?'
used to come back answered by code, verified, 0.9: "at least 50 kA". Code now checks the direction the question asks
(maximum / upper limit / at most / cap vs minimum / at least) against the rule's op, and a rule that can't answer that
direction leaves the RFI to a person.
"""

import pytest

from amber_site import services as S
from amber_site.rfi import asked_directions
from amber_site.rag.search import reset_index_cache


@pytest.fixture(autouse=True)
def _fresh_index():
    reset_index_cache()


def ask(question, **kw):
    kw.setdefault("project_id", "alpha-l3")
    kw.setdefault("raised_by_role", "SITE_ENGINEER")
    return S.raise_rfi(question=question, **kw)


@pytest.mark.parametrize("question", [
    "What is the maximum fault rating allowed for SB-2?",
    "Is the CRAH cooling capacity requirement an upper limit, capped at 200 kW?",
    "Is there a cap on the fault rating of SB-2, at most 65 kA?",
])
def test_maximum_question_against_a_minimum_rule_is_not_answered_confidently(app, question):
    r = ask(question)
    rfi = r["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["answered_by"] is None and rfi["final_answer"] is None
    assert r["needs_human"] and r["confidence"] <= 0.5
    assert rfi["flag"]["code"] == "RFI_OPEN"


def test_minimum_questions_are_still_answered_by_code(app):
    r = ask("What is the minimum fault rating for SB-2?")
    rfi = r["result"]["rfi"]
    assert rfi["status"] == "answered" and rfi["amber_answer_by"] == "code" and "50 kA" in rfi["final_answer"]
    no = ask("Can we use a 35 kA switchboard for SB-2?")["result"]["rfi"]
    assert no["status"] == "answered" and "35 kA would not meet it" in no["final_answer"]
    least = ask("Does SB-2 need to be rated at least 50 kA?")["result"]["rfi"]
    assert least["status"] == "answered" and least["amber_answer_by"] == "code"


@pytest.mark.parametrize("question, want", [
    ("What is the maximum fault rating allowed for SB-2?", {"max"}),
    ("upper limit, capped at 200 kW?", {"max"}),
    ("no more than 65 kA?", {"max"}),
    ("What is the minimum fault rating for SB-2?", {"min"}),
    ("no less than 150 kW?", {"min"}),
    ("Can we use a 35 kA switchboard for SB-2?", set()),
    ("what are the min and max ratings?", {"min", "max"}),
])
def test_direction_words(question, want):
    assert asked_directions(question) == want
