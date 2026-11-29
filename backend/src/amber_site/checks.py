"""Deterministic checks. The model extracted candidates; this module decides verdicts.

Each check returns an Outcome: verdict, flags to raise, actions to draft, links to record and extra
citations. Nothing here calls a model. A missing requirement is `needs_info`, never `compliant`.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from .db import loads, one, rows
from .geometry import distance
from .normalize import compare_codes, norm_code, parse_value
from .resolve import element_position, find_codes, get_element, nearest_elements, order_lines_for_element
from .vocab import attributes, convert, unit_for

OP_TEXT = {"gte": "≥", "lte": "≤", "eq": "=", "in": "in"}
CRITICAL_PHOTO_ATTRS = {"model_no", "sccr_kA", "rated_kVA", "rated_current_A", "cooling_kW", "voltage_V"}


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

def check_decision(conn: sqlite3.Connection, cand: dict[str, Any]) -> Outcome:
    out = Outcome()
    el = cand.get("element")
    ev = cand.get("evidence_citations", [])
    kind = cand["change_kind"]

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
        if el is None:
            out.verdict = "needs_info"
        elif tz is None and cand.get("target_zone_ref_raw"):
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
            out.action("drawing_revision", f"Revise {el['drawing_ref']}: {el['tag']} moved to {tz['name']} {tz['code']}",
                       {"sheet": el["drawing_ref"], "element": el["tag"],
                        "from": from_zone and f"{from_zone['name']} {from_zone['code']}", "to": f"{tz['name']} {tz['code']}",
                        "verify_at_new_location": [f"{spec_label(r['locator'])}: {req_text(r)}" for r in installation]},
                       [el["citation"], *ev, *(r["clause_citation"] for r in installation)], "drawing_revision")
            for t in schedule_context(conn, el):
                if t["zone_id"] and t["zone_id"] != tz["id"]:
                    out.flag("SCHEDULE_ZONE_STALE", "info",
                             f"Schedule task {t['code']} ({t['name']}) still plans {el['tag']} in "
                             f"{from_zone['name'] if from_zone else 'its drawn room'}; it now goes to {tz['name']}.",
                             [t["citation"], *ev], "Update the task location.", el["id"])
                    out.link("schedule_task", t["id"], "affects")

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
                out.action("order_change", f"Change {ol['po_number']} line {ol['line_no']}: {ol['qty']:g} → {new_total:g} {ol['unit']}",
                           {"po_number": ol["po_number"], "line_no": ol["line_no"], "description": ol["description"],
                            "from_qty": ol["qty"], "to_qty": new_total, "unit": ol["unit"], "vendor": ol["vendor"]},
                           [ol["citation"], *ev], "order_change")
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


def _contradictions(conn: sqlite3.Connection, cand: dict[str, Any], out: Outcome) -> None:
    el = cand.get("element")
    if el is None:
        return
    prior = rows(conn, "SELECT * FROM decisions WHERE element_id = ? AND change_kind = ? AND status NOT IN "
                       "('rejected', 'superseded') AND capture_id != ? ORDER BY observed_at",
                 (el["id"], cand["change_kind"], cand["capture_id"]))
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
            if elsewhere and (target is None or elsewhere[0]["ref_id"] != target["id"]):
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
    return out


def as_unit(attribute: str | None) -> str | None:
    return unit_for(attribute)


__all__ = ["Outcome", "check_decision", "check_nameplate", "check_delivery_note", "requirements_for", "distance"]
