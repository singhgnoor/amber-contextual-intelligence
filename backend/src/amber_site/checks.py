"""Deterministic checks. The model extracted candidates; this module decides verdicts.

Each check returns an Outcome: verdict, flags to raise, actions to draft, links to record and extra
citations. Nothing here calls a model. A missing requirement is `needs_info`, never `compliant`.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from .db import loads, one, rows
from .geometry import distance
from .inventory import (check_need, clauses_for_item, ledger_row_for_order_line, needed_by_in_zone, strip_count,
                        summary_line, unclear_reason)
from .normalize import compare_codes, norm_code, parse_value
from .resolve import DIRECTION, element_position, find_codes, get_element, nearest_elements, order_lines_for_element
from .vocab import attributes, convert, unit_for

OP_TEXT = {"gte": "≥", "lte": "≤", "eq": "=", "in": "in"}
CRITICAL_PHOTO_ATTRS = {"model_no", "sccr_kA", "rated_kVA", "rated_current_A", "cooling_kW", "voltage_V"}
# what's on site (or decided) disagrees with the drawings, spec, orders or another decision. Shown by check_spot,
# and any item carrying one of these always goes to a person (needs_human), however confident the reading is.
MISMATCH_CODES = {"WRONG_ITEM_AT_LOCATION", "DECISION_CONFLICTS_SPEC", "OBSERVED_SPEC_CONFLICT", "CONTRADICTORY_DECISIONS",
                  "LOCATION_MISMATCH", "SHORT_DELIVERY", "OVER_DELIVERY", "UNMATCHED_DELIVERY_LINE",
                  "INSTALLED_IN_WRONG_ROOM", "INSTALLED_AGAINST_DECISION", "DELIVERY_LOCATION_MISMATCH"}


@dataclass
class Outcome:
    verdict: str = "n/a"  # conflict | compliant | needs_info | n/a | mismatch | match | short | ok
    flags: list[dict[str, Any]] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    approval_required: bool = False
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # every value-vs-rule comparison code made, in the shape the model's extraction and the spec rule meet:
    # {element, attribute, from, to, unit, rule: {op, value, unit, source}, result: CONFLICT | OK}
    comparisons: list[dict[str, Any]] = field(default_factory=list)

    def flag(self, code: str, severity: str, message: str, citations: list[dict], suggested: str | None = None,
             element_id: str | None = None) -> None:
        self.flags.append({"code": code, "severity": severity, "message": message, "citations": citations,
                           "suggested_action": suggested, "element_id": element_id})

    def action(self, type_: str, title: str, payload: dict[str, Any], citations: list[dict], key: str) -> None:
        self.actions.append({"type": type_, "title": title, "payload": payload, "citations": citations, "key": key})

    def link(self, to_type: str, to_id: str, relation: str, method: str = "exact", score: float = 1.0) -> None:
        self.links.append({"to_type": to_type, "to_id": to_id, "relation": relation, "method": method, "score": score})


# ------------------------------------------------------------------ requirement lookup

def spec_label(locator: str) -> str:
    """How a clause is cited: 'Spec 26 24 13 §2.3.C'."""
    return f"Spec {locator}"


def requirements_for(conn: sqlite3.Connection, element: dict[str, Any], attribute: str | None = None,
                     scope: str | None = "product", status: str = "active") -> list[dict[str, Any]]:
    """Rules that apply to an element. Only `active` rules (checked against their clause text) are used for
    verdicts; `rejected` / `stale` ones are looked up only to tell a person a rule exists but is unverified."""
    out = []
    for r in rows(conn, "SELECT r.*, c.locator, c.text AS clause_text, c.citation AS clause_citation "
                        "FROM requirements r JOIN spec_clauses c ON c.id = r.clause_id WHERE r.project_id = ? "
                        "AND r.status = ?", (element["project_id"], status)):
        applies = (norm_code(element["tag"]) in {norm_code(t) for t in r["applies_tags"]}
                   or element["type"] in r["applies_types"])
        if not applies:
            continue
        if attribute and r["attribute"] != attribute:
            continue
        if scope and r["scope"] != scope:
            continue
        r["clause_citation"] = loads(r["clause_citation"]) if isinstance(r["clause_citation"], str) else r["clause_citation"]
        out.append(r)
    return out


def meets(op: str, actual: float | str, required: Any) -> bool:
    if op == "eq":
        return actual == required or (isinstance(actual, float) and isinstance(required, (int, float)) and abs(actual - required) < 1e-9)
    if op == "in":
        return actual in required
    try:
        a, v = float(actual), float(required)
    except (TypeError, ValueError):
        return False
    return a >= v - 1e-9 if op == "gte" else a <= v + 1e-9


def req_text(r: dict[str, Any]) -> str:
    return f"{r['attribute']} {OP_TEXT.get(r['op'], r['op'])} {_fmt(r['value'])}{(' ' + r['unit']) if r['unit'] else ''}"


def _fmt(v: Any) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def check_against_requirements(conn: sqlite3.Connection, element: dict[str, Any], attribute: str, value: float,
                               unit: str | None, out: Outcome, evidence: list[dict], *, conflict_code: str,
                               subject: str, scope: str | None = "product", from_value: str | None = None) -> str:
    """Compare a value to every applicable requirement. Returns conflict | compliant | needs_info.
    The comparison is plain Python (`meets`), recorded in out.comparisons so it can be shown and explained."""
    reqs = requirements_for(conn, element, attribute, scope=scope)
    if not reqs:
        return "needs_info"
    verdict = "compliant"
    for r in reqs:
        v = convert(value, unit, r["unit"])
        if v is None:
            out.notes.append(f"Can't compare {value} {unit} with {req_text(r)} (unit mismatch)")
            verdict = "needs_info" if verdict != "conflict" else verdict
            continue
        out.link("requirement", r["id"], "checked_against")
        ok = meets(r["op"], v, r["value"])
        sym = OP_TEXT.get(r["op"], r["op"])
        out.comparisons.append({
            "element": element["tag"], "attribute": attribute, "from": from_value, "to": round(v, 6), "unit": r["unit"],
            "rule": {"op": r["op"], "value": r["value"], "unit": r["unit"], "source": spec_label(r["locator"]),
                     "requirement_id": r["id"], "quote": r.get("quote")},
            "result": "OK" if ok else "CONFLICT",
            "explanation": f"{_fmt(v)} {r['unit'] or ''} {sym} {_fmt(r['value'])} {r['unit'] or ''}? "
                           f"{'yes' if ok else 'no'} → {'OK' if ok else 'CONFLICT'}".replace("  ", " ")})
        if not ok:
            verdict = "conflict"
            out.flag(conflict_code, "critical",
                     f"{subject}: {attributes()[attribute]['label']} {v:g} {r['unit'] or ''} breaks {spec_label(r['locator'])}, which "
                     f"requires {req_text(r)}.",
                     [r["clause_citation"], *evidence], "Engineer of record must approve a deviation or reject it.",
                     element["id"])
            out.citations.append(r["clause_citation"])
        else:
            out.citations.append(r["clause_citation"])
    return verdict


def schedule_context(conn: sqlite3.Connection, element: dict[str, Any]) -> list[dict[str, Any]]:
    tasks = []
    for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ?", (element["project_id"],)):
        if norm_code(element["tag"]) in {norm_code(x) for x in t["tags"]}:
            tasks.append(t)
    return sorted(tasks, key=lambda t: t["start"] or "")


# ------------------------------------------------------------------ decisions

# a room code is three digits, unless a distance unit follows ('300 mm to the left' is a distance, '303' is a room)
_PLACE = re.compile(r"\b(?:room|hall|corridor|bay|plant|riser|store|zone|level|floor|area|yard|laydown|office)\b|"
                    r"\b\d{3}\b(?!\s*(?:mm|cm|m|metres?|meters?)\b)", re.I)


def _within_room(target_text: str) -> bool:
    """'north to clear the PDU row', 'one metre towards the door': a direction or distance and no place on the plan
    is a move within the element's room, not an unplaced destination. Any place word ('corridor', '303') keeps it a
    destination, so a real place that didn't resolve still goes to a person as UNPLACED."""
    return bool(DIRECTION.search(target_text)) and not _PLACE.search(target_text)


