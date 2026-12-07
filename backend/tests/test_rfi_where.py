"""'Where is the generator stored?' is answered from the records (panel review N9, N10, N11).

Before: the RFI code answered spec-rule, delivery and why questions, but not "where is X?". So the track's own example,
a warehouse lead who can't find material, went to the model; in replay there was no recorded answer, and the RFI went
to a person as "no model answer was available", although where_is and check_inventory knew GEN-1 was received into
Loading Bay 308. Now code answers it from each unit's last recorded place, says a move nobody has approved yet next to
it, and leaves advice, plan and spec questions to the model or a person. check_inventory for a generator with a
quantity but no size still checks nothing (a 500 kVA ask never takes the 2500 kVA unit), but it now says what is
recorded instead of reading as "we have none"."""

from __future__ import annotations

import pytest

from amber_site import rfi as Q
from amber_site import services as S
from amber_site.db import one

GEN_PLACE = ("GEN-1: received into Loading Bay 308 on 2027-01-29 (delivery DN-7741, from the delivery record). Not seen "
             "installed yet. It goes to Hoist Landing 311: A-370 Set standby generator on the hoist-landing terrace needs it "
             "there from 2027-02-15.")


def ask(question, **kw):
    kw.setdefault("project_id", "alpha-l3")
    kw.setdefault("raised_by_role", "WAREHOUSE_LEAD")
    return S.raise_rfi(question=question, **kw)


@pytest.mark.parametrize("question", ["Where is the generator stored?", "Where is GEN-1?", "where's the genset?",
                                      "Which room is GEN-1 in?", "Where can I find the generator?"])
def test_where_is_the_generator_is_answered_by_code(app, question):
    app.llm.answer = None  # no model: the answer must come from the records alone
    r = ask(question)
    rfi = r["result"]["rfi"]
    assert (rfi["status"], rfi["answered_by"], rfi["amber_answer_by"]) == ("answered", "AMBER", "code")
    assert rfi["final_answer"] == "Last recorded, from the project records: " + GEN_PLACE
    assert rfi["flag_id"] is None and not r["needs_human"]
    assert any(s.get("locator") == "DN-7741 line 1" for s in r["sources"])  # the delivery line it comes from


def test_asked_by_type_every_unit_is_listed(app):
    app.llm.answer = None
    rfi = ask("Where are the CRAH units?")["result"]["rfi"]
    assert rfi["status"] == "answered" and rfi["amber_answer_by"] == "code"
    text = rfi["final_answer"]
    assert "CRAH-A1: received into Loading Bay 308 on 2027-01-05 (delivery DN-7701" in text
    assert "CRAH-A2: received into Loading Bay 308" in text
    # the Hall B units have no delivery yet: each is said to have no record, never left out ("not listed" is not "here")
    for tag in ("CRAH-B1", "CRAH-B2"):
        assert f"{tag}: no delivery, photo, install check or move is recorded for it yet" in text


def test_the_pdus_have_no_place_until_the_photo_gives_one(app):
    """The PDUs' delivery room comes from the seeded photo of them in the Loading Bay. Without it nothing places them,
    so no place is said and a person answers."""
    from amber_site.inventory import where_is
    assert not [k for k in where_is(app.conn, "alpha-l3") if k.startswith("PDU")]
    app.llm.answer = None
    rfi = ask("Where are the PDUs?")["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["amber_answer_by"] is None


def test_a_move_nobody_approved_is_said_next_to_the_drawn_room(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.llm.answer = None
    rfi = ask("Where is DB-3C?")["result"]["rfi"]
    assert rfi["status"] == "answered" and rfi["amber_answer_by"] == "code"
    text = rfi["final_answer"]
    assert "DB-3C: received into Loading Bay 308" in text and "It goes to Electrical Room 304" in text
    assert "A move recorded for it is not approved: DEC-0001" in text and "spine corridor" in text
    assert text.endswith("Not reviewed yet, so the drawing still shows it as drawn.")
    # a person approves the drawing revision in the dashboard (the demo's step 3): the move is the plan now
    act = one(app.conn, "SELECT id FROM actions WHERE decision_id = 'DEC-0001' AND type = 'drawing_revision'")
    S.decide_action(act["id"], "approve", "SITE_MANAGER")
    again = ask("Where is DB-3C now?")["result"]["rfi"]["final_answer"]
    assert "not approved" not in again and "DEC-0001" not in again
    assert "It goes to Spine Corridor 303" in again


def test_a_rejected_move_is_not_said_as_pending(app):
    """Rejecting the drawing revision leaves the drawing standing; the answer must not say the move awaits review."""
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.llm.answer = None
    act = one(app.conn, "SELECT id FROM actions WHERE decision_id = 'DEC-0001' AND type = 'drawing_revision'")
    S.decide_action(act["id"], "reject", "SITE_MANAGER")
    text = ask("Where is DB-3C?")["result"]["rfi"]["final_answer"]
    assert "It goes to Electrical Room 304" in text and "DEC-0001" not in text and "Not reviewed yet" not in text


@pytest.mark.parametrize("question", [
    "Where should DB-3C go?",                  # advice / the plan
    "Why is DB-3C where it is?",               # the decision trail answers this (why_answer)
    "Where must the PDUs be mounted?",         # the spec
    "Who moved GEN-1 to where it is?",
    "Where is the 25 mm conduit?",             # no tagged unit: check_inventory answers bulk stock
])
def test_other_questions_are_not_answered_with_a_place(app, question):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.llm.answer = None
    rfi = ask(question)["result"]["rfi"]
    assert not (rfi["final_answer"] or "").startswith("Last recorded")


def test_no_record_for_any_unit_is_not_an_answer(app):
    """Neither UPS has a delivery, photo, move or install check: nothing to say, so a person answers."""
    app.llm.answer = None
    rfi = ask("Where are the UPS units?")["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["amber_answer_by"] is None and rfi["flag"]["code"] == "RFI_OPEN"


def test_where_and_arrived_still_gets_the_delivery_answer(app):
    rfi = ask("Where is the generator, has it arrived?")["result"]["rfi"]
    assert rfi["amber_answer_by"] == "code" and "PO-1090 line 1" in rfi["final_answer"] and "Loading Bay 308" in rfi["final_answer"]


@pytest.mark.parametrize("question,expect", [("Where is GEN-1?", True), ("Which bay is the generator in?", True),
                                             ("Where should GEN-1 go?", False), ("Is GEN-1 late?", False),
                                             ("Where is the delivery note for GEN-1?", False)])
def test_asks_where(question, expect):
    assert Q.asks_where(question) is expect


def test_an_unchecked_answer_reads_as_handed_to_a_person_not_as_a_fault(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    app.llm.answer = None
    rfi = ask("What did the site walk say about DB-3C and the electrical room?", element="DB-3C")["result"]["rfi"]
    assert rfi["status"] == "open" and rfi["amber_status"] == "unavailable"
    assert rfi["amber_reason"] == "it had no answer it could check against the records, so a person answers"
    assert "no model answer" not in rfi["flag"]["message"]


def test_generator_with_a_quantity_says_what_is_recorded(app):
    r = S.inventory("alpha-l3", item="generator", qty=1)["result"]
    assert r["need"]["status"] == "needs_size" and r["count"] == 1  # still not checked without a size
    assert r["message"] == ("No size or rating was said for the generator, so the need isn't checked and nothing is ordered. "
                            "Recorded: Standby diesel generator 2500 kVA (DG-2000): received. Say the size or rating to check it.")
    assert S.inventory("alpha-l3", item="500 kVA generator", qty=1)["result"]["need"]["status"] == "not_in_inventory"
