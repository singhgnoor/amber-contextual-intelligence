"""The gate on the door brief: HOLD, UNVERIFIED or CLEAR for every task that would cover other work.

This is the "stop" in predict → gate → detect → stop. It is plain code over the dependency graph and what people have
verified. It uses no model and no forecast, so it is always current and can't be talked out of a HOLD by a prediction:

- HOLD — do not cover: a task under it (directly or through other layers) is not verified done, or it is verified but
  its cure or test time (trade_rules.yaml `min_gap_days`) has not passed. More than LOOKAHEAD_DAYS ahead, the headline
  says it is normal sequence, so a room full of work in progress doesn't read as an emergency.
- UNVERIFIED — scan before covering: nothing known is unverified, but we can't show that nothing else is under it
  (dependencies unknown for a task in the room, an expected layer missing from the schedule, nothing recorded under it,
  or a link a model suggested that nobody has confirmed).
- CLEAR: every task under it is verified done AND the room's dependency coverage is complete.

The room's status is its worst gate, and the room is CLEAR only if, in addition, no unverified work that can end up
buried (conduit, pipework, membrane, screed) is left with nothing in this room's schedule covering it. Such work may be
covered by something booked under another zone (a floor-wide screed), with no zone, or not scheduled yet: "no covering
work here" is not proof that nothing will go over it, so the room is UNVERIFIED and says what to scan.

"Unknown → scan it, never clear" is the same rule as check_drill's `unknown` (walls.py): no record is not a safe answer.
Self-reported progress of 100% is not verification; only an inspecting role's check (trade_rules.yaml `inspectors`, so a
trade can't sign off its own work) is.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from . import rules as R
from .graph import Graph

ORDER = {"HOLD": 0, "UNVERIFIED": 1, "CLEAR": 2}
LOOKAHEAD_DAYS = 14  # a HOLD further ahead than this is normal sequence, and the headline says so


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def covering_tasks(graph: Graph, room: str) -> list[str]:
    tasks = graph.site.room_tasks(room)
    codes = {t.code for t in tasks}
    out = {t.code for t in tasks if t.trade in R.covering_types()}
    out |= {e.then for e in graph.edges if e.kind == "covers" and e.then in codes}
    # an unrecognised task that comes after other work in the same room (by a link or by its planned start) may be laid
    # over it (a raised floor after data cabling): "after" never means "not over", and a link to another room says
    # nothing about this one. Gate it, so the room can't pass as "no covering work".
    out |= {t.code for t in tasks if not t.trade and (any(p in codes for p in graph.predecessors(t.code))
                                                       or any(o.code != t.code and o.start <= t.start for o in tasks))}
    return [t.code for t in tasks if t.code in out]


def gate_task(graph: Graph, code: str, coverage: dict[str, Any] | None = None) -> dict[str, Any]:
    site = graph.site
    k = site.tasks[code]
    coverage = coverage or graph.coverage(k.zone)
    under = graph.covered_by(code)
    unverified = sorted((site.tasks[u] for u in under if not site.tasks[u].verified), key=lambda t: (t.start, t.code))
    reasons: list[str] = []
    if not coverage["complete"]:
        reasons.append(coverage["text"] + " Unknown: " + ", ".join(f"{u['name']} ({u['code']})" for u in coverage["unknown"]) + ".")
    need = R.trade_rules()["requires_any"].get(k.trade or "")
    if need and not any(t.trade in need for t in site.room_tasks(k.zone)):
        reasons.append(f"{R.trade_label(k.trade).capitalize()} normally goes on {_join([R.trade_label(n) for n in need])}, "
                       "but none is in this room's schedule. Something may be missing from the data.")
    if not under:
        reasons.append("Nothing is recorded under this work. That is not proof nothing is there.")
    # a task that starts before this one in the same room but isn't linked to it could be under it: we can't tell
    before = graph.ancestors(code)
    # (work a person has verified finished can't be unfinished work under it, so it never blocks)
    loose = [t for t in site.room_tasks(k.zone) if t.code != code and t.code not in before and t.start <= k.start
             and t.code not in graph.descendants(code) and not t.verified]
    if loose:
        reasons.append("Not linked to this work, so we can't tell whether it is under it: "
                       + ", ".join(f"{t.name} ({t.code})" for t in loose) + ".")
    # linked only by order (depends_on), not by covers: "must finish first" doesn't say whether it ends up underneath,
    # so unfinished, unverified work linked that way blocks CLEAR exactly like unlinked work does
    order_only = sorted((site.tasks[a] for a in before if a not in under and site.tasks[a].zone == k.zone
                         and not site.tasks[a].verified), key=lambda t: (t.start, t.code))
    if order_only:
        reasons.append("Must be finished before this work, but nothing says whether it ends up under it, and it is not "
                       "verified: " + ", ".join(f"{t.name} ({t.code})" for t in order_only) + ".")
    for e in graph.suggested():
        if e.then == code:
            reasons.append(f"A document suggests {e.id} (“{e.quote}”, {e.source_doc}). Not confirmed yet: a person "
                           "must confirm or reject it.")
    # cure or test time: verified work under it with a minimum gap (rules `min_gap_days`) must have had that long
    waits = []
    for e in graph.direct_covers(code):
        a = site.tasks[e.first]
        # by the two trades, not the edge's provenance: an edge a schedule predecessor and a rule both gave reads
        # "schedule+rule:..." and must still wait for the cure (a P6 export always has predecessors)
        rule = R.gap_rule(a.trade, k.trade)
        if rule is None or not rule.min_gap_days or not a.verified:
            continue
        if a.verified_on is None:
            reasons.append(f"{a.name} ({a.code}) is verified but with no date, so the {rule.min_gap_days}-day wait for "
                           f"{rule.gap_reason} can't be checked.")
        elif a.verified_on + timedelta(days=rule.min_gap_days) > site.as_of:
            waits.append((a.verified_on + timedelta(days=rule.min_gap_days), a, rule))
    started = k.progress > 0
    days = (k.start - site.as_of).days
    when = ("already started" if started else f"planned {k.start.isoformat()}" + (f", in {days} day{'s' * (days != 1)}"
                                                                                  if days >= 0 else f", {-days} days overdue"))
    if unverified:
        status = "HOLD"
        names = _join([f"{t.name} ({t.code})" for t in unverified])
        headline = (f"HOLD — do not cover. {k.name} ({k.code}, {when}) must not go on until {names} "
                    f"{'is' if len(unverified) == 1 else 'are'} verified done.")
        if started:
            headline += " Covering work has already started: stop and inspect before more goes on."
        elif days > LOOKAHEAD_DAYS:
            headline += f" (Normal sequence: it is {days} days away; this only needs action if the forecast shows a risk.)"
    elif waits:
        status = "HOLD"
        ready, a, rule = max(waits, key=lambda w: w[0])
        headline = (f"HOLD — not yet. {k.name} ({k.code}, {when}) must wait for {rule.gap_reason} of {a.name} ({a.code}): "
                    f"verified {a.verified_on.isoformat()}, ready from {ready.isoformat()}.")
    elif reasons:
        status = "UNVERIFIED"
        headline = f"UNVERIFIED — scan before covering. {k.name} ({k.code}, {when}): we can't show nothing unfinished is under it."
    else:
        status = "CLEAR"
        headline = f"CLEAR: everything under {k.name} ({k.code}) is verified done and this room's dependencies are all known."
    return {"task": code, "name": k.name, "trade": k.trade, "status": status, "headline": headline, "starts": k.start.isoformat(),
            "days_to_start": days, "started": started, "done": k.done, "verified": k.verified,
            "under": [{"code": u, "name": site.tasks[u].name, "verified": site.tasks[u].verified,
                       "verified_by_role": site.tasks[u].verified_by_role, "progress": round(site.tasks[u].progress, 3)}
                      for u in under],
            "unverified_under": [t.code for t in unverified], "reasons": reasons}


def _covered_too_soon(graph: Graph, room: str) -> list[tuple[Any, Any, Any]]:
    """(cover, work under it, rule) where the cover was verified FINISHED before the cure or test wait under it ended:
    it must have gone on too early. Dates of the checks, not today's date, so this holds weeks later too."""
    site, out = graph.site, []
    for e in graph.confirmed("covers"):
        a, b = site.tasks[e.first], site.tasks[e.then]
        rule = R.gap_rule(a.trade, b.trade)
        if (b.zone == room and rule and a.verified_on and b.verified_on
                and b.verified_on < a.verified_on + timedelta(days=rule.min_gap_days)):
            out.append((b, a, rule))
    return sorted(out, key=lambda x: (x[0].start, x[0].code))


