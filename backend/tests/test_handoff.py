"""Who decides: confident readings of a mismatch still go to a person, and well evidenced decisions aren't held
back by fields that don't apply to them (gaps 3, 5 and 6 in guide/repo-state.md)."""

from __future__ import annotations

from amber_site import services as S
from amber_site.db import rows
from amber_site.resolve import resolve_element
from tests.fakes import decision, ev
from tests.test_photos import NAMEPLATE_WRONG, _setup, px


def _text(app, text, zone, cid, *decisions):
    app.llm.tamper = lambda data, variant: {"decisions": [dict(d) for d in decisions]}
    return S.ingest_capture(project_id="alpha-l3", kind="text", text=text, zone_code=zone, client_capture_id=cid)


def test_move_target_restated_as_to_value_does_not_cap_confidence(app):
    # the model often repeats the destination in to_value; that's not a value, so it mustn't count as a missing one
    said = "Move ATS-1 to the UPS room, the cable route is shorter. Agreed with the site manager."
    r = _text(app, said, "304", "move-text-value", decision(
        summary="Move ATS-1 to the UPS room.", element_ref="ATS-1", element_evidence=ev("S1", "Move ATS-1"),
        change_kind="move", attribute="location", to_value="the UPS room", value_evidence=ev("S1", "to the UPS room"),
        target_zone_ref="the UPS room", target_evidence=ev("S1", "to the UPS room"),
        reason="the cable route is shorter", reason_evidence=ev("S1", "the cable route is shorter")))
    d = r["result"]["decisions"][0]
    assert d["target_zone_id"] == "alpha-l3:Z305"
    gates = [g["gate"] for g in d["confidence_breakdown"]["gates"]]
    assert "key_field_not_in_recording" not in gates and d["confidence_breakdown"]["cleared_fields"] == []
    assert d["confidence"] >= 0.85


def test_numeric_move_value_that_wasnt_said_still_caps(app):
    r = _text(app, "Shift DB-3C along the wall, it clashes with the tray.", "304", "move-bad-number", decision(
        summary="Shift DB-3C 500 mm.", element_ref="DB-3C", element_evidence=ev("S1", "Shift DB-3C"),
        change_kind="move", attribute="location", to_value="500 mm", value_evidence=ev("S1", "Shift DB-3C along the wall")))
    d = r["result"]["decisions"][0]
    assert "key_field_not_in_recording" in [g["gate"] for g in d["confidence_breakdown"]["gates"]]
    assert d["confidence"] <= 0.5 and d["needs_human"]


def test_unit_heard_names_a_missing_attribute(app):
    said = "For CH-2 we're taking the 1600 kilowatt Coolstream unit instead, same footprint. Agreed with the client."
    r = _text(app, said, "307", "attr-from-unit", decision(
        summary="CH-2 becomes the 1600 kW Coolstream unit.", element_ref="CH-2", element_evidence=ev("S1", "For CH-2"),
        change_kind="substitute", attribute=None, to_value="1600", value_evidence=ev("S1", "the 1600 kilowatt Coolstream unit")))
    d = r["result"]["decisions"][0]
    assert d["attribute"] == "cooling_kW" and d["verdict"] == "compliant"
    assert "DECISION_NEEDS_INFO" not in {f["code"] for f in r["result"]["flags"]}


def test_unit_shared_by_no_attribute_stays_unknown(app):
    r = _text(app, "PDU-B1 goes to the 400 unit version, confirmed.", "302", "attr-unknown", decision(
        summary="PDU-B1 400 version.", element_ref="PDU-B1", element_evidence=ev("S1", "PDU-B1"),
        change_kind="substitute", attribute=None, to_value="400", value_evidence=ev("S1", "the 400 unit version")))
    d = r["result"]["decisions"][0]
    assert d["attribute"] is None and d["verdict"] == "needs_info" and d["needs_human"]


