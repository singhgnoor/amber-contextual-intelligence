"""The gate on the door brief: HOLD, UNVERIFIED or CLEAR for every task that would cover other work.

This is the "stop" in predict → gate → detect → stop. It is plain code over the dependency graph and what people have
verified. It uses no model and no forecast, so it is always current and can't be talked out of a HOLD by a prediction:

- HOLD — do not cover: a task under it (directly or through other layers) is not verified done.
- UNVERIFIED — scan before covering: nothing known is unverified, but we can't show that nothing else is under it
  (dependencies unknown for a task in the room, an expected layer missing from the schedule, nothing recorded under it,
  or a link a model suggested that nobody has confirmed).
- CLEAR: every task under it is verified done AND the room's dependency coverage is complete.

"Unknown → scan it, never clear" is the same rule as check_drill's `unknown` (walls.py): no record is not a safe answer.
Self-reported progress of 100% is not verification; only a person's check (or the state file's verified_by_role) is.
"""

from __future__ import annotations

from typing import Any

from . import rules as R
from .graph import Graph

ORDER = {"HOLD": 0, "UNVERIFIED": 1, "CLEAR": 2}


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def covering_tasks(graph: Graph, room: str) -> list[str]:
    tasks = graph.site.room_tasks(room)
    codes = {t.code for t in tasks}
    out = {t.code for t in tasks if t.trade in R.covering_types()}
    out |= {e.then for e in graph.edges if e.kind == "covers" and e.then in codes}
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
    loose = [t for t in site.room_tasks(k.zone) if t.code != code and t.code not in before and t.start <= k.start
             and t.code not in graph.descendants(code)]
    if loose:
        reasons.append("Not linked to this work, so we can't tell whether it is under it: "
                       + ", ".join(f"{t.name} ({t.code})" for t in loose) + ".")
    for e in graph.suggested():
        if e.then == code:
            reasons.append(f"A document suggests {e.id} (“{e.quote}”, {e.source_doc}). Not confirmed yet: a person "
                           "must confirm or reject it.")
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


def gate_room(graph: Graph, room: str) -> dict[str, Any]:
    """The room's gate: one entry per covering task not yet finished, and the worst status as the room's status."""
    cov = graph.coverage(room)
    gates = [gate_task(graph, c, cov) for c in covering_tasks(graph, room)]
    # a covering task that only REPORTS itself finished is still gated (self-reported progress is not verification):
    # the room is never better than its worst gate. Covering work a person has verified is history, unless something
    # under it is still unverified (contradictory data: keep the HOLD).
    active = [g for g in gates if not ((g["verified"] or (g["done"] and g["status"] == "CLEAR")) and g["status"] != "HOLD")]
    if active:
        worst = min(active, key=lambda g: (ORDER[g["status"]], g["starts"]))
        status, headline = worst["status"], worst["headline"]
    else:
        open_links = [e for e in graph.suggested() if graph.site.tasks[e.then].zone == room]
        status = "CLEAR" if cov["complete"] and not open_links else "UNVERIFIED"
        headline = ("No covering work is waiting in this room." if status == "CLEAR" else
                    "UNVERIFIED — " + (cov["text"] if not cov["complete"] else "a suggested link here is not confirmed yet."))
    return {"room": room, "status": status, "headline": headline, "coverage": cov, "gates": gates,
            "problems": list(graph.problems)}