def gate_room(graph: Graph, room: str) -> dict[str, Any]:
    """The room's gate: one entry per covering task not yet finished, and the worst status as the room's status."""
    cov = graph.coverage(room)
    gates = [gate_task(graph, c, cov) for c in covering_tasks(graph, room)]
    tasks = graph.site.room_tasks(room)
    if tasks and all(t.verified for t in tasks):
        # a finished room: every task is verified done, so nothing unfinished can be under anything, whatever is
        # unknown about the links. Only a cure or test wait can still hold a gate here, which means covering work was
        # verified before the wait under it had passed: ask for a check, never a plain CLEAR.
        early = [g for g in gates if g["status"] == "HOLD"]
        too_soon = _covered_too_soon(graph, room)
        if too_soon and not early:
            b, a, rule = too_soon[0]
            return {"room": room, "status": "UNVERIFIED", "coverage": cov, "gates": gates, "reasons": [],
                    "headline": f"UNVERIFIED — check {b.name} ({b.code}): it was verified done {b.verified_on.isoformat()}, "
                                f"before the {rule.min_gap_days}-day wait for {rule.gap_reason} of {a.name} ({a.code}, "
                                f"verified {a.verified_on.isoformat()}) had passed.",
                    "problems": list(graph.problems), "finished": True}
        if early:
            g = early[0]
            return {"room": room, "status": "UNVERIFIED", "coverage": cov, "gates": gates, "reasons": [],
                    "headline": f"UNVERIFIED — check {g['name']} ({g['task']}): it is verified done, but the wait "
                                f"under it had not passed. {g['headline']}", "problems": list(graph.problems), "finished": True}
        return {"room": room, "status": "CLEAR", "coverage": cov, "gates": gates, "reasons": [],
                "headline": "CLEAR: every task in this room is verified done, so nothing unfinished can be under "
                            "anything here.", "problems": list(graph.problems), "finished": True}
    # a covering task that only REPORTS itself finished is still gated (self-reported progress is not verification):
    # the room is never better than its worst gate. Covering work a person has verified is history, unless something
    # under it is still unverified (contradictory data: keep the HOLD).
    active = [g for g in gates if not ((g["verified"] or (g["done"] and g["status"] == "CLEAR")) and g["status"] != "HOLD")]
    # unverified work that can be buried, with nothing in this room's schedule over it (an active covering task's own
    # gate already speaks for that task, so it isn't counted here while it is still to come)
    active_codes = {g["task"] for g in active}
    under_some = {u for g in gates for u in graph.covered_by(g["task"])}
    exposed = [t for t in graph.site.room_tasks(room) if t.trade in R.buried_types() and not t.verified
               and t.code not in under_some and t.code not in active_codes]
    reasons = []
    if exposed:
        reasons.append("Not verified, and nothing scheduled in this room goes over it: "
                       + ", ".join(f"{t.name} ({t.code}, {t.progress:.0%} reported)" for t in exposed)
                       + ". Work booked under another zone (a whole floor, say), with no zone, or not scheduled yet "
                         "could still be laid over it: scan it first.")
    open_links = [e for e in graph.suggested() if graph.site.tasks[e.then].zone == room]
    if active:
        worst = min(active, key=lambda g: (ORDER[g["status"]], g["starts"]))
        status, headline = worst["status"], worst["headline"]
        if status == "CLEAR" and open_links:
            status, headline = "UNVERIFIED", "UNVERIFIED — a suggested link here is not confirmed yet."
        elif status == "CLEAR" and reasons:
            status, headline = "UNVERIFIED", "UNVERIFIED — scan before covering. " + reasons[0]
    else:
        if not cov["complete"]:
            status, headline = "UNVERIFIED", "UNVERIFIED — " + cov["text"]
        elif open_links:
            status, headline = "UNVERIFIED", "UNVERIFIED — a suggested link here is not confirmed yet."
        elif reasons:
            status, headline = "UNVERIFIED", "UNVERIFIED — scan before covering. " + reasons[0]
        else:
            status, headline = "CLEAR", ("No covering work is waiting in this room, and nothing that could be buried "
                                         "here is unverified.")
    return {"room": room, "status": status, "headline": headline, "coverage": cov, "gates": gates,
            "reasons": reasons, "problems": list(graph.problems)}
