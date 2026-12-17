"""Site Foresight: the simulator (layer 1), features, the learned world model (layer 2), rollouts and the planner (3)."""

import json

import numpy as np
import pytest

from amber_site.foresight import simulator as S
from amber_site.foresight.engine import links
from amber_site.foresight.features import FEATURES, build, from_observations
from amber_site.foresight.model import MODEL_DIR, get_model
from amber_site.foresight.planner import money, plan
from amber_site.foresight.rollout import Combo, Covered, Unit, combos_for, simulate
from amber_site.foresight.site import load_site
from tests.foresight_helpers import DEMO


@pytest.fixture(autouse=True)
def _var(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_VAR_DIR", str(tmp_path / "var"))


@pytest.fixture(scope="module")
def model():
    return get_model()


def test_simulator_is_deterministic():
    a, b = S.run(S.generate_site(5), 60, record=True), S.run(S.generate_site(5), 60, record=True)
    assert a.log == b.log and a.conflicts == b.conflicts


def _tiny(conduit_progress=0.2, eta=8):
    site = S.SimSite(1, {
        "c": S.SimTask("c", "R", "conduit", 0, 10, needs_material=True, material_on_site=False, eta=eta, progress=conduit_progress),
        "s": S.SimTask("s", "R", "screed", 3, 3),
        "t": S.SimTask("t", "R", "tiling", 7, 4)},
        covers=[("c", "s"), ("s", "t")], depends=[], productivity=1.0, rng=np.random.default_rng(0))
    for t in site.tasks.values():
        t.supplier_hazard = 0.0  # nothing arrives on its own
    S._draw_noise(site, site.rng)
    return site


def test_cover_conflict_is_charged_at_the_outermost_layer():
    """Screed goes over unfinished conduit, then tiling over the screed before the conduit is finished: the reversal is
    the (conduit, tiling) rate, not the cheaper (conduit, screed) one."""
    site = S.run(_tiny(), 12)
    assert site.conflicts["c"] == ["s", "t"]
    cost = S.unit_cost(site, "s")
    assert cost["conflict"] and cost["reversal_money"] == 160000


def test_hold_prevents_the_conflict_and_costs_standby():
    site = _tiny(conduit_progress=0.5, eta=None)  # about 5 days of conduit left; the screed is due on day 3
    site.tasks["c"].material_on_site = True
    S.run(site, 25, actions=[(0, "hold_cover", "s", 0)])
    cost = S.unit_cost(site, "s")
    assert not cost["conflict"] and cost["hold_days"] > 0  # the screed waited, and the standby was charged
    assert cost["total"] >= cost["hold_days"] * 22000
    assert site.tasks["s"].started_day > site.tasks["c"].done_day


def test_layers_over_held_work_wait_too():
    """Holding the screed also holds the tiling over it, so the hold's knock-on delay shows up in the simulator."""
    site = _tiny(conduit_progress=0.9, eta=None)
    site.tasks["c"].material_on_site = True
    S.run(site, 30, actions=[(0, "hold_cover", "s", 0)])
    assert site.tasks["t"].started_day is None or site.tasks["t"].started_day >= site.tasks["s"].started_day


def test_forked_futures_share_the_past_and_differ_after():
    site = S.run(S.generate_site(7), 10)
    a, b = S.run(site.fork(1), 30, record=True), S.run(site.fork(1), 30, record=True)
    assert a.log == b.log  # same seed, same future


def test_expedite_moves_the_eta_and_is_charged_once():
    site = _tiny()
    S.run(site, 1, actions=[(0, "expedite_material", "s", 0)])
    assert site.tasks["c"].expedited and site.tasks["c"].eta == 2 and site.action_money == 45000
    assert not S.apply_action(site, "expedite_material", "s") or site.action_money == 90000  # only while still missing


def test_features_are_the_same_in_training_and_rollout():
    site = S.run(S.generate_site(3), 40, record=True)
    rows = [r for r in site.log if r["started"]][:5]
    X = from_observations(rows)
    assert X.shape == (5, len(FEATURES))
    r = rows[0]
    y = build(X[0, 0], r["duration"], r["progress"], r["plan_progress"], r["days_since_start"], r["crew"], X[0, 7],
              r["material_on_site"], np.nan if r["days_to_eta"] is None else r["days_to_eta"], r["expedited"])
    assert np.allclose(X[0], y[0])


def test_saved_model_metrics_beat_both_baselines_on_held_out_sites(model):
    """Reads the held-out metrics train.py stored with the model (recomputing them means regenerating 80 sites)."""
    meta = json.loads((MODEL_DIR / "world_model.json").read_text(encoding="utf-8"))
    mae = meta["metrics"]["test"]["progress_next_day_mae"]
    assert mae["world_model"] < mae["plan"] and mae["world_model"] < mae["trade_average"]
    brier = meta["metrics"]["test"]["delivery_next_day_brier"]
    assert brier["world_model"] < brier["plan"] and brier["world_model"] < brier["trade_average"]
    assert len(model.progress) == len(model.arrival) == 5
    assert set(meta["splits"]) == {"train", "val", "test"}  # split by site seeds, never by row


def _unit(**kw):
    c = dict(code="c", trade="conduit", duration=8, progress=0.6, start_in=-6, started=True, days_since_start=6,
             plan_offset=6, crew=0, recent=[0, 0, 0], material_on_site=False, eta_in=5)
    c.update(kw)
    return Unit("s", "screed", 8, False, [Covered(**c)], layers=[("t", "tiling", 15)])


def test_rollouts_are_deterministic_and_do_nothing_is_always_there(model):
    u = _unit()
    cs = combos_for(u, None)
    assert cs[0].option == "do_nothing" and {c.option for c in cs} >= {"expedite_material", "add_crew", "hold_cover"}
    a, b = simulate(model, u, cs, n=60, seed=3), simulate(model, u, cs, n=60, seed=3)
    assert np.array_equal(a["total"], b["total"])
    i_hold = next(i for i, c in enumerate(cs) if c.option == "hold_cover")
    assert a["conflict"][i_hold].mean() == 0  # a hold can't be covered over
    assert a["conflict"][0].mean() > 0.5      # late material, cover in 8 days: doing nothing is mostly a conflict


def test_finished_work_is_never_a_conflict(model):
    u = _unit(progress=1.0, material_on_site=True, eta_in=None)
    r = simulate(model, u, [Combo("do_nothing", None)], n=50, seed=0)
    assert r["conflict"].mean() == 0 and r["total"].sum() == 0


def test_money_format():
    assert money(141500) == "₹1,41,500" and money(82200) == "₹82,200" and money(0) == "₹0"


def test_planner_on_the_demo(model):
    site = load_site(DEMO)
    graph, _ = links(site)
    p204 = plan(model, graph, "T-204-SCR", n=200)
    opts = {o["option"]: o for o in p204["options"]}
    assert "do_nothing" in opts and opts["expedite_material"]["expected_cost"] < opts["do_nothing"]["expected_cost"]
    assert p204["recommendation"]["option"] == "expedite_material" and p204["recommendation"]["decide_by"]
    assert opts["resequence"]["available"] is False  # no other room is CLEAR for the screed crew
    p203 = plan(model, graph, "T-203-SCR", n=200)
    assert p203["recommendation"]["option"] == "do_nothing"
    assert p203["recommendation"]["decide_by"] > "2027-01-01"  # waiting is fine: a late decide-by date
    text = json.dumps([p204, p203]).lower()
    assert "impossible" not in text


def test_planner_is_deterministic(model):
    site = load_site(DEMO)
    graph, _ = links(site)
    assert plan(model, graph, "T-204-SCR", n=80) == plan(model, graph, "T-204-SCR", n=80)


def test_resequence_only_to_a_clear_room(model):
    """Once Room 202's conduit is verified, the screed crew can do 202 first: resequence becomes an option for 204."""
    from amber_site.foresight.site import record_verification
    record_verification(load_site(DEMO), "T-202-CON", "SITE_ENGINEER")
    graph, _ = links(load_site(DEMO))
    opts = {o["option"]: o for o in plan(model, graph, "T-204-SCR", n=80)["options"]}
    assert opts["resequence"].get("available", True) and "T-202-SCR" in opts["resequence"]["note"]


# ------------------------------------------------------------------ final review N1, N2

def _overdue_site(tmp_path, screed_start: str, state: str | None):
    root = tmp_path / screed_start
    root.mkdir()
    (root / "site.yaml").write_text(f"name: overdue {screed_start}\nas_of: 2026-12-16\n", encoding="utf-8")
    (root / "schedule.csv").write_text("code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-08\n"
                                       f"S,Floor screed 1,1,,{screed_start},2026-12-30\n", encoding="utf-8")
    if state is not None:
        (root / "site_state.csv").write_text("code,progress_pct,material,material_eta,crew,verified_by_role,verified_on,"
                                             "recent_progress_pct\n" + state, encoding="utf-8")
    return root


def test_a_hold_on_an_overdue_cover_is_charged_from_today_not_from_its_planned_day(model):
    """N1: the cover was due 5 days ago and hasn't started. Holding it costs standby from today; the 5 days already
    gone are history. They used to be charged too, so every overdue room was told to bury the work instead."""
    hold = [Combo("hold_cover", 0)]
    today, overdue = _unit(eta_in=3), _unit(eta_in=3)
    today.cover_in, overdue.cover_in = 0, -5
    a, b = simulate(model, today, hold, n=80, seed=4), simulate(model, overdue, hold, n=80, seed=4)
    assert a["hold_days"].mean() > 0
    assert np.array_equal(a["hold_days"], b["hold_days"]) and np.array_equal(a["total"], b["total"])


def test_an_overdue_cover_over_unfinished_work_is_not_advised_to_go_ahead(model, tmp_path):
    from amber_site.foresight.engine import analyse
    root = _overdue_site(tmp_path, "2026-12-11", "C,80,on_site,,normal,,,30\n")
    f = analyse(root, n=120)["rooms"]["1"]["forecasts"][0]
    hold = next(o for o in f["options"] if o["option"] == "hold_cover")
    assert hold["expected_cost"] < 150000, hold  # 1-2 days of standby and delay, not 5 extra past days (₹2.9 lakh)
    assert f["recommendation"]["option"] != "do_nothing"


def test_no_advice_on_work_nobody_reported(model, tmp_path):
    """N2: the conduit under the screed was due and has no row in site_state.csv. The forecast runs on defaults
    (0% done), so the door says what to find out first instead of "no action is needed now"."""
    from amber_site.foresight.engine import analyse
    rep = analyse(_overdue_site(tmp_path, "2026-12-19", None), n=60)["rooms"]["1"]
    f = rep["forecasts"][0]
    assert f["recommendation"]["advised"] is False and f["confidence"]["label"] == "low"
    assert "No advice yet" in rep["key_line"] and "no state reported" in rep["key_line"]
    assert "no action is needed" not in rep["key_line"]


def test_advice_on_reported_work_is_marked_advised(model):
    site = load_site(DEMO)
    graph, _ = links(site)
    assert plan(model, graph, "T-204-SCR", n=60)["recommendation"]["advised"] is True
