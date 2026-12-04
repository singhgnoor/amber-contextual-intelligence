"""The sample project runs on its own calendar (demo_today in project.yaml, panel review B10). Before this, anything
captured live was stamped with the real date (Dec 2026) and sorted before the scripted story (Jan-Feb 2027): the room
brief kept saying "Latest change (2027-01-26)" after a live install check."""

from __future__ import annotations

from amber_site import services as S
from amber_site.db import one
from tests.test_installs import CHILLER, check, nameplate, photo

DEMO_DAY = "2027-02-03"


def test_live_input_takes_the_project_date_and_keeps_the_device_clock(app):
    r = S.ingest_capture(project_id="alpha-l3", kind="text", text="Checked the chillers, all fine.", zone_code="307",
                         captured_at="2026-12-17T11:00:00+05:30", uploaded_via="api", client_capture_id="clock-1")
    cap = r["result"]["capture"]
    assert cap["captured_at"].startswith(DEMO_DAY)
    assert cap["meta"]["device_captured_at"] == "2026-12-17T11:00:00+05:30"


def test_scripted_input_keeps_its_own_time(app):
    S.seed_demo_captures("alpha-l3")
    first = one(app.conn, "SELECT captured_at FROM captures ORDER BY id LIMIT 1")["captured_at"]
    assert first.startswith("2026-12-02")  # seed walk 01, as scripted


def test_room_brief_shows_a_live_install_check_as_the_latest_and_says_the_date(app):
    S.seed_demo_captures("alpha-l3")
    img = photo(app, "IMG-CH1", CHILLER, nameplate("L2", "CS-AC1500"))
    check(zone="307", x=50.3, y=33.2, photos=[(img, "ch1.jpg", "image/jpeg")], client_check_id="clock-ch1")
    lines = S.room_brief("alpha-l3", zone="307")["result"]["summary"]
    assert any(line.startswith("Seen installed: CH-1") and DEMO_DAY in line for line in lines)
    assert any(f"today on it is {DEMO_DAY}" in line for line in lines)
    latest = next(line for line in lines if line.startswith("Latest change"))
    assert DEMO_DAY in latest
