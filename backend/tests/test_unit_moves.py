"""A unit moved after delivery (the 22nd MCP tool, record_unit_move).

Before: where_is knew where a unit was received, photographed or seen installed, but not that a forklift took it from
the laydown to its room. GEN-1 stayed "received into Loading Bay 308; it goes to Hoist Landing 311" until somebody
photographed it there. Now a site role can record the move, and where_is, check_inventory and room_brief follow it."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from amber_site import services as S
from amber_site.db import rows
from amber_site.inventory import where_is
from amber_site.resolve import get_element


def test_the_move_is_where_the_unit_last_was(app):
    r = S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER", note="forklift from laydown")
    res = r["result"]
    assert not r["needs_human"] and res["current"] and not res["duplicate"]
    assert (res["move"]["from"], res["move"]["to"]) == ("Loading Bay 308", "Hoist Landing 311")
    gen = where_is(app.conn, "alpha-l3")["GEN1"]
    assert (gen["state"], gen["zone"], gen["move_to"]) == ("moved", "Hoist Landing 311", None)
    assert gen["sentence"].startswith("GEN-1: recorded moved to Hoist Landing 311 on 2027-02-03 (move MOV-0001 by site engineer).")
    assert "Not seen installed yet." in gen["sentence"]  # a move is not an install
    assert r["sources"][0]["source_type"] == "unit_move"
    # said out loud, with where it was known to be before: the delivery that brought it there
    assert res["message"].startswith("Recorded MOV-0001: GEN-1 moved from Loading Bay 308 (last recorded there 2027-01-29: "
                                     "delivery DN-7741")
    assert "to Hoist Landing 311 on 2027-02-03, by site engineer. Not seen installed yet." in res["message"]
    assert res["move"]["from_record"].startswith("2027-01-29: delivery DN-7741")


def test_check_inventory_and_room_briefs_follow_the_move(app):
    assert "GEN-1" in [w["tag"] for w in S.room_brief("alpha-l3", zone="308")["result"]["stored_here"]]
    assert "GEN-1" in [w["tag"] for w in S.room_brief("alpha-l3", zone="311")["result"]["waiting_elsewhere"]]
    S.record_unit_move("alpha-l3", element="GEN-1", marker="QR-L3-311", moved_by_role="SITE_ENGINEER")
    assert "GEN-1" not in [w["tag"] for w in S.room_brief("alpha-l3", zone="308")["result"]["stored_here"]]
    assert "GEN-1" not in [w["tag"] for w in S.room_brief("alpha-l3", zone="311")["result"]["waiting_elsewhere"]]
    line = S.inventory("alpha-l3", tag="GEN-1")["result"]["items"][0]["lines"][0]
    assert line["where"]["state"] == "moved" and line["where"]["zone"] == "Hoist Landing 311"


def test_a_move_to_another_room_still_says_where_it_has_to_go(app):
    S.record_unit_move("alpha-l3", element="GEN-1", zone="307", moved_by_role="SITE_ENGINEER")
    gen = where_is(app.conn, "alpha-l3")["GEN1"]
    assert gen["zone"] != "Hoist Landing 311" and gen["move_to"]["zone"] == "Hoist Landing 311"
    assert gen["move_to"]["task"] == "A-370"


def test_the_reply_says_where_it_still_has_to_go(app):
    msg = S.record_unit_move("alpha-l3", element="GEN-1", zone="307", moved_by_role="SITE_ENGINEER")["result"]["message"]
    assert "moved from Loading Bay 308" in msg and msg.endswith("It goes to Hoist Landing 311: A-370 " +
                                                                  where_is(app.conn, "alpha-l3")["GEN1"]["move_to"]["task_name"] +
                                                                  " needs it there from 2027-02-15.")


def test_a_unit_with_no_record_says_so(app):
    # UPS-1 has 0 of 1 received on PO-1050, so there is no unit to move (red-team fix: refused, not recorded)
    with pytest.raises(S.ServiceError) as e:
        S.record_unit_move("alpha-l3", element="UPS-1", zone="308", moved_by_role="SITE_ENGINEER")
    assert e.value.status == 409 and "nothing received on PO-1050 line 1" in str(e.value)


def test_safe_to_retry_with_the_same_client_move_id(app):
    a = S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER", client_move_id="m-1")
    b = S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER", client_move_id="m-1")
    assert b["result"]["duplicate"] and a["result"]["move"]["id"] == b["result"]["move"]["id"]
    assert len(rows(app.conn, "SELECT id FROM unit_moves")) == 1


def test_a_move_dated_before_the_newest_record_is_refused_with_the_reason(app):
    """GEN-1 arrived on 2027-01-29; a move dated 2027-01-20 can't follow that record, so it is refused, not stored."""
    with pytest.raises(S.ServiceError) as e:
        S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER", moved_at="2027-01-20T10:00:00")
    assert e.value.status == 409
    assert str(e.value).startswith("Not recorded: the move is dated 2027-01-20, before GEN-1's newest record (2027-01-29: "
                                   "delivery DN-7741")
    assert rows(app.conn, "SELECT id FROM unit_moves") == []
    assert where_is(app.conn, "alpha-l3")["GEN1"]["state"] == "received"


