"""What is behind this wall (drill check, wall records) and the room brief behind each door's QR code."""

from fastapi.testclient import TestClient


def test_drill_check_verdicts(app):
    from amber_site import services as S
    # on the 304/305 partition at the height of the recorded water pipe
    stop = S.drill_check("alpha-l3", x=18, y=33, z=1.15)
    assert stop["result"]["verdict"] == "stop" and stop["needs_human"]
    assert stop["result"]["nearby"][0]["kind"] == "water_pipe"
    assert any(s["doc"] == "hidden_services.csv" for s in stop["sources"])
    assert any(s["doc"] == "wall_records.csv" for s in stop["sources"])
    # no height: the pipe runs somewhere in this wall, so check rather than guess
    assert S.drill_check("alpha-l3", x=18, y=33)["result"]["verdict"] == "check"
    # same wall, well above the pipe: recorded wall with nothing near
    clear = S.drill_check("alpha-l3", x=18, y=33, z=2.5)
    assert clear["result"]["verdict"] == "clear" and not clear["needs_human"]
    # a wall nobody recorded before close-up: unknown, never clear
    unknown = S.drill_check("alpha-l3", x=46, y=30, z=1.0)
    assert unknown["result"]["verdict"] == "unknown" and unknown["needs_human_reason"] == "no_wall_record"
    # the middle of a room isn't a wall
    assert S.drill_check("alpha-l3", x=10, y=33, z=1.0)["needs_human_reason"] == "not_on_a_wall"


def test_drill_flag_is_idempotent_and_raised(app):
    from amber_site import services as S
    from amber_site.db import one
    a = S.drill_check("alpha-l3", x=11, y=26, z=1.0, flag=True)["result"]
    b = S.drill_check("alpha-l3", x=11, y=26, z=1.0, flag=True)["result"]
    assert a["flag_id"] and a["flag_id"] == b["flag_id"]
    f = one(app.conn, "SELECT * FROM flags WHERE id = ?", (a["flag_id"],))
    assert f["code"] == "DRILL_STRIKE_RISK" and f["severity"] == "critical" and f["subject_zone_id"] == "alpha-l3:Z304"
    r = one(app.conn, "SELECT * FROM raises WHERE id = ?", (a["raise_id"],))
    assert r["to_role"] == "SITE_MANAGER" and r["status"] == "queued"
    # read-only by default: a clear spot is never flagged
    assert S.drill_check("alpha-l3", x=18, y=33, z=2.5, flag=True)["result"]["flag_id"] is None


def test_record_wall_contents(app):
    from amber_site import services as S
    svc = [{"kind": "electrical_conduit", "path": [[36, 40, 0.5], [44, 40, 0.5]], "diameter_mm": 25, "carries": "fan supply"}]
    r = S.record_wall_contents("alpha-l3", zone="Battery Room", services=svc, recorded_by_role="ELECTRICAL_FOREMAN",
                               closed_on="2027-02-18", client_record_id="wr-test-1")
    assert not r["result"]["duplicate"] and r["result"]["services"][0]["kind"] == "electrical_conduit"
    again = S.record_wall_contents("alpha-l3", zone="306", services=svc, recorded_by_role="ELECTRICAL_FOREMAN",
                                   client_record_id="wr-test-1")
    assert again["result"]["duplicate"] and again["result"]["record"]["id"] == r["result"]["record"]["id"]
    # the Battery Room is now recorded: its south wall at the conduit's height is a stop, elsewhere clear
    assert S.drill_check("alpha-l3", x=40, y=40, z=0.5)["result"]["verdict"] == "stop"
    assert S.drill_check("alpha-l3", x=34, y=33, z=1.0)["result"]["verdict"] == "clear"
    import pytest
    with pytest.raises(S.ServiceError, match="isn't along a wall"):  # off the wall line: refused, not snapped
        S.record_wall_contents("alpha-l3", zone="306", services=[{"kind": "water_pipe", "path": [[40, 33, 1], [41, 33, 1]]}],
                               recorded_by_role="PLUMBING_FOREMAN")
    with pytest.raises(S.ServiceError, match="role label"):
        S.record_wall_contents("alpha-l3", zone="306", services=[], recorded_by_role="Ravi")
    # site records survive a re-seed of the reference files
    from amber_site.seed import seed_all
    seed_all(app.conn, app.settings.projects_dir, force=True)
    assert any(s["origin"] == "site" for s in S.hidden_services("alpha-l3", zone="306")["result"]["services"])


def test_room_brief(app):
    from amber_site import services as S
    S.seed_demo_captures("alpha-l3")
    b = S.room_brief("alpha-l3", marker="QR-L3-304")
    r = b["result"]
    assert r["zone"]["code"] == "304" and r["verdict"] == "stop" and b["needs_human"]
    assert {"SB-1", "SB-2", "ATS-1", "DB-3C"} <= {e["tag"] for e in r["elements_here"]}
    assert r["open_flags"] and r["recent_changes"] and r["pending_actions"]
    assert len(r["behind_walls"]["services"]) == 3 and r["behind_walls"]["documented"]
    assert any("Behind the walls" in line for line in r["summary"])
    # a room nobody recorded says so instead of implying the walls are empty
    b306 = S.room_brief("alpha-l3", zone="306")["result"]
    assert any("no record of what went in" in line for line in b306["summary"])


def test_rest_and_pages(app):
    from amber_site.api import app as api
    c = TestClient(api)  # no lifespan: the MCP session manager may run once per process (test_api starts it)
    assert c.get("/api/projects/alpha-l3/drill-check", params={"x": 18, "y": 33, "z": 1.15}).json()["result"]["verdict"] == "stop"
    assert c.post("/api/projects/alpha-l3/drill-checks", json={"x": 18, "y": 33, "z": 1.15}).json()["result"]["flag_id"]
    hs = c.get("/api/projects/alpha-l3/hidden-services").json()["result"]
    assert len(hs["services"]) == 6 and any(z["code"] == "306" for z in hs["undocumented_zones"])
    assert c.get("/api/projects/alpha-l3/rooms/QR-L3-305/brief").json()["result"]["zone"]["code"] == "305"
    page = c.get("/room/QR-L3-304", params={"project": "alpha-l3"})
    assert page.status_code == 200 and "Electrical Room" in page.text and "Behind the walls" in page.text
    assert c.get("/room/QR-NOPE").status_code == 404
    sheet = c.get("/rooms/qr")
    assert sheet.status_code == 200 and sheet.text.count("class=sign ") == 10  # 11 rooms, the riser has no marker
    assert "<svg viewBox=" in sheet.text and "rel=icon" in sheet.text  # scales inside its sign; has the favicon
    bad = c.post("/api/projects/alpha-l3/wall-records", json={"zone": "306", "recorded_by_role": "nobody", "services": []})
    assert bad.status_code == 422


def test_mcp_tools_listed():
    import anyio
    from amber_site.mcp_server import build_mcp
    names = {t.name for t in anyio.run(build_mcp().list_tools)}
    assert {"room_brief", "whats_behind_wall", "check_drill", "record_wall_contents"} <= names
    assert {"log_install_check", "install_status", "raise_rfi", "list_rfis", "get_rfi"} <= names
    assert {"get_site_activity", "record_unit_move"} <= names
    assert len(names) == 23
