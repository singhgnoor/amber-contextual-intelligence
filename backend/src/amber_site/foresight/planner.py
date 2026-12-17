"""Layer 3, the decision-maker: search inside the world model, MPC-style. For each covering task that is on HOLD, try
every option on every day it could be taken, roll each one forward many times (rollout.py), and compare.

The answer is never just "act now". It is:
- a table of options with their expected cost (10th–90th percentile range), chance of a cover conflict and schedule
  impact, where `do_nothing` is ALWAYS a row;
- a decide-by date: the last day the best option can still be taken at close to its best cost; waiting past it costs
  more. "Close" = within DECIDE_TOLERANCE of the best expected cost, and never less than
  DECIDE_FLOOR in money (a 10% band of a small number is noise);
- what doing nothing most likely leads to (the consequence chain), built from rollout statistics with templates.

Model Predictive Control: plan ahead, act one step, re-plan. `site-foresight run` is meant to be re-run every day on the
new site state; a decide-by date is a plan for today, not a commitment. No language model is used here.
"""

from __future__ import annotations

import zlib
from datetime import date, timedelta
from typing import Any

import numpy as np

from . import rules as R
from .features import TRADES
from .gate import gate_task
from .graph import Graph
from .model import WorldModel
from .rollout import Combo, Covered, Unit, combos_for, simulate
from .site import CREW, Site, Task

DECIDE_TOLERANCE = 0.10
DECIDE_FLOOR = 5000.0
N_ROLLOUTS = 300
LIKELY_CONFLICT = 0.5  # do nothing is cheapest, but a conflict this likely is never "no action needed"


def money(v: float) -> str:
    """₹ with Indian digit grouping (1,23,456) for INR; plain grouping otherwise."""
    cur = R.currency()
    v = int(round(float(v), -2)) if abs(v) >= 1000 else int(round(float(v)))
    if cur != "INR":
        return f"{cur} {v:,}"
    s, neg = str(abs(v)), v < 0
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    out = (head + "," + tail) if head else tail
    return ("-" if neg else "") + "₹" + out


def _day(site: Site, offset: float) -> date:
    return site.as_of + timedelta(days=int(round(offset)))


def fmt_day(d: date) -> str:
    return d.strftime("%a %d %b %Y")


def covered_state(site: Site, t: Task) -> Covered:
    start_in = (t.start - site.as_of).days
    started = t.progress > 0 or start_in <= 0
    recent = [t.recent_rate / t.duration] * 3 if t.recent_rate is not None else []
    eta_in = None if t.material_eta is None else (t.material_eta - site.as_of).days
    return Covered(code=t.code, trade=t.trade or "", duration=t.duration, progress=t.progress, start_in=start_in,
                   started=started, days_since_start=max(0, -start_in) if started else 0,
                   plan_offset=(site.as_of - t.start).days, crew=CREW[t.crew], recent=recent,
                   material_on_site=t.material == "on_site", eta_in=eta_in)


def layers_above(graph: Graph, code: str) -> list[Task]:
    out, stack = [], [e.then for e in graph.confirmed("covers") if e.first == code]
    while stack:
        c = stack.pop()
        if c not in [t.code for t in out]:
            out.append(graph.site.tasks[c])
            stack += [e.then for e in graph.confirmed("covers") if e.first == c]
    return sorted(out, key=lambda t: (t.start, t.code))


def resequence_shift(graph: Graph, k: Task) -> tuple[int | None, str | None]:
    """Is there another room where the same covering crew could work first? Only one that is CLEAR (everything under it
    verified, dependencies known) and planned later, so the swap never moves a problem elsewhere."""
    site = graph.site
    for j in sorted(site.tasks.values(), key=lambda t: (t.start, t.code)):
        if j.code == k.code or j.zone == k.zone or j.trade != k.trade or j.trade is None or j.progress > 0 or j.start <= k.start:
            continue
        if gate_task(graph, j.code)["status"] == "CLEAR":
            return j.duration, j.code
    return None, None


