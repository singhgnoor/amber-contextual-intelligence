"""How we prove it works (docs/site-foresight/EVALUATION.md). Every number in that file comes from this script.

All evaluation is on HELD-OUT synthetic sites (the test seeds in train.py), which the model never saw:
1. accuracy: next-day progress and delivery (from training), and finish date, against both baselines;
2. rollout drift: how the progress error grows with the horizon (1, 3, 7, 14 days);
3. calibration: predicted chance of a cover conflict if nothing is done vs how often it really happened;
4. lead time: on futures that end in a conflict, how many days before it Site Foresight first flagged the risk;
5. counterfactual value: the simulator is ground truth, so we can apply the planner's recommendation in it and compare
   the realised cost with doing nothing, holding every cover, and always acting immediately, on the same futures.

The truth always comes from the simulator with its hidden state (site productivity, supplier reliability, disruption)
and fresh random draws; the forecast only sees the observable state. Fixed seeds: same code, same numbers.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import simulator as S
from .model import WorldModel, get_model
from .planner import choose, rows_from
from .rollout import Combo, Covered, Unit, combos_for, simulate
from .train import SPLITS

AT_RISK = 0.5            # "flag" threshold for lead time: P(conflict if nothing is done) >= 50%
TRUTH_FUTURES = 5        # true futures per episode for the counterfactual (same seeds for every policy)


def covered_from_sim(site: S.SimSite, t: S.SimTask) -> Covered:
    """The observable state of a simulated task (what a site log would hold), in the planner's format."""
    day = site.day
    return Covered(code=t.code, trade=t.trade, duration=t.duration, progress=t.progress, start_in=t.start - day,
                   started=t.started_day is not None, days_since_start=(day - t.started_day) if t.started_day is not None else 0,
                   plan_offset=day - t.start, crew=t.crew, recent=list(t.history[-3:]), material_on_site=t.material_on_site,
                   eta_in=None if t.eta is None else t.eta - day, expedited=t.expedited)


def unit_from_sim(site: S.SimSite, covering: str) -> Unit | None:
    k = site.tasks[covering]
    under = [site.tasks[a] for a in site.covered_under(covering) if not site.tasks[a].done]
    if not under or k.started_day is not None:
        return None
    layers = [(c, site.tasks[c].trade, site.tasks[c].start - site.day) for c in S.layers_above(site, covering)[1:]]
    return Unit(covering, k.trade, k.start + site.start_shift.get(covering, 0) - site.day, False,
                [covered_from_sim(site, t) for t in under], sorted(layers, key=lambda l: l[2]))


def _sites(n: int | None = None) -> list[int]:
    first, count = SPLITS["test"]
    return list(range(first, first + (n or count)))


# ------------------------------------------------------------------ 1 + 2: accuracy and drift

