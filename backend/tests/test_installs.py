"""Install checks: photos of finished work → "Seen installed ✓" on the planned item, or a ghost where it really is.

Identity comes only from printed text both readings agree on. Rooms hold identical units (CH-1/CH-2 share a model),
so a nameplate alone never picks one: a tap, a named item or a tag sticker has to say which.
"""

import pytest

from amber_site import services as S
from amber_site.db import rows
from amber_site.llm import LLMUnavailable
from tests.fakes import ev

CHILLER = ("COOLSTREAM (synthetic)\nMODEL CS-AC1500\n1500 kW", "COOLSTREAM (synthetic)\nMODEL CS-AC1500\n1500 kW")
CRAH_WRONG = ("BREEZELINE (synthetic)\nMODEL BL-CR120\nCOOLING 120 kW", "BREEZELINE (synthetic)\nMODEL BL-CR120\nCOOLING 120 kW")
CRAH_A2_STICKER = ("CRAH-A2\nBREEZELINE (synthetic)\nMODEL BL-CR160", "CRAH-A2\nBREEZELINE (synthetic)\nMODEL BL-CR160")
BLURRY = ("BREEZELINE\nMODEL BL-CR160\nCOOLING 160 kW", "BREEZELINE\nMODEL BL-CR1?0\nCOOLING 1?0 kW")


def nameplate(model_line: str, model: str, tag: tuple[str, str] | None = None) -> dict:
    return {"doc_kind": "nameplate", "manufacturer": None, "manufacturer_evidence": None,
            "element_tag": tag[0] if tag else None, "tag_evidence": ev(tag[1], tag[0]) if tag else None,
            "fields": [{"attribute": "model_no", "value": model, "evidence": ev(model_line, f"MODEL {model}")}],
            "po_number": None, "po_evidence": None, "delivery_note_no": None, "dn_evidence": None, "lines": [], "illegible": []}


def photo(app, key: str, readings: tuple[str, str], extraction: dict | None) -> bytes:
    app.llm.photo_readings[key] = readings
    if extraction:
        app.llm.photo_extractions[next(ln for ln in readings[0].splitlines() if ln.startswith("MODEL"))] = extraction
    return key.encode()


def check(**kw):
    kw.setdefault("project_id", "alpha-l3")
    kw.setdefault("reported_by_role", "FOREMAN_MECH")
    return S.log_install_check(**kw)


def test_tap_on_the_unit_gives_seen_installed(app):
    img = photo(app, "IMG-CH1", CHILLER, nameplate("L2", "CS-AC1500"))
    r = check(zone="307", x=50.3, y=33.2, photos=[(img, "ch1.jpg", "image/jpeg")], client_check_id="job-ch1")
    f = r["result"]["findings"][0]
    assert f["status"] == "installed" and f["tag"] == "CH-1" and f["identified_by"] == "tap"
    assert not r["needs_human"] and r["result"]["verdict"] == "confirmed"
    assert any(c["source_type"] == "span" and "CS-AC1500" in c["quote"] for c in f["citations"])  # the reading, cited
    assert "CH-2" in r["result"]["not_photographed"]  # listed as not photographed, never as missing
    assert not r["result"]["flags"] and not r["result"]["raises"]
    st = S.install_status("alpha-l3")["result"]
    assert [(e["tag"], e["status"]) for e in st["elements"]] == [("CH-1", "installed")]
    ch1 = next(e for e in S.map_state("alpha-l3")["result"]["elements"] if e["tag"] == "CH-1")
    assert ch1["install"]["status"] == "installed" and ch1["install"]["label"] == "Seen installed"


def test_identical_units_in_a_room_are_not_guessed(app):
    img = photo(app, "IMG-CH", CHILLER, nameplate("L2", "CS-AC1500"))
    r = check(zone="307", photos=[(img, "ch.jpg", None)])
    f = r["result"]["findings"][0]
    assert f["status"] == "ambiguous" and set(f["candidates"]) == {"CH-1", "CH-2"}
    assert r["needs_human"] and r["needs_human_reason"] == "ambiguous"
    assert S.install_status("alpha-l3")["result"]["elements"] == []
    # naming the unit settles it
    r2 = check(zone="307", element="CH-2", photos=[(img, "ch.jpg", None)], client_check_id="job-ch2")
    assert r2["result"]["findings"][0]["status"] == "installed" and r2["result"]["findings"][0]["tag"] == "CH-2"


def test_wrong_model_at_the_tapped_unit(app):
    img = photo(app, "IMG-CRAH", CRAH_WRONG, nameplate("L2", "BL-CR120"))
    r = check(zone="301", x=2.4, y=4.3, photos=[(img, "np.jpg", None)])
    f = r["result"]["findings"][0]
    assert f["status"] == "wrong_item" and f["tag"] == "CRAH-A1" and f["expected_models"] == ["BL-CR160"]
    # the photo pipeline already flagged this unit from this photo: no second flag for the same thing
    assert not r["result"]["flags"]
    assert rows(app.conn, "SELECT COUNT(*) AS n FROM flags WHERE code = 'WRONG_ITEM_AT_LOCATION' AND element_id = 'alpha-l3:CRAH-A1'")[0]["n"] == 1
    assert S.install_status("alpha-l3", zone="301")["result"]["elements"][0]["status"] == "wrong_item"


