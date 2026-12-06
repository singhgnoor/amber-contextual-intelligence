"""Site watch: fixed CCTV streams -> keyframes -> one model reading each -> code checks against scene memory and records.

The model only reports what a keyframe shows (closed vocabulary, tags copied verbatim, people as a count). Every
warning is decided by code, needs a second keyframe (except smoke/fire and water) and cites the keyframe and the record.
"""

import hashlib
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from amber_site import services as S
from amber_site.db import dumps, now_iso, rows
from amber_site.site_watch import HEIGHT, WIDTH, KeyframeGate, ffmpeg_frames, png_bytes

BACKEND = Path(__file__).resolve().parents[1]
CCTV = BACKEND / "projects" / "alpha-l3" / "cctv"
REC = {"source_type": "span", "ref_id": "SPN-T1", "capture_id": "CAP-T1", "locator": "Site walk, Electrical Room 304 00:17–00:23",
       "quote": "let's move DB-3C out to the spine corridor"}


def reading(objects=(), activities=(), conditions=(), people=0, readable=True, caption="A site camera view."):
    return {"readable": readable, "people_count": people, "objects": list(objects), "activities": list(activities),
            "conditions": list(conditions), "caption": caption}


def obj(category, label, placement, text=(), count=1):
    return {"category": category, "label": label, "placement": placement, "printed_text": list(text), "count": count}


def act(kind, evidence="visible"):
    return {"kind": kind, "evidence": evidence}