def check_decision(conn: sqlite3.Connection, cand: dict[str, Any]) -> Outcome:
    out = Outcome()
    el = cand.get("element")
    ev = cand.get("evidence_citations", [])
    kind = cand["change_kind"]

    if kind == "install":
        _check_install(conn, cand, out)
        return out

    if el is None and cand.get("order_line") is None:
        if cand.get("element_match_method") == "ambiguous":
            names = ", ".join(c["tag"] for c in cand.get("element_candidates", []))
            out.flag("AMBIGUOUS_REFERENCE", "warning", f"'{cand.get('element_ref')}' could mean {names}. Not linked.", ev,
                     "Ask the speaker which one they meant.")
            out.action("clarify", f"Which element: {names}?", {"question": f"Which element did '{cand.get('element_ref')}' mean?",
                                                               "options": [c["tag"] for c in cand.get("element_candidates", [])]}, ev, "clarify")
            out.reasons.append("ambiguous")
        elif cand.get("element_ref_raw") and not cand.get("element_ref") and not cand.get("vague"):
            out.flag("DECISION_NEEDS_INFO", "warning",
                     f"The element '{cand['element_ref_raw']}' couldn't be traced to the recording, so it isn't linked.", ev,
                     "Listen to the recording and link the element by hand.")
            out.action("clarify", "Confirm which element this decision is about", {"question": "Which element?"}, ev, "clarify")
            out.reasons.append("needs_info")
        elif cand.get("element_ref") and not cand.get("vague"):
            out.flag("UNLINKED", "warning", f"'{cand['element_ref']}' matches nothing on the drawings or orders. Not linked.", ev,
                     "Check the tag, or link it to an element by hand.")
            out.action("clarify", f"Link '{cand['element_ref']}' to an element", {"question": "Which element is this?"}, ev, "clarify")
            out.reasons.append("unlinked")
        else:
            hint = cand.get("nearby_hint")
            msg = "The decision doesn't say which element or what exactly changes."
            if hint:
                msg += f" Nearest element to where it was recorded: {hint['tag']} ({hint['distance_m']} m), not assumed."
            out.flag("VAGUE_DECISION", "warning", msg, ev, "Ask the speaker to name the element and the change.")
            out.action("clarify", "Clarify a vague site instruction",
                       {"question": "Which element should move, and where to?", "said": cand.get("summary"),
                        "nearest_candidate": hint}, ev, "clarify")
            out.reasons.append("needs_info")
        out.verdict = "needs_info"
        return out

    if el is not None:
        out.link("element", el["id"], "affects", cand.get("element_match_method", "exact"), cand.get("element_match_score", 1.0))
        out.citations.append(el["citation"])

    if kind in {"substitute", "requirement"}:
        attr, val = cand.get("attribute"), cand.get("to_parsed")
        if el is None or not attr or val is None:
            out.verdict = "needs_info"
            out.flag("DECISION_NEEDS_INFO", "warning",
                     "The decision changes a product but the new value or attribute couldn't be traced to the recording.",
                     ev, "Confirm the new value with the decision maker.", el["id"] if el else None)
            out.reasons.append("needs_info")
        else:
            out.verdict = check_against_requirements(conn, el, attr, val["value"], val["unit"], out, ev,
                                                     conflict_code="DECISION_CONFLICTS_SPEC", subject=f"Decision on {el['tag']}",
                                                     scope=None, from_value=cand.get("from_value"))
            if out.verdict == "needs_info":
                unverified = [r for st in ("rejected", "stale") for r in requirements_for(conn, el, attr, scope=None, status=st)]
                where = "; ".join(sorted({spec_label(r["locator"]) for r in unverified}))
                out.flag("DECISION_NEEDS_INFO", "warning",
                         (f"No verified spec requirement for {attr} on {el['tag']}: {where} has a rule for it that failed its "
                          f"check, so it isn't used. Can't say whether {val['value']:g} {val['unit'] or ''} is acceptable."
                          if unverified else
                          f"No spec requirement found for {attr} on {el['tag']}; can't say whether {val['value']:g} {val['unit'] or ''} is acceptable."),
                         [*ev, *(r["clause_citation"] for r in unverified)], "Ask the engineer of record.", el["id"])
                out.reasons.append("needs_info")
            if out.verdict == "conflict":
                out.approval_required = True
                clause = next((c for c in out.citations if c.get("source_type") == "spec"), None)
                out.action("deviation_request", f"Deviation request: {el['tag']} {attr} → {val['value']:g} {val['unit'] or ''}",
                           {"element": el["tag"], "attribute": attr, "to": val, "clause": clause and clause.get("locator"),
                            "comparison": [c for c in out.comparisons if c["result"] == "CONFLICT"],
                            "to_role": "ENGINEER_OF_RECORD",
                            "body": f"Site decided to change {el['tag']} {attributes()[attr]['label']} to {val['value']:g} "
                                    f"{val['unit'] or ''}. This conflicts with {clause and clause.get('locator')}. Approve or reject."},
                           [*(c for c in out.citations if c), *ev], "deviation_request")
                out.action("hold_install", f"Hold: don't install a {val['value']:g} {val['unit'] or ''} unit at {el['tag']}",
                           {"element": el["tag"], "until": "deviation decided"}, ev, "hold_install")
        if el is not None:
            _order_and_schedule_context(conn, el, out)

    elif kind == "move":
        tz = cand.get("target_zone")
        relative = cand.get("target_match_method") == "relative"  # beside a landmark, not into a room (resolve_target_zone)
        landmark = (cand.get("target_landmarks") or [None])[0]
        if el is None:
            out.verdict = "needs_info"
        elif relative and landmark and landmark["id"] != element_position(conn, el)["zone_id"]:
            # beside another room ('300 mm left of the riser' for a board in 304): not inside its own room, and not a
            # move into the landmark either, so a person places it
            out.verdict = "needs_info"
            out.flag("UNPLACED", "warning", f"Move of {el['tag']} to '{cand['target_zone_ref_raw']}' recorded: a position by "
                                            f"{landmark['name']} {landmark['code']}, not a move into it, so it isn't placed on "
                                            "the plan.", ev, "Drag the decision onto the plan.", el["id"])
            out.reasons.append("unplaced")
        elif tz is None and not relative and cand.get("target_zone_ref_raw") and not _within_room(cand["target_zone_ref_raw"]):
            out.verdict = "needs_info"
            out.flag("UNPLACED", "warning", f"Move of {el['tag']} to '{cand['target_zone_ref_raw']}' recorded, but that place "
                                            "couldn't be found on the plan.", ev, "Drag the decision onto the plan.", el["id"])
            out.reasons.append("unplaced")
        elif tz is None:
            # relative move within the same room ('1 m north'): recorded at the element, position not redrawn
            out.verdict = "n/a"
            out.flag("MOVE_POSITION_APPROX", "info", f"{el['tag']} moves within its room ({cand.get('summary')}). The exact new "
                                                     "position isn't on the plan yet; the pin stays at the drawn position.", ev,
                     "Mark the new position on the plan when it's set out.", el["id"])
            out.action("drawing_revision", f"Revise {el['drawing_ref']}: {el['tag']} shifted within its room",
                       {"sheet": el["drawing_ref"], "element": el["tag"], "change": cand.get("summary")},
                       [el["citation"], *ev], "drawing_revision")
        else:
            out.verdict = "n/a"
            pos = element_position(conn, el)
            from_zone = one(conn, "SELECT name, code FROM zones WHERE id = ?", (pos["zone_id"],)) if pos["zone_id"] else None
            out.link("zone", tz["id"], "moves_to", cand.get("target_match_method", "alias"))
            installation = requirements_for(conn, el, scope="installation")
            out.action("drawing_revision", f"Revise {el['drawing_ref']}: proposed move of {el['tag']} to {tz['name']} {tz['code']}",
                       {"sheet": el["drawing_ref"], "element": el["tag"],
                        "from": from_zone and f"{from_zone['name']} {from_zone['code']}", "to": f"{tz['name']} {tz['code']}",
                        "verify_at_new_location": [f"{spec_label(r['locator'])}: {req_text(r)}" for r in installation]},
                       [el["citation"], *ev, *(r["clause_citation"] for r in installation)], "drawing_revision")
            for t in schedule_context(conn, el):
                if t["zone_id"] and t["zone_id"] != tz["id"]:
                    out.flag("SCHEDULE_ZONE_STALE", "info",
                             f"Schedule task {t['code']} ({t['name']}) still plans {el['tag']} in "
                             f"{from_zone['name'] if from_zone else 'its drawn room'}; a proposed move would put it in "
                             f"{tz['name']}. Update the task if the move is approved.",
                             [t["citation"], *ev], "Update the task location.", el["id"])
                    out.link("schedule_task", t["id"], "affects")
            findings = move_target_conflicts(conn, el, tz, exclude_capture=cand.get("capture_id"),
                                             on_date=cand.get("observed_at"))
            coord = coordination_clauses(conn, el["project_id"])
            for f in findings:
                out.flag("MOVE_TARGET_CONFLICT", "warning", f"Moving {el['tag']} to {tz['name']} {tz['code']}: {f['message']}",
                         [*f["citations"], *coord, *ev], "Check with the MEP coordinator and the planner before setting out. "
                         "Nothing is changed; a person decides.", el["id"])
                if f.get("link"):
                    out.link(*f["link"], "clashes_with")
            if findings:
                out.citations.extend(coord)
                out.reasons.append("target_conflict")

    elif kind == "quantity":
        ol = cand.get("order_line")
        val = cand.get("to_parsed")
        if ol is None or val is None:
            out.verdict = "needs_info"
            out.flag("DECISION_NEEDS_INFO", "warning", "A quantity change was mentioned but the item or amount couldn't be traced.",
                     ev, "Confirm the item and quantity.", el["id"] if el else None)
            out.reasons.append("needs_info" if val is None else "unlinked")
        else:
            out.link("order_line", ol["id"], "changes", cand.get("order_match_method", "alias"), cand.get("order_match_score", 0.8))
            out.citations.append(ol["citation"])
            qty = convert(val["value"], val["unit"], ol["unit"])
            if qty is None:
                out.verdict = "needs_info"
                out.notes.append(f"Unit {val['unit']} can't be converted to the order unit {ol['unit']}")
                out.reasons.append("needs_info")
            else:
                new_total = (ol["qty"] or 0) + qty if cand.get("is_delta") else qty
                out.verdict = "n/a"
                _quantity_with_inventory(conn, cand, ol, new_total, out, ev)
    else:
        out.verdict = "n/a"

    _contradictions(conn, cand, out)
    return out


