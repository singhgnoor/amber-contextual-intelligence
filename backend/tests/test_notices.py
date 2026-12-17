"""Notices: decisions, holds, retakes and messages reach the workers' phones (Eyes of Amber).

Phones are addressed by device ID and by the room a worker picked; the room is not stored. Notices are built from
the records by code, once each, so polling is safe."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from amber_site import services as S
from amber_site.db import one, rows

PHONE = "EOA-TEST0001"
OTHER = "EOA-TEST0002"


def _client():
    from amber_site.api import app as api
    return TestClient(api)


def _poll(device=PHONE, zone=None, after=0):
    return S.phone_notices("alpha-l3", device, zone, after)["result"]


@pytest.fixture()
def demo(app):
    S.seed_demo_captures("alpha-l3")
    return app


def _holds(conn, room):
    """Open critical flags pinned to `room` that aren't office business: what its phones must be told."""
    from amber_site.notices import OFFICE_FLAGS
    return {f["id"] for f in rows(conn, "SELECT f.id, f.code FROM flags f JOIN zones z ON z.id = f.subject_zone_id "
                                        "WHERE z.code = ? AND f.status = 'open' AND f.severity = 'critical'", (room,))
            if f["code"] not in OFFICE_FLAGS}


def test_holds_reach_the_phones_in_that_room_only(demo):
    in_304 = _poll(zone="304")["notices"]
    assert in_304 and {n["source_id"] for n in in_304} == _holds(demo.conn, "304")
    assert all(n["kind"] == "stop" and n["urgency"] == "critical" for n in in_304)
    assert all([r["code"] for r in n["rooms"]] == ["304"] for n in in_304)
    assert all(n["title"].startswith("Hold work in Electrical Room 304") for n in in_304)
    late = one(demo.conn, "SELECT id FROM flags WHERE code = 'LATE_DELIVERY' AND status = 'open'")
    assert late and all(n["source_id"] != late["id"] for n in in_304)  # a late delivery is office business, not a hold
    assert _holds(demo.conn, "309") == set() and _poll(zone="309")["notices"] == []
    assert _poll()["notices"] == []  # no room picked: only what is addressed to this phone


def test_polling_is_safe_and_pages_forward(demo):
    first = _poll(zone="304")
    again = _poll(zone="304")
    assert [n["id"] for n in again["notices"]] == [n["id"] for n in first["notices"]]  # no duplicates
    assert _poll(zone="304", after=first["cursor"])["notices"] == []
    total = one(demo.conn, "SELECT COUNT(*) AS n FROM notices")["n"]
    S.project_notices("alpha-l3")
    assert one(demo.conn, "SELECT COUNT(*) AS n FROM notices")["n"] == total


def test_approval_reaches_the_sender_and_both_rooms_of_a_move(demo):
    act = one(demo.conn, "SELECT * FROM actions WHERE type = 'drawing_revision'")
    cap = one(demo.conn, "SELECT c.id FROM decisions d JOIN captures c ON c.id = d.capture_id WHERE d.id = ?",
              (act["decision_id"],))
    demo.conn.execute("UPDATE captures SET device_id = ? WHERE id = ?", (PHONE, cap["id"]))
    cursor = _poll(OTHER, "303")["cursor"]
    S.decide_action(act["id"], "approve", "SITE_MANAGER", "Corridor wall is clear.")

    mine = [n for n in _poll()["notices"] if n["kind"] == "decision"]  # the sender, wherever they are now
    assert len(mine) == 1
    n = mine[0]
    assert n["title"] == f"Approved: {act['title']}"
    assert "Approved by SITE_MANAGER" in n["body"] and "Corridor wall is clear." in n["body"]
    assert {r["code"] for r in n["rooms"]} == {"304", "303"}  # where the panel was, and where it goes
    assert [x["id"] for x in _poll(OTHER, "303", after=cursor)["notices"]] == [n["id"]]
    assert _poll(OTHER, "309", after=cursor)["notices"] == []


