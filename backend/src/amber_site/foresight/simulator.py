"""Layer 1, the synthetic "real world": a hand-written, rule-based site simulator.

It stands in for the company's daily site logs, which we don't have. It is NOT the world model: the world model
(model.py) only ever sees what the simulator logs (the observable state), never the hidden causes below, and has to learn
the dynamics from data. The simulator is also the ground truth the evaluation scores recommendations against
(evaluate.py), because there we can replay the same site under every option.

What it simulates, per day, for synthetic sites built from the trade rules:
- progress of each started task = planned rate x trade bias x site productivity x task factor x crew x disruption x noise
  (hidden: site productivity, task factor, the disruption level, which is autocorrelated, and the daily noise);
- late material: a task waiting for material makes no progress; delivery is a daily hazard that rises after the ETA and
  depends on a hidden supplier reliability; expediting moves the ETA and makes delivery reliable (action_costs.yaml);
- crews: random spells of reduced crew; `add_crew` boosts the rate by `rate_multiplier`;
- covering crews follow the programme: a covering task starts on its planned day whatever state the work under it is in
  (that is the failure this feature exists to stop), unless a hold or a resequence moves it;
- a cover conflict is recorded when a covering task starts over unfinished work, and is charged the reversal cost of the
  outermost layer that went on before the buried work was finished (reversal_costs.yaml): tiling over a screed that
  buried unfinished conduit costs the (conduit, tiling) rate, not the (conduit, screed) one.

Fixed seeds everywhere: the same seed gives the same site and the same history.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import rules as R

ROUGH_IN = ("conduit", "plumbing_roughin", "hvac_roughin")
DURATION = {"conduit": (4, 10), "plumbing_roughin": (4, 9), "hvac_roughin": (4, 8), "waterproofing": (2, 3),
            "screed": (2, 4), "tiling": (3, 6), "plaster": (3, 6), "drywall": (3, 5), "paint": (2, 4)}
# hidden systematic bias of each trade against its planned rate (rough-in usually runs slow)
TRADE_BIAS = {"conduit": 0.85, "plumbing_roughin": 0.9, "hvac_roughin": 0.9, "waterproofing": 1.0, "screed": 1.0,
              "tiling": 0.95, "plaster": 0.95, "drywall": 1.0, "paint": 1.0}
TEMPLATES = [
    ["conduit", "screed", "tiling"],
    ["plumbing_roughin", "screed", "waterproofing", "tiling"],
    ["conduit", "plaster", "paint"],
    ["hvac_roughin", "drywall", "paint"],
    ["conduit", "plumbing_roughin", "screed", "tiling"],
]
CREW_FACTOR = {-1: 0.6, 0: 1.0}
MAX_DAYS = 400  # pre-drawn noise per (day, task): enough for any synthetic site


def crew_factor(level: int) -> float:
    return R.action_costs()["add_crew"]["rate_multiplier"] if level > 0 else CREW_FACTOR[level]


@dataclass
class SimTask:
    code: str
    room: str
    trade: str
    start: int                       # planned start day
    duration: int
    needs_material: bool = False
    material_on_site: bool = True
    eta: int | None = None           # day the material is promised
    expedited: bool = False
    supplier_hazard: float = 0.6     # hidden: chance per day of delivery once the ETA has passed
    factor: float = 1.0              # hidden: this task's own productivity
    progress: float = 0.0
    started_day: int | None = None
    done_day: int | None = None
    crew: int = 0
    crew_spell: int = 0              # days left of a reduced-crew spell
    crew_call: int | None = None     # day an extra crew was called (add_crew); it works from call + mobilise_days
    history: list[float] = field(default_factory=list)  # daily progress increments since it started

    @property
    def done(self) -> bool:
        return self.done_day is not None

    @property
    def planned_rate(self) -> float:
        return 1.0 / self.duration


@dataclass
class SimSite:
    seed: int
    tasks: dict[str, SimTask]
    covers: list[tuple[str, str]]          # (covered, covering), same room
    depends: list[tuple[str, str]]         # (first, then) order-only edges
    productivity: float                    # hidden site productivity
    disruption: float = 0.0                # hidden AR(1) state (log factor)
    day: int = 0
    rng: Any = None
    # random draws fixed in advance per (day, task, purpose): an action changes what happens to the tasks it touches,
    # never the luck of every other task on the site (common random numbers for the ground truth too)
    noise_u: Any = None    # (MAX_DAYS, tasks, 3) uniforms: delivery, crew drop, crew-spell length
    noise_n: Any = None    # (MAX_DAYS, tasks) standard normals: daily progress noise
    day_n: Any = None      # (MAX_DAYS,) standard normals: disruption
    day_u: Any = None      # (MAX_DAYS,) uniforms: bad day
    start_shift: dict[str, int] = field(default_factory=dict)   # covering task -> days moved by resequence
    holds: set[str] = field(default_factory=set)                # covering tasks on hold until the work under them is done
    log: list[dict[str, Any]] = field(default_factory=list)     # observable daily rows (what a site log would hold)
    conflicts: dict[str, list[str]] = field(default_factory=dict)  # covered task -> covering tasks started over it
    action_money: float = 0.0
    hold_days: dict[str, int] = field(default_factory=dict)

    def covered_under(self, code: str) -> list[str]:
        return [a for a, b in self.covers if b == code]

    def covering_over(self, code: str) -> list[str]:
        return [b for a, b in self.covers if a == code]

    def fork(self, seed: int) -> SimSite:
        """An identical copy of the site (hidden state included) whose future, from today on, has fresh random draws."""
        other = copy.deepcopy(self)
        other.rng = np.random.default_rng(seed)
        other.log = []
        _draw_noise(other, other.rng, from_day=other.day)
        return other


def generate_site(seed: int, n_rooms: tuple[int, int] = (6, 14)) -> SimSite:
    """A synthetic site: rooms built from trade-rule templates, planned dates with random slack, some late material."""
    rng = np.random.default_rng(seed)
    lib = R.trade_rules()
    tasks: dict[str, SimTask] = {}
    covers: list[tuple[str, str]] = []
    depends: list[tuple[str, str]] = []
    hazard = {t: float(np.clip(rng.beta(3, 2), 0.15, 0.95)) for t in ROUGH_IN}
    for r in range(int(rng.integers(n_rooms[0], n_rooms[1] + 1))):
        room = f"R{r + 1:02d}"
        template = TEMPLATES[int(rng.integers(len(TEMPLATES)))]
        day = int(rng.integers(0, 26))
        codes: list[str] = []
        for i, trade in enumerate(template):
            lo, hi = DURATION[trade]
            dur = int(rng.integers(lo, hi + 1))
            code = f"{room}-{trade}"
            t = SimTask(code, room, trade, day, dur, factor=float(rng.lognormal(0, 0.12)))
            if trade in ROUGH_IN:
                t.needs_material = True
                t.supplier_hazard = hazard[trade]
                if rng.random() < 0.55:
                    t.material_on_site = False
                    t.eta = day + int(rng.integers(-3, 6))
            tasks[code] = t
            codes.append(code)
            # parallel rough-ins in one template start together; others follow with slack
            nxt = template[i + 1] if i + 1 < len(template) else None
            if not (trade in ROUGH_IN and nxt in ROUGH_IN):
                day += dur + int(rng.choice([0, 0, 1, 1, 2, 3, 4, 6, 9]))
        for rule in lib["rules"]:
            for a in (c for c in codes if tasks[c].trade in rule.before):
                for b in (c for c in codes if tasks[c].trade == rule.after):
                    (covers if rule.relation == "covers" else depends).append((a, b))
    site = SimSite(seed, tasks, covers, depends, productivity=float(rng.lognormal(0, 0.12)), rng=rng)
    _draw_noise(site, rng)
    return site


def _draw_noise(site: SimSite, rng: Any, from_day: int = 0) -> None:
    n = len(site.tasks)
    u, z = rng.random((MAX_DAYS, n, 3)), rng.standard_normal((MAX_DAYS, n))
    dn, du = rng.standard_normal(MAX_DAYS), rng.random(MAX_DAYS)
    if from_day == 0 or site.noise_u is None:
        site.noise_u, site.noise_n, site.day_n, site.day_u = u, z, dn, du
        return
    site.noise_u[from_day:], site.noise_n[from_day:] = u[from_day:], z[from_day:]
    site.day_n[from_day:], site.day_u[from_day:] = dn[from_day:], du[from_day:]


# ------------------------------------------------------------------ actions (shared effects, action_costs.yaml)

def expedite(site: SimSite, code: str) -> bool:
    """Expedite a task's material. Only bought if the material is still not on site (returns whether it was)."""
    t = site.tasks[code]
    if t.material_on_site or t.done:
        return False
    lead = int(R.action_costs()["expedite_material"]["lead_days"])
    t.eta = site.day + lead if t.eta is None else min(t.eta, site.day + lead)
    t.expedited = True
    site.action_money += R.action_costs()["expedite_material"]["money"]
    return True