def frame_bytes(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    return png_bytes(rng.integers(0, 255, size=(54, 96, 3), dtype=np.uint8))


def send(app, camera, at, rd, seed, via="seed"):
    data = frame_bytes(seed)
    app.llm.scene_readings = {**(app.llm.scene_readings or {}), hashlib.sha256(data).hexdigest(): rd}
    return S.ingest_scene_frame("alpha-l3", camera, data, observed_at=at, client_capture_id=f"t-{camera}-{seed}",
                                frame_meta={"reason": "heartbeat", "stream_t": float(seed)}, uploaded_via=via)


def codes(r):
    return [f["code"] for f in r["result"]["flags"]]


def move_decision(app, status):
    app.conn.execute(
        "INSERT INTO decisions(id, project_id, capture_id, element_id, element_ref, change_kind, target_zone_id, decided_by_role, "
        "observed_at, status, summary, subject_zone_id, subject_x, subject_y, confidence, confidence_breakdown, needs_human, "
        "citations, created_at) VALUES ('DEC-T1', 'alpha-l3', 'CAP-T1', 'alpha-l3:DB-3C', 'DB-3C', 'move', 'alpha-l3:Z303', "
        "'MEP_COORDINATOR', ?, ?, 'Move DB-3C to the spine corridor, on the wall next to the riser door.', 'alpha-l3:Z303', "
        "32.0, 11.0, 0.98, '{}', 0, ?, ?)", (now_iso(), status, dumps([REC]), now_iso()))
    app.conn.commit()


# ------------------------------------------------------------------ edge: choosing keyframes


def flat(v: int) -> np.ndarray:
    return np.full((HEIGHT, WIDTH, 3), v, dtype=np.uint8)


def test_gate_sends_a_settled_scene_change_and_heartbeats_but_not_every_frame():
    gate = KeyframeGate(heartbeat=60, settle_seconds=1.0)
    scene_a, scene_b = flat(90), flat(90)
    scene_b[200:400, 300:700] = 200  # a pallet appears
    sent = []
    t = 0.0
    for _ in range(40):  # 20 s of a still scene at 2 fps
        sent += [k for k in [gate.step(t, scene_a)] if k]
        t += 0.5
    assert [k.reason for k in sent] == ["baseline"]
    for i in range(6):  # something moving through the view: never sent while it moves
        moving = scene_a.copy()
        moving[100:300, 50 + i * 120:150 + i * 120] = 30
        assert gate.step(t, moving) is None
        t += 0.5
    for _ in range(10):  # then the view settles with the pallet in it
        k = gate.step(t, scene_b)
        if k:
            sent.append(k)
        t += 0.5
    assert [k.reason for k in sent] == ["baseline", "scene_change"]
    assert sent[1].change > 0.1  # 15 % of the view changed
    while t < 150:
        k = gate.step(t, scene_b)
        if k:
            sent.append(k)
        t += 0.5
    assert [k.reason for k in sent][2:] == ["heartbeat", "heartbeat"]  # a still scene is still looked at, slowly
    assert gate.frames == 300 and len(sent) == 4  # 300 frames looked at, 4 read


def test_gate_respects_the_hourly_spend_cap():
    gate = KeyframeGate(heartbeat=10, max_per_hour=3)
    sent = [k for t in range(0, 600, 5) if (k := gate.step(float(t), flat(100)))]
    assert len(sent) == 3 and gate.suppressed > 0


def test_the_sharpest_settled_frame_is_sent():
    gate = KeyframeGate(settle_seconds=1.0, settle=50)  # treat these frames as settled; pick on sharpness alone
    for t in (0.0, 0.5, 1.0, 1.5):
        gate.step(t, flat(10))  # baseline
    crisp, soft = flat(120), flat(120)
    crisp[::2, ::2] = 160  # fine texture: high Laplacian variance (a readable tag)
    soft[::12, ::12] = 135  # the same scene, motion-blurred
    k = None
    for t, f in ((2.0, soft), (2.5, crisp), (3.0, soft), (3.5, soft)):
        k = gate.step(t, f) or k
    assert k is not None and k.reason == "scene_change" and k.t == 2.5


def test_png_is_valid_and_deterministic():
    rgb = (np.arange(48 * 64 * 3) % 251).astype(np.uint8).reshape(48, 64, 3)
    a, b = png_bytes(rgb), png_bytes(rgb.copy())
    assert a == b and a.startswith(b"\x89PNG\r\n\x1a\n")
    idat = a[a.index(b"IDAT") + 4:a.index(b"IEND") - 8]
    raw = zlib.decompress(idat)
    assert len(raw) == 48 * (1 + 64 * 3)


def test_ffmpeg_reads_a_committed_clip_without_opencv():
    clip = CCTV / "cam-l3-303.mp4"
    if not clip.exists():
        pytest.skip("demo clip not rendered")
    gate = KeyframeGate(heartbeat=60)
    sent = []
    for t, frame in ffmpeg_frames(str(clip), fps=2):
        assert frame.shape == (HEIGHT, WIDTH, 3)
        k = gate.step(t, frame)
        if k:
            sent.append(k)
    reasons = [k.reason for k in sent]
    assert reasons[0] == "baseline" and "scene_change" in reasons  # the pallet arriving at ~40 s
    assert len(sent) <= 8  # 240 s of video at 2 fps = 480 frames looked at, a handful read


# ------------------------------------------------------------------ backend: reading and checking


def test_object_left_in_an_egress_route_is_flagged_only_after_a_second_keyframe_and_dwell(app):
    pallet = reading([obj("material", "pallet of cable drums", "walkway")], caption="A corridor with cable drums on a pallet.")
    r1 = send(app, "CAM-L3-303", "2027-02-03T09:00:00+00:00", reading(caption="An empty corridor."), 1)
    assert r1["result"]["capture"]["status"] == "processed" and not codes(r1)
    r2 = send(app, "CAM-L3-303", "2027-02-03T09:02:30+00:00", pallet, 2)
    assert not codes(r2)  # one keyframe is not a confirmation
    assert any("flagged if still there" in n for n in r2["result"]["observations"][0]["confidence_breakdown"]["notes"])
    r3 = send(app, "CAM-L3-303", "2027-02-03T09:05:30+00:00", pallet, 3)
    assert codes(r3) == ["CAMERA_POSSIBLE_OBSTRUCTION"]
    f = r3["result"]["flags"][0]
    assert f["citations"][0]["source_type"] == "camera" and "CAM-L3-303 keyframe" in f["citations"][0]["locator"]
    assert any(x["to_role"] == "SITE_MANAGER" for x in r3["result"]["raises"])
    r4 = send(app, "CAM-L3-303", "2027-02-03T09:08:30+00:00", pallet, 4)
    assert not codes(r4)  # same episode: one flag, not one per keyframe
    act_ = S.site_activity("alpha-l3", camera_id="CAM-L3-303")["result"]["cameras"][0]
    assert act_["in_view"][0]["confirmed"] and act_["in_view"][0]["sightings"] == 3
    assert [f["code"] for f in act_["open_flags"]] == ["CAMERA_POSSIBLE_OBSTRUCTION"]


def test_something_no_longer_in_view_is_not_seen_not_gone(app):
    pallet = reading([obj("material", "pallet", "walkway")])
    send(app, "CAM-L3-303", "2027-02-03T09:00:00+00:00", pallet, 11)
    r = send(app, "CAM-L3-303", "2027-02-03T09:03:00+00:00", reading(caption="An empty corridor."), 12)
    notes = r["result"]["observations"][0]["confidence_breakdown"]["notes"]
    assert any("not confirmed gone" in n for n in notes)
    assert rows(app.conn, "SELECT status FROM scene_items WHERE camera_id = 'CAM-L3-303'")[0]["status"] == "not_seen"


def test_an_unreadable_keyframe_changes_nothing_and_needs_a_human(app):
    pallet = reading([obj("material", "pallet", "walkway")])
    send(app, "CAM-L3-303", "2027-02-03T09:00:00+00:00", pallet, 21)
    r = send(app, "CAM-L3-303", "2027-02-03T09:03:00+00:00", reading(readable=False, caption="Dark."), 22)
    o = r["result"]["observations"][0]
    assert o["needs_human"] and o["needs_human_reason"] == "illegible" and not codes(r)
    assert rows(app.conn, "SELECT status, sightings FROM scene_items")[0] == {"status": "present", "sightings": 1}


def test_tag_installed_at_its_drawn_spot_against_a_move_decision(app):
    move_decision(app, "approved")
    db3c = reading([obj("equipment", "wall-mounted panelboard", "installed_in_position", ["DB-3C"])],
                   [act("drilling_or_cutting", "a drill against the wall beside the panel")], people=1,
                   caption="An electrical room; a panelboard labelled DB-3C on the wall, one person drilling beside it.")
    r1 = send(app, "CAM-L3-304", "2027-02-03T10:00:00+00:00", db3c, 31)
    # drilling over live services is raised at once (marked unconfirmed); the tag waits for a second keyframe
    assert codes(r1) == ["CAMERA_DRILLING_NEAR_SERVICES"] and "unconfirmed" in r1["result"]["flags"][0]["message"]
    r2 = send(app, "CAM-L3-304", "2027-02-03T10:03:00+00:00", db3c, 32)
    assert codes(r2) == ["INSTALLED_AGAINST_DECISION"]  # the drilling flag isn't repeated for the same episode
    by = {f["code"]: f for f in r1["result"]["flags"] + r2["result"]["flags"]}
    assert by["INSTALLED_AGAINST_DECISION"]["severity"] == "critical" and "DEC-T1" in by["INSTALLED_AGAINST_DECISION"]["message"]
    assert any(c.get("ref_id") == "SPN-T1" for c in by["INSTALLED_AGAINST_DECISION"]["citations"])  # the recording
    drill = by["CAMERA_DRILLING_NEAR_SERVICES"]
    assert "WR-304" in dumps(drill["citations"]) and "cold water" in drill["message"]
    o = r2["result"]["observations"][0]
    assert o["element_id"] == "alpha-l3:DB-3C" and o["needs_human"]
    assert "1 people (count only)" in o["summary"]
    links = rows(app.conn, "SELECT to_id, relation FROM links WHERE from_id = ? AND to_type = 'schedule_task'", (o["id"],))
    assert links and links[0]["relation"] == "consistent_with"  # A-312 sets DB-3C in 304 on these days


def test_tag_where_the_pending_move_puts_it_is_fine_and_an_unknown_tag_is_not_guessed(app):
    move_decision(app, "needs_review")
    rd = reading([obj("equipment", "panelboard", "installed_in_position", ["DB-3C"]),
                  obj("container", "crate", "against_wall", ["ZX-999"])])
    send(app, "CAM-L3-303", "2027-02-03T12:00:00+00:00", rd, 41)
    r = send(app, "CAM-L3-303", "2027-02-03T12:03:00+00:00", rd, 42)
    assert not codes(r)
    notes = " ".join(r["result"]["observations"][0]["confidence_breakdown"]["notes"])
    assert "where DEC-T1 moves it" in notes and "ZX-999' matches no drawn element" in notes


def test_tag_installed_in_the_wrong_room_but_not_a_delivery_waiting_in_the_bay(app):
    crate = reading([obj("equipment", "switchboard", "on_vehicle", ["SB-2"])])
    send(app, "CAM-L3-308", "2027-02-03T11:00:00+00:00", crate, 51)
    r = send(app, "CAM-L3-308", "2027-02-03T11:04:00+00:00", crate, 52)
    assert not codes(r)  # delivered equipment waits in the loading bay before it is set
    assert "not installed" in " ".join(r["result"]["observations"][0]["confidence_breakdown"]["notes"])
    set_ = reading([obj("equipment", "switchboard", "installed_in_position", ["SB-2"])])
    r = send(app, "CAM-L3-308", "2027-02-03T12:00:00+00:00", set_, 53)  # same tag, already seen twice: now installed
    assert codes(r) == ["CAMERA_ITEM_IN_WRONG_ROOM"] and "Electrical Room 304" in r["result"]["flags"][0]["message"]


def test_work_with_no_task_scheduled_and_smoke_raised_at_once(app):
    hot = reading([], [act("welding_or_hot_work", "bright arc and sparks")], ["sparks"])
    r = send(app, "CAM-L3-308", "2027-02-03T13:00:00+00:00", hot, 61)
    assert codes(r) == ["CAMERA_UNSCHEDULED_WORK"] and r["result"]["flags"][0]["severity"] == "warning"
    assert "permit" in r["result"]["flags"][0]["message"]
    smoke = send(app, "CAM-L3-308", "2027-02-03T13:01:00+00:00", reading(conditions=["smoke_or_fire"]), 62)
    f = next(f for f in smoke["result"]["flags"] if f["code"] == "CAMERA_SAFETY_CONDITION")
    assert f["severity"] == "critical" and "unconfirmed" in f["message"]


def test_delivery_is_checked_against_order_lines_and_never_marked_received(app):
    unload = reading([obj("vehicle", "box truck", "other")], [act("delivering_or_unloading", "a forklift lifting a crate off a truck")])
    send(app, "CAM-L3-308", "2027-02-03T11:00:00+00:00", unload, 71)
    before = app.conn.execute("SELECT COUNT(*) FROM delivery_lines").fetchone()[0]
    r = send(app, "CAM-L3-308", "2027-02-03T11:03:00+00:00", unload, 72)
    notes = " ".join(r["result"]["observations"][0]["confidence_breakdown"]["notes"])
    assert ("Due within 7 days" in notes) or codes(r) == ["CAMERA_UNEXPECTED_DELIVERY"]
    assert app.conn.execute("SELECT COUNT(*) FROM delivery_lines").fetchone()[0] == before
    far = send(app, "CAM-L3-308", "2029-06-01T11:00:00+00:00", unload, 73)
    far2 = send(app, "CAM-L3-308", "2029-06-01T11:03:00+00:00", unload, 74)
    assert "CAMERA_UNEXPECTED_DELIVERY" in codes(far) + codes(far2)


def test_no_model_answer_means_not_read_not_clear(app):
    data = frame_bytes(81)
    r = S.ingest_scene_frame("alpha-l3", "CAM-L3-303", data, observed_at="2027-02-03T09:00:00+00:00", uploaded_via="seed")
    assert r["result"]["capture"]["status"] == "not_read" and r["needs_human"]
    act_ = S.site_activity("alpha-l3", zone="303")["result"]["cameras"][0]
    assert act_["not_read"] and not act_["in_view"]


def test_unknown_camera_and_bad_frames_are_refused(app):
    with pytest.raises(S.ServiceError, match="Unknown camera"):
        S.ingest_scene_frame("alpha-l3", "CAM-NOPE", frame_bytes(1))
    with pytest.raises(S.ServiceError, match="PNG or JPEG"):
        S.ingest_scene_frame("alpha-l3", "CAM-L3-303", b"not an image")


def test_live_camera_time_lands_on_the_project_calendar_with_its_time_of_day(app):
    r = send(app, "CAM-L3-303", "2026-12-06T09:15:00+00:00", reading(), 91, via="camera")
    cap = r["result"]["capture"]
    assert cap["captured_at"].startswith("2027-02-03T09:15:00")
    assert cap["meta"]["frame"]["device_observed_at"].startswith("2026-12-06")


def test_scene_frames_endpoint_needs_the_camera_token(app):
    from amber_site.api import app as api
    app.settings = replace(app.settings, camera_token="cam-secret")
    client = TestClient(api)
    data = frame_bytes(101)
    app.llm.scene_readings = {hashlib.sha256(data).hexdigest(): reading(caption="An empty corridor.")}
    url = "/api/projects/alpha-l3/scene-frames"
    form = {"camera_id": "CAM-L3-303", "observed_at": "2027-02-03T09:00:00Z", "reason": "baseline", "stream_t": "0"}
    assert client.post(url, data=form, files={"file": ("k.png", data, "image/png")}).status_code == 401
    r = client.post(url, data=form, files={"file": ("k.png", data, "image/png")}, headers={"Authorization": "Bearer cam-secret"})
    assert r.status_code == 200 and r.json()["result"]["capture"]["kind"] == "scene"
    g = client.get("/api/projects/alpha-l3/site-activity", params={"zone": "303"}).json()
    assert g["result"]["cameras"][0]["keyframes"][0]["citations"][0]["source_type"] == "camera"


def test_seeded_demo_scenes_run_in_order(app):
    manifest = BACKEND / "projects" / "alpha-l3" / "scenes.yaml"
    out = S.seed_demo_scenes("alpha-l3")
    import yaml
    assert len(out) == len(yaml.safe_load(manifest.read_text(encoding="utf-8")))
    assert all(o["status"] == "not_read" for o in out)  # no recorded readings in this offline test: nothing guessed