def test_a_newer_record_still_wins_and_the_reply_says_so(app):
    S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER", client_move_id="m-2",
                       moved_at="2027-02-01T08:00:00")
    app.conn.execute("INSERT INTO unit_moves(id, project_id, element_id, to_zone_id, moved_at, moved_by_role, uploaded_via, "
                     "citation, created_at) SELECT 'MOV-0099', project_id, element_id, from_zone_id, '2027-02-02T08:00:00', "
                     "moved_by_role, 'api', citation, created_at FROM unit_moves WHERE id = 'MOV-0001'")
    r = S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER", client_move_id="m-2")
    assert r["result"]["duplicate"] and not r["result"]["current"]
    assert "A newer record still decides where it last was: GEN-1: recorded moved to Loading Bay 308" in r["result"]["message"]


def test_an_installed_unit_is_not_moved_by_a_logistics_note(app, monkeypatch):
    from amber_site import installs
    el = get_element(app.conn, "alpha-l3:GEN-1")
    seen = {el["id"]: {"status": "installed", "zone_id": el["zone_id"], "captured_at": "2027-02-02T09:00:00+00:00",
                       "check_id": "ICK-0001", "tag": "GEN-1", "citations": []}}
    monkeypatch.setattr(installs, "element_statuses", lambda conn, pid, zone_id=None: (seen, [], []))
    with pytest.raises(S.ServiceError) as e:
        S.record_unit_move("alpha-l3", element="GEN-1", zone="308", moved_by_role="SITE_ENGINEER")
    assert e.value.status == 409 and "seen installed" in str(e.value)
    assert rows(app.conn, "SELECT id FROM unit_moves") == []
    # over MCP the refusal is the usual envelope, and the reason is in words the person can act on
    from amber_site.mcp_server import _call
    env = _call(S.record_unit_move, "alpha-l3", "GEN-1", "308", None, "SITE_ENGINEER")
    assert env["result"] is None and env["needs_human_reason"] == "request_error"
    assert env["error"].startswith("Not recorded: GEN-1 was seen installed in Hoist Landing 311 on 2027-02-02 (install check ICK-0001).")
    assert "log_site_observation" in env["error"]


@pytest.mark.parametrize("kwargs,status", [
    ({"element": "GEN-1", "zone": "311", "moved_by_role": "Gurnoor"}, 400),        # a name, not a role
    ({"element": "GEN-1", "zone": "311"}, 400),                                    # no role
    ({"element": "GEN-9", "zone": "311", "moved_by_role": "SITE_ENGINEER"}, 404),  # no such unit
    ({"element": "GEN-1", "zone": "999", "moved_by_role": "SITE_ENGINEER"}, 404),  # no such room
    ({"element": "GEN-1", "zone": "311", "moved_by_role": "SITE_ENGINEER", "moved_at": "yesterday"}, 400),
    ({"element": "GEN-1", "zone": "311", "moved_by_role": "SITE_ENGINEER", "photo_capture_id": "CAP-9999"}, 404),
])
def test_bad_input_is_refused_not_guessed(app, kwargs, status):
    with pytest.raises(S.ServiceError) as e:
        S.record_unit_move("alpha-l3", **kwargs)
    assert e.value.status == status
    assert rows(app.conn, "SELECT id FROM unit_moves") == []


def test_rest_route(app):
    from amber_site.api import app as api
    c = TestClient(api)
    r = c.post("/api/projects/alpha-l3/unit-moves", json={"element": "GEN-1", "zone": "311", "moved_by_role": "SITE_ENGINEER"})
    assert r.status_code == 200 and r.json()["result"]["where"]["state"] == "moved"
    assert rows(app.conn, "SELECT uploaded_via FROM unit_moves")[0]["uploaded_via"] == "api"
    assert c.post("/api/projects/alpha-l3/unit-moves", json={"element": "GEN-1", "zone": "311",
                                                            "moved_by_role": "nobody"}).status_code == 400
