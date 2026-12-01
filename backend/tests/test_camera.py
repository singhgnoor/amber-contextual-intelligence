from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from amber_site.camera_worker import Detection, MotionGate, MotionSession
from amber_site.db import one


def test_motion_gate_skips_idle_frames_and_limits_inference():
    cv = pytest.importorskip("cv2")
    import numpy as np

    quiet = np.zeros((90, 160, 3), dtype=np.uint8)
    motion = quiet.copy()
    motion[20:55, 40:80] = 255
    gate = MotionGate(cv, quiet_seconds=1, motion_fraction=0.008)
    assert gate.step(quiet, 0) == (False, False)
    assert gate.step(quiet, 0.25) == (False, False)
    assert gate.step(motion, 0.50) == (True, True)
    assert gate.step(motion, 0.75) == (True, False)
    assert gate.step(motion, 1.00) == (True, True)
    assert gate.step(motion, 1.25) == (True, False)
    assert gate.step(motion, 1.50) == (True, True)
    assert gate.step(motion, 1.75) == (False, False)


def test_session_tracks_vehicles_and_keeps_people_anonymous():
    session = MotionSession("CAM-1", "303")
    truck = Detection("truck", 0.92, (0.1, 0.1, 0.8, 0.5))
    moved = Detection("truck", 0.89, (0.17, 0.1, 0.87, 0.5))
    person = Detection("person", 0.91, (0.3, 0.1, 0.4, 0.4))
    plate = Detection("license_plate", 0.85, (0.4, 0.3, 0.5, 0.35))
    timestamp = datetime.now(UTC)
    assert not session.update([truck, person, plate], 0, timestamp)
    # The same plate must be read on two sampled frames before sending it.
    def read(_):
        return "MH12AB3456"

    events = session.update([moved, person, plate], 0.5, timestamp, read)
    assert [e.kind for e in events] == ["people", "object"]
    assert events[0].count == 1 and events[0].box is None
    assert events[1].moving
    events = session.update([moved, person, plate], 1, timestamp, read)
    assert len(events) == 1 and events[0].kind == "plate" and events[0].plate == "MH12AB3456"
    rest = [event for n in range(3, 27) for event in session.update([moved, person, plate], n / 2, timestamp, read)]
    assert [event.kind for event in rest] == ["stationary"]


def test_camera_endpoint_persists_and_routes_with_no_llm(app):
    from amber_site.api import app as api

    app.settings = replace(app.settings, camera_token="camera-test", camera_obstruction_zones=frozenset({"303"}))
    client = TestClient(api)
    endpoint = "/api/projects/alpha-l3/camera-events"
    event = {"event_id": "event-1", "camera_id": "CAM-1", "zone_code": "303", "kind": "stationary",
             "observed_at": "2026-12-01T08:00:00Z", "samples": 21, "confidence": 0.90,
             "label": "truck", "box": [0.1, 0.2, 0.3, 0.4], "stationary_seconds": 10.0}
    headers = {"Authorization": "Bearer camera-test"}
    assert client.post(endpoint, json=event).status_code == 401
    assert client.post(endpoint, json={**event, "zone_code": "unknown"}, headers=headers).status_code == 422
    response = client.post(endpoint, json=event, headers=headers)
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["capture"]["status"] == "processed"
    assert result["observations"][0]["citations"][0]["source_type"] == "camera"
    assert result["flags"][0]["code"] == "CAMERA_POSSIBLE_OBSTRUCTION"
    assert result["raises"][0]["to_role"] == "SITE_MANAGER"
    assert result["raises"][0]["status"] == "queued"
    assert result["decisions"] == result["actions"] == []
    assert not one(app.conn, "SELECT id FROM model_calls WHERE run_id = ?", (result["capture"]["run_id"],))
    retry = client.post(endpoint, json=event, headers=headers).json()["result"]
    assert retry["duplicate"] and retry["flags"][0]["id"] == result["flags"][0]["id"]
    captures = client.get("/api/projects/alpha-l3/captures").json()["result"]["captures"]
    assert captures[0]["kind"] == "camera" and captures[0]["observations"]

    plate = {k: v for k, v in event.items() if k != "stationary_seconds"}
    plate.update(event_id="event-2", kind="plate", plate="MH12AB3456")
    read = client.post(endpoint, json=plate, headers=headers)
    assert read.status_code == 200 and "MH12AB3456" not in read.text and "plate_key" not in read.text
    assert "******3456" in read.text