def drift_and_finish(model: WorldModel, seeds: list[int], horizons=(1, 3, 7, 14), n: int = 100,
                     per_site: int = 8) -> dict[str, Any]:
    """From a snapshot of each working task, roll its progress forward h days (model: mean of n futures) and compare with
    what really happened; also the predicted finish day. Baselines: the plan, and the trade-average rate."""
    err = {h: {"world_model": [], "plan": [], "trade_average": []} for h in horizons}
    open_err = {h: {"world_model": [], "plan": [], "trade_average": []} for h in horizons}  # truth still unfinished
    fin = {"world_model": [], "plan": [], "trade_average": []}
    rng = np.random.default_rng(11)
    for seed in seeds:
        end = max(t.start + t.duration for t in S.generate_site(seed).tasks.values()) + 40
        truth = S.run(S.generate_site(seed), end, record=True)
        by = {(r["code"], r["day"]): r for r in truth.log}
        cands = [c for c, t in truth.tasks.items() if t.done_day is not None and
                 any(r["code"] == c and r["started"] and r["material_on_site"] and r["progress"] < 0.4 for r in truth.log)]
        for code in sorted(rng.choice(cands, size=min(per_site, len(cands)), replace=False)) if cands else []:
            t = truth.tasks[code]
            days = [r["day"] for r in truth.log if r["code"] == code and r["started"] and r["material_on_site"] and r["progress"] < 0.4]
            t0 = int(rng.choice(days))
            snap = S.run(S.generate_site(seed), t0)  # same seed, same history up to t0
            c = covered_from_sim(snap, snap.tasks[code])
            unit = Unit("none", "screed", 10**6, False, [c])
            H = max(horizons) + 1
            res = simulate(model, unit, [Combo("do_nothing", None)], n=n, seed=seed, horizon=max(H, 90), trace=True)
            avg = model.trade_avg[t.trade]
            rem = 1.0 - c.progress
            done = res["done_day"][0, :, 0]
            fin["world_model"].append(abs(t0 + float(np.median(done)) - t.done_day))
            fin["plan"].append(abs(t0 + rem * t.duration - 1 - t.done_day))
            fin["trade_average"].append(abs(t0 + rem * t.duration / max(avg, 1e-3) - 1 - t.done_day))
            for h in horizons:
                r = by.get((code, t0 + h))
                actual = r["progress"] if r else 1.0  # no row: finished (done tasks are not logged)
                pred = float(res["trace"][h - 1, 0, :, 0].mean())  # end of day t0+h-1 = state seen on day t0+h
                e = {"world_model": abs(pred - actual), "plan": abs(min(1.0, c.progress + h / t.duration) - actual),
                     "trade_average": abs(min(1.0, c.progress + h * avg / t.duration) - actual)}
                for k, v in e.items():
                    err[h][k].append(v)
                    if r is not None:
                        open_err[h][k].append(v)
    return {"progress_mae_by_horizon": {str(h): {k: round(float(np.mean(v)), 4) for k, v in e.items()} for h, e in err.items()},
            "progress_mae_by_horizon_unfinished_only": {
                str(h): {k: (round(float(np.mean(v)), 4) if v else None) for k, v in e.items()} | {"tasks": len(e["plan"])}
                for h, e in open_err.items()},
            "snapshot": "a random day while the task is working with its material and under 40% done",
            "finish_day_mae": {k: round(float(np.mean(v)), 3) for k, v in fin.items()},
            "tasks": len(fin["plan"])}


# ------------------------------------------------------------------ episodes for 3, 4, 5

def episodes(seeds: list[int], leads=(2, 5, 9)) -> list[tuple[int, str, int]]:
    """(site seed, covering task, snapshot day) for every covering task with unfinished work under it at the snapshot."""
    out = []
    for seed in seeds:
        site = S.generate_site(seed)
        for covering in sorted({b for _, b in site.covers}):
            for lead in leads:
                t0 = site.tasks[covering].start - lead
                if t0 < 1:
                    continue
                snap = S.run(S.generate_site(seed), t0)
                if unit_from_sim(snap, covering) is not None:
                    out.append((seed, covering, t0))
    return out


def _truth(seed: int, t0: int, covering: str, actions: list[tuple[int, str, str, int]], future: int) -> dict[str, Any]:
    """One true future: the same site and history up to t0, then fresh randomness, the given actions, run to the end."""
    site = S.run(S.generate_site(seed), t0).fork(seed * 1000 + future)
    k = site.tasks[covering]
    end = max(t.start + t.duration for t in site.tasks.values()) + 40
    S.run(site, end - t0, actions=actions)
    add_day = next((a[0] for a in actions if a[1] == "add_crew"), None)
    return S.unit_cost(site, covering, add_day) | {"cover_day": k.started_day}


