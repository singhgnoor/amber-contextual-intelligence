"""Where a delivery went, and where each unit last was (panel review G2).

Before: a delivery line had no room. The CH-1 nameplate photographed in the Loading Bay (the laydown) came back as a
critical WRONG_ITEM_AT_LOCATION and the install check said `wrong_room`, for a unit that was simply delivered and
waiting; DN-7734's pin had no point, so it sat in the map's Unplaced tray; and nothing could tell the warehouse lead
which received units still had to go where, by when."""

from __future__ import annotations

import pytest

from amber_site import services as S
from amber_site.checks import delivery_location, in_storage_area
from amber_site.db import tx
from amber_site.inventory import where_is
from amber_site.pipeline import DELIVER_TO

CITE = {"source_type": "span", "ref_id": "SPN-T"}


def cand(**kw):
    return {"project_id": "alpha-l3", "delivery_note_no": "DN-T1", **kw}


def test_the_room_it_was_photographed_in_wins(conn):
    loc = delivery_location(conn, cand(captured={"zone_id": "alpha-l3:Z308"}))
    assert (loc["zone_id"], loc["located_by"], loc["conflict"]) == ("alpha-l3:Z308", "photo_location", None)


def test_the_notes_deliver_to_line_is_used_when_no_room_was_given(conn):
    loc = delivery_location(conn, cand(deliver_to={"text": "Project Alpha L3, Loading Bay", "citation": CITE}))
    assert (loc["zone_id"], loc["located_by"]) == ("alpha-l3:Z308", "delivery_note") and loc["citations"] == [CITE]


def test_with_neither_it_is_the_receiving_point_and_says_so(conn):
    loc = delivery_location(conn, cand())
    assert (loc["zone_id"], loc["located_by"]) == ("alpha-l3:Z308", "order")  # project.yaml receiving_zone, not proof


def test_photo_and_note_disagree_keeps_the_photo_and_asks(conn):
    loc = delivery_location(conn, cand(captured={"zone_id": "alpha-l3:Z301"},
                                       deliver_to={"text": "Loading Bay", "citation": CITE}))
    assert loc["zone_id"] == "alpha-l3:Z301" and loc["located_by"] == "photo_location"
    assert "Loading Bay 308" in loc["conflict"] and "Data Hall A 301" in loc["conflict"]


@pytest.mark.parametrize("line,expect", [("DELIVER TO: Project Alpha L3, Loading Bay", "Project Alpha L3, Loading Bay"),
                                         ("Ship to - Gate 2", "Gate 2"), ("Delivered to: Store", "Store"),
                                         ("Deliveries to site must be booked", None)])
def test_deliver_to_line(line, expect):
    m = DELIVER_TO.search(line)
    assert (m.group(1).strip() if m else None) == expect


def test_only_the_laydown_is_storage(conn):
    assert in_storage_area(conn, "alpha-l3:Z308") and not in_storage_area(conn, "alpha-l3:Z307")


def test_where_is_says_last_recorded_and_where_it_goes(app):
    sb1 = where_is(app.conn, "alpha-l3")["SB1"]
    assert (sb1["state"], sb1["zone"], sb1["planned_zone"]) == ("received", "Loading Bay 308", "Electrical Room 304")
    assert sb1["move_to"]["task"] == "A-310" and sb1["move_to"]["by"] == "2027-02-01" and sb1["move_to"]["overdue"]
    assert "received into Loading Bay 308" in sb1["sentence"] and "Not seen installed yet." in sb1["sentence"]
    assert "SB2" not in where_is(app.conn, "alpha-l3")  # nothing received, so no place is claimed


def test_check_inventory_carries_the_room_of_each_delivery(app):
    line = S.inventory("alpha-l3", tag="SB-1")["result"]["items"][0]["lines"][0]
    assert line["received_into"][0]["zone"] == "Loading Bay 308" and line["received_into"][0]["located_by"] == "recorded"
    assert line["where"]["move_to"]["zone"] == "Electrical Room 304"


def test_an_install_check_that_saw_it_installed_outranks_the_delivery(app, monkeypatch):
    from amber_site import installs as I
    seen = {"alpha-l3:SB-1": {"status": "installed", "tag": "SB-1", "zone_id": "alpha-l3:Z304", "check_id": "IC-T",
                              "captured_at": "2027-02-02T09:00:00Z", "citations": []}}
    monkeypatch.setattr(I, "element_statuses", lambda conn, pid, zone_id=None: (seen, [], []))
    sb1 = where_is(app.conn, "alpha-l3")["SB1"]
    assert (sb1["state"], sb1["zone"], sb1["move_to"]) == ("installed", "Electrical Room 304", None)


def test_room_briefs_say_what_is_waiting_and_where(app):
    room = S.room_brief("alpha-l3", zone="304")["result"]
    assert any(l.startswith("Not seen here yet, last recorded elsewhere: SB-1 (Loading Bay 308") for l in room["summary"])
    bay = S.room_brief("alpha-l3", zone="308")["result"]
    assert any(l.startswith("Last recorded here, not seen installed yet:") and "CH-1 (to Mechanical Plant 307" in l
               for l in bay["summary"])
    assert {w["tag"] for w in room["waiting_elsewhere"]} >= {"SB-1", "ATS-1"}


def test_a_pin_with_a_room_but_no_point_goes_to_the_room_not_the_unplaced_tray(app):
    with app.lock, tx(app.conn):  # a delivery photo tied to the Loading Bay's QR marker only: a room, no point
        app.conn.execute("INSERT INTO observations(id, project_id, capture_id, kind, claims, summary, subject_zone_id, confidence, "
                         "confidence_breakdown, needs_human, citations, created_at) VALUES ('OBS-T', 'alpha-l3', 'CAP-T', "
                         "'delivery', '{}', 'Delivery note DN-T', 'alpha-l3:Z308', 0.9, '{}', 0, '[]', '2027-02-02')")
    m = S.map_state("alpha-l3")["result"]
    pin = next(p for p in m["pins"] if p["id"] == "OBS-T")
    assert pin["approximate"] and pin["x"] is not None
    assert all(p["id"] != "OBS-T" for p in m["unplaced"])