def _order_and_schedule_context(conn: sqlite3.Connection, el: dict[str, Any], out: Outcome) -> None:
    """Link the order the decision changes, and note when its promised date misses the schedule."""
    tasks = schedule_context(conn, el)
    for ol in order_lines_for_element(conn, el):
        out.link("order_line", ol["id"], "changes")
        out.citations.append(ol["citation"])
        if tasks and ol["promised_date"] and tasks[0]["start"] and ol["promised_date"] > tasks[0]["start"]:
            from datetime import date
            days = (date.fromisoformat(ol["promised_date"]) - date.fromisoformat(tasks[0]["start"])).days
            out.notes.append(f"{ol['po_number']} line {ol['line_no']} is promised {ol['promised_date']}, {days} days after "
                             f"{tasks[0]['code']} needs it ({tasks[0]['start']}).")
            out.citations.append(tasks[0]["citation"])


# ------------------------------------------------------------------ change impact: what's already planned there

def _short_side(zone: dict[str, Any]) -> float | None:
    poly = zone.get("polygon") or []
    if isinstance(poly, str):
        poly = loads(poly, [])
    if len(poly) < 3:
        return None
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(max(xs) - min(xs), max(ys) - min(ys))


def coordination_clauses(conn: sqlite3.Connection, pid: str) -> list[dict[str, Any]]:
    """The project's own spec clauses that require coordinating equipment locations with other services, cited
    with a move-target conflict. Found by their words; none found means none cited."""
    pat = re.compile(r"\bcoordinat\w*\b[^.]{0,40}\blocation|\bworking spaces?\b[^.]{0,30}\bfree\b", re.I)
    out = []
    for c in rows(conn, "SELECT text, citation FROM spec_clauses WHERE project_id = ? ORDER BY doc, start_line", (pid,)):
        if pat.search(c["text"]):
            out.append(c["citation"] if isinstance(c["citation"], dict) else loads(c["citation"]))
    return out[:2]