def calibration(model: WorldModel, eps: list[tuple[int, str, int]], n: int = 200) -> dict[str, Any]:
    pred, real, plan_says = [], [], []
    for seed, covering, t0 in eps:
        unit = unit_from_sim(S.run(S.generate_site(seed), t0), covering)
        res = simulate(model, unit, [Combo("do_nothing", None)], n=n, seed=seed + t0)
        pred.append(float(res["conflict"][0].mean()))
        real.append(float(_truth(seed, t0, covering, [], 0)["conflict"]))
        # what the programme says: conflict iff the remaining work at the planned rate (after the ETA) ends after the cover
        late = max((0 if c.material_on_site else max(0, (c.eta_in or 0)) + 1) + (1 - c.progress) * c.duration
                   + max(0, c.start_in) for c in unit.under)
        plan_says.append(float(late > unit.cover_in))
    pred_a, real_a, plan_a = np.array(pred), np.array(real), np.array(plan_says)
    bins = []
    edges = [0, 0.1, 0.3, 0.5, 0.7, 0.9, 1.0001]
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (pred_a >= lo) & (pred_a < hi)
        if m.any():
            bins.append({"bin": f"{lo:.1f}–{min(hi, 1):.1f}", "episodes": int(m.sum()), "mean_predicted": round(float(pred_a[m].mean()), 3),
                         "observed_rate": round(float(real_a[m].mean()), 3)})
    base_rate = float(real_a.mean())
    return {"episodes": len(eps), "observed_conflict_rate": round(base_rate, 3),
            "brier": {"world_model": round(float(np.mean((pred_a - real_a) ** 2)), 4),
                      "plan_says": round(float(np.mean((plan_a - real_a) ** 2)), 4),
                      "base_rate": round(float(np.mean((base_rate - real_a) ** 2)), 4)},
            "reliability": bins}


def lead_time(model: WorldModel, seeds: list[int], n: int = 150, window: int = 21) -> dict[str, Any]:
    """On one true do-nothing future per site, re-forecast every day before each cover starts (as a daily run would) and
    record the first day the risk was flagged (P >= AT_RISK)."""
    caught, leads, missed, false_alarms, quiet = 0, [], 0, 0, 0
    for seed in seeds:
        truth = S.run(S.generate_site(seed), max(t.start + t.duration for t in S.generate_site(seed).tasks.values()) + 40)
        site = S.generate_site(seed)
        for covering in sorted({b for _, b in site.covers}):
            k_start = truth.tasks[covering].started_day
            if k_start is None:
                continue
            conflict = any(covering in truth.conflicts.get(a, []) for a in truth.covered_under(covering))
            first = None
            for t0 in range(max(1, k_start - window), k_start):
                unit = unit_from_sim(S.run(S.generate_site(seed), t0), covering)
                if unit is None:
                    continue
                p = float(simulate(model, unit, [Combo("do_nothing", None)], n=n, seed=seed + t0)["conflict"][0].mean())
                if p >= AT_RISK:
                    first = t0
                    break
            if conflict:
                if first is None:
                    missed += 1
                else:
                    caught += 1
                    leads.append(k_start - first)
            else:
                false_alarms += first is not None
                quiet += first is None
    return {"conflict_episodes": caught + missed, "flagged_before_conflict": caught, "missed": missed,
            "median_lead_days": float(np.median(leads)) if leads else None,
            "mean_lead_days": round(float(np.mean(leads)), 2) if leads else None,
            "lead_days_distribution": {str(d): leads.count(d) for d in sorted(set(leads))},
            "no_conflict_episodes": false_alarms + quiet, "flagged_but_no_conflict": false_alarms,
            "threshold": AT_RISK, "window_days": window,
            "note": "a lead equal to the window means the risk was already flagged on the first day checked"}


