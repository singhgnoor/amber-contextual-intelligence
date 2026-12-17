"""Site Foresight end to end on the demo site, offline (fixture provider): the CLI, the saved reports, the door brief
and the API. The four rooms of the demo story must come out as designed:
- 204: HOLD, conduit late, expediting is cheaper than doing nothing, with a decide-by date and a consequence chain;
- 203: HOLD on the gate (conduit not verified yet) but waiting is right, with a later decide-by date;
- 302: UNVERIFIED with coverage shown, never CLEAR;
- 101: CLEAR."""

import json

import pytest
from fastapi.testclient import TestClient

from amber_site.foresight.cli import main


@pytest.fixture()
def ran(app, capsys, monkeypatch):
    monkeypatch.delenv("AMBER_FORESIGHT_PROVIDER", raising=False)
    main(["run", "--rollouts", "200"])
    out = capsys.readouterr().out
    folder = app.settings.var_dir / "foresight" / "foresight-demo-block"
    return out, json.loads((folder / "report.json").read_text(encoding="utf-8")), folder


def test_run_gives_the_demo_story(ran):
    out, rep, folder = ran
    rooms = rep["rooms"]
    assert {r: rooms[r]["status"] for r in ("101", "203", "204", "302")} == {
        "101": "CLEAR", "203": "HOLD", "204": "HOLD", "302": "UNVERIFIED"}
    r204 = rooms["204"]
    assert r204["key_line"].startswith("HOLD — do not screed Room 204 until electrical conduit rough-in is verified.")
    f = next(f for f in r204["forecasts"] if f["task"] == "T-204-SCR")
    opts = {o["option"]: o for o in f["options"]}
    assert opts["expedite_material"]["expected_cost"] < opts["do_nothing"]["expected_cost"]
    assert f["recommendation"]["option"] == "expedite_material" and "Decide by" in f["recommendation"]["text"]
    assert "covers unfinished" in f["consequence_chain"]["text"] and "₹" in f["consequence_chain"]["text"]
    f203 = next(f for f in rooms["203"]["forecasts"] if f["task"] == "T-203-SCR")
    assert f203["recommendation"]["option"] == "do_nothing" and "Re-check by" in f203["recommendation"]["text"]
    assert f203["recommendation"]["decide_by"] > f["recommendation"]["decide_by"]
    assert rooms["302"]["coverage"]["text"] == "Dependencies known for 1 of 3 tasks in this room."
    assert rooms["101"]["coverage"]["complete"]
    for rep_ in rooms.values():  # do_nothing is in every option table
        for f_ in rep_["forecasts"]:
            if f_.get("forecast") == "ok":
                assert f_["options"][0]["option"] == "do_nothing"
    rejected = rep["extraction"]["rejected"]
    assert any("quote does not appear" in r["reason"] for r in rejected)
    assert "impossible" not in json.dumps(rep).lower()
    assert (folder / "rooms" / "204.html").is_file() and (folder / "rooms" / "204.md").is_file()
    assert "204   HOLD" in out and "302   UNVERIFIED" in out


def test_explain_prints_the_options_table(ran, capsys):
    main(["explain", "--room", "204"])
    text = capsys.readouterr().out
    assert "| Do nothing (ignore the risk; the covering crew starts as programmed) |" in text and "Expedite the late material" in text
    assert "If nothing is done, most likely:" in text and "placeholder rates" in text


def test_door_brief_and_api(ran, app):
    from amber_site.api import app as api
    c = TestClient(api)  # no lifespan: the MCP session manager may run once per process (test_api starts it)
    j = c.get("/api/foresight/rooms/204").json()
    assert j["status"] == "HOLD" and j["forecasts"] and j["forecast_made_at"]
    page = c.get("/room/204")
    assert page.status_code == 200 and "HOLD — do not screed Room 204" in page.text and "SITE FORESIGHT" in page.text
    assert "UNVERIFIED" in c.get("/foresight/room/302").text
    assert c.get("/api/foresight/rooms/999").status_code == 404
    amber = c.get("/room/QR-L3-304", params={"project": "alpha-l3"})  # Amber's own room brief is unchanged
    assert amber.status_code == 200 and "SITE FORESIGHT" not in amber.text
    # Amber's data halls 301 and 302 share room numbers with the stand-alone demo site: never mixed up
    for qr in ("QR-L3-301", "QR-L3-302"):
        r = c.get(f"/room/{qr}", params={"project": "alpha-l3"})
        assert r.status_code == 200 and "SITE FORESIGHT" not in r.text
    assert c.get("/room/204", params={"project": "nope"}).status_code == 404  # an unknown project is not a Foresight room


def test_confirm_then_verify_closes_the_loop(ran, capsys):
    with pytest.raises(SystemExit) as e:
        main(["confirm-link", "covers(T-204-SCR,T-302-DAT)"])
    assert e.value.code == 2
    main(["confirm-link", "covers(T-302-RAF,T-302-DAT)", "--role", "SITE_ENGINEER"])
    main(["run", "--rollouts", "100"])
    out = capsys.readouterr().out
    assert "302   HOLD" in out  # now we know what is under the raised floor, and it isn't verified
    main(["verify-task", "T-302-DAT", "--role", "SITE_ENGINEER"])
    main(["run", "--rollouts", "100"])
    out = capsys.readouterr().out
    assert "302   CLEAR" in out


def test_verifying_lifts_only_what_it_should(ran, capsys):
    main(["verify-task", "T-204-CON", "--role", "SITE_ENGINEER"])
    main(["run", "--rollouts", "100"])
    out = capsys.readouterr().out
    # the screed is now free to go, but the tiling still waits for the screed to be verified
    assert "204   HOLD" in out and "do not tile Room 204 until floor screed is verified" in out


def test_verifying_the_screed_too_leaves_the_tiling_on_its_cure_wait(ran, capsys):
    """The next step after the demo: verify the conduit, then the screed. The tiling waits for the cure, and run,
    explain, the door brief and the API all say so (the key line used to crash here)."""
    from amber_site.api import app as api
    main(["verify-task", "T-204-CON", "--role", "SITE_ENGINEER"])
    main(["verify-task", "T-204-SCR", "--role", "SITE_ENGINEER"])
    main(["run", "--rollouts", "100"])
    out = capsys.readouterr().out
    assert "204   HOLD" in out and "HOLD — not yet. Floor tiling Room 204" in out and "screed curing" in out
    main(["explain", "--room", "204"])
    assert "ready from" in capsys.readouterr().out
    c = TestClient(api)
    page = c.get("/room/204").text
    assert "HOLD — not yet" in page and "could not read" not in page
    j = c.get("/api/foresight/rooms/204").json()
    assert j["status"] == "HOLD" and j["key_line"].startswith("HOLD — not yet")


def test_room_not_found_page_escapes_the_name(app):
    """N3: the room name in the link was put into the page as HTML (reflected XSS on the dashboard's origin)."""
    from amber_site.api import app as api
    r = TestClient(api).get("/room/zz%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E")
    assert r.status_code == 404 and "<img" not in r.text and "&lt;img src=x onerror=alert(1)&gt;" in r.text


def test_bad_site_folder_exits_cleanly(app, tmp_path):
    with pytest.raises(SystemExit) as e:
        main(["run", "--site", str(tmp_path)])
    assert e.value.code == 2
