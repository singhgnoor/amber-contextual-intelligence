"""Site photos on walls: the feed from Site Memory and the pins people place. No backend needed: the
REST calls are replaced by rows shaped like the backend's captures feed."""

from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from sitemap import api, photos, store as store_mod
from sitemap.models import PhotoPin
from sitemap.store import ProjectStore

REPO = Path(__file__).resolve().parents[1]
PROJECT = REPO / "projects" / "alpha-l3"

CAPTURES = [
    {"id": "CAP-0007", "kind": "photo", "has_media": True, "client_capture_id": "seed-photo-sb2", "title": "Nameplate at SB-2",
     "captured_at": "2027-02-02T09:10:00+05:30", "device_id": "DEV-PHN-03", "zone_code": "304", "captured_marker": "QR-L3-304",
     "captured_x": 11.2, "captured_y": 30.4,
     "observations": [{"id": "OBS-0001", "summary": "SB-2 nameplate reads 35 kA"}], "decisions": [],
     "flags": [{"id": "FLG-1", "code": "INFO_X", "severity": "info", "message": "minor"},
               {"id": "FLG-2", "code": "SPEC_CONFLICT", "severity": "critical", "message": "35 kA < 50 kA"}]},
    {"id": "CAP-0008", "kind": "photo", "has_media": True, "client_capture_id": "seed-photo-dn7734", "title": "Delivery note",
     "captured_at": "2027-01-27T08:45:00+05:30", "zone_code": "308", "captured_marker": "QR-L3-308",
     "captured_x": None, "captured_y": None, "observations": [], "decisions": [], "flags": []},
    {"id": "CAP-0009", "kind": "audio", "has_media": True, "client_capture_id": "walk-1", "observations": [], "decisions": [], "flags": []},
    {"id": "CAP-0010", "kind": "photo", "has_media": False, "client_capture_id": "broken", "observations": [], "decisions": [], "flags": []},
]


@pytest.fixture
def store(tmp_path):
    return ProjectStore(PROJECT, tmp_path)


def a_wall(store):
    zone = next(z for z in store.ideal().zones if z.id == "304")
    (x1, y1), (x2, y2) = zone.polygon[0], zone.polygon[1]
    return zone, ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5


def test_photos_come_from_the_captures_feed(store, monkeypatch):
    monkeypatch.setattr(photos, "_get", lambda path: {"captures": CAPTURES})
    out = photos.list_photos(store)
    assert out["linked"] and out["connected"]
    assert [p["key"] for p in out["photos"]] == ["seed-photo-sb2", "seed-photo-dn7734"]  # photos with an image only
    sb2, dn = out["photos"]
    assert sb2["position"] == [11.2, 30.4] and sb2["zone_id"] == "304"
    assert sb2["severity"] == "critical" and sb2["flags"][0]["code"] == "SPEC_CONFLICT"  # worst first
    assert sb2["findings"] == ["SB-2 nameplate reads 35 kA"]
    assert sb2["image"] == "api/projects/alpha-l3/photos/CAP-0007/image?k=seed-photo-sb2"  # relative: works behind /map/
    assert dn["position"] is None and dn["severity"] is None


def test_offline_backend_keeps_pins_and_never_raises(store, monkeypatch):
    zone, length = a_wall(store)
    photos.set_pin(store, "seed-photo-sb2", PhotoPin(zone_id="304", wall=0, along_m=length / 2, height_m=1.5))

    def down(path):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(photos, "_get", down)
    out = photos.list_photos(store)
    assert out["connected"] is False and out["photos"] == []
    assert out["pins"]["seed-photo-sb2"]["wall"] == 0


def test_pins_persist_and_delete(store, tmp_path):
    zone, length = a_wall(store)
    pin = PhotoPin(zone_id="304", wall=0, along_m=round(length / 3, 2), height_m=1.2, crop=(0.1, 0.2, 0.5, 0.4))
    photos.set_pin(store, "seed-photo-sb2", pin)
    assert photos.load_pins(ProjectStore(PROJECT, tmp_path))["seed-photo-sb2"] == pin  # survives a reopen
    assert photos.delete_pin(store, "seed-photo-sb2") == {}
    assert photos.delete_pin(store, "seed-photo-sb2") == {}  # deleting twice is fine
    assert store.versions()[-1].kind == "baseline"  # pins never touch the Ideal map's event log


@pytest.mark.parametrize("change, message", [
    ({"zone_id": "999"}, "Unknown zone"),
    ({"wall": 99}, "does not exist"),
    ({"along_m": 10_000}, "past the end"),
    ({"height_m": 4.6}, "above the top"),  # alpha-l3 walls are 4.5 m
    ({"crop": (0.6, 0, 0.6, 1)}, "inside the photo"),
    ({"crop": (0, 0, 0, 1)}, "inside the photo"),
])
def test_pins_must_sit_on_a_real_wall(store, change, message):
    pin = PhotoPin.model_validate({"zone_id": "304", "wall": 0, "along_m": 0.5, "height_m": 1.5} | change)
    with pytest.raises(photos.PinRejected, match=message):
        photos.set_pin(store, "seed-photo-sb2", pin)
    with pytest.raises(photos.PinRejected, match="letters"):
        photos.set_pin(store, "../evil", PhotoPin(zone_id="304", wall=0, along_m=0.5, height_m=1.5))


def test_pin_model_rejects_out_of_range_values():
    for bad in ({"crop": (0, 0, 1.2, 1)}, {"along_m": -1}, {"wall": -1}, {"extra": 1}):
        with pytest.raises(ValidationError):
            PhotoPin.model_validate({"zone_id": "304", "wall": 0, "along_m": 0.5, "height_m": 1.5} | bad)


def test_http_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(store_mod, "RUNTIME_DIR", tmp_path)
    monkeypatch.setattr(photos, "_get", lambda path: {"captures": CAPTURES})
    client = TestClient(api.app)
    assert client.put("/api/projects/alpha-l3/photos/seed-photo-sb2/pin",
                      json={"zone_id": "304", "wall": 0, "along_m": 0.5, "height_m": 1.5}).status_code == 200
    assert client.put("/api/projects/alpha-l3/photos/seed-photo-sb2/pin",
                      json={"zone_id": "304", "wall": 99, "along_m": 0.5, "height_m": 1.5}).status_code == 422
    body = client.get("/api/projects/alpha-l3/photos").json()
    assert body["pins"]["seed-photo-sb2"]["crop"] == [0, 0, 1, 1] and len(body["photos"]) == 2
    assert client.delete("/api/projects/alpha-l3/photos/seed-photo-sb2/pin").json() == {}
    assert client.get("/api/projects/nope/photos").status_code == 404


def test_image_proxy_only_serves_this_projects_photos(store, monkeypatch):
    seen = []

    def fake_get(path):
        seen.append(path)
        return {"capture": {"id": "CAP-0007", "kind": "photo", "project_id": "other-project"}}
    monkeypatch.setattr(photos, "_get", fake_get)
    assert photos.photo_image(store, "CAP-0007") is None  # another project's capture
    assert photos.photo_image(store, "../../etc") is None and len(seen) == 1  # rejected before any request