def test_rejection_and_office_only_outcomes(demo):
    order = one(demo.conn, "SELECT * FROM actions WHERE type = 'order_change'")
    cap = one(demo.conn, "SELECT capture_id FROM decisions WHERE id = ?", (order["decision_id"],))
    demo.conn.execute("UPDATE captures SET device_id = ? WHERE id = ?", (PHONE, cap["capture_id"]))
    S.decide_action(order["id"], "reject", "PROCUREMENT_LEAD")
    n = next(x for x in _poll()["notices"] if x["source_id"] == order["id"])
    assert n["title"].startswith("Not approved: ") and "Keep to the current drawing" in n["body"]
    assert n["rooms"] == []  # an order is office business: only the sender hears


def test_unreadable_photo_asks_its_sender_to_retake(app):
    app.llm.photo_readings[b"IMG-NOTHING"] = ["NO_TEXT", "NO_TEXT"]
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-NOTHING", filename="x.jpg", zone_code="301",
                         device_id=PHONE, uploaded_via="app")
    assert any(a["type"] == "retake_photo" for a in r["result"]["actions"])
    retakes = [n for n in _poll()["notices"] if n["kind"] == "retake"]
    assert len(retakes) == 1
    assert retakes[0]["title"].startswith("Retake your photo from") and "301" in retakes[0]["title"]
    assert retakes[0]["still_open"] is True
    assert [n for n in _poll(OTHER, "301")["notices"] if n["kind"] == "retake"] == []  # nobody else's business


def test_message_from_the_dashboard_and_got_it(demo):
    c = _client()
    r = c.post("/api/projects/alpha-l3/notices", json={"role": "SITE_MANAGER", "body": "Crane lift at 14:00, clear 307.",
                                                      "zone": "307", "urgent": True})
    assert r.status_code == 200
    nid = r.json()["result"]["notice"]["id"]
    got = c.get("/api/projects/alpha-l3/notices", params={"device_id": PHONE, "zone": "307"}).json()["result"]["notices"]
    msg = next(n for n in got if n["id"] == nid)
    assert msg["kind"] == "message" and msg["urgency"] == "critical" and msg["seen"] is False
    assert msg["title"] == "From the site manager"
    assert all(n["id"] != nid for n in _poll(zone="304")["notices"])

    assert c.post(f"/api/notices/{nid}/seen", json={"device_id": PHONE}).json()["result"]["already_seen"] is False
    assert c.post(f"/api/notices/{nid}/seen", json={"device_id": PHONE}).json()["result"]["already_seen"] is True
    board = c.get("/api/projects/alpha-l3/notices").json()["result"]["notices"]
    row = next(n for n in board if n["id"] == nid)
    assert row["seen_by"] == 1 and row["seen_by_devices"] == [PHONE]

    everyone = c.post("/api/projects/alpha-l3/notices", json={"role": "SITE_MANAGER", "body": "Site closes at 17:00."})
    eid = everyone.json()["result"]["notice"]["id"]
    assert any(n["id"] == eid for n in _poll(OTHER)["notices"])  # no room: every phone


@pytest.mark.parametrize("role", ["AMBER", "MCP_CLIENT", "SITE_BOT"])
def test_only_a_person_messages_the_phones(demo, role):
    r = _client().post("/api/projects/alpha-l3/notices", json={"role": role, "body": "Stop everything."})
    assert r.status_code == 403


def test_bad_input_is_refused(demo):
    c = _client()
    assert c.get("/api/projects/alpha-l3/notices", params={"device_id": "Ravi's phone"}).status_code == 400
    assert c.get("/api/projects/alpha-l3/notices", params={"device_id": PHONE, "zone": "999"}).status_code == 404
    assert c.post("/api/projects/alpha-l3/notices", json={"role": "SITE_MANAGER", "body": "  "}).status_code == 400
    assert c.post("/api/notices/NTC-9999/seen", json={"device_id": PHONE}).status_code == 404


def test_a_cleared_hold_says_so_and_the_room_is_never_stored(demo):
    hold = _poll(zone="304")["notices"][0]
    demo.conn.execute("UPDATE flags SET status = 'resolved' WHERE id = ?", (hold["source_id"],))
    again = next(n for n in _poll(zone="304")["notices"] if n["id"] == hold["id"])
    assert again["still_open"] is False
    # the server keeps which phones tapped "Got it", never where a phone was
    cols = {r["name"] for t in ("notices", "notice_reads") for r in rows(demo.conn, f"PRAGMA table_info({t})")}
    assert not {"zone", "zone_id", "zone_code", "room"} & cols