def unit_for(graph: Graph, code: str) -> tuple[Unit | None, list[str]]:
    """The planning unit for covering task `code`, or None with the reasons it can't be forecast."""
    site = graph.site
    k = site.tasks[code]
    under = [site.tasks[e.first] for e in graph.direct_covers(code)]
    unfinished = [t for t in under if t.progress < 1.0 and not t.verified]
    issues = [f"{t.label()}: unrecognised work, the model can't forecast it" for t in unfinished if not t.trade]
    issues += [f"{t.label()}: the world model was not trained on {R.trade_label(t.trade)}, so it can't forecast it"
               for t in unfinished if t.trade and t.trade not in TRADES]
    issues += [f"{t.label()}: no state reported (progress, material) in site_state.csv, although it was due to start"
               for t in unfinished if not t.state_known and t.start <= site.as_of]
    if not unfinished or any(not t.trade or t.trade not in TRADES for t in unfinished):
        return None, issues
    unit = Unit(covering=code, covering_trade=k.trade or "", cover_in=(k.start - site.as_of).days,
                covering_started=k.progress > 0,
                under=[covered_state(site, t) for t in unfinished],
                layers=[(t.code, t.trade or "", (t.start - site.as_of).days) for t in layers_above(graph, code)])
    return unit, issues


def choose(main: list[dict[str, Any]]) -> tuple[dict[str, Any], float]:
    """The best row (option + day) and the near-best cost threshold. `main[0]` must be do_nothing. If doing nothing is
    within the noise band of the best, waiting wins: acting early isn't free and locks a choice in."""
    best = min(main, key=lambda r: (r["expected_cost"], r["option"] != "do_nothing", -(r["day"] or 0)))
    threshold = best["expected_cost"] + max(DECIDE_TOLERANCE * best["expected_cost"], DECIDE_FLOOR)
    if main[0]["expected_cost"] <= threshold:
        best = main[0]
    return best, threshold


def decide_day(main: list[dict[str, Any]], best: dict[str, Any], threshold: float) -> int:
    """The latest day the best option can still be taken at near-best cost (the decide-by day)."""
    return max(r["day"] for r in main if r["option"] == best["option"] and r["expected_cost"] <= threshold)


def rows_from(combos: list[Combo], res: dict[str, Any]) -> list[dict[str, Any]]:
    """Per combo (option, day): chance of a conflict and the expected cost with its 10th–90th percentile range."""
    rows = []
    for i, c in enumerate(combos):
        tot = res["total"][i]
        rows.append({"option": c.option, "day": c.day, "member": c.member, "p_conflict": float(res["conflict"][i].mean()),
                     "expected_cost": float(tot.mean()), "p10": float(np.percentile(tot, 10)), "p90": float(np.percentile(tot, 90)),
                     "action_cost": float(res["action_money"][i].mean()), "reversal_cost": float(res["reversal_money"][i].mean()),
                     "delay_days": float(res["delay_days"][i].mean())})
    return rows


