"""Site Memory -> Ideal map bridge. No backend needed: the REST calls are replaced by fixture rows
shaped like the seeded demo database."""

from __future__ import annotations

import csv
import urllib.error
from pathlib import Path

import pytest

from sitemap import site_memory
from sitemap.sources import resolve_citation
from sitemap.store import ProjectStore

REPO = Path(__file__).resolve().parents[1]
PROJECT = REPO / "projects" / "alpha-l3"

SPAN = "span"
DECISIONS = [
    {"id": "DEC-0001", "element_ref": "DB-3C", "change_kind": "move", "attribute": "location", "to_value": None, "unit": None,
     "target_zone_id": "alpha-l3:Z303", "subject_x": 32.0, "subject_y": 11.0, "status": "approved",
     "summary": "Move DB-3C to the spine corridor.",
     "citations": [{"source_type": SPAN, "locator": "Site walk 00:17", "quote": "move DB-3C out to the spine corridor"}]},
    {"id": "DEC-0002", "element_ref": "25 mm conduit", "change_kind": "quantity", "attribute": "quantity", "to_value": "20 m",
     "unit": "m", "target_zone_id": None, "subject_x": 9.0, "subject_y": 33.0, "status": "approved", "summary": "20 m more conduit.",
     "citations": [{"source_type": SPAN, "locator": "Site walk 00:30", "quote": "the 25 mm conduit for the extra run"}]},
    {"id": "DEC-0004", "element_ref": "SB-2", "change_kind": "substitute", "attribute": "sccr_kA", "to_value": "50 kA", "unit": "kA",
     "target_zone_id": None, "subject_x": 11.0, "subject_y": 30.0, "status": "conflicts",
     "summary": "Keep SB-2 at 50 kA and wait for the original unit.",
     "citations": [{"source_type": SPAN, "locator": "Site walk 00:00", "quote": "SB-2, the 35 kA unit is not acceptable here"}]},
]
ACTIONS = [
    {"id": "ACT-0001", "type": "drawing_revision", "decision_id": "DEC-0001", "decided_by_role": "ENGINEER_OF_RECORD",
     "decided_at": "2026-11-30T10:00:00+00:00", "payload": {"element": "DB-3C"}, "citations": []},
    {"id": "ACT-0002", "type": "order_change", "decision_id": "DEC-0002", "decided_by_role": "PROJECT_MANAGER",
     "decided_at": "2026-11-30T10:01:00+00:00", "payload": {}, "citations": []},
    {"id": "ACT-0005", "type": "resolve_contradiction", "decision_id": "DEC-0004", "decided_by_role": "ENGINEER_OF_RECORD",
     "decided_at": "2026-11-30T10:02:00+00:00", "payload": {"older": "DEC-0003"}, "citations": []},
]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(site_memory, "_status", {})
    return ProjectStore(PROJECT, tmp_path)


def backend(monkeypatch, actions):
    def fake(path):
        if "/actions" in path:
            return {"actions": actions}
        return {"decisions": DECISIONS}
    monkeypatch.setattr(site_memory, "_get", fake)


def test_generated_project_matches_backend(store):
    """projects/alpha-l3 is generated from backend/projects/alpha-l3; fail loudly if they drift apart."""
    rows = list(csv.DictReader((REPO / "backend/projects/alpha-l3/elements.csv").read_text(encoding="utf-8-sig").splitlines()))
    m = store.ideal()
    assert {i.tag: (i.zone_id, i.position) for i in m.items} == \
        {r["tag"]: (r["zone"], (float(r["x_m"]), float(r["y_m"]))) for r in rows}
    assert not m.unplaced
    assert all(i.footprint_m for i in m.items), "every backend element type needs a geometry default"


def test_approvals_become_amendments(store, monkeypatch):
    backend(monkeypatch, ACTIONS)
    st = site_memory.sync(store, force=True)
    assert st["connected"] and st["applied"] == ["ACT-0001", "ACT-0005"]
    assert "order_change" in st["skipped"]["ACT-0002"]

    m = store.ideal()
    assert m.version == 3
    db = next(i for i in m.items if i.tag == "DB-3C")
    assert (db.zone_id, db.position) == ("303", (32.0, 11.0))
    assert db.citations[-1].source_type == "decision"
    assert not [f for f in m.flags if f.subject == "DB-3C" and f.code == "POSITION_OUTSIDE_ZONE"]
    sb2 = next(i for i in m.items if i.tag == "SB-2")
    req = next(r for r in sb2.requirements if r.attribute == "sccr_kA")
    assert (req.op, req.value, req.unit, req.clause) == ("gte", 50, "kA", "amendment ACT-0005")

    # The evidence behind an amendment resolves for the viewer.
    assert "35 kA unit is not acceptable" in resolve_citation(store.root, req.citations[0])


def test_sync_is_idempotent(store, monkeypatch):
    backend(monkeypatch, ACTIONS)
    site_memory.sync(store, force=True)
    st = site_memory.sync(store, force=True)
    assert store.ideal().version == 3 and st["applied"] == ["ACT-0001", "ACT-0005"]


