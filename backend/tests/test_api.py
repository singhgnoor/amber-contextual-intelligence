from fastapi.testclient import TestClient


def test_api_end_to_end(app):
    from amber_site import services as S
    from amber_site.api import app as api
    S.seed_demo_captures("alpha-l3")
    with TestClient(api) as c:
        assert c.get("/api/health").json()["ok"]
        m = c.get("/api/projects/alpha-l3/map").json()["result"]
        db3c = next(e for e in m["elements"] if e["tag"] == "DB-3C")
        assert db3c["zone_id"] == "alpha-l3:Z303" and db3c["drawn"]["zone_id"] == "alpha-l3:Z304"
        sb2 = next(e for e in m["elements"] if e["tag"] == "SB-2")
        assert sb2["status"] == "conflict"

        w = c.get("/api/projects/alpha-l3/why", params={"element": "DB-3C"}).json()
        assert "Spine Corridor" in w["result"]["explanation"] and w["sources"]
        assert {"confidence", "needs_human", "sources", "cost_usd", "latency_ms"} <= set(w)

        r = c.post("/api/projects/alpha-l3/captures", data={"kind": "text", "text": "Shift that thing a bit to the left.",
                                                            "zone_code": "301", "client_capture_id": "api-1"})
        assert r.status_code == 200 and r.json()["needs_human"]
        assert c.post("/api/projects/alpha-l3/captures", data={"kind": "photo"}).status_code == 400

        acts = c.get("/api/projects/alpha-l3/actions").json()["result"]["actions"]
        dev = next(a for a in acts if a["type"] == "deviation_request")
        assert c.post(f"/api/actions/{dev['id']}/reject", json={"role": "Ravi"}).status_code == 400  # names refused
        r1 = c.post(f"/api/actions/{dev['id']}/reject", json={"role": "ENGINEER_OF_RECORD", "note": "fault level 42 kA"})
        assert r1.json()["result"]["action"]["status"] == "rejected"
        r2 = c.post(f"/api/actions/{dev['id']}/reject", json={"role": "ENGINEER_OF_RECORD"})
        assert r2.json()["result"]["already_decided"] is True  # safe to repeat
        assert c.post(f"/api/actions/{dev['id']}/approve", json={"role": "ENGINEER_OF_RECORD"}).status_code == 409

        spot = c.get("/api/projects/alpha-l3/spot", params={"marker": "QR-L3-304"}).json()["result"]
        assert spot["drawn_here_but_moved"][0]["tag"] == "DB-3C"
        found = c.get("/api/projects/alpha-l3/search", params={"q": "DB-3C"}).json()["result"]
        assert [e["tag"] for e in found["records"]["elements"]] == ["DB-3C"]
        assert found["records"]["order_lines"][0]["citation"]["locator"] == "PO-1043 line 1"
        assert c.get("/upload").status_code == 200


def test_resolve_contradiction_supersedes_older(app):
    from amber_site import services as S
    from amber_site.db import one
    S.seed_demo_captures("alpha-l3")
    act = one(app.conn, "SELECT * FROM actions WHERE type = 'resolve_contradiction'")
    S.decide_action(act["id"], "approve", "CONSULTANT_ELEC")
    older = one(app.conn, "SELECT status FROM decisions WHERE id = ?", (act["payload"]["older"],))
    newer = one(app.conn, "SELECT status FROM decisions WHERE id = ?", (act["decision_id"],))
    assert older["status"] == "superseded" and newer["status"] == "approved"
    dev = one(app.conn, "SELECT status FROM actions WHERE type = 'deviation_request'")
    assert dev["status"] == "rejected"  # the superseded decision's deviation request is closed