def plan(model: WorldModel, graph: Graph, code: str, n: int = N_ROLLOUTS, seed: int | None = None) -> dict[str, Any]:
    """Forecast and compare options for one covering task. Deterministic for a given seed."""
    site = graph.site
    k = site.tasks[code]
    unit, issues = unit_for(graph, code)
    if unit is None:
        reported = [site.tasks[e.first] for e in graph.direct_covers(code) if not site.tasks[e.first].verified]
        if not issues and reported:
            return {"task": code, "forecast": "verify_only", "issues": [],
                    "summary": f"{_join([t.label() for t in reported])} reported finished but not verified. Verify before "
                               f"{k.name} starts; no other action needed."}
        return {"task": code, "forecast": "unavailable", "issues": issues,
                "summary": "No forecast: " + "; ".join(issues) if issues else "Nothing unfinished under this task."}
    if unit.covering_started:
        return {"task": code, "forecast": "started", "issues": issues,
                "summary": f"{k.name} has already started over unfinished work. Stop it and inspect; the cost of putting it "
                           f"right grows with every layer that goes on."}
    shift, other = resequence_shift(graph, k)
    combos = combos_for(unit, shift) + [Combo("do_nothing", None, member=m) for m in range(len(model.progress))]
    seed = zlib.crc32(f"{site.slug}:{code}".encode()) if seed is None else seed
    res = simulate(model, unit, combos, n=n, seed=seed)
    rows = rows_from(combos, res)
    main =[r for r in rows if r["member"] < 0]
    pinned = [r["p_conflict"] for r in rows if r["member"] >= 0]
    best, threshold = choose(main)
    options = []
    for name in dict.fromkeys(r["option"] for r in main):
        opts = [r for r in main if r["option"] == name]
        top = min(opts, key=lambda r: (r["expected_cost"], -(r["day"] or 0)))
        own = top["expected_cost"] + max(DECIDE_TOLERANCE * top["expected_cost"], DECIDE_FLOOR)
        ok_days = [r["day"] for r in opts if r["day"] is not None and r["expected_cost"] <= own]
        options.append({"option": name, "label": R.action_costs()[name]["label"], "best_day": top["day"],
                        "best_date": None if top["day"] is None else _day(site, top["day"]).isoformat(),
                        "decide_by": None if not ok_days else _day(site, max(ok_days)).isoformat(),
                        "p_conflict": round(top["p_conflict"], 3), "expected_cost": round(top["expected_cost"]),
                        "cost_range": [round(top["p10"]), round(top["p90"])], "action_cost": round(top["action_cost"]),
                        "expected_reversal_cost": round(top["reversal_cost"]), "schedule_impact_days": round(top["delay_days"], 1),
                        "note": f"crew moves to {other} first" if name == "resequence" else None})
    if not any(o["option"] == "resequence" for o in options) and not unit.covering_started:
        options.append({"option": "resequence", "label": R.action_costs()["resequence"]["label"], "available": False,
                        "note": "not available: no other room is ready (CLEAR) for this crew"})
    nothing = next(o for o in options if o["option"] == "do_nothing")
    acts = [r for r in main if r["option"] != "do_nothing"]
    if best["option"] == "do_nothing":
        # waiting is right: report the slack, i.e. how long the best action stays near its best cost if things change
        if acts:
            top_act = min(acts, key=lambda r: r["expected_cost"])
            band = top_act["expected_cost"] + max(DECIDE_TOLERANCE * top_act["expected_cost"], DECIDE_FLOOR)
            last = max(r["day"] for r in acts if r["option"] == top_act["option"] and r["expected_cost"] <= band)
        else:
            last = max(0, unit.cover_in - 1)
        # an action that turns out unneeded costs nothing in the rollouts, so the band alone can run up to the cover
        # day; re-check early enough that the slowest action (expedite lead, crew mobilisation) could still help
        costs = R.action_costs()
        slowest = max(int(costs["expedite_material"]["lead_days"]), int(costs["add_crew"].get("mobilise_days", 0)))
        last = max(0, min(last, unit.cover_in - slowest - 1))
        decide_by = _day(site, last)
        if nothing["p_conflict"] >= LIKELY_CONFLICT:
            # cheapest is not the same as fine: the cover is likely to go on over unfinished work, so say that, and
            # that no single option priced here beats putting it right afterwards (expedite and hold together, for
            # example, is not one of the options)
            text = (f"Likely to be covered unfinished: in {nothing['p_conflict']:.0%} of futures {k.name} goes on over "
                    f"unfinished work (expected {money(nothing['expected_cost'])} to put right). None of the single "
                    f"options priced here costs less at these rates. That is a money comparison only: the HOLD stays "
                    f"until the work is verified. Re-check by {fmt_day(decide_by)} as progress comes in.")
        else:
            text = (f"The forecast says no action is needed now (expected {money(nothing['expected_cost'])} if the "
                    f"covering crew starts as programmed). Re-check by {fmt_day(decide_by)}: after that, acting costs "
                    "more. Re-run the forecast as progress comes in.")
        rec = {"option": "do_nothing", "decide_by": decide_by.isoformat(), "text": text}
    else:
        last = decide_day(main, best, threshold)
        decide_by = _day(site, last)
        top = next(o for o in options if o["option"] == best["option"])
        rec = {"option": best["option"], "decide_by": decide_by.isoformat(),
               "text": (f"Decide by {fmt_day(decide_by)}: {top['label'].lower()} (expected {money(top['expected_cost'])}) vs do "
                        f"nothing (expected {money(nothing['expected_cost'])} and {nothing['schedule_impact_days']:g} days)."
                        + (" After that it costs more." if last > 0 else " Today is the last day it is near its best cost."))}
    sens = rate_sensitivity(main, best["option"])
    if sens["changes"]:
        rec["text"] += " " + sens["text"]
    if issues:
        # the forecast ran on defaults (0% done, material on site) for work nobody reported: advice built on that
        # would look like advice built on data. Say what to find out first; the options stay, marked low confidence.
        rec["advised"] = False
        rec["text"] = (f"No advice yet: {'; '.join(issues)}. Check the work on site and record its progress before "
                       f"{k.name} starts on {fmt_day(k.start)}. The options below assume what the files show.")
    else:
        rec["advised"] = True
    spread = (max(pinned) - min(pinned)) if pinned else 0.0
    conf = "high" if spread <= 0.10 else "medium" if spread <= 0.25 else "low"
    if issues:
        conf = "low"
    chain = consequence_chain(site, graph, unit, res, combos)
    return {"task": code, "forecast": "ok", "issues": issues, "covering": {"code": code, "name": k.name, "trade": k.trade,
            "planned_start": k.start.isoformat()},
            "under": [{"code": c.code, "name": site.tasks[c.code].name, "trade": c.trade, "progress": round(c.progress, 3),
                       "material": site.tasks[c.code].material,
                       "material_eta": None if c.eta_in is None else _day(site, c.eta_in).isoformat()} for c in unit.under],
            "p_conflict": nothing["p_conflict"], "options": options, "recommendation": rec,
            "confidence": {"label": conf, "p_conflict_by_member": [round(p, 3) for p in pinned], "spread": round(spread, 3),
                           "why": "agreement of the 5 ensemble members on the chance of a conflict if nothing is done"
                                  + ("; lowered because some state is missing" if issues else "")},
            "consequence_chain": chain, "rollouts": n, "seed": seed, "rate_sensitivity": sens,
            "assumptions": _assumptions(unit) + ([] if sens["changes"] else [sens["text"]])}