def add_crew(site: SimSite, code: str) -> bool:
    t = site.tasks[code]
    if t.done:
        return False
    if t.crew_call is None:
        t.crew_call = site.day
    return True


def _mobilise_days() -> int:
    return int(R.action_costs()["add_crew"].get("mobilise_days", 0))


def hold(site: SimSite, covering: str) -> bool:
    if site.tasks[covering].started_day is not None:
        return False
    site.holds.add(covering)
    return True


def resequence(site: SimSite, covering: str, shift: int) -> bool:
    if site.tasks[covering].started_day is not None:
        return False
    site.start_shift[covering] = site.start_shift.get(covering, 0) + shift
    site.action_money += R.action_costs()["resequence"]["money"]
    return True


# ------------------------------------------------------------------ one day

def observe(site: SimSite, t: SimTask) -> dict[str, Any]:
    """The observable state of one task today: exactly what a daily site log would hold. Hidden causes are left out."""
    over = [site.tasks[c] for c in site.covering_over(t.code)]
    nxt = min((c.start + site.start_shift.get(c.code, 0) for c in over if c.started_day is None), default=None)
    return {"day": site.day, "code": t.code, "trade": t.trade, "duration": t.duration, "progress": t.progress,
            "started": t.started_day is not None, "days_since_start": (site.day - t.started_day) if t.started_day is not None else 0,
            "plan_progress": min(1.0, max(0.0, (site.day - t.start) / t.duration)), "crew": t.crew,
            "material_on_site": t.material_on_site, "days_to_eta": None if t.eta is None else t.eta - site.day,
            "expedited": t.expedited, "recent": list(t.history[-3:]),
            "days_to_cover": None if nxt is None else nxt - site.day}


