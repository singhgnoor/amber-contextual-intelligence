"""The dependency graph: which task must finish before which (`depends_on`) and which physically buries which (`covers`).

`schedule.csv` has no predecessor links, so edges come from three sources, in order of trust:
1. the schedule itself, when it has a `predecessors` column (P6 / MS Project exports do): provenance `schedule`;
2. the trade rule library (rules/trade_rules.yaml), matched by code within one room: provenance `rule:<rule_id>`;
3. links a model proposed from free-text documents: provenance `llm_suggested`, status `suggested`. A suggestion is
   never used to clear anything. It counts only when code matches it to a rule (then the rule edge is what counts) or a
   person confirms it (provenance `human_confirmed`).

Notation, as in the design: depends_on(A, B) means B can't start until A is done; covers(B, A) means B physically covers
A (and so also depends on it). The edge id is written the same way, e.g. `covers(T-204-SCR,T-204-CON)`.

Coverage is the guard against silent failure: a task whose dependencies we don't know is counted, reported ("known for
9 of 12 tasks") and makes its room UNVERIFIED, never CLEAR.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from . import rules as R
from .site import Site, Task

KINDS = ("depends_on", "covers")


@dataclass
class Edge:
    kind: str            # depends_on | covers
    first: str           # the task that must be finished first (A; the covered task for covers)
    then: str            # the task that waits for it (B; the covering task for covers)
    provenance: str      # schedule | rule:<id> | llm_suggested | human_confirmed
    status: str          # confirmed | suggested
    quote: str | None = None
    source_doc: str | None = None
    why: str | None = None

    @property
    def id(self) -> str:
        return edge_id(self.kind, self.first, self.then)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "first": self.first, "then": self.then, "provenance": self.provenance,
                "status": self.status, "quote": self.quote, "source_doc": self.source_doc, "why": self.why}


def edge_id(kind: str, first: str, then: str) -> str:
    """depends_on(A,B): B waits for A. covers(B,A): B covers A. The covering task is written first, as in the design."""
    return f"depends_on({first},{then})" if kind == "depends_on" else f"covers({then},{first})"


def parse_edge_id(text: str) -> tuple[str, str, str]:
    """(kind, first, then) from an id such as `covers(T-204-SCR,T-204-CON)`. Raises ValueError."""
    t = (text or "").replace(" ", "")
    for kind in KINDS:
        if t.startswith(kind + "(") and t.endswith(")"):
            parts = t[len(kind) + 1:-1].split(",")
            if len(parts) == 2 and all(parts):
                a, b = parts
                return (kind, a, b) if kind == "depends_on" else (kind, b, a)
    raise ValueError(f"not an edge id: {text!r} (expected e.g. covers(T-204-SCR,T-204-CON))")


@dataclass
class Graph:
    site: Site
    edges: list[Edge] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)       # data problems found while building (cycles, ...)
    corroborated: list[dict[str, Any]] = field(default_factory=list)  # suggestions that matched a rule or schedule edge
    cyclic: set[str] = field(default_factory=set)            # tasks on a dependency loop: treated as unknown

    def confirmed(self, kind: str | None = None) -> list[Edge]:
        return [e for e in self.edges if e.status == "confirmed" and (kind is None or e.kind == kind)]

    def suggested(self) -> list[Edge]:
        return [e for e in self.edges if e.status == "suggested"]

    def find(self, eid: str) -> Edge | None:
        return next((e for e in self.edges if e.id == eid), None)

    def covered_by(self, code: str) -> list[str]:
        """Every task buried under `code`, directly or through other layers (tile → screed → conduit). Confirmed only."""
        out: list[str] = []
        stack = [e.first for e in self.confirmed("covers") if e.then == code]
        while stack:
            c = stack.pop()
            if c in out or c == code:
                continue
            out.append(c)
            stack += [e.first for e in self.confirmed("covers") if e.then == c]
        return out

    def ancestors(self, code: str) -> set[str]:
        """Every task that must be finished before `code`, through confirmed links of either kind."""
        out: set[str] = set()
        stack = [e.first for e in self.confirmed() if e.then == code]
        while stack:
            c = stack.pop()
            if c not in out and c != code:
                out.add(c)
                stack += [e.first for e in self.confirmed() if e.then == c]
        return out

    def descendants(self, code: str) -> set[str]:
        """Every task that waits for `code`, through confirmed links."""
        out: set[str] = set()
        stack = [e.then for e in self.confirmed() if e.first == code]
        while stack:
            c = stack.pop()
            if c not in out and c != code:
                out.add(c)
                stack += [e.then for e in self.confirmed() if e.first == c]
        return out

    def direct_covers(self, code: str) -> list[Edge]:
        return [e for e in self.confirmed("covers") if e.then == code]

    def predecessors(self, code: str) -> list[str]:
        return sorted({e.first for e in self.confirmed() if e.then == code})

    def known(self, task: Task) -> tuple[bool, str]:
        """Do we know this task's dependencies? Yes if the rule library recognises its trade, or the schedule or a
        person gave it a link. An unrecognised task with no confirmed link is unknown, whatever else is true."""
        if task.code in self.cyclic:
            return False, "in a dependency cycle (the data contradicts itself)"
        if task.trade:
            return True, f"trade recognised: {R.trade_label(task.trade)}"
        linked = [e for e in self.confirmed() if task.code in (e.first, e.then) and not e.provenance.startswith("rule:")]
        if linked:
            return True, "linked by " + ", ".join(sorted({e.provenance for e in linked}))
        return False, ("task name matches more than one trade" if task.trade_how == "ambiguous"
                       else "trade not recognised and no link given")

    def coverage(self, room: str) -> dict[str, Any]:
        tasks = self.site.room_tasks(room)
        rows = [{"code": t.code, "name": t.name, "known": k, "why": why} for t in tasks for k, why in [self.known(t)]]
        known = sum(r["known"] for r in rows)
        return {"room": room, "known": known, "total": len(rows), "complete": known == len(rows),
                "unknown": [r for r in rows if not r["known"]], "tasks": rows,
                "text": f"Dependencies known for {known} of {len(rows)} task{'s' * (len(rows) != 1)} in this room."}


def _cycle_nodes(edges: list[Edge]) -> set[str]:
    """Tasks on a cycle of confirmed order edges (Tarjan-free: repeated pruning of nodes with no incoming edges)."""
    nodes = {e.first for e in edges} | {e.then for e in edges}
    incoming = {n: {e.first for e in edges if e.then == n} for n in nodes}
    changed = True
    while changed:
        changed = False
        for n in [n for n, src in incoming.items() if not src]:
            del incoming[n]
            for src in incoming.values():
                src.discard(n)
            changed = True
    # what is left is on a cycle or downstream of one; keep only nodes that reach themselves
    left = set(incoming)
    return {n for n in left if _reaches(n, n, [e for e in edges if e.first in left and e.then in left])}


def _reaches(start: str, goal: str, edges: list[Edge]) -> bool:
    seen, stack = set(), [e.then for e in edges if e.first == start]
    while stack:
        n = stack.pop()
        if n == goal:
            return True
        if n not in seen:
            seen.add(n)
            stack += [e.then for e in edges if e.first == n]
    return False


def would_cycle(edges: list[Edge], first: str, then: str) -> bool:
    """Would adding first → then close a loop in the order graph?"""
    return first == then or _reaches(then, first, edges)


def _zone_key(zone: str) -> str:
    """'Room 204', 'room-204', 'RM 204' and '204' all give '204' (for spotting one room written two ways)."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(room|rm)\b", "", zone.lower()))


