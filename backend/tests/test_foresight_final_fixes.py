"""Regression tests for the fixes from the final review walkthrough (DECISIONS D27). Each test fails on the code before
the fix."""

from __future__ import annotations

from pathlib import Path

import pytest

from amber_site.foresight import simulator as S
from amber_site.foresight.gate import gate_room
from amber_site.foresight.graph import build_graph
from amber_site.foresight.model import get_model
from amber_site.foresight.planner import plan
from amber_site.foresight.report import foresight_card
from amber_site.foresight.site import load_site, record_link_confirmation

H = "code,name,zone,tags,start,finish,predecessors\n"
SH = "code,progress_pct,material,material_eta,crew,verified_by_role,verified_on,recent_progress_pct\n"


@pytest.fixture(autouse=True)
def _var(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_VAR_DIR", str(tmp_path / "var"))
    monkeypatch.delenv("AMBER_FORESIGHT_PROVIDER", raising=False)


@pytest.fixture(scope="module")
def model():
    return get_model()


def _site(tmp_path: Path, schedule: str, state: str = "") -> Path:
    d = tmp_path / "site"
    d.mkdir()
    (d / "site.yaml").write_text("name: final fixes\nas_of: 2026-12-16\n", encoding="utf-8")
    (d / "schedule.csv").write_text(H + schedule, encoding="utf-8")
    if state:
        (d / "site_state.csv").write_text(SH + state, encoding="utf-8")
    return d


def test_seed_reset_keeps_site_foresight_state(tmp_path):
    """`seed --reset` after `site-foresight run` (the demo script's order) must not wipe the saved forecast."""
    from amber_site.cli import reset_var
    var = tmp_path / "var"
    (var / "foresight" / "demo").mkdir(parents=True)
    (var / "foresight" / "demo" / "report.json").write_text("{}", encoding="utf-8")
    (var / "media").mkdir()
    (var / "media" / "a.jpg").write_bytes(b"x")
    (var / "app.db").write_bytes(b"x")
    reset_var(var)
    assert (var / "foresight" / "demo" / "report.json").is_file()
    assert not (var / "media").exists() and not (var / "app.db").exists()
    reset_var(tmp_path / "missing")  # no var dir yet: nothing to do, no error


def test_door_says_when_no_forecast_is_saved(tmp_path):
    from amber_site.foresight.engine import live_room
    from tests.foresight_helpers import demo_copy
    rep = live_room(demo_copy(tmp_path), "204")  # no `site-foresight run` in this var dir
    assert rep["status"] == "HOLD" and rep["forecasts"] == [] and rep["forecast_made_at"] is None
    assert "No forecast saved yet" in foresight_card(rep, None)


def test_confirming_one_of_two_suggestions_for_the_same_pair_counts(tmp_path):
    """The model proposed both depends_on(A,B) and covers(B,A); a person confirms covers. The edge must be confirmed
    (it stayed `suggested`, so the room was UNVERIFIED for good)."""
    d = _site(tmp_path, "A,Data cabling R9,R9,,2026-12-01,2026-12-05,\nB,Raised floor R9,R9,,2026-12-20,2026-12-22,\n",
              "A,40,on_site,,normal,,,10\n")
    sug = [{"kind": "depends_on", "first": "A", "then": "B", "quote": "q", "source_doc": "x"},
           {"kind": "covers", "first": "A", "then": "B", "quote": "q2", "source_doc": "x"}]
    record_link_confirmation(load_site(d), "covers(B,A)", "SITE_ENGINEER")
    g = build_graph(load_site(d), sug)
    e = g.find("covers(B,A)")
    assert e is not None and e.status == "confirmed" and e.provenance == "human_confirmed"
    assert not g.suggested()
    room = gate_room(g, "R9")
    assert room["status"] == "HOLD" and room["gates"][0]["unverified_under"] == ["A"]  # now known to be buried


def test_an_action_on_one_task_never_changes_another_rooms_luck():
    """Common random numbers in the ground truth: expediting one room's material must leave every other room's future
    exactly as it was (a shadowed day index broke this)."""
    checked = 0
    for seed in range(30000, 30030):
        base = S.run(S.generate_site(seed), 5)
        targets = [c for a, c in base.covers if not base.tasks[a].material_on_site and not base.tasks[a].done]
        if not targets:
            continue
        cov = targets[0]
        a, b = base.fork(1), base.fork(1)
        assert S.apply_action(b, "expedite_material", cov)
        S.run(a, 25)
        S.run(b, 25)
        room = base.tasks[cov].room
        for code, t in a.tasks.items():
            if t.room != room:
                assert t.progress == b.tasks[code].progress and t.done_day == b.tasks[code].done_day, code
        checked += 1
    assert checked >= 5


def test_likely_conflict_is_never_called_no_action_needed(tmp_path, model):
    """Material not ordered, screed in 6 days: doing nothing may be the cheapest single option, but a near-certain
    conflict must be said as such, never "no action is needed"."""
    d = _site(tmp_path, "C,Conduit R1,R1,,2026-12-10,2026-12-18,\nS,Floor screed R1,R1,,2026-12-22,2026-12-24,\n",
              "C,40,not_ordered,,normal,,,0\n")
    f = plan(model, build_graph(load_site(d)), "S", n=60)
    assert f["forecast"] == "ok" and f["p_conflict"] >= 0.5
    text = f["recommendation"]["text"]
    assert "no action is needed" not in text
    if f["recommendation"]["option"] == "do_nothing":
        assert "Likely to be covered unfinished" in text and "the HOLD stays" in text


def test_a_trade_the_model_was_not_trained_on_gives_no_forecast_not_a_crash(tmp_path, model):
    d = _site(tmp_path, "E,Wiring devices R1,R1,,2026-12-10,2026-12-18,\nP,Wall plaster R1,R1,,2026-12-22,2026-12-24,\n",
              "E,40,on_site,,normal,,,10\n")
    site = load_site(d)
    record_link_confirmation(site, "covers(P,E)", "SITE_ENGINEER")
    g = build_graph(load_site(d), [{"kind": "covers", "first": "E", "then": "P", "quote": "q", "source_doc": "x"}])
    assert g.find("covers(P,E)").status == "confirmed"
    f = plan(model, g, "P", n=20)
    assert f["forecast"] == "unavailable" and "not trained on electrical second fix" in f["summary"]