def _can_start(site: SimSite, t: SimTask) -> bool:
    if t.started_day is not None:
        return False
    if site.day < t.start + site.start_shift.get(t.code, 0):
        return False
    if any(not site.tasks[a].done for a, b in site.depends if b == t.code):
        return False  # order-only predecessors are respected (nothing is buried; the crew can see it isn't ready)
    if t.code in site.holds and any(not site.tasks[a].done or site.day < site.tasks[a].done_day + _verify_lag()
                                    for a in site.covered_under(t.code)):
        site.hold_days[t.code] = site.hold_days.get(t.code, 0) + 1
        return False
    if _over_held_work(site, t.code):
        return False  # the layer above held work waits with it (the hold is on the room's floor, not one crew)
    return True  # covering crews follow the programme: they don't wait for the work they bury


def _over_held_work(site: SimSite, code: str) -> bool:
    for m in site.covered_under(code):
        if not site.tasks[m].done and (m in site.holds or _over_held_work(site, m)):
            return True
    return False


def _verify_lag() -> int:
    return int(R.action_costs()["hold_cover"]["verify_lag_days"])


def step(site: SimSite, record: bool = False) -> None:
    """Advance the site by one day. With record=True each task's observable state and its outcome are logged."""
    d = site.day
    site.disruption = 0.6 * site.disruption + 0.15 * float(site.day_n[d])
    bad_day = site.day_u[d] < 0.05
    day_factor = 0.3 if bad_day else float(np.exp(site.disruption))
    for t in site.tasks.values():  # who starts today (covering conflicts are recorded at the start)
        if _can_start(site, t):
            t.started_day = site.day
            for a in site.covered_under(t.code):
                if not site.tasks[a].done:
                    site.conflicts.setdefault(a, []).append(t.code)
            for a in _buried_through(site, t.code):  # a layer going on over a layer that already buried unfinished work
                if not site.tasks[a].done and t.code not in site.conflicts.get(a, []):
                    site.conflicts.setdefault(a, []).append(t.code)
    for i, t in enumerate(site.tasks.values()):
        if t.done:
            continue
        u = site.noise_u[d, i]
        if t.crew_call is not None and t.crew != 1 and site.day >= t.crew_call + _mobilise_days():
            t.crew, t.crew_spell = 1, 0  # the extra crew has arrived
        row = observe(site, t) if record else None
        arrived = None
        if not t.material_on_site:
            # (named `to_eta`, not `d`: reusing `d` changed the day index of every later task's random draws, so an
            # action on one task changed the luck of tasks in other rooms)
            to_eta = t.eta - site.day if t.eta is not None else 99
            p = 0.9 if (t.expedited and to_eta <= 0) else (t.supplier_hazard if to_eta <= 0 else (0.04 if to_eta <= 3 else 0.0))
            arrived = bool(u[0] < p)
            if arrived:
                t.material_on_site = True
        inc = 0.0
        if t.started_day is not None and t.material_on_site and arrived is None:
            if t.crew == 0 and u[1] < 0.03:
                t.crew, t.crew_spell = -1, int(np.ceil(np.log(1 - u[2]) / np.log(2 / 3)))  # geometric, mean 3 days
            inc = (t.planned_rate * TRADE_BIAS[t.trade] * site.productivity * t.factor * crew_factor(t.crew) * day_factor
                   * float(np.exp(0.2 * site.noise_n[d, i])))
            t.history.append(inc)
            t.progress = min(1.0, t.progress + inc)
            if t.crew == -1:
                t.crew_spell -= 1
                if t.crew_spell <= 0:
                    t.crew = 0
            if t.progress >= 1.0:
                t.done_day = site.day
        elif t.started_day is not None:
            t.history.append(0.0)
        if record and row is not None:
            row["inc"] = inc if (t.started_day is not None and row["material_on_site"]) else None
            row["arrived"] = arrived
            site.log.append(row)
    site.day += 1