def move_target_conflicts(conn: sqlite3.Connection, el: dict[str, Any], tz: dict[str, Any], *,
                          exclude_capture: str | None = None, on_date: str | None = None) -> list[dict[str, Any]]:
    """What is already planned in the room an element is being moved to. Plain lookups, room level:
      - schedule tasks planned there that overlap the element's own install window (two trades, one place)
      - other open decisions that move a different element into the same room
      - equipment already placed there, when the room is a corridor (no spare wall to assume)
      - an installation clearance the room is too narrow to give
    Each finding cites both sides. Nothing here changes the decision; it tells a person before set-out."""
    pid = el["project_id"]
    where = f"{tz['name']} {tz['code']}"
    findings: list[dict[str, Any]] = []
    own = [t for t in schedule_context(conn, el) if t["start"]]
    # the element's install window is its first task (setting it); later ones (energising) aren't work at the wall
    window = (own[0]["start"], own[0]["finish"] or own[0]["start"]) if own else None
    own_ids = {t["id"] for t in own}
    for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ? AND zone_id = ? ORDER BY start", (pid, tz["id"])):
        if t["id"] in own_ids or not t["start"]:
            continue
        end = t["finish"] or t["start"]
        if window and t["start"] <= window[1] and end >= window[0]:
            findings.append({"kind": "schedule", "ref": t["code"], "link": ("schedule_task", t["id"]),
                             "message": f"schedule task {t['code']} ({t['name']}) is planned there {t['start']} to {end}, "
                                        f"the same days {el['tag']} is to be set ({own[0]['code']}, {window[0]} to {window[1]}).",
                             "citations": [t["citation"], own[0]["citation"]]})
        elif not window and (not on_date or end >= on_date[:10]):
            findings.append({"kind": "schedule", "ref": t["code"], "link": ("schedule_task", t["id"]),
                             "message": f"schedule task {t['code']} ({t['name']}) is planned there {t['start']} to {end}.",
                             "citations": [t["citation"]]})
    sql = ("SELECT * FROM decisions WHERE project_id = ? AND change_kind = 'move' AND target_zone_id = ? AND element_id IS NOT NULL "
           "AND element_id != ? AND status NOT IN ('rejected', 'superseded')")
    params: list[Any] = [pid, tz["id"], el["id"]]
    if exclude_capture:
        sql += " AND capture_id != ?"
        params.append(exclude_capture)
    for d in rows(conn, sql + " ORDER BY observed_at", params):
        other = get_element(conn, d["element_id"])
        findings.append({"kind": "decision", "ref": d["id"], "link": ("decision", d["id"]),
                         "message": f"{d['id']} already moves {other['tag'] if other else 'another element'} there "
                                    f"({d['summary']}).", "citations": d["citations"][:2]})
    if (tz.get("kind") or "") == "corridor":
        for e in rows(conn, "SELECT * FROM elements WHERE project_id = ? AND id != ?", (pid, el["id"])):
            if element_position(conn, e)["zone_id"] == tz["id"]:
                findings.append({"kind": "element", "ref": e["tag"], "link": ("element", e["id"]),
                                 "message": f"{e['tag']} ({e['type'].replace('_', ' ')}) is already planned in that corridor.",
                                 "citations": [e["citation"]]})
    side = _short_side(tz)
    for r in requirements_for(conn, el, "front_clearance_m", scope="installation"):
        need = convert(float(r["value"]), r["unit"], "m")
        if side is not None and need is not None and side < need - 1e-9:
            findings.append({"kind": "clearance", "ref": r["locator"], "link": ("requirement", r["id"]),
                             "message": f"the room is {side:g} m across, less than the {need:g} m working space "
                                        f"{spec_label(r['locator'])} requires in front of {el['tag']}.",
                             "citations": [r["clause_citation"]]})
    return findings


# ------------------------------------------------------------------ inventory: quantities and installs

def _quantity_with_inventory(conn: sqlite3.Connection, cand: dict[str, Any], ol: dict[str, Any], new_total: float,
                             out: Outcome, ev: list[dict]) -> None:
    """A quantity change on an order line. More needed: can the site store cover it? If so, draw from stock
    instead of changing the order; if not, change the order and say how short we are."""
    row = ledger_row_for_order_line(conn, cand["project_id"], ol)
    more = new_total - (ol["qty"] or 0)
    unit = ol["unit"] or ""
    inv = {"summary": summary_line(row) if row else None, "free": row["free"] if row else 0.0, "need": more}
    stock_cites = [s["citation"] for s in (row or {}).get("stock", [])]
    if more > 1e-9 and row and row["free"] >= more - 1e-9:
        take = [{"stock_item_id": s["stock_item_id"], "description": s["description"], "qty": min(s["free"], more),
                 "unit": unit, "where": s["where"], "citation": s["citation"]} for s in row["stock"] if s["free"] > 0]
        left, parts = more, []
        for t in take:
            q = min(left, t["qty"])
            if q > 1e-9:
                parts.append({**t, "qty": q})
                left -= q
        out.flag("STOCK_AVAILABLE", "info",
                 f"{ol['description']}: the extra {more:g} {unit} can come from the site store ({inv['summary']}). "
                 f"No order change is needed.", [*stock_cites, ol["citation"], *ev], "Issue it from the store.")
        out.action("issue_from_stock", f"Issue {more:g} {unit} {ol['description']} from the site store",
                   {"item": ol["description"], "model_no": ol["model_no"], "qty": more, "unit": unit, "from_stock": parts,
                    "instead_of": f"{ol['po_number']} line {ol['line_no']} change"},
                   [*stock_cites, *ev], "issue_from_stock")
        return
    if more > 1e-9:
        short = more - (row["free"] if row else 0.0)
        out.flag("INSUFFICIENT_STOCK", "warning",
                 f"{ol['description']}: {more:g} {unit} more needed. {inv['summary'] or 'No stock recorded'}. "
                 f"At least {short:g} {unit} has to be ordered; the drafted change to {ol['po_number']} line "
                 f"{ol['line_no']} asks for the {more:g} {unit} decided.",
                 [ol["citation"], *stock_cites, *ev], "Approve the order change so procurement can act on it.")
        inv["short"] = short
    out.action("order_change", f"Change {ol['po_number']} line {ol['line_no']}: {ol['qty']:g} → {new_total:g} {ol['unit']}",
               {"po_number": ol["po_number"], "line_no": ol["line_no"], "description": ol["description"],
                "from_qty": ol["qty"], "to_qty": new_total, "unit": ol["unit"], "vendor": ol["vendor"], "inventory": inv},
               [ol["citation"], *ev], "order_change")