def test_tag_sticker_in_the_wrong_room_leaves_a_ghost_and_a_flag(app):
    img = photo(app, "IMG-A2", CRAH_A2_STICKER, nameplate("L3", "BL-CR160", tag=("CRAH-A2", "L1")))
    r = check(zone="302", photos=[(img, "a2.jpg", None)], client_check_id="job-a2")
    f = r["result"]["findings"][0]
    assert f["status"] == "wrong_room" and f["tag"] == "CRAH-A2" and f["identified_by"] == "tag"
    assert "Data Hall A 301" in f["message"] and "Data Hall B 302" in f["message"]
    g = r["result"]["ghosts"][0]
    assert g["label"] == "CRAH-A2" and g["approximate"] and g["zone_id"] == "alpha-l3:Z302" and 34 <= g["x"] <= 64
    flag = r["result"]["flags"][0]
    assert flag["code"] == "WRONG_ITEM_AT_LOCATION" and flag["element_id"] == "alpha-l3:CRAH-A2" and flag["severity"] == "critical"
    assert r["result"]["raises"][0]["to_role"] == "SITE_MANAGER"
    m = S.map_state("alpha-l3")["result"]
    assert [x["label"] for x in m["ghosts"]] == ["CRAH-A2"]
    assert next(e for e in m["elements"] if e["tag"] == "CRAH-A2")["status"] == "conflict"
    # retrying the same check is safe: same check, no second flag or raise
    again = check(zone="302", photos=[(img, "a2.jpg", None)], client_check_id="job-a2")
    assert again["result"]["duplicate"] and again["result"]["id"] == r["result"]["id"] and not again["result"]["flags"]
    assert rows(app.conn, "SELECT COUNT(*) AS n FROM install_checks")[0]["n"] == 1


def test_model_planned_elsewhere_is_a_ghost_without_a_duplicate_flag(app):
    img = photo(app, "IMG-CH-302", CHILLER, nameplate("L2", "CS-AC1500"))
    r = check(marker="QR-L3-302", photos=[(img, "ch.jpg", None)])
    f = r["result"]["findings"][0]
    assert f["status"] == "wrong_room" and set(f["candidates"]) == {"CH-1", "CH-2"}
    g = r["result"]["ghosts"][0]
    assert g["label"] == "CH-1/CH-2" and g["approximate"]
    # no tap: placed in a free spot of the room, never on top of a planned unit (PDU-B1 is near the middle of 302)
    assert ((g["x"] - 48.0) ** 2 + (g["y"] - 11.0) ** 2) ** 0.5 >= 2.5 and 34 <= g["x"] <= 64 and 0 <= g["y"] <= 22
    assert not r["result"]["flags"]  # the photo pipeline's WRONG_ITEM_AT_LOCATION already covers it


def test_unreadable_and_unprocessed_photos_confirm_nothing(app, monkeypatch):
    img = photo(app, "IMG-BLUR", BLURRY, nameplate("L2", "BL-CR160"))
    r = check(zone="301", photos=[(img, "blur.jpg", None)])
    assert r["result"]["findings"][0]["status"] == "unreadable" and r["needs_human"]

    def down(*a, **k):
        raise LLMUnavailable("no model in this test")
    monkeypatch.setattr(app.llm, "vision_text", down)
    r = check(zone="307", x=50.3, y=33.2, photos=[(b"IMG-OFFLINE", "x.jpg", None)], client_check_id="job-offline")
    f = r["result"]["findings"][0]
    assert f["status"] == "not_processed" and f["needs_human_reason"] == "model_unavailable"
    assert S.install_status("alpha-l3")["result"]["elements"] == []


def test_failed_photo_is_read_again_on_retry(app, monkeypatch):
    img = photo(app, "IMG-CH1", CHILLER, nameplate("L2", "CS-AC1500"))
    real = app.llm.vision_text

    def down(*a, **k):
        raise LLMUnavailable("model down")
    monkeypatch.setattr(app.llm, "vision_text", down)
    first = check(zone="307", x=50.3, y=33.2, photos=[(img, "ch1.jpg", None)], client_check_id="job-retry")
    assert first["result"]["findings"][0]["status"] == "not_processed"
    monkeypatch.setattr(app.llm, "vision_text", real)
    again = check(zone="307", x=50.3, y=33.2, photos=[(img, "ch1.jpg", None)], client_check_id="job-retry")
    assert again["result"]["duplicate"] and again["result"]["findings"][0]["status"] == "installed"


def test_a_later_unreadable_photo_does_not_erase_a_tick(app):
    good = photo(app, "IMG-CH1", CHILLER, nameplate("L2", "CS-AC1500"))
    check(zone="307", x=50.3, y=33.2, photos=[(good, "ch1.jpg", None)], client_check_id="job-1")
    check(zone="307", element="CH-1", photos=[(b"IMG-NOTHING", "dark.jpg", None)], client_check_id="job-2")
    st = S.install_status("alpha-l3", element="CH-1")["result"]
    assert st["elements"][0]["status"] == "installed" and len(st["checks"]) == 2


