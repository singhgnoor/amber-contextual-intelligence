"""The capture feed the dashboard polls, and the upload path the Eyes of Amber phone app uses."""

from pathlib import Path

from fastapi.testclient import TestClient

# a real photo: the upload route refuses a file that isn't one (photo quality gate, test_photo_quality.py)
PHOTO = (Path(__file__).resolve().parents[1] / "projects" / "alpha-l3" / "photos" / "np-db3c-correct.jpg").read_bytes()


def _client():
    from amber_site.api import app as api
    return TestClient(api)  # no lifespan: the MCP session manager may start only once per process (test_api does)


def test_phone_upload_shows_in_feed(app):
    c = _client()
    assert c.get("/api/projects/alpha-l3/captures").json()["result"] == {"captures": [], "total": 0}

    # what the app sends: a text note with the worker's name and room, then the same item again (a retry)
    form = {"kind": "text", "text": "Shift that thing a bit to the left.", "zone_code": "301",
            "client_capture_id": "eoa-test-1", "device_id": "Eyes of Amber · Ravi", "title": "Ravi"}
    first = c.post("/api/projects/alpha-l3/captures", data=form)
    assert first.status_code == 200
    again = c.post("/api/projects/alpha-l3/captures", data=form).json()
    assert again["result"]["duplicate"] is True

    photo = c.post("/api/projects/alpha-l3/captures",
                   data={"kind": "photo", "client_capture_id": "eoa-test-2", "device_id": "Eyes of Amber · Ravi"},
                   files={"file": ("photo.jpg", PHOTO, "image/jpeg")})
    assert photo.status_code == 200

    feed = c.get("/api/projects/alpha-l3/captures", params={"limit": 10}).json()
    assert feed["result"]["total"] == 2  # the retry did not add a row
    newest, older = feed["result"]["captures"]
    assert newest["kind"] == "photo" and newest["has_media"] is True
    assert older["kind"] == "text" and older["has_media"] is False
    assert older["device_id"] == "Eyes of Amber · Ravi" and older["zone_code"] == "301"
    assert older["text"] == "Shift that thing a bit to the left."
    assert {"decisions", "observations", "flags", "transcript", "status"} <= set(older)
    assert "media_path" not in older  # server paths stay on the server
    assert c.get(f"/api/captures/{newest['id']}/media").status_code == 200
    # the dashboard asks with HEAD before it plays a recording; a 405 there made every memo look missing
    assert c.head(f"/api/captures/{newest['id']}/media").status_code == 200
    assert c.head(f"/api/captures/{older['id']}/media").status_code == 404  # a typed note has no file

    assert c.get("/api/projects/nope/captures").status_code == 404


def test_public_url_and_apk_download(app, tmp_path):
    from dataclasses import replace
    c = _client()
    app.settings = replace(app.settings, public_url="", apk_path=tmp_path / "missing.apk")
    h = c.get("/api/health").json()
    assert h["public_url"] is None and h["apk_available"] is False
    assert c.get("/app.apk").status_code == 404

    apk = tmp_path / "eyes-of-amber.apk"
    apk.write_bytes(b"PK\x03\x04fake")
    app.settings = replace(app.settings, public_url="https://abc.trycloudflare.com", apk_path=apk)
    h = c.get("/api/health").json()
    assert h["public_url"] == "https://abc.trycloudflare.com" and h["apk_available"] is True
    r = c.get("/app.apk")
    assert r.status_code == 200 and r.content == b"PK\x03\x04fake"
    assert r.headers["content-type"] == "application/vnd.android.package-archive"