def _check_install(conn: sqlite3.Connection, cand: dict[str, Any], out: Outcome) -> None:
    """'We have to install an X here.' A drawn element: is it delivered? Anything else: identify the item from a
    closed vocabulary, then cover it from stock, or raise a procurement request. Unclear item, size or quantity
    -> a clarify action, never a request."""
    pid, ev, el = cand["project_id"], cand.get("evidence_citations", []), cand.get("element")
    subj = cand.get("subject") or {}
    zone = one(conn, "SELECT id, code, name FROM zones WHERE id = ?", (subj.get("zone_id"),)) if subj.get("zone_id") else None
    where = f"{zone['name']} {zone['code']}" if zone else "an unplaced spot"
    if el is not None:
        out.link("element", el["id"], "affects", cand.get("element_match_method", "exact"), cand.get("element_match_score", 1.0))
        out.citations.append(el["citation"])
        for ol in order_lines_for_element(conn, el):
            got = one(conn, "SELECT COALESCE(SUM(qty_received), 0) AS q FROM delivery_lines WHERE project_id = ? AND po_number = ? "
                            "AND line_no = ?", (pid, ol["po_number"], ol["line_no"]))["q"]
            out.notes.append(f"{ol['po_number']} line {ol['line_no']}: {got:g} of {ol['qty']:g} {ol['unit'] or ''} received.")
        _order_and_schedule_context(conn, el, out)
        out.verdict = "n/a"
        return
    item_text = cand.get("material_ref")
    if not item_text:
        out.verdict = "needs_info"
        out.flag("VAGUE_DECISION", "warning", "Something has to be installed, but the recording doesn't say what.", ev,
                 "Ask the speaker what exactly must be installed.")
        out.action("clarify", "What has to be installed here?", {"question": "Which item, what size or rating, how many?",
                                                                 "said": cand.get("summary")}, ev, "clarify")
        out.reasons.append("needs_info")
        return
    val = cand.get("to_parsed")
    need = check_need(conn, pid, item_text, val["value"] if val else None, val["unit"] if val else None)
    cand["inventory"] = need
    st = need["status"]
    if st == "unclear_item":
        out.verdict = "needs_info"
        out.flag("UNLINKED", "warning", f"{unclear_reason(item_text)}. Nothing is checked against inventory "
                                        "and nothing is ordered.", ev, "Ask what exactly must be installed.")
        out.action("clarify", f"What is '{item_text}'?", {"question": f"What item is '{item_text}' (type, size or rating)?",
                                                          "said": cand.get("summary")}, ev, "clarify")
        out.reasons.append("unlinked")
        return
    if st in {"needs_size", "needs_quantity"}:
        out.verdict = "needs_info"
        opts = [o["description"] for o in need.get("options", [])]
        msg = need["message"] + (f" We have: {'; '.join(opts)}. Not assumed." if opts else "")
        out.flag("DECISION_NEEDS_INFO", "warning", msg, [*ev, *need.get("citations", [])],
                 "Confirm the size/rating and quantity with the speaker.")
        out.action("clarify", f"Which {need['item_label']}, and how many?",
                   {"question": f"What size or rating of {need['item_label']}, and how many?", "options": opts,
                    "said": cand.get("summary")}, ev, "clarify")
        out.reasons.append("needs_info")
        return
    out.verdict = "n/a"
    q, unit, label = need["qty"], need["unit"], need["item_label"]
    item = re.sub(r"\s+", " ", strip_count(item_text)).strip()
    for o in need["matches"]:
        out.link("inventory_item", o["key"], "needs")
    stock_cites = [p["citation"] for p in need.get("from_stock", [])]
    out.citations.extend(need.get("citations", [])[:3])
    task = needed_by_in_zone(conn, pid, zone["id"] if zone else None, cand.get("observed_at"))
    clauses = clauses_for_item(conn, pid, need["item_type"])
    if need.get("from_stock"):
        took = sum(p["qty"] for p in need["from_stock"])
        out.action("issue_from_stock", f"Issue {took:g} {unit} {item} from the site store for {where}",
                   {"item": item, "item_type": need["item_type"], "qty": took, "unit": unit, "from_stock": need["from_stock"],
                    "where": where, "zone_id": zone["id"] if zone else None}, [*stock_cites, *ev], "issue_from_stock")
    if st == "in_stock":
        out.flag("STOCK_AVAILABLE", "info", f"{q:g} {unit} × {item} for {where} can come from the site store "
                                            f"({'; '.join(o['summary'] for o in need['matches'])}). Nothing to order.",
                 [*stock_cites, *ev], "Issue it from the store.")
        return
    short = need["short"]
    if st == "insufficient":
        have = "; ".join(o["summary"] for o in need["matches"])
        out.flag("INSUFFICIENT_STOCK", "warning", f"{q:g} {unit} × {item} needed in {where}. We have: {have}. "
                                                  f"{short:g} {unit} short.", [*need.get("citations", []), *ev],
                 "Approve the procurement request so the bid leveler can source the rest.")
        status_text = f"{have}; {short:g} {unit} short"
    else:
        near = [f"{o['description']} ({o['summary']})" for o in need["near"]]
        out.flag("NOT_IN_INVENTORY", "warning", f"{q:g} {unit} × {item} needed in {where} isn't on any order or in the site "
                                                f"store." + (f" Similar items we do have, not assumed to fit: {'; '.join(near)}."
                                                             if near else ""),
                 [*ev, *need.get("citations", [])], "Approve the procurement request so the bid leveler can source it.")
        status_text = "not on any order or in the site store"
    out.approval_required = True
    out.action("procurement_request", f"Procurement request: {short:g} {unit} × {item} for {where}",
               {"item": item, "item_type": need["item_type"], "item_label": label, "qty": q, "short": short, "unit": unit,
                "where": where, "zone_id": zone["id"] if zone else None,
                "needed_by": {"task": task["code"], "name": task["name"], "start": task["start"]} if task else None,
                "check_against": [f"{c['clause']}: {c['text'][:120]}" for c in clauses],
                "near": [f"{o['description']} ({o['summary']})" for o in need["near"]],
                "inventory_status_text": status_text, "decision_summary": cand.get("summary")},
               [*ev, *(c["citation"] for c in clauses), *([task["citation"]] if task else []), *need.get("citations", [])[:3]],
               "procurement_request")