def build_graph(site: Site, suggestions: list[dict[str, Any]] | None = None) -> Graph:
    """Schedule edges, then rule edges, then validated model suggestions (see extraction.py), then people's confirmations."""
    g = Graph(site)
    seen: dict[tuple[str, str], Edge] = {}

    def add(kind: str, first: str, then: str, provenance: str, status: str, **kw) -> Edge | None:
        key = (first, then)
        old = seen.get(key)
        if old is not None:
            if old.kind == "depends_on" and kind == "covers" and status == "confirmed":
                # covers implies the order, so one edge carries both sources
                old.kind, old.provenance, old.why = "covers", f"{old.provenance}+{provenance}", kw.get("why") or old.why
            return None
        e = Edge(kind, first, then, provenance, status, **kw)
        seen[key] = e
        g.edges.append(e)
        return e

    for t in site.tasks.values():
        for p in t.predecessors:
            add("depends_on", p, t.code, "schedule", "confirmed", why="predecessor in the schedule")

    lib = R.trade_rules()
    for room in site.rooms():
        tasks = site.room_tasks(room)
        for rule in lib["rules"]:
            for a in (t for t in tasks if t.trade in rule.before):
                for b in (t for t in tasks if t.trade == rule.after):
                    add(rule.relation, a.code, b.code, f"rule:{rule.id}", "confirmed", why=rule.why)

    # rules only link tasks in the same zone, so zone data problems hide links: say them (gate_room keeps the room
    # UNVERIFIED while work that could be buried has nothing in its own zone over it)
    no_zone = sorted(t.code for t in site.tasks.values() if not t.zone)
    if no_zone:
        g.problems.append(f"No zone (room) for {', '.join(no_zone)}: these tasks are not gated in any room and no rule "
                          "links them to other work. Give each a zone.")
    spelled: dict[str, set[str]] = {}
    for z in site.rooms():
        spelled.setdefault(_zone_key(z), set()).add(z)
    for names in (sorted(v) for v in spelled.values() if len(v) > 1):
        g.problems.append(f"Zones {' / '.join(repr(n) for n in names)} look like the same room written differently. "
                          "Rules only link tasks with exactly the same zone, so links between them are missing. "
                          "Use one spelling.")

    later = sorted(f"{v['task']} on {v['at'][:10]}" for v in site.human.get("verifications", [])
                   if v["task"] in site.tasks and v["at"][:10] > site.as_of.isoformat())
    if later:
        g.problems.append(f"Verified after the site's date {site.as_of.isoformat()} (site.yaml as_of fixes 'today'): "
                          f"{', '.join(later)}. Cure and test waits count from the real date of the check; remove as_of "
                          "to work on today's date.")

    cyc = _cycle_nodes(g.confirmed())
    if cyc:
        g.problems.append(f"The schedule and rules contradict each other (a dependency loop) for: {', '.join(sorted(cyc))}. "
                          "These tasks are treated as unknown until a person fixes the data.")
    g.cyclic = cyc

    confirmed_ids = {c["edge_id"]: c for c in site.human.get("confirmed_links", [])}
    listed = {edge_id(s["kind"], s["first"], s["then"]) for s in suggestions or []}
    kept = []
    for c in confirmed_ids.values():
        if c["edge_id"] in listed:
            continue
        try:
            kind, first, then = parse_edge_id(c["edge_id"])
        except ValueError:
            g.problems.append(f"A confirmation in the saved state is not a link id ({c['edge_id']!r}); ignored.")
            continue
        # no longer suggested by the documents, but a person confirmed it: still a fact (checked below like any other:
        # tasks must exist, and it may not close a loop)
        kept.append({"kind": kind, "first": first, "then": then, "quote": c.get("quote"),
                     "source_doc": c.get("source_doc") or "confirmed by a person (no longer in the documents)"})
    for s in list(suggestions or []) + kept:
        if s["first"] not in site.tasks or s["then"] not in site.tasks:
            # saved from an older schedule: a link to a task that is gone is dropped, and said
            g.problems.append(f"{edge_id(s['kind'], s['first'], s['then'])} names a task no longer in the schedule; ignored.")
            continue
        key = (s["first"], s["then"])
        old = seen.get(key)
        eid = edge_id(s["kind"], s["first"], s["then"])
        if old is not None and old.status == "confirmed" and (old.kind == s["kind"] or old.kind == "covers"):
            # code already knows this link (schedule or rule; covers implies the order): the suggestion only corroborates
            g.corroborated.append({"suggestion": eid, "matched": old.id, "by": old.provenance, "quote": s["quote"],
                                   "source_doc": s["source_doc"]})
            continue
        if eid in confirmed_ids:
            if would_cycle([e for e in g.confirmed() if (e.first, e.then) != key], s["first"], s["then"]):
                g.problems.append(f"{eid} was confirmed by a person but now closes a dependency loop; ignored.")
                continue
            why = f"confirmed by {confirmed_ids[eid]['by_role']}"
            if old is not None:
                # the schedule had only the order, or the model also suggested the other kind for this pair: a person
                # says which it is, so the edge takes that kind and is confirmed (it was left `suggested` before, so the
                # confirmation never counted and the room stayed UNVERIFIED for good)
                prov = "human_confirmed" if old.status == "suggested" else f"{old.provenance}+human_confirmed"
                old.kind, old.provenance, old.status, old.quote, old.source_doc, old.why = (
                    s["kind"], prov, "confirmed", s["quote"], s["source_doc"], why)
                continue
            add(s["kind"], s["first"], s["then"], "human_confirmed", "confirmed", quote=s["quote"],
                source_doc=s["source_doc"], why=why)
        elif old is not None:
            # a confirmed order-only link exists, but the document says more (it is buried): keep it as a suggestion
            # beside the confirmed edge, so a person is asked and the gate treats the task as covering work
            g.edges.append(Edge(s["kind"], s["first"], s["then"], "llm_suggested", "suggested", quote=s["quote"],
                                source_doc=s["source_doc"], why="proposed by the model from a document; not used until "
                                                                "code or a person confirms it"))
        else:
            add(s["kind"], s["first"], s["then"], "llm_suggested", "suggested", quote=s["quote"], source_doc=s["source_doc"],
                why="proposed by the model from a document; not used until code or a person confirms it")
    return g
