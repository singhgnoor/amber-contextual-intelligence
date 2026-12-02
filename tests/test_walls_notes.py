"""Notes pinned to walls, and the wall records / drill check relayed from Site Memory. No backend needed."""

from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sitemap import api, photos, store as store_mod, walls
from sitemap.models import PhotoPin
from sitemap.store import ProjectStore

PROJECT = Path(__file__).resolve().parents[1] / "projects" / "alpha-l3"

NOTE = {"id": "CAP-0011", "kind": "text", "has_media": False, "client_capture_id": "note-1", "is_note": True,
        "text": "Brackets on the east wall go at 1.6 m: water feed behind at 1.1 m.", "captured_at": "2027-01-20T10:00:00+05:30",
        "zone_code": "304", "captured_x": None, "captured_y": None,
        "observations": [{"id": "OBS-9", "summary": "Bracket height noted for the east wall"}], "decisions": [],
        "flags": [], "raises": [{"id": "RSE-1", "to_role": "SITE_MANAGER", "status": "queued", "subject": "Heads-up"}]}
WALK = {**NOTE, "id": "CAP-0012", "client_capture_id": "walk-1", "is_note": False, "text": "long recorded walk ..."}
NO_ROOM = {**NOTE, "id": "CAP-0013", "client_capture_id": "note-2", "zone_code": None}


@pytest.fixture
def store(tmp_path):
    return ProjectStore(PROJECT, tmp_path)


def test_notes_join_photos_with_what_amber_did(store, monkeypatch):
    monkeypatch.setattr(photos, "_get", lambda path: {"captures": [NOTE, WALK, NO_ROOM]})
    out = photos.list_photos(store)["photos"]
    assert [p["key"] for p in out] == ["note-1"]  # a recorded walk isn't a note; a note with no room has no wall
    n = out[0]
    assert n["kind"] == "note" and n["image"] is None and n["text"].startswith("Brackets")
    assert n["findings"] == ["Bracket height noted for the east wall"] and n["raises"][0]["to_role"] == "SITE_MANAGER"


def test_notes_pin_like_photos(store):
    zone = next(z for z in store.ideal().zones if z.id == "304")
    photos.set_pin(store, "note-1", PhotoPin(zone_id="304", wall=1, along_m=3, height_m=1.6))
    assert photos.load_pins(store)["note-1"].zone_id == zone.id


def test_hidden_services_and_drill_relay(store, monkeypatch):
    monkeypatch.setattr(walls, "_get", lambda path: {"services": [{"id": "alpha-l3:HS-01"}], "records": [], "undocumented_zones": []})
    assert walls.hidden_services(store)["services"][0]["id"] == "alpha-l3:HS-01"
    seen = {}

    def fake(path, body=None):
        seen["path"], seen["body"] = path, body
        return {"result": {"verdict": "stop"}, "confidence": 0.9, "needs_human": True, "sources": []}
    monkeypatch.setattr(walls, "_envelope", fake)
    assert walls.drill_check(store, 18, 33, 1.15)["result"]["verdict"] == "stop"
    assert seen["path"].startswith("/api/projects/alpha-l3/drill-check?") and "z=1.15" in seen["path"]
    walls.drill_check(store, 18, 33, None, flag=True)
    assert seen["path"] == "/api/projects/alpha-l3/drill-checks" and seen["body"] == {"x": 18, "y": 33, "z": None}


def test_offline_drill_check_never_says_clear(store, monkeypatch):
    def down(*a, **k):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(walls, "_envelope", down)
    monkeypatch.setattr(walls, "_get", down)
    out = walls.drill_check(store, 18, 33, 1.0)
    assert out["result"] is None and out["needs_human"] and "Not saying it's clear" in out["error"]
    assert walls.hidden_services(store)["connected"] is False


def test_http_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod, "RUNTIME_DIR", tmp_path)
    monkeypatch.setattr(walls, "_envelope", lambda path, body=None: {"result": {"verdict": "check", "path": path}, "sources": []})
    c = TestClient(api.app)
    assert c.get("/api/projects/alpha-l3/drill-check", params={"x": 18, "y": 33}).json()["result"]["verdict"] == "check"
    assert c.post("/api/projects/alpha-l3/drill-checks", json={"y": 1}).status_code == 422
    assert c.get("/api/projects/alpha-l3/rooms/304/brief").json()["result"]["path"] == "/api/projects/alpha-l3/rooms/304/brief"
    assert c.get("/api/projects/house-g1/drill-check", params={"x": 1, "y": 1}).json()["linked"] is False


def test_install_checks_relay_maps_zones_and_is_read_only(store, monkeypatch):
    """Seen-on-site is evidence, not design: the relay passes install status through and never amends the Ideal map."""
    seen = {"elements": [{"tag": "CH-1", "status": "installed", "label": "Seen installed", "message": "CH-1 seen installed",
                          "check_id": "ICK-0001", "captured_at": "2026-12-01", "identified_by": "tap", "confidence": 0.9,
                          "needs_human": False, "citations": [], "element_id": "alpha-l3:CH-1"}],
            "ghosts": [{"id": "ICK-0003:CAP-9", "label": "CH-1/CH-2", "tags": ["CH-1", "CH-2"], "zone_id": "alpha-l3:Z302",
                        "x": 50.5, "y": 11.0, "approximate": True, "status": "wrong_room"}]}
    monkeypatch.setattr(walls, "_get", lambda path: seen)
    before = len(store.amendments())
    out = walls.installs(store)
    assert out["connected"] and out["elements"][0]["tag"] == "CH-1" and "element_id" not in out["elements"][0]
    assert out["ghosts"][0]["zone_id"] == "302"  # the map's own zone id
    assert len(store.amendments()) == before

    def down(*a, **k):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(walls, "_get", down)
    off = walls.installs(store)
    assert off["connected"] is False and off["elements"] == [] and off["ghosts"] == []  # offline: nothing drawn