def test_backend_down_keeps_last_version(store, monkeypatch):
    def down(path):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(site_memory, "_get", down)
    st = site_memory.sync(store, force=True)
    assert st["connected"] is False and "not reachable" in st["error"]
    assert store.ideal().version == 1


def test_unlinked_project_is_left_alone(tmp_path):
    assert site_memory.sync(ProjectStore(REPO / "projects" / "dc-alpha", tmp_path)) == {"linked": False}


SITE_FLAGS = [
    {"id": "FLG-0009", "code": "WRONG_ITEM_AT_LOCATION", "severity": "critical", "element_id": "alpha-l3:CRAH-A1",
     "subject_zone_id": "alpha-l3:Z301", "message": "Nameplate reads BL-CR120, but CRAH-A1 is drawn and ordered as BL-CR160.",
     "citations": [{"source_type": "photo", "locator": "CAP-0006 nameplate", "quote": "BL-CR120"}]},
    {"id": "FLG-0013", "code": "SHORT_DELIVERY", "severity": "warning", "element_id": None, "subject_zone_id": "alpha-l3:Z308",
     "message": "PO-1080: 1 short.", "citations": []},
]


def test_site_findings_show_on_the_latest_map(store, monkeypatch):
    """A wrong unit found in a site photo turns its pin red on the map, as on the dashboard (judge review)."""
    from fastapi.testclient import TestClient
    from sitemap import api
    monkeypatch.setattr(site_memory, "_flag_cache", {})
    monkeypatch.setattr(site_memory, "_get", lambda path: {"flags": SITE_FLAGS} if path.endswith("/flags") else
                        {"actions": [], "decisions": DECISIONS})
    monkeypatch.setattr(api, "_store", lambda pid: store)
    m = TestClient(api.app).get("/api/projects/alpha-l3/ideal").json()
    crah = [f for f in m["flags"] if f["subject"] == "CRAH-A1" and f["code"] == "WRONG_ITEM_AT_LOCATION"]
    assert crah and crah[0]["severity"] == "critical" and crah[0]["message"].startswith("Seen on site:")
    assert any(f["subject"] == "308" and f["code"] == "SHORT_DELIVERY" for f in m["flags"])  # no item: pinned to its room


def test_site_findings_are_not_shown_twice_and_say_where_they_come_from(store, monkeypatch):
    """The map already works out SB-2's late delivery from the orders; the backend's copy must not add a second one.
    Labels follow the evidence: a photo is 'seen', a voice memo 'decided', an order 'from the records'."""
    from fastapi.testclient import TestClient
    from sitemap import api
    own = {(f.subject, f.code) for f in store.ideal().flags}
    assert ("SB-2", "LATE_DELIVERY") in own
    backend = [*SITE_FLAGS,
               {"id": "FLG-0020", "code": "LATE_DELIVERY", "severity": "critical", "element_id": "alpha-l3:SB-2",
                "subject_zone_id": "alpha-l3:Z304", "message": "SB-2 is late.",
                "citations": [{"source_type": "order_line", "locator": "PO-1042 line 1", "quote": "PO-1042,1,SB-2"}]},
               {"id": "FLG-0021", "code": "DECISION_CONFLICTS_SPEC", "severity": "critical", "element_id": "alpha-l3:SB-2",
                "subject_zone_id": "alpha-l3:Z304", "message": "Decision on SB-2: 35 kA breaks the spec.",
                "citations": [{"source_type": SPAN, "locator": "Site walk 00:05", "quote": "go with the 35 kA board"}]}]
    monkeypatch.setattr(site_memory, "_flag_cache", {})
    monkeypatch.setattr(site_memory, "_get", lambda path: {"flags": backend} if path.endswith("/flags") else
                        {"actions": [], "decisions": DECISIONS})
    monkeypatch.setattr(api, "_store", lambda pid: store)
    flags = TestClient(api.app).get("/api/projects/alpha-l3/ideal").json()["flags"]
    assert sum(1 for f in flags if f["subject"] == "SB-2" and f["code"] == "LATE_DELIVERY") == 1
    by_code = {f["code"]: f["message"] for f in flags if f["subject"] in {"SB-2", "CRAH-A1", "308"}}
    assert by_code["WRONG_ITEM_AT_LOCATION"].startswith("Seen on site:")
    assert by_code["DECISION_CONFLICTS_SPEC"].startswith("Decided on site:")
    assert by_code["SHORT_DELIVERY"].startswith("Seen on site:")  # a delivery-note photo
    late = [f for f in flags if f["code"] == "LATE_DELIVERY" and f["subject"] == "SB-2"][0]
    assert not late["message"].startswith(("Seen on site", "Decided on site"))  # the map's own, from the orders
    assert site_memory._origin(backend[-2]) == "From the records"


def test_site_findings_never_break_the_map(store, monkeypatch):
    def down(path):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(site_memory, "_flag_cache", {})
    monkeypatch.setattr(site_memory, "_get", down)
    assert site_memory.site_flags(store) == []