def _contradictions(conn: sqlite3.Connection, cand: dict[str, Any], out: Outcome) -> None:
    el = cand.get("element")
    if el is None:
        return
    # A substitution ("take the 35 kA unit") and a requirement ("keep it at 50 kA") about the same attribute
    # are the same question, so they're compared with each other; the attribute check below keeps it narrow.
    kinds = ["substitute", "requirement"] if cand["change_kind"] in {"substitute", "requirement"} else [cand["change_kind"]]
    prior = rows(conn, f"SELECT * FROM decisions WHERE element_id = ? AND change_kind IN ({','.join('?' * len(kinds))}) "
                       "AND status NOT IN ('rejected', 'superseded') AND capture_id != ? ORDER BY observed_at",
                 (el["id"], *kinds, cand["capture_id"]))
    for p in prior:
        if cand["change_kind"] in {"substitute", "requirement"}:
            if p["attribute"] != cand.get("attribute") or cand.get("to_parsed") is None:
                continue
            prev = parse_value(p["to_value"] or "", p["unit"], allow_unitless=True)
            if prev is None or abs(prev.value - cand["to_parsed"]["value"]) < 1e-9:
                continue
            what = f"{p['to_value']} vs {cand['to_parsed']['value']:g} {cand['to_parsed']['unit'] or ''}"
        elif cand["change_kind"] == "move":
            if not cand.get("target_zone") or p["target_zone_id"] == cand["target_zone"]["id"]:
                continue
            what = "different target locations"
        else:
            continue
        out.flag("CONTRADICTORY_DECISIONS", "warning",
                 f"{el['tag']}: this decision contradicts {p['id']} ({what}). Both are kept; a person decides.",
                 [*p["citations"][:2], *cand.get("evidence_citations", [])],
                 "Confirm which decision stands." if not cand.get("reverses_previous")
                 else f"The speaker reverses {p['id']}. Approve to mark it superseded.", el["id"])
        out.action("resolve_contradiction", f"Which decision stands for {el['tag']}: {p['id']} or the new one?",
                   {"older": p["id"], "older_summary": p["summary"], "newer_summary": cand.get("summary"),
                    "approve_means": "the newer decision stands and the older one is superseded",
                    "reject_means": "the older decision stands and the newer one is rejected"},
                   [*p["citations"][:1], *cand.get("evidence_citations", [])], f"resolve:{p['id']}")
        out.link("decision", p["id"], "contradicts")
        out.reasons.append("contradiction")


# ------------------------------------------------------------------ photos

def check_nameplate(conn: sqlite3.Connection, cand: dict[str, Any]) -> Outcome:
    out = Outcome()
    ev = cand.get("evidence_citations", [])
    fields: dict[str, dict[str, Any]] = cand.get("fields", {})
    model = fields.get("model_no")
    loc = cand["captured"]

    disagree = [a for a, f in fields.items() if a in CRITICAL_PHOTO_ATTRS and not f.get("agreed")]
    if disagree or cand.get("illegible"):
        what = ", ".join(sorted(set(disagree) | set(cand.get("illegible", []))))
        out.flag("ILLEGIBLE", "warning", f"Couldn't read {what} reliably (the two readings disagree or it's unreadable). "
                                         "Nothing is assumed.", ev, "Retake the photo closer, with less glare.")
        out.action("retake_photo", "Retake the nameplate photo", {"unclear": what}, ev, "retake_photo")
        out.reasons.append("illegible")

    # which element should be here?
    expected, how = None, None
    if cand.get("tag_element"):
        expected, how = cand["tag_element"], "tag"
    elif loc.get("x") is not None:
        near = nearest_elements(conn, cand["project_id"], loc["x"], loc["y"], radius=3.0)
        if near:
            expected, how = near[0][1], "tap"
    candidates_here = []
    if expected is None and loc.get("zone_id"):
        candidates_here = [el for el in rows(conn, "SELECT * FROM elements WHERE project_id = ?", (cand["project_id"],))
                           if element_position(conn, el)["zone_id"] == loc["zone_id"]]

    model_ok_for: dict[str, Any] | None = None
    if model and model.get("agreed"):
        pool = [expected] if expected else candidates_here
        best = None
        for el in pool:
            for ref in filter(None, [el.get("model_no"), *(ol["model_no"] for ol in order_lines_for_element(conn, el))]):
                m = compare_codes(model["value"], ref)
                if best is None or m.score > best[0].score:
                    best = (m, el, ref)
        if best and best[0].method in {"exact", "normalized", "ocr"}:
            model_ok_for = best[1]
            out.verdict = "match"
            out.link("element", best[1]["id"], "identifies", best[0].method, best[0].score)
            out.citations.append(best[1]["citation"])
        else:
            elsewhere = [h for h in find_codes(conn, cand["project_id"], model["value"], ("model",)) if "/" not in h["ref_id"]]
            target = expected or (candidates_here[0] if len(candidates_here) == 1 else None)
            if elsewhere and target is None and in_storage_area(conn, loc.get("zone_id")):
                # a planned unit in the laydown is delivered and waiting, not installed in the wrong place
                owners = [get_element(conn, h["ref_id"]) for h in elsewhere]
                out.verdict = "in_storage"
                if len(owners) == 1:
                    out.link("element", owners[0]["id"], "identifies", "exact")
                    out.citations.append(owners[0]["citation"])
                out.notes.append(f"Model {model['value']} seen in storage: delivered, not installed. {storage_note(conn, owners)}")
            elif elsewhere and (target is None or elsewhere[0]["ref_id"] != target["id"]):
                owners = [get_element(conn, h["ref_id"]) for h in elsewhere]
                belongs = owners[0]
                bz = one(conn, "SELECT name, code FROM zones WHERE id = ?", (element_position(conn, belongs)["zone_id"],))
                out.verdict = "mismatch"
                here = f" at {target['tag']}" if target else ""
                out.flag("WRONG_ITEM_AT_LOCATION", "critical",
                         f"Nameplate model {model['value']}{here} is the unit drawn for {', '.join(o['tag'] for o in owners)} "
                         f"in {bz['name']} {bz['code']}.",
                         [*ev, belongs["citation"], *([target["citation"]] if target else [])],
                         f"Don't install here. Move it to {bz['name']} {bz['code']}.", target["id"] if target else belongs["id"])
                out.action("hold_install", f"Hold: wrong unit{here}", {"observed_model": model["value"],
                                                                        "belongs_to": [o["tag"] for o in owners]},
                           ev, "hold_install")
                out.link("element", belongs["id"], "belongs_to", "exact")
            elif target is not None:
                expected_models = sorted({x for x in [target.get("model_no"), *(ol["model_no"] for ol in order_lines_for_element(conn, target))] if x})
                out.verdict = "mismatch"
                out.flag("WRONG_ITEM_AT_LOCATION", "critical",
                         f"Nameplate reads {model['value']}, but {target['tag']} is drawn and ordered as {', '.join(expected_models)}.",
                         [*ev, target["citation"], *(ol["citation"] for ol in order_lines_for_element(conn, target))],
                         "Don't install. Check with procurement whether the wrong unit was shipped.", target["id"])
                out.action("hold_install", f"Hold: {target['tag']} nameplate doesn't match the order",
                           {"observed_model": model["value"], "expected": expected_models}, ev, "hold_install")
                out.link("element", target["id"], "observed_at", how or "zone")
            else:
                out.verdict = "needs_info"
                out.flag("UNLINKED", "warning", f"Nameplate model {model['value']} matches nothing drawn or ordered here.", ev,
                         "Link it to an element by hand, or check the delivery.")
                out.reasons.append("unlinked")

    el = model_ok_for or expected
    if el is not None:
        for attr, f in fields.items():
            if attr == "model_no" or not f.get("agreed") or f.get("parsed") is None:
                continue
            verdict = check_against_requirements(conn, el, attr, f["parsed"]["value"], f["parsed"]["unit"], out, ev,
                                                 conflict_code="OBSERVED_SPEC_CONFLICT", subject=f"Unit at {el['tag']}")
            if verdict == "conflict":
                out.verdict = "mismatch"
                out.action("hold_install", f"Hold: {el['tag']} unit doesn't meet spec", {"attribute": attr, "observed": f["parsed"]},
                           ev, "hold_install")
                for d in rows(conn, "SELECT * FROM decisions WHERE element_id = ? AND attribute = ? AND status NOT IN ('approved','rejected','superseded')",
                              (el["id"], attr)):
                    pv = parse_value(d["to_value"] or "", d["unit"], allow_unitless=True)
                    if pv and abs(pv.value - f["parsed"]["value"]) < 1e-9:
                        out.notes.append(f"This unit matches decision {d['id']}, which is not approved.")
                        out.link("decision", d["id"], "evidence_of")
    elif not out.flags and out.verdict == "n/a":
        out.verdict = "needs_info"
        out.flag("UNLINKED", "warning", "Couldn't tell which element this nameplate belongs to.", ev,
                 "Scan the room QR or tap the spot on the plan, then retake.")
        out.reasons.append("unlinked")
    return out