def test_spelled_out_tags_resolve(conn):
    for said in ("D B three C", "D-B-3-C", "DB three C", "DB-3C"):
        m = resolve_element(conn, "alpha-l3", f"Move {said} to the spine corridor")
        assert m.record and m.record["tag"] == "DB-3C", said
    m = resolve_element(conn, "alpha-l3", "C R A H B two")
    assert m.record and m.record["tag"] == "CRAH-B2"


def test_confirmation_that_changes_nothing_is_not_a_decision(app):
    # gap 4 / eval C25: SB-1 is drawn and ordered at 50 kA, so this records nothing, whatever kind the model picks
    for kind, attr in (("other", None), ("substitute", "sccr_kA")):
        r = _text(app, "SB-1 stays at 50 kA, confirmed with the consultant.", "304", f"confirm-{kind}", decision(
            summary="SB-1 stays at 50 kA.", element_ref="SB-1", element_evidence=ev("S1", "SB-1 stays"),
            change_kind=kind, attribute=attr, to_value="50 kA", value_evidence=ev("S1", "SB-1 stays at 50 kA")))
        assert r["result"]["decisions"] == [], kind


def test_confirmation_with_no_value_from_the_model_is_not_a_decision(app):
    # voice eval V10: from real speech ('SB1 stays at 50KA'), the model sometimes records `other` with no value.
    # Code reads the one value in the quoted line, sees it equals the drawing, and records nothing.
    r = _text(app, "SB1 stays at 50KA confirmed with the consultant.", "304", "confirm-novalue", decision(
        summary="SB-1 stays as it is.", element_ref="SB1", element_evidence=ev("S1", "SB1 stays"),
        change_kind="other", attribute=None, to_value=None, value_evidence=None))
    assert r["result"]["decisions"] == []


def test_a_real_change_with_no_value_from_the_model_is_still_recorded(app):
    # the fallback can only drop a confirmation: a value that differs from the drawing keeps the decision
    r = _text(app, "SB-1 goes to the 35 kA board from the other job.", "304", "change-novalue", decision(
        summary="SB-1 changes board.", element_ref="SB-1", element_evidence=ev("S1", "SB-1 goes"),
        change_kind="other", attribute=None, to_value=None, value_evidence=None))
    assert len(r["result"]["decisions"]) == 1


