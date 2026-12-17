"""Monte Carlo rollouts: imagine the next weeks of one covering task and the work under it, many times, under each option.

The unit of planning is a covering task K (e.g. screed) and the unfinished work directly under it U (e.g. conduit).
Each imagined future steps one day at a time through the learned world model (model.py):
- waiting material arrives with the delivery head's probability;
- working tasks progress at the progress head's rate, plus noise: a persistent per-task offset drawn once per future
  (RSSM's stochastic latent, "this is a slow job") and a day-to-day residual;
- at each step one ensemble member is sampled per future (epistemic uncertainty).
The deterministic parts are code, not learned: when the covering crew starts (the programme, a hold, a resequence), what
counts as a conflict, and what it costs (reversal_costs.yaml, action_costs.yaml), with the same accounting as the
simulator's ground truth (simulator.unit_cost).

All options and action days are simulated together with common random numbers (the same random draws for every
option), so differences between options come from the options, not from luck.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import rules as R
from .features import build, trade_index
from .model import WorldModel

try:
    from threadpoolctl import threadpool_limits
except ImportError:  # pragma: no cover - threadpoolctl comes with scikit-learn
    threadpool_limits = None

OPTIONS = ("do_nothing", "expedite_material", "add_crew", "hold_cover", "resequence")


@dataclass
class Covered:
    code: str
    trade: str
    duration: int
    progress: float
    start_in: int                 # days from today to its planned start (<= 0: due or started)
    started: bool
    days_since_start: int
    plan_offset: int              # days from its planned start to today (plan progress = (offset + t) / duration)
    crew: int
    recent: list[float]           # last (up to) 3 daily increments
    material_on_site: bool
    eta_in: int | None            # days from today to the promised material date
    expedited: bool = False


@dataclass
class Unit:
    covering: str
    covering_trade: str
    cover_in: int                 # days from today to the covering task's planned start
    covering_started: bool
    under: list[Covered]
    layers: list[tuple[str, str, int]] = field(default_factory=list)  # (code, trade, starts_in) of layers above K


@dataclass
class Combo:
    option: str
    day: int | None               # action day (None for do_nothing)
    shift: int = 0                # resequence: days the covering task moves
    member: int = -1              # >= 0 pins one ensemble member (used for the confidence spread)


def combos_for(unit: Unit, resequence_shift: int | None, max_days: int = 15) -> list[Combo]:
    """Every option worth simulating, on every candidate day from today until the cover starts."""
    out = [Combo("do_nothing", None)]
    if unit.covering_started:
        return out
    last = max(0, unit.cover_in - 1)
    days = list(range(0, last + 1))
    if len(days) > max_days:
        days = sorted(set(np.linspace(0, last, max_days).round().astype(int).tolist()))
    unfinished = [c for c in unit.under if c.progress < 1.0]
    if any(not c.material_on_site for c in unfinished):
        out += [Combo("expedite_material", d) for d in days]
    if unfinished:
        out += [Combo("add_crew", d) for d in days]
        out.append(Combo("hold_cover", last))       # a hold has the same effect whenever it is placed before the cover
        if resequence_shift:
            out.append(Combo("resequence", last, shift=int(resequence_shift)))
    return out


def simulate(model: WorldModel, unit: Unit, combos: list[Combo], n: int = 300, seed: int = 0,
             horizon: int | None = None, trace: bool = False) -> dict[str, np.ndarray]:
    """See _simulate. Runs single-threaded: each day predicts on small batches, and letting OpenMP spread those over
    every core makes a busy machine tens of times slower (a review measured 7 s vs more than 26 CPU-minutes)."""
    if threadpool_limits is None:
        return _simulate(model, unit, combos, n, seed, horizon, trace)
    with threadpool_limits(limits=1):
        return _simulate(model, unit, combos, n, seed, horizon, trace)


def _simulate(model: WorldModel, unit: Unit, combos: list[Combo], n: int = 300, seed: int = 0,
              horizon: int | None = None, trace: bool = False) -> dict[str, np.ndarray]:
    """Run n futures for every combo. Returns arrays of shape (combos, n); with trace=True also the progress of every
    task at the end of each day ("trace", shape (days, combos, n, tasks)), for the drift evaluation."""
    costs = R.action_costs()
    C, U = len(combos), len(unit.under)
    H = horizon or int(min(120, max(unit.cover_in, max((l[2] for l in unit.layers), default=0)) + 45))
    rng = np.random.default_rng(seed)
    lag = int(costs["hold_cover"]["verify_lag_days"])
    lead = int(costs["expedite_material"]["lead_days"])
    mobilise = int(costs["add_crew"].get("mobilise_days", 0))

    # state, (C, n, U)
    shape = (C, n, U)
    prog = np.broadcast_to(np.array([c.progress for c in unit.under]), shape).copy()
    started = np.broadcast_to(np.array([c.started for c in unit.under]), shape).copy()
    dss = np.broadcast_to(np.array([c.days_since_start for c in unit.under], dtype=float), shape).copy()
    crew = np.broadcast_to(np.array([c.crew for c in unit.under], dtype=float), shape).copy()
    mat = np.broadcast_to(np.array([c.material_on_site for c in unit.under]), shape).copy()
    eta = np.broadcast_to(np.array([np.nan if c.eta_in is None else c.eta_in for c in unit.under], dtype=float), shape).copy()
    exped = np.broadcast_to(np.array([c.expedited for c in unit.under], dtype=float), shape).copy()
    hist = np.zeros(shape + (3,))
    hcount = np.zeros(shape)
    for j, c in enumerate(unit.under):
        r = c.recent[-3:]
        if r:
            hist[:, :, j, 3 - len(r):] = r
            hcount[:, :, j] = len(r)
    done_day = np.where(prog >= 1.0, -1, -999).astype(float)  # -1: done before today; -999: not yet
    crew_from = np.full(shape, np.nan)
    arrival_day = np.where(mat, -1.0, np.nan)
    trade = np.array([trade_index(c.trade) for c in unit.under])
    dur = np.array([c.duration for c in unit.under], dtype=float)
    start_in = np.array([c.start_in for c in unit.under])
    plan_off = np.array([c.plan_offset for c in unit.under], dtype=float)

    opt = np.array([c.option for c in combos])
    aday = np.array([-1 if c.day is None else c.day for c in combos])
    shift = np.array([c.shift for c in combos])
    member_pin = np.array([c.member for c in combos])
    money = np.zeros((C, n))
    k_start = np.where(unit.covering_started, -1, np.nan) * np.ones((C, n))
    k_planned = unit.cover_in + shift[:, None] * np.ones((1, n))
    held = np.zeros((C, n), dtype=bool)
    conflict_u = np.zeros(shape, dtype=bool)
    outer = np.zeros(shape, dtype=int)  # 0 = the covering task itself; i = layers[i-1]
    if unit.covering_started:
        conflict_u[:] = prog < 1.0

    # common random numbers: the same draws for every combo
    z = _from_quantiles(model.persistent, rng.random((n, U)))
    # one ensemble member per imagined future, for the whole future (TS-inf, as in PETS): drawing a new member every day
    # would average their disagreement away over a multi-week horizon
    member_draw = rng.integers(0, len(model.progress), size=n)
    arrive_u = rng.random((H, n, U))
    eps = _from_quantiles(model.transient, rng.random((H, n, U)))

    path = []
    for t in range(H):
        # 1. actions placed today (only if still useful, as a decide-by plan would be carried out)
        today = aday == t
        if today.any():
            for ci in np.flatnonzero(today):
                o = opt[ci]
                if o == "expedite_material":
                    need = (~mat[ci]) & (done_day[ci] == -999)
                    eta[ci] = np.where(need, np.fmin(np.nan_to_num(eta[ci], nan=1e9), t + lead), eta[ci])
                    exped[ci] = np.where(need, 1.0, exped[ci])
                    money[ci] += need.sum(axis=1) * costs["expedite_material"]["money"]
                elif o == "add_crew":  # the extra crew arrives mobilise_days later (see step 4)
                    need = (done_day[ci] == -999) & np.isnan(crew_from[ci])
                    crew_from[ci] = np.where(need, t + mobilise, crew_from[ci])
                elif o == "hold_cover":
                    held[ci] = np.isnan(k_start[ci])
                elif o == "resequence":
                    money[ci] += np.isnan(k_start[ci]) * costs["resequence"]["money"]
        # 2. the covering crew starts on its (possibly moved) planned day, unless held until the work under it is done
        waiting_k = np.isnan(k_start)
        due = waiting_k & (t >= k_planned)
        all_done_by = np.where((done_day != -999).all(axis=2), done_day.max(axis=2), np.inf)
        release = ~held | (t >= all_done_by + lag)
        go = due & release
        if go.any():
            k_start = np.where(go, t, k_start)
            conflict_u |= go[:, :, None] & (done_day == -999)
        for li, (_, _, l_in) in enumerate(unit.layers, start=1):
            if t == max(l_in, 0):  # a layer above goes on as programmed; if K is down over unfinished work, it escalates
                buried = (~np.isnan(k_start))[:, :, None] & conflict_u & (done_day == -999)
                outer = np.where(buried, li, outer)
        crew = np.where(crew_from <= t, 1.0, crew)  # an extra crew that has arrived works from today
        # 3. material deliveries
        waiting = (~mat) & (done_day == -999)
        if waiting.any():
            idx = np.nonzero(waiting)
            X = build(trade[idx[2]], dur[idx[2]], prog[idx], np.clip((plan_off[idx[2]] + t) / dur[idx[2]], 0, 1),
                      dss[idx], crew[idx], _recent_rate(hist[idx], hcount[idx], dur[idx[2]]), 0.0, eta[idx] - t,
                      exped[idx])
            p = _pick(model.arrival_members(X), member_draw[idx[1]], member_pin[idx[0]])
            got = arrive_u[t][idx[1], idx[2]] < p
            mat[idx] = got
            arrival_day[idx] = np.where(got, t, arrival_day[idx])
        # 4. progress of working tasks (not on the day the material arrives, as in the simulator)
        working = started.copy() | (t >= start_in)[None, None, :]
        started = working
        prog_rows = working & mat & (done_day == -999) & ~(arrival_day == t)
        if prog_rows.any():
            idx = np.nonzero(prog_rows)
            X = build(trade[idx[2]], dur[idx[2]], prog[idx], np.clip((plan_off[idx[2]] + t) / dur[idx[2]], 0, 1),
                      dss[idx], crew[idx], _recent_rate(hist[idx], hcount[idx], dur[idx[2]]), 1.0, eta[idx] - t,
                      exped[idx])
            rate = _pick(model.progress_members(X), member_draw[idx[1]], member_pin[idx[0]])
            inc = np.maximum(0.0, rate + z[idx[1], idx[2]] + eps[t][idx[1], idx[2]]) / dur[idx[2]]
            prog[idx] = np.minimum(1.0, prog[idx] + inc)
            hist[idx] = np.concatenate([hist[idx][:, 1:], inc[:, None]], axis=1)
            hcount[idx] = np.minimum(3, hcount[idx] + 1)
            finished = prog[idx] >= 1.0
            done_day[tuple(i[finished] for i in idx)] = t
        blocked = working & (~mat | (arrival_day == t)) & (done_day == -999)
        if blocked.any():  # started but waiting (or unloading today): a zero day goes into the recent history, as on site
            hist[blocked] = np.concatenate([hist[blocked][:, 1:], np.zeros((int(blocked.sum()), 1))], axis=1)
            hcount[blocked] = np.minimum(3, hcount[blocked] + 1)
        dss = np.where(working, dss + 1, dss)
        if trace:
            path.append(prog.copy())
        if ((~np.isnan(k_start)).all() or unit.cover_in >= H) and (done_day != -999).all() \
                and t >= max((l[2] for l in unit.layers), default=0) and not trace:
            break

    # unfinished at the horizon: counted as finishing then (a conflict already recorded stays a conflict)
    done_final = np.where(done_day == -999, H, done_day)
    k_final = np.where(np.isnan(k_start), H, k_start)
    # held from the later of today and the planned start: for a cover already overdue, the days before today are
    # history, not standby this decision causes (charging them told every overdue room to bury the work instead)
    hold_days = np.where(held, np.maximum(0, k_final - np.maximum(k_planned, 0)), 0)
    # the extra crew is paid from the later of the decision and the task's own start, as in simulator.unit_cost
    crew_days = np.where(np.isnan(crew_from), 0, np.maximum(0, done_final + 1 - np.fmax(crew_from, np.maximum(start_in, 0)))).sum(axis=2)
    rev_money = np.zeros((C, n))
    rev_days = np.zeros((C, n))
    trades_layers = [unit.covering_trade] + [l[1] for l in unit.layers]
    for j, c in enumerate(unit.under):
        table = np.array([R.reversal(c.trade, tr).money for tr in trades_layers])
        tdays = np.array([R.reversal(c.trade, tr).days for tr in trades_layers])
        # the outermost layer reached decides the price; never cheaper than the covering task's own rate
        m = np.maximum.accumulate(table)[outer[:, :, j]]
        d = np.maximum.accumulate(tdays)[outer[:, :, j]]
        rev_money += np.where(conflict_u[:, :, j], m, 0)
        rev_days = np.maximum(rev_days, np.where(conflict_u[:, :, j], d, 0))
    total = (money + crew_days * costs["add_crew"]["money_per_day"] + hold_days * costs["hold_cover"]["standby_per_day"]
             + rev_money + (hold_days + rev_days) * costs["delay"]["per_day"])
    return {"conflict": conflict_u.any(axis=2), "total": total, "action_money": money + crew_days * costs["add_crew"]["money_per_day"]
            + hold_days * costs["hold_cover"]["standby_per_day"], "reversal_money": rev_money, "reversal_days": rev_days,
            "hold_days": hold_days, "delay_days": hold_days + rev_days, "k_start": k_final, "done_day": done_final,
            "arrival_day": arrival_day, "outer": outer, "progress": prog, "horizon": np.array(H),
            **({"trace": np.stack(path)} if trace else {})}


def _from_quantiles(quantiles: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Inverse-CDF sampling from the stored residual quantiles (uniform u in, residuals out)."""
    return np.interp(u, np.linspace(0, 1, len(quantiles)), quantiles)


def _recent_rate(hist: np.ndarray, count: np.ndarray, duration: np.ndarray) -> np.ndarray:
    k = np.maximum(count, 1)
    s = hist.sum(axis=-1)
    return np.where(count > 0, s / k * duration, 1.0)


def _pick(members: np.ndarray, draw: np.ndarray, pin: np.ndarray) -> np.ndarray:
    """One member's prediction per row: the sampled member, or the pinned one for the confidence spread combos."""
    m = np.where(pin >= 0, pin, draw)
    return members[m, np.arange(members.shape[1])]