def test_open_spec_issue_keeps_the_tick_off(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)  # SB-2's 35 kA decision breaks the spec: a flag is open on it
    sb2 = ("VOLTLINE (synthetic)\nMODEL VLX-SB3000-50\n480 V", "VOLTLINE (synthetic)\nMODEL VLX-SB3000-50\n480 V")
    img = photo(app, "IMG-SB2", sb2, nameplate("L2", "VLX-SB3000-50"))
    r = check(marker="QR-L3-304", element="SB-2", photos=[(img, "sb2.jpg", None)])
    f = r["result"]["findings"][0]
    assert f["status"] == "installed_with_issue" and f["issues"] and r["needs_human"]


def test_ordinary_photos_never_count_as_install_checks(app):
    S.seed_demo_photos("alpha-l3")
    assert S.install_status("alpha-l3")["result"]["elements"] == []
    assert S.map_state("alpha-l3")["result"]["ghosts"] == []


@pytest.mark.parametrize("kw, msg", [
    ({"zone": "307", "photos": []}, "1-3 photos"),
    ({"zone": "307", "photos": [(b"a", "a.jpg", None)] * 4}, "at most 3"),
    ({"photos": [(b"a", "a.jpg", None)]}, "Pick the room"),
    ({"zone": "307", "x": 2.0, "y": 4.0, "photos": [(b"a", "a.jpg", None)]}, "isn't inside"),
    ({"zone": "307", "reported_by_role": "Ravi Kumar", "photos": [(b"a", "a.jpg", None)]}, "role label"),
])
def test_bad_requests_are_refused(app, kw, msg):
    with pytest.raises(S.ServiceError, match=msg):
        check(**kw)


def test_install_check_over_rest(app):
    from fastapi.testclient import TestClient

    from amber_site.api import app as api
    img = photo(app, "IMG-CH1", CHILLER, nameplate("L2", "CS-AC1500"))
    c = TestClient(api)
    r = c.post("/api/projects/alpha-l3/install-checks", files=[("files", ("ch1.jpg", img, "image/jpeg"))],
               data={"zone_code": "307", "x": "50.3", "y": "33.2", "reported_by_role": "FOREMAN_MECH", "client_check_id": "rest-1"}).json()
    assert r["result"]["findings"][0]["status"] == "installed"
    st = c.get("/api/projects/alpha-l3/installs", params={"zone": "307"}).json()["result"]
    assert [(e["tag"], e["status"]) for e in st["elements"]] == [("CH-1", "installed")]
    assert c.get(f"/api/install-checks/{r['result']['id']}").json()["result"]["verdict"] == "confirmed"


def test_same_model_seen_in_another_room_does_not_spoil_a_confirmed_unit(app):
    """Found in a live run: the photo pipeline pins its 'unit drawn for CH-1, CH-2' flag on CH-1. That sighting is in
    another room, so CH-1, confirmed in its own room, stays ✓ while the ghost in 302 is still shown."""
    img = photo(app, "IMG-CH1", CHILLER, nameplate("L2", "CS-AC1500"))
    check(zone="307", x=50.3, y=33.2, photos=[(img, "ch1.jpg", None)], client_check_id="job-307")
    check(zone="302", photos=[(img, "ch.jpg", None)], client_check_id="job-302")
    st = S.install_status("alpha-l3")["result"]
    assert [(e["tag"], e["status"]) for e in st["elements"]] == [("CH-1", "installed")]
    assert [g["label"] for g in st["ghosts"]] == ["CH-1/CH-2"]


def test_short_pan_video_becomes_three_frames(app, tmp_path):
    """A pan is cut into three stills with the bundled ffmpeg and each is read like a photo (here nothing is legible)."""
    import subprocess
    from pathlib import Path

    from amber_site.pipeline import _ffmpeg
    still = Path(__file__).resolve().parents[1] / "projects" / "alpha-l3" / "photos" / "np-ch1-correct.jpg"
    clip = tmp_path / "pan.mp4"
    subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-loop", "1", "-i", str(still), "-t", "2", "-r", "5",
                    "-vf", "scale=320:-2", "-pix_fmt", "yuv420p", str(clip)], check=True, capture_output=True, timeout=60)
    frames = S.video_frames(clip.read_bytes(), "pan.mp4")
    assert len(frames) == 3 and all(f[:2] == b"\xff\xd8" for f in frames)  # three JPEG stills
    r = check(zone="307", photos=[(clip.read_bytes(), "pan.mp4", "video/mp4")], client_check_id="job-pan")
    assert [f["status"] for f in r["result"]["findings"]] == ["unreadable"] * 3 and r["needs_human"]


def test_a_broken_video_is_refused_not_crashed(app):
    with pytest.raises(S.ServiceError, match="Couldn't read that video") as e:
        check(zone="307", photos=[(b"not a video at all", "pan.mp4", "video/mp4")])
    assert e.value.status == 422