def test_keeping_the_drawn_value_after_a_change_is_still_a_decision(app):
    # the SB-2 reversal ('keep SB-2 at 50 kA') equals the drawing, but an open 35 kA substitution makes it a decision
    S.seed_demo_captures("alpha-l3", include_photos=False)
    keep = rows(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND to_value = '50 kA'")
    assert keep and keep[0]["status"] == "conflicts"
    assert rows(app.conn, "SELECT 1 FROM flags WHERE code = 'CONTRADICTORY_DECISIONS' AND subject_id = ?", (keep[0]["id"],))


def test_confident_wrong_unit_goes_to_a_person(app):
    _setup(app, "IMG-CRAH", NAMEPLATE_WRONG, px("nameplate", fields=[
        {"attribute": "model_no", "value": "BL-CR120", "evidence": ev("L2", "MODEL BL-CR120")},
        {"attribute": "cooling_kW", "value": "120 kW", "evidence": ev("L3", "COOLING 120 kW")}]))
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-CRAH", filename="np.jpg", zone_code="301", x=2.4, y=4.3)
    obs = r["result"]["observations"][0]
    assert obs["confidence"] >= 0.85  # the reading itself is clear
    assert obs["needs_human"] and r["needs_human"] and obs["needs_human_reason"] == "mismatch"


def test_here_but_drawn_elsewhere_goes_to_a_person(app):
    r = _text(app, "This DB-3C right here moves 300 mm to the left, final.", "302", "here-elsewhere", decision(
        summary="DB-3C here moves 300 mm left.", element_ref="DB-3C", element_evidence=ev("S1", "This DB-3C right here"),
        refers_to_here=True, change_kind="move", attribute="location", to_value="300 mm",
        value_evidence=ev("S1", "moves 300 mm to the left")))
    d = r["result"]["decisions"][0]
    assert "LOCATION_MISMATCH" in {f["code"] for f in r["result"]["flags"]}
    assert d["needs_human"] and d["status"] == "needs_review"


def test_direction_is_a_move_within_the_room_not_an_unknown_place(app):
    # eval C17: the model put 'north' as the target; that's a shift in the room, not a place to find on the plan
    r = _text(app, "CRAH-A2 moves one metre north to clear the PDU row.", "309", "move-north", decision(
        summary="CRAH-A2 moves 1 m north.", element_ref="CRAH-A2", element_evidence=ev("S1", "CRAH-A2 moves"),
        change_kind="move", attribute="location", to_value="1 m", value_evidence=ev("S1", "moves one metre north"),
        target_zone_ref="north", target_evidence=ev("S1", "one metre north")))
    codes = {f["code"] for f in r["result"]["flags"]}
    assert "MOVE_POSITION_APPROX" in codes and "UNPLACED" not in codes


def test_direction_with_a_reason_is_still_a_move_within_the_room(app):
    # eval C17, live failure: the model wrote the whole phrase as the target and dropped 'north' from to_value
    r = _text(app, "CRAH-A2 moves one metre north to clear the PDU row.", "309", "move-north-reason", decision(
        summary="CRAH-A2 moves 1 m.", element_ref="CRAH-A2", element_evidence=ev("S1", "CRAH-A2 moves"),
        change_kind="move", attribute="location", to_value="1 m", value_evidence=ev("S1", "moves one metre"),
        target_zone_ref="north to clear the PDU row", target_evidence=ev("S1", "north to clear the PDU row")))
    codes = {f["code"] for f in r["result"]["flags"]}
    assert "MOVE_POSITION_APPROX" in codes and "UNPLACED" not in codes


def test_within_room_reads_distances_and_keeps_places():
    from amber_site.checks import _within_room
    assert _within_room("300 mm to the left") and _within_room("one metre north") and _within_room("left")
    assert not _within_room("room 303") and not _within_room("the spine corridor north of the riser")


def test_a_place_that_does_not_resolve_stays_unplaced(app):
    # a direction next to a place word is a destination we couldn't find, so it goes to a person, never 'in the room'
    r = _text(app, "Move CRAH-A2 to the chiller yard on the west roof.", "309", "move-unknown-place", decision(
        summary="Move CRAH-A2.", element_ref="CRAH-A2", element_evidence=ev("S1", "Move CRAH-A2"),
        change_kind="move", attribute="location",
        target_zone_ref="the chiller yard on the west roof", target_evidence=ev("S1", "the chiller yard on the west roof")))
    codes = {f["code"] for f in r["result"]["flags"]}
    assert "UNPLACED" in codes and "MOVE_POSITION_APPROX" not in codes


def test_install_item_left_out_by_the_model_is_read_from_the_line(app):
    # eval C30, live failure: Hinglish line, the model gave the quantity but no item; code reads it from the same line
    said = "Hall B mein rack ke paas 2 socket outlets lagane padenge, 16 amp wale. Final hai."
    r = _text(app, said, "302", "hinglish-socket", decision(
        summary="Install 2 units near the rack.", change_kind="install", attribute="quantity", to_value="2",
        value_evidence=ev("S1", "2 socket outlets lagane padenge")))
    assert "VAGUE_DECISION" not in {f["code"] for f in r["result"]["flags"]}
    assert r["result"]["decisions"][0]["confidence_breakdown"]["material_from"] == "quoted_line"
    assert "NOT_IN_INVENTORY" in {f["code"] for f in r["result"]["flags"]}
    assert "procurement_request" in {a["type"] for a in r["result"]["actions"]}


def test_two_item_types_in_the_line_stay_unclear(app):
    r = _text(app, "Fit 2 isolators and a socket here.", "306", "two-items", decision(
        summary="Install 2 units.", change_kind="install", attribute="quantity", to_value="2",
        value_evidence=ev("S1", "Fit 2 isolators")))
    assert "procurement_request" not in {a["type"] for a in r["result"]["actions"]}
    assert r["needs_human"]