def counterfactual(model: WorldModel, eps: list[tuple[int, str, int]], n: int = 200) -> dict[str, Any]:
    """Apply each policy in the simulator (ground truth) on the same TRUTH_FUTURES futures per episode."""
    pols = {"do_nothing": [], "always_hold": [], "act_now": [], "planner": []}
    waited, waited_ok, acted = 0, 0, 0
    choices: dict[str, int] = {}
    for seed, covering, t0 in eps:
        unit = unit_from_sim(S.run(S.generate_site(seed), t0), covering)
        combos = combos_for(unit, None)
        main = rows_from(combos, simulate(model, unit, combos, n=n, seed=seed + t0))
        best, _ = choose(main)
        acts_now = [r for r in main if r["option"] != "do_nothing" and r["day"] == 0]
        now = min(acts_now, key=lambda r: r["expected_cost"]) if acts_now else None
        last = max(0, unit.cover_in - 1)

        def actions(row):
            if row is None or row["option"] == "do_nothing":
                return []
            return [(t0 + row["day"], row["option"], covering, 0)]

        plan_actions = actions(best)
        choices[best["option"]] = choices.get(best["option"], 0) + 1
        res = {}
        for name, acts in {"do_nothing": [], "always_hold": [(t0 + last, "hold_cover", covering, 0)],
                           "act_now": actions(now), "planner": plan_actions}.items():
            res[name] = float(np.mean([_truth(seed, t0, covering, acts, f)["total"] for f in range(TRUTH_FUTURES)]))
            pols[name].append(res[name])
        if best["option"] == "do_nothing" or (best["day"] or 0) > 0:
            waited += 1
            waited_ok += res["planner"] <= res["act_now"] + 1e-6
        else:
            acted += 1
    mean = {k: round(float(np.mean(v))) for k, v in pols.items()}
    arr = {k: np.array(v) for k, v in pols.items()}
    return {"episodes": len(eps), "truth_futures_per_episode": TRUTH_FUTURES, "mean_realised_cost": mean,
            "planner_saving_vs": {k: round(mean[k] - mean["planner"]) for k in ("do_nothing", "always_hold", "act_now")},
            "planner_no_worse_than": {k: round(float(np.mean(arr["planner"] <= arr[k] + 1e-6)), 3)
                                      for k in ("do_nothing", "always_hold", "act_now")},
            "planner_choices": choices,
            "planner_waited": waited, "waiting_was_no_worse_than_acting_now": waited_ok,
            "waiting_correct_rate": round(waited_ok / waited, 3) if waited else None, "planner_acted_today": acted}


def evaluate(out: Path, quick: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()
    model = get_model()
    seeds = _sites(8 if quick else None)
    acc = model.meta.get("metrics", {}).get("test")
    drift = drift_and_finish(model, seeds[: (4 if quick else 40)], n=60 if quick else 100)
    eps = episodes(seeds)
    cal = calibration(model, eps, n=100 if quick else 200)
    lead = lead_time(model, seeds[: (4 if quick else 40)], n=100 if quick else 150)
    # one decision point per covering task (5 days before the cover) on half the test sites: each episode runs the
    # planner and four policies x TRUTH_FUTURES true futures, so this is the slow part
    cf_eps = episodes(seeds[: (4 if quick else 40)], leads=(5,))
    cf = counterfactual(model, cf_eps, n=100 if quick else 200)
    res = {"quick": quick, "test_sites": len(seeds), "one_step_accuracy": acc, "drift": drift, "calibration": cal,
           "lead_time": lead, "counterfactual": cf, "seconds": round(time.perf_counter() - t0, 1),
           "model": {"seed": model.meta.get("seed"), "versions": model.meta.get("versions")}}
    res["headline"] = {
        "next_day_progress_mae": acc and acc["progress_next_day_mae"],
        "finish_day_mae": drift["finish_day_mae"],
        "brier_conflict": cal["brier"],
        "median_lead_days": lead["median_lead_days"], "conflicts_flagged": f"{lead['flagged_before_conflict']}/{lead['conflict_episodes']}",
        "mean_realised_cost": cf["mean_realised_cost"], "waiting_correct_rate": cf["waiting_correct_rate"],
    }
    out.mkdir(parents=True, exist_ok=True)
    name = "evaluation_quick.json" if quick else "evaluation.json"
    (out / name).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