def rate_sensitivity(main: list[dict[str, Any]], chosen: str) -> dict[str, Any]:
    """Does the choice survive the placeholder rates being wrong? Re-rank with the costs of acting (action, standby,
    delay) 50% higher and reversal 50% lower, and the other way round. Same rollouts; only the prices change."""
    out = {}
    for name, act, rev in (("acting_dearer", 1.5, 0.5), ("reversal_dearer", 0.5, 1.5)):
        def cost(r):
            return (r["expected_cost"] - r["reversal_cost"]) * act + r["reversal_cost"] * rev
        best, threshold = choose([dict(r, expected_cost=cost(r)) for r in main])
        out[name] = best["option"]
    changes = any(o != chosen for o in out.values())
    label = lambda o: R.action_costs()[o]["label"].split(" (")[0].lower()
    if changes:
        text = ("This choice depends on the placeholder rates: " + "; ".join(
            f"with {'acting 50% dearer and reversal 50% cheaper' if k == 'acting_dearer' else 'acting 50% cheaper and reversal 50% dearer'}"
            f", {label(o)} would be best" for k, o in out.items() if o != chosen) + ".")
    else:
        text = "The best option stays the same with the costs of acting or of reversal 50% higher or lower."
    return {"changes": changes, "best_if": out, "text": text}