def _buried_through(site: SimSite, code: str) -> list[str]:
    """Work buried under `code` through a layer that has already started (tile over screed over conduit)."""
    out = []
    for mid in site.covered_under(code):
        if site.tasks[mid].started_day is not None:
            out += [a for a in site.covered_under(mid) if a not in out]
    return out


def run(site: SimSite, days: int, record: bool = False, actions: list[tuple[int, str, str, int]] | None = None) -> SimSite:
    """Simulate `days` days. actions: (day, kind, target, arg) applied at the start of that day (if still useful)."""
    todo = sorted(actions or [])
    for _ in range(days):
        for a in [a for a in todo if a[0] == site.day]:
            apply_action(site, a[1], a[2], a[3])
        step(site, record)
    return site


def apply_action(site: SimSite, kind: str, target: str, arg: int = 0) -> bool:
    """`target` is the covering task for hold/resequence and for expedite/add_crew (applied to every unfinished task
    under it, like the planner's options)."""
    if kind == "hold_cover":
        return hold(site, target)
    if kind == "resequence":
        return resequence(site, target, arg)
    did = False
    for a in site.covered_under(target):
        if kind == "expedite_material":
            did |= expedite(site, a)
        elif kind == "add_crew":
            did |= add_crew(site, a)
    return did


# ------------------------------------------------------------------ cost of one covering unit (ground truth)

def layers_above(site: SimSite, covering: str) -> list[str]:
    """The covering task and every layer that later goes on top of it (screed, then tiling over the screed)."""
    out, stack = [], [covering]
    while stack:
        c = stack.pop()
        if c not in out:
            out.append(c)
            stack += site.covering_over(c)
    return out


def unit_cost(site: SimSite, covering: str, action_start: int | None = None) -> dict[str, Any]:
    """What one covering task's decision cost by now: action money, reversal money (outermost layer over unfinished
    work), hold standby and delay. The planner's rollout uses the same accounting (rollout.py)."""
    costs = R.action_costs()
    k = site.tasks[covering]
    under = site.covered_under(covering)
    conflict = any(covering in site.conflicts.get(a, []) for a in under)
    layers = layers_above(site, covering)
    reversal_money, reversal_days = 0.0, 0
    for a in under:
        over = [c for c in site.conflicts.get(a, []) if c in layers]
        if covering not in over:
            continue
        rev = max((R.reversal(site.tasks[a].trade, site.tasks[c].trade) for c in over), key=lambda r: r.money)
        reversal_money += rev.money
        reversal_days = max(reversal_days, rev.days)
    crew_days = 0
    if action_start is not None:
        for a in under:
            t = site.tasks[a]
            if t.crew_call is not None:  # paid from the day the extra crew arrives (or the task starts, if later)
                end = t.done_day + 1 if t.done_day is not None else site.day
                arrives = t.crew_call + _mobilise_days()
                crew_days += max(0, end - max(arrives, t.started_day if t.started_day is not None else arrives))
    held = site.hold_days.get(covering, 0)
    money = (site.action_money + crew_days * costs["add_crew"]["money_per_day"] + held * costs["hold_cover"]["standby_per_day"]
             + reversal_money + (held + reversal_days) * costs["delay"]["per_day"])
    return {"conflict": conflict, "reversal_money": reversal_money, "reversal_days": reversal_days, "hold_days": held,
            "crew_days": crew_days, "action_money": site.action_money, "total": money,
            "started_day": k.started_day}