def check_delivery_note(conn: sqlite3.Connection, cand: dict[str, Any]) -> Outcome:
    out = Outcome(verdict="ok")
    ev = cand.get("evidence_citations", [])
    pid = cand["project_id"]
    po = cand.get("po_number")
    po_lines = []
    if po:
        po_lines = rows(conn, "SELECT * FROM order_lines WHERE project_id = ? AND po_number IN "
                              "(SELECT DISTINCT po_number FROM order_lines WHERE project_id = ?)", (pid, pid))
        po_lines = [ol for ol in po_lines if norm_code(ol["po_number"]) == norm_code(po)]
    if po and not po_lines:
        out.flag("UNLINKED", "warning", f"Delivery note cites {po}, which is not an order on this project.", ev,
                 "Check the PO number with procurement.")
        out.reasons.append("unlinked")
        out.verdict = "needs_info"
    pool = po_lines or rows(conn, "SELECT * FROM order_lines WHERE project_id = ?", (pid,))
    for line in cand.get("lines", []):
        lev = line.get("citations", ev)
        group, method, score = [], None, 0.0
        if line.get("po_line_ref") and po_lines:
            group = [ol for ol in po_lines if str(ol["line_no"]) == str(line["po_line_ref"]).strip()]
            method, score = "line_ref", 0.9
            # a delivery note numbers its own items ('Item 1'); when several lines of the PO carry this model, that number
            # can't tell them apart, so the delivery is allocated across all of them in line order instead
            if group and line.get("model_no"):
                same = [ol for ol in po_lines
                        if compare_codes(line["model_no"], ol["model_no"]).method in {"exact", "normalized", "ocr"}]
                if len(same) > 1 and group[0] in same:
                    group, method = same, "model"
        if not group and line.get("model_no"):
            best = 0.0
            for ol in pool:
                m = compare_codes(line["model_no"], ol["model_no"])
                if m.method in {"exact", "normalized", "ocr"}:
                    if m.score > best + 1e-9:
                        group, best, method = [ol], m.score, m.method
                    elif abs(m.score - best) < 1e-9:
                        group.append(ol)
            score = best
        if not group:
            out.flag("UNMATCHED_DELIVERY_LINE", "warning", f"Delivery line '{line.get('description') or line.get('model_no')}' matches no order line.",
                     lev, "Check with the vendor before accepting it.")
            out.verdict = "mismatch"
            continue
        if len({ol["po_number"] for ol in group}) > 1:
            out.flag("AMBIGUOUS_REFERENCE", "warning",
                     f"Delivery line '{line.get('model_no')}' matches order lines on several POs; not allocated.", lev,
                     "Ask the driver for the PO number.")
            out.reasons.append("ambiguous")
            continue
        group.sort(key=lambda ol: ol["line_no"])
        for ol in group:
            out.link("order_line", ol["id"], "delivers", method, score)
            out.citations.append(ol["citation"])
        qty = line.get("qty_parsed")
        refs = ", ".join(str(ol["line_no"]) for ol in group)
        po_no = group[0]["po_number"]
        if qty is None or not line.get("qty_agreed", True):
            out.flag("ILLEGIBLE", "warning", f"Quantity for {po_no} line(s) {refs} couldn't be read reliably.", lev,
                     "Retake the delivery note photo.")
            out.action("retake_photo", "Retake the delivery note photo", {"unclear": "quantity"}, lev, "retake_photo")
            out.reasons.append("illegible")
            continue
        unit = group[0]["unit"]
        q = convert(qty["value"], qty["unit"], unit) if qty["unit"] else qty["value"]
        if q is None:
            out.notes.append(f"Quantity unit {qty['unit']} can't be converted to {unit}")
            continue
        outstanding_by_line = []
        for ol in group:
            prev = one(conn, "SELECT COALESCE(SUM(qty_received), 0) AS q FROM delivery_lines WHERE project_id = ? AND po_number = ? "
                             "AND line_no = ? AND (capture_id IS NULL OR capture_id != ?)",
                       (pid, ol["po_number"], ol["line_no"], cand["capture_id"]))["q"]
            outstanding_by_line.append((ol, max(0.0, (ol["qty"] or 0) - prev)))
        outstanding = sum(o for _, o in outstanding_by_line)
        # allocate what arrived across the matching lines, in line order
        left, allocations = q, []
        for ol, o in outstanding_by_line:
            take = min(left, o)
            if take > 0:
                allocations.append({"order_line": ol, "qty": take})
                left -= take
        if left > 1e-9 and allocations:
            allocations[-1]["qty"] += left
        line["allocations"] = allocations
        line["qty_received"] = q
        desc = group[0]["description"]
        if q < outstanding - 1e-9:
            out.verdict = "short"
            out.flag("SHORT_DELIVERY", "warning",
                     f"{po_no} line(s) {refs} ({desc}): {q:g} {unit} delivered, {outstanding:g} outstanding. {outstanding - q:g} short.",
                     [*lev, *(ol["citation"] for ol in group)], "Note the shortage on the delivery note before signing.")
            out.action("vendor_notice", f"Short delivery notice to {group[0]['vendor']}",
                       {"po_number": po_no, "line_nos": [ol["line_no"] for ol in group], "short_by": outstanding - q, "unit": unit,
                        "delivery_note": cand.get("delivery_note_no")}, [*lev, *(ol["citation"] for ol in group)],
                       f"short:{po_no}:{refs}")
        elif q > outstanding + 1e-9:
            out.verdict = "mismatch" if out.verdict == "ok" else out.verdict
            out.flag("OVER_DELIVERY", "info", f"{po_no} line(s) {refs}: {q:g} {unit} delivered, only {outstanding:g} outstanding.",
                     [*lev, *(ol["citation"] for ol in group)], "Confirm before accepting the extra quantity.")
    loc = cand["delivery_location"] = delivery_location(conn, cand)
    if loc.get("conflict"):
        out.flag("DELIVERY_LOCATION_MISMATCH", "warning", loc["conflict"], [*ev, *loc["citations"]],
                 "Check where the goods were put down, and correct the delivery record if they aren't there.")
        out.reasons.append("location_unclear")
    return out


