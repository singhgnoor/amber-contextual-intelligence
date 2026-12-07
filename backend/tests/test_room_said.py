"""A memo sent with the wrong room picked (voice eval V09): the room said wins, and a person is asked to check."""

from __future__ import annotations

from amber_site import services as S
from amber_site.resolve import rooms_named
from tests.fakes import decision, ev

SAID = "In Hall B, we have to install 2 socket outlets, 16 amp ones. Final."


def _install(app, zone, cid, text=SAID):
    app.llm.tamper = lambda data, variant: {"decisions": [dict(decision(
        summary="Install 2 socket outlets in Hall B.", change_kind="install", material_ref="socket outlet 16 amp",
        material_evidence=ev("S1", "socket outlets, 16 amp"), to_value="2", value_evidence=ev("S1", "install 2 socket outlets")))]}
    return S.ingest_capture(project_id="alpha-l3", kind="text", text=text, zone_code=zone, client_capture_id=cid)


def test_wrong_room_picked_goes_where_it_was_said(app):
    r = _install(app, "307", "room-said-wrong")["result"]
    d = r["decisions"][0]
    assert d["subject_zone_id"] == "alpha-l3:Z302"
    assert d["needs_human"]
    flags = {f["code"]: f for f in r["flags"]}
    assert "LOCATION_MISMATCH" in flags and "Data Hall B 302" in flags["LOCATION_MISMATCH"]["message"]
    assert "Mechanical Plant 307" in flags["LOCATION_MISMATCH"]["message"]
    req = [a for a in r["actions"] if a["type"] == "procurement_request"]
    assert req and "Mechanical Plant" not in req[0]["title"]


def test_right_room_picked_is_left_alone(app):
    r = _install(app, "302", "room-said-right")["result"]
    assert r["decisions"][0]["subject_zone_id"] == "alpha-l3:Z302"
    assert "LOCATION_MISMATCH" not in {f["code"] for f in r["flags"]}


def test_rooms_named(app):
    conn = app.conn
    assert [z["code"] for z in rooms_named(conn, "alpha-l3", "In Hall B, we have to install 2 socket outlets")] == ["302"]
    assert [z["code"] for z in rooms_named(conn, "alpha-l3", "fit it in room 306 please")] == ["306"]
    # a landmark, a generic word and a distance are not rooms
    assert rooms_named(conn, "alpha-l3", "on the wall next to the riser door") == []
    assert rooms_named(conn, "alpha-l3", "the corridor lights are out") == []
    assert rooms_named(conn, "alpha-l3", "cut 300 mm of tray") == []