def _assumptions(unit: Unit) -> list[str]:
    out = [f"Costs are placeholder rates in {R.currency()} (rules/action_costs.yaml, rules/reversal_costs.yaml); replace "
           "with the client's own.",
           "The covering crew starts on its programmed day unless held (what usually happens on site).",
           "Resequencing charges no delay: the other room moves earlier by as much as this one moves later."]
    for c in unit.under:
        gap = next((r for r in R.trade_rules()["rules"] if r.after == unit.covering_trade and c.trade in r.before
                    and r.min_gap_days), None)
        if gap:
            out.append(f"Not in this forecast: the gate also waits {gap.min_gap_days} days for {gap.gap_reason} after "
                       f"{R.trade_label(c.trade)} is verified (rule {gap.id}); a conflict here means covering unfinished work.")
        for tr in [unit.covering_trade]:
            rv = R.reversal(c.trade, tr)
            out.append(f"Reversal if {R.trade_label(tr)} goes over unfinished {R.trade_label(c.trade)}: {rv.method}, "
                       f"{money(rv.money)} and {rv.days} days ({rv.assumption})" + ("" if rv.priced else " [default rate: no rate for this pair]"))
    return out


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def consequence_chain(site: Site, graph: Graph, unit: Unit, res: dict[str, Any], combos: list[Combo]) -> dict[str, Any]:
    """The most likely sequence of events if nothing is done, in plain words, from the do_nothing rollouts."""
    i = 0  # do_nothing (sampled members)
    steps: list[str] = []
    k = site.tasks[unit.covering]
    for j, c in enumerate(unit.under):
        t = site.tasks[c.code]
        name = R.trade_label(c.trade)
        if not c.material_on_site:
            arr = res["arrival_day"][i, :, j]
            got = arr[~np.isnan(arr)]
            if got.size:
                med = float(np.median(got))
                late = c.eta_in is not None and med > c.eta_in
                steps.append(f"{name.capitalize()} material arrives about {fmt_day(_day(site, med))}"
                             + (f" (promised {fmt_day(_day(site, c.eta_in))})" if late and c.eta_in is not None else ""))
            else:
                steps.append(f"{name.capitalize()} material does not arrive within the forecast")
        done = res["done_day"][i, :, j]
        lo, med, hi = np.percentile(done, [10, 50, 90])
        steps.append(f"{name} ({t.code}) finishes about {fmt_day(_day(site, med))} (10–90%: {_day(site, lo):%d %b}–{_day(site, hi):%d %b})")
    p = float(res["conflict"][i].mean())
    steps.append(f"{k.name} starts as planned on {fmt_day(k.start)}")
    under_names = _join([R.trade_label(c.trade) for c in unit.under])
    if p >= 0.5:
        rv = max((R.reversal(c.trade, unit.covering_trade) for c in unit.under), key=lambda r: r.money)
        steps.append(f"{R.trade_label(unit.covering_trade)} covers unfinished {under_names} (in {p:.0%} of futures)")
        steps.append(f"putting it right: {rv.method} ≈ {money(rv.money)}, {rv.days} days")
        esc = float((res["outer"][i] > 0).any(axis=-1).mean())
        if esc > 0.05 and unit.layers:
            top = unit.layers[-1]
            rv2 = max((R.reversal(c.trade, top[1]) for c in unit.under), key=lambda r: r.money)
            steps.append(f"if {R.trade_label(top[1])} goes on before it is put right ({esc:.0%} of futures): {rv2.method} "
                         f"≈ {money(rv2.money)}, {rv2.days} days")
    else:
        steps.append(f"{under_names} most likely finishes first; a cover conflict happens in {p:.0%} of futures")
    return {"steps": steps, "text": " → ".join(steps), "p_conflict": round(p, 3)}