STORAGE_KINDS = {"laydown", "store", "storage"}


def storage_note(conn: sqlite3.Connection, units: list[dict[str, Any]]) -> str:
    """For a unit seen in storage: its order line, where it is planned and the work that needs it there, by when.
    ("GEN-1 is PO-1090 line 1; it goes to Hoist Landing 311, where A-370 Set standby generator starts 2027-02-15.")"""
    from .record_checks import need_tasks
    need, out = need_tasks(conn, units[0]["project_id"]) if units else {}, []
    for el in units:
        z = one(conn, "SELECT name, code FROM zones WHERE id = ?", (element_position(conn, el)["zone_id"],))
        po = ", ".join(f"{ol['po_number']} line {ol['line_no']}" for ol in order_lines_for_element(conn, el))
        task = need.get(norm_code(el["tag"]))
        out.append(f"{el['tag']}" + (f" is {po};" if po else ":") + f" it goes to {z['name']} {z['code']}"
                   + (f", where {task['code']} {task['name']} starts {task['start']}." if task else "."))
    return " ".join(out) if len(out) <= 1 else "It is one of these: " + " ".join(out)


def in_storage_area(conn: sqlite3.Connection, zone_id: str | None) -> bool:
    """A laydown area or store: equipment found there is waiting to be installed, not installed in the wrong room."""
    z = one(conn, "SELECT kind FROM zones WHERE id = ?", (zone_id,)) if zone_id else None
    return bool(z and (z["kind"] or "") in STORAGE_KINDS)


def receiving_zone(conn: sqlite3.Connection, pid: str) -> dict[str, Any] | None:
    """The project's receiving point (`receiving_zone` in project.yaml): where a delivery is meant to go, not proof it did."""
    meta = (one(conn, "SELECT meta FROM projects WHERE id = ?", (pid,)) or {}).get("meta") or {}
    code = meta.get("receiving_zone")
    return one(conn, "SELECT * FROM zones WHERE project_id = ? AND code = ?", (pid, str(code))) if code else None


def delivery_location(conn: sqlite3.Connection, cand: dict[str, Any]) -> dict[str, Any]:
    """Where a delivery note's goods were received, and how we know, strongest first:
      photo_location  the room the note was photographed in (QR, tap or picked room): the worker is with the goods
      delivery_note   the note's own "Deliver to:" line, read in both readings and matched to a room
      order           the project's receiving point: intended, never confirmed
    When the photo's room and the note disagree, the photo's room is kept and a person is asked (`conflict`)."""
    from .resolve import resolve_zone
    pid = cand["project_id"]
    here = (cand.get("captured") or {}).get("zone_id")
    said = cand.get("deliver_to") or {}
    said_zone = resolve_zone(conn, pid, said["text"]).record if said.get("text") else None
    planned = receiving_zone(conn, pid)
    if here:
        zone_id, by = here, "photo_location"
    elif said_zone:
        zone_id, by = said_zone["id"], "delivery_note"
    else:
        zone_id, by = (planned["id"], "order") if planned else (None, None)
    out = {"zone_id": zone_id, "located_by": by, "citations": [said["citation"]] if said.get("citation") else [], "conflict": None}
    if here and said_zone and said_zone["id"] != here:
        hz = one(conn, "SELECT name, code FROM zones WHERE id = ?", (here,))
        out["conflict"] = (f"Delivery note {cand.get('delivery_note_no') or ''} says \"deliver to {said['text']}\" "
                           f"({said_zone['name']} {said_zone['code']}), but it was photographed in {hz['name']} {hz['code']}. "
                           "Recorded where it was photographed; a person confirms where the goods are.").replace("  ", " ")
    return out


def as_unit(attribute: str | None) -> str | None:
    return unit_for(attribute)


__all__ = ["Outcome", "check_decision", "check_nameplate", "check_delivery_note", "requirements_for", "distance"]
