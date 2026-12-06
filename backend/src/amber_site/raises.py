"""Raises: what contextual intelligence brings to a person's notice, for Amber to deliver.

A raise is the outbound half of a flag or a drafted action: who should hear about it (a role, never a person),
what to tell them (subject, body and payload built by code from the source and its citations), and where
delivery stands. Amber's MCP client, mail agent, bid leveler or Client Connect picks it up; we never send
mail ourselves.

Rules (see guide/integration-plan.md):
  * Not a second approval system. Every raise has exactly one source, a flag or an action, and its lifecycle
    follows that source (`sync_raises`).
  * Anything that commits (an order change, a procurement request, a vendor notice, a drawing revision) is
    `held` until a person approves its action in the portal; then it is `queued` for Amber.
  * Heads-ups (critical flags) and requests for a decision (deviation requests) go out at once, labelled so.
  * Every raise carries the trust envelope: citations, confidence, confidence_breakdown, needs_human(_reason).
  * Agents may acknowledge and close a raise; only a person approves the action behind it.
"""

from __future__ import annotations

import os
import re
import sqlite3
from typing import Any

from .db import dumps, next_id, now_iso, one, rows

SEV_RANK = {"critical": 0, "warning": 1, "info": 2}
URGENCY = {"critical": "critical", "warning": "normal", "info": "fyi"}
OPEN_STATUSES = ("held", "queued", "picked_up")
# actions that ask someone to decide (they go out at once; the answer is given in the portal)
DECISION_REQUESTS = {"deviation_request", "resolve_contradiction"}
ROLE_RE = re.compile(r"[A-Z][A-Z0-9_]{1,40}")
AGENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\- ]{0,59}")

FLAG_TITLES = {
    "MOVE_TARGET_CONFLICT": "Planned move runs into something already planned there",
    "WRONG_ITEM_AT_LOCATION": "Wrong item at location",
    "INSTALLED_IN_WRONG_ROOM": "Unit installed in a room it isn't planned for",
    "INSTALLED_AGAINST_DECISION": "Unit installed from the old drawing, against a move decision",
    "DECISION_CONFLICTS_SPEC": "Site decision breaks the spec",
    "OBSERVED_SPEC_CONFLICT": "Installed unit breaks the spec",
    "NOT_IN_INVENTORY": "Needed item isn't in inventory",
    "INSUFFICIENT_STOCK": "Not enough stock for a site need",
    "CONTRADICTORY_DECISIONS": "Contradictory site decisions",
    "SHORT_DELIVERY": "Short delivery",
    "DELIVERY_LOCATION_MISMATCH": "Delivery note and photo disagree on where the goods are",
    "SCHEDULE_ZONE_STALE": "Schedule task location out of date",
    "LATE_DELIVERY": "Delivery will miss the work that needs it",
    "SCHEDULE_ZONE_MISMATCH": "Schedule and drawing put an item in different rooms",
    "DRILL_STRIKE_RISK": "Planned drilling is close to a pipe or conduit inside the wall",
    "RFI_OPEN": "Request for information",
}

DEFAULT_ROUTING: dict[str, Any] = {
    "channel_hint": "mail",
    "contacts": {},
    "rules": [
        {"action": "order_change", "to": "PROCUREMENT_LEAD", "kind": "request"},
        {"action": "procurement_request", "to": "PROCUREMENT_LEAD", "kind": "request"},
        {"action": "vendor_notice", "to": "PROCUREMENT_LEAD", "kind": "notice"},
        {"action": "deviation_request", "to": "ENGINEER_OF_RECORD", "cc": ["SITE_MANAGER"], "kind": "request"},
        {"action": "drawing_revision", "to": "MEP_COORDINATOR", "kind": "request"},
        {"flag": "LATE_DELIVERY", "to": "PROCUREMENT_LEAD", "kind": "heads_up"},
        {"flag": "RFI_OPEN", "to": "SITE_MANAGER", "kind": "request"},
    ],
    "default": {"to": "SITE_MANAGER", "kind": "heads_up", "min_severity": "critical"},
}


def webhook_on() -> bool:
    return bool(os.environ.get("AMBER_RAISE_WEBHOOK_URL", "").strip())


def routing_for(conn: sqlite3.Connection, pid: str) -> dict[str, Any]:
    p = one(conn, "SELECT meta FROM projects WHERE id = ?", (pid,))
    return ((p or {}).get("meta") or {}).get("routing") or DEFAULT_ROUTING


def match_rule(routing: dict[str, Any], source_type: str, code: str, severity: str | None = None) -> dict[str, Any] | None:
    for r in routing.get("rules", []):
        if r.get(source_type) == code:
            return r
    d = routing.get("default")
    if source_type == "flag" and d and severity in SEV_RANK and SEV_RANK[severity] <= SEV_RANK.get(d.get("min_severity", "critical"), 0):
        return d
    return None


def _event(conn: sqlite3.Connection, raise_id: str, event: str, actor: str, note: str | None = None) -> None:
    conn.execute("INSERT INTO raise_events(raise_id, at, event, actor, note) VALUES (?,?,?,?,?)",
                 (raise_id, now_iso(), event, actor, note))


def _role(value: str | None, decision: dict[str, Any] | None) -> str | None:
    if value == "decided_by_role":
        value = (decision or {}).get("decided_by_role")
    return value if value and ROLE_RE.fullmatch(value) else None


def _cite_lines(citations: list[dict[str, Any]], limit: int = 5) -> list[str]:
    out = []
    for c in citations[:limit]:
        q = (c.get("quote") or "").strip().replace("\n", " ")
        q = f': "{q[:160]}"' if q else ""
        out.append(f"  - {c.get('locator') or c.get('ref_id')}{q}")
    return out


def _decision_lines(d: dict[str, Any] | None) -> list[str]:
    if not d:
        return []
    who = f", {d['decided_by_role'].replace('_', ' ').lower()}" if d.get("decided_by_role") else ""
    why = f" Reason given: {d['reason'].rstrip('. ')}." if d.get("reason") else ""
    return [f"Site decision {d['id']} ({d['observed_at'][:10]}{who}): {d['summary']}{why}"]


def _zone(conn: sqlite3.Connection, zone_id: str | None) -> dict[str, Any] | None:
    z = one(conn, "SELECT id, code, name FROM zones WHERE id = ?", (zone_id,)) if zone_id else None
    return {"id": z["id"], "code": z["code"], "name": z["name"]} if z else None


def _tag(conn: sqlite3.Connection, element_id: str | None) -> str | None:
    e = one(conn, "SELECT tag FROM elements WHERE id = ?", (element_id,)) if element_id else None
    return e["tag"] if e else None


def _action_text(a: dict[str, Any], decision: dict[str, Any] | None) -> tuple[str, list[str]]:
    """Subject and body lines for an action, by type. Only fields the action already holds are used."""
    p, t = a["payload"] or {}, a["type"]
    if t == "order_change":
        inv = p.get("inventory") or {}
        lines = [f"Please change {p['po_number']} line {p['line_no']} ({p.get('description')}, {p.get('vendor')}): "
                 f"{p['from_qty']:g} → {p['to_qty']:g} {p.get('unit') or ''}."]
        if inv.get("summary"):
            short = f" At least {inv['short']:g} {p.get('unit') or ''} has to be ordered." if inv.get("short") else ""
            lines.append(f"Inventory: {inv['summary']}.{short}")
        return f"Order change: {p['po_number']} line {p['line_no']} {p['from_qty']:g} → {p['to_qty']:g} {p.get('unit') or ''}", lines
    if t == "procurement_request":
        need = p.get("needed_by")
        src_qty = p.get("short") if p.get("short") is not None else p["qty"]
        lines = [f"Please source {src_qty:g} {p.get('unit') or ''} × {p['item']} for {p.get('where') or 'site'}."]
        if src_qty < p["qty"] - 1e-9:
            lines.append(f"{p['qty']:g} {p.get('unit') or ''} are needed; the site store covers {p['qty'] - src_qty:g}.")
        lines.append(f"Inventory: {p.get('inventory_status_text') or 'not on any order or in the site store'}.")
        if need:
            lines.append(f"Needed by {need['start']} ({need['task']} {need['name']}).")
        if p.get("check_against"):
            lines.append("Must meet: " + "; ".join(p["check_against"]) + ".")
        else:
            lines.append("No spec clause names this item; confirm the requirement with the engineer.")
        if p.get("near"):
            lines.append("Similar items we do have (not assumed to fit): " + "; ".join(p["near"]) + ".")
        return f"Procurement request: {src_qty:g} {p.get('unit') or ''} × {p['item']} ({p.get('where') or 'site'})", lines
    if t == "vendor_notice":
        lines = [f"Short delivery on {p['po_number']} line(s) {', '.join(str(x) for x in p.get('line_nos', []))}: "
                 f"{p['short_by']:g} {p.get('unit') or ''} short" + (f" on delivery note {p['delivery_note']}." if p.get("delivery_note") else "."),
                 "Please notify the vendor and confirm when the balance ships."]
        return f"Short delivery notice: {p['po_number']}", lines
    if t == "deviation_request":
        lines = [p.get("body") or a["title"], "Decide in the Amber portal (approve = accept the deviation, reject = keep the spec)."]
        for c in p.get("comparison", []):
            if c.get("explanation"):
                lines.append(f"Check: {c['explanation']} ({c['rule']['source']}).")
        return a["title"], lines
    if t == "drawing_revision":
        lines = [f"Please revise {p.get('sheet')}: {p.get('element')}" +
                 (f" moves from {p['from']} to {p['to']}." if p.get("to") else f" — {p.get('change')}.")]
        if p.get("verify_at_new_location"):
            lines.append("Verify at the new location: " + "; ".join(p["verify_at_new_location"]) + ".")
        return a["title"], lines
    if t == "resolve_contradiction":
        return a["title"], [f"Older: {p.get('older')} — {p.get('older_summary')}", f"Newer: {p.get('newer_summary')}",
                            "Decide in the Amber portal which one stands."]
    return a["title"], [a["title"]]


def _content(conn: sqlite3.Connection, source_type: str, src: dict[str, Any], decision: dict[str, Any] | None,
             kind: str, note: str | None) -> dict[str, Any]:
    if source_type == "flag":
        f = src
        tag = _tag(conn, f["element_id"])
        zone = _zone(conn, f["subject_zone_id"] or (decision or {}).get("subject_zone_id"))
        where = tag or (f"{zone['name']} {zone['code']}" if zone else None)
        subject = f"{FLAG_TITLES.get(f['code'], f['code'].replace('_', ' ').capitalize())}" + (f": {where}" if where else "")
        lines = [f["message"]]
        if f.get("suggested_action"):
            lines.append(f"Suggested: {f['suggested_action']}")
        urgency = URGENCY.get(f["severity"], "normal")
        citations = f["citations"]
        details = {"flag_code": f["code"], "severity": f["severity"], "message": f["message"],
                   "suggested_action": f.get("suggested_action")}
        conf, needs, reason = f["confidence"], True, f.get("needs_human_reason") or "review"
    else:
        a = src
        subject, lines = _action_text(a, decision)
        tag = _tag(conn, a["element_id"])
        zone = _zone(conn, (decision or {}).get("subject_zone_id") or (a["payload"] or {}).get("zone_id"))
        urgency = "critical" if a["type"] in {"deviation_request", "hold_install"} else "normal"
        citations = a["citations"]
        details = {"action_type": a["type"], "title": a["title"], **(a["payload"] or {})}
        conf = (decision or {}).get("confidence", 1.0)
        needs, reason = True, "approval_required" if a["type"] not in DECISION_REQUESTS else "decision_requested"
    lines += _decision_lines(decision)
    if note:
        lines.append(f"Note from site: {note}")
    if citations:
        lines.append("Sources:")
        lines += _cite_lines(citations)
    if kind == "heads_up":
        lines.append("This is a heads-up from Amber site memory. It doesn't commit anyone to anything.")
    payload = {"source": {"type": source_type, "id": src["id"]}, "kind": kind, "element": tag, "zone": zone,
               "decision": ({"id": decision["id"], "summary": decision["summary"], "change_kind": decision["change_kind"],
                             "status": decision["status"], "decided_by_role": decision.get("decided_by_role"),
                             "observed_at": decision["observed_at"], "reason": decision.get("reason")} if decision else None),
               "details": details}
    breakdown = {k: v for k, v in ((decision or {}).get("confidence_breakdown") or {}).items() if k in {"components", "gates", "weighted_mean"}}
    return {"subject": subject, "body": "\n".join(lines), "payload": payload, "citations": citations or [],
            "urgency": urgency, "confidence": float(conf if conf is not None else 1.0), "breakdown": breakdown,
            "needs_human": needs, "reason": reason, "zone_id": zone["id"] if zone else None, "element_id": src.get("element_id")}


def _load_source(conn: sqlite3.Connection, source_type: str, source_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    src = one(conn, f"SELECT * FROM {'flags' if source_type == 'flag' else 'actions'} WHERE id = ?", (source_id,))
    if src is None:
        return None, None
    did = src.get("decision_id") if source_type == "action" else (src["subject_id"] if src.get("subject_type") == "decision" else None)
    return src, (one(conn, "SELECT * FROM decisions WHERE id = ?", (did,)) if did else None)


def create(conn: sqlite3.Connection, pid: str, source_type: str, source_id: str, run_id: str | None = None, *,
           to_role: str | None = None, cc_roles: list[str] | None = None, raised_by: str = "SYSTEM",
           note: str | None = None, skip_roles: set[str] | None = None) -> str | None:
    """Raise a flag or action if routing says so (or if a person raises it to `to_role`). Call inside the
    transaction that wrote the source. Returns the raise id, or None when nothing is raised."""
    src, decision = _load_source(conn, source_type, source_id)
    if src is None:
        return None
    routing = routing_for(conn, pid)
    code = src["code"] if source_type == "flag" else src["type"]
    if to_role:  # a person raised it by hand
        rule = {"to": to_role, "cc": cc_roles or [], "kind": "heads_up", "dispatch": "on_create"}
    else:
        rule = match_rule(routing, source_type, code, src.get("severity"))
        if rule is None:
            return None
    role = _role(rule.get("to"), decision)
    if role is None or (skip_roles and role in skip_roles):
        return None
    dispatch = rule.get("dispatch") or ("on_create" if source_type == "flag" or code in DECISION_REQUESTS else "on_approve")
    if source_type == "flag":
        if src["status"] != "open":
            return None
        status = "queued"
    elif src["status"] == "draft":
        status = "held" if dispatch == "on_approve" else "queued"
    elif src["status"] == "approved" and dispatch == "on_approve":
        status = "queued"
    else:
        return None
    key = f"{source_type}:{source_id}:{role}"
    again = (src.get("reopen_count") or 0) if source_type == "flag" else 0
    earlier = one(conn, "SELECT id, status, closed_reason, closed_at FROM raises WHERE source_type = 'flag' AND source_id = ? "
                        "AND to_role = ? ORDER BY created_at DESC, id DESC LIMIT 1", (source_id, role)) if again else None
    if again:  # the flag was resolved and came back: a new episode gets its own raise, unless one is still open
        if earlier and earlier["status"] in OPEN_STATUSES:
            return earlier["id"] if to_role else None
        key += f":reopen{again}"
    existing = one(conn, "SELECT id FROM raises WHERE dedupe_key = ?", (key,))
    if existing:
        return existing["id"] if to_role else None
    kind = rule.get("kind") or ("heads_up" if source_type == "flag" else "request")
    c = _content(conn, source_type, src, decision, kind, note)
    if again:
        said = (f"Open again: {source_id} was resolved and has come back" +
                (f" (raised before as {earlier['id']}, closed {(earlier['closed_at'] or '')[:10]}: {earlier['closed_reason']})"
                 if earlier else "") + ".")
        c["body"] = said + "\n" + c["body"]
        c["payload"]["reopened"] = {"count": again, "earlier_raise": earlier["id"] if earlier else None}
    contacts = routing.get("contacts") or {}
    ccs = [r for r in (_role(x, decision) for x in rule.get("cc", [])) if r and r != role]
    rid = next_id(conn, "RSE")
    now = now_iso()
    held = status == "held"
    conn.execute(
        "INSERT INTO raises(id, project_id, kind, source_type, source_id, source_code, decision_id, element_id, to_role, to_address, "
        "cc_roles, cc_addresses, channel_hint, urgency, dispatch, subject, body, payload, status, raised_by, webhook_state, "
        "subject_zone_id, confidence, confidence_breakdown, needs_human, needs_human_reason, citations, run_id, created_at, "
        "updated_at, dedupe_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, pid, kind, source_type, source_id, code, (decision or {}).get("id"), c["element_id"], role, contacts.get(role),
         dumps(ccs), dumps([contacts[r] for r in ccs if contacts.get(r)]), routing.get("channel_hint", "mail"), c["urgency"],
         dispatch, c["subject"], c["body"], dumps(c["payload"]), status, raised_by,
         "pending" if status == "queued" and webhook_on() else "off", c["zone_id"], c["confidence"], dumps(c["breakdown"]),
         int(c["needs_human"] or held), "approval_required" if held else c["reason"], dumps(c["citations"]), run_id, now, now, key))
    _event(conn, rid, "raised", raised_by, f"to {role}" + (f" (cc {', '.join(ccs)})" if ccs else ""))
    _event(conn, rid, status, "SYSTEM", "waiting for a person to approve the action in the portal" if held else "ready for Amber")
    return rid


def raise_for_candidate(conn: sqlite3.Connection, pid: str, flag_ids: list[str], action_ids: list[str],
                        run_id: str | None) -> list[str]:
    """Raise what one decision/observation produced. An action's raise already carries its flag's story, so a
    flag isn't raised again to a role that the same candidate's action already reaches."""
    made, roles = [], set()
    for aid in action_ids:
        rid = create(conn, pid, "action", aid, run_id)
        if rid:
            made.append(rid)
            r = one(conn, "SELECT to_role, status FROM raises WHERE id = ?", (rid,))
            if r["status"] == "queued":  # only a raise that goes out now carries the flag's story; a held one waits
                roles.add(r["to_role"])
    for fid in flag_ids:
        rid = create(conn, pid, "flag", fid, run_id, skip_roles=roles)
        if rid:
            made.append(rid)
    return made


def _close(conn: sqlite3.Connection, r: dict[str, Any], reason: str, actor: str, note: str | None) -> None:
    conn.execute("UPDATE raises SET status = 'closed', closed_reason = ?, closed_at = ?, close_note = ?, updated_at = ?, "
                 "needs_human = 0, webhook_state = CASE WHEN webhook_state = 'pending' THEN 'off' ELSE webhook_state END "
                 "WHERE id = ?", (reason, now_iso(), note, now_iso(), r["id"]))
    _event(conn, r["id"], "closed", actor, f"{reason}" + (f": {note}" if note else ""))


def sync_raises(conn: sqlite3.Connection, pid: str) -> list[str]:
    """Bring every open raise in line with its source. Idempotent; call after anything that changes flags or
    actions (approvals, supersessions, reprocessing). Returns ids that changed."""
    changed = []
    for r in rows(conn, f"SELECT * FROM raises WHERE project_id = ? AND status IN ({','.join('?' * len(OPEN_STATUSES))})",
                  (pid, *OPEN_STATUSES)):
        if r["source_type"] == "flag":
            f = one(conn, "SELECT status FROM flags WHERE id = ?", (r["source_id"],))
            if f is None or f["status"] != "open":
                _close(conn, r, "source_resolved", "SYSTEM", f"{r['source_id']} is {f['status'] if f else 'gone'}")
                changed.append(r["id"])
            continue
        a = one(conn, "SELECT status, decided_by_role, decided_at, note FROM actions WHERE id = ?", (r["source_id"],))
        if a is None:
            _close(conn, r, "source_rejected", "SYSTEM", f"{r['source_id']} is gone")
            changed.append(r["id"])
            continue
        if a["status"] == "draft":
            continue
        by = a["decided_by_role"] or "SYSTEM"
        if r["dispatch"] == "on_approve":
            if a["status"] == "approved" and r["status"] == "held":
                body = r["body"] + f"\nApproved in the Amber portal by {by.replace('_', ' ').lower()} on {(a['decided_at'] or now_iso())[:10]}."
                conn.execute("UPDATE raises SET status = 'queued', body = ?, needs_human = 0, needs_human_reason = NULL, updated_at = ?, "
                             "webhook_state = ? WHERE id = ?", (body, now_iso(), "pending" if webhook_on() else "off", r["id"]))
                _event(conn, r["id"], "queued", by, f"{r['source_id']} approved")
                changed.append(r["id"])
            elif a["status"] == "rejected" and r["status"] != "picked_up":
                _close(conn, r, "superseded" if by == "SYSTEM" else "source_rejected", by, a["note"])
                changed.append(r["id"])
        else:
            outcome = "approved" if a["status"] == "approved" else "rejected"
            _close(conn, r, "superseded" if by == "SYSTEM" and outcome == "rejected" else "source_resolved", by,
                   f"{r['source_id']} {outcome} by {by}" + (f" ({a['note']})" if a["note"] else ""))
            changed.append(r["id"])
    return changed


# ------------------------------------------------------------------ what Amber (and the portal) call

class RaiseError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def view(conn: sqlite3.Connection, r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["events"] = rows(conn, "SELECT at, event, actor, note FROM raise_events WHERE raise_id = ? ORDER BY id", (r["id"],))
    r.pop("dedupe_key", None)
    return r


def get(conn: sqlite3.Connection, raise_id: str) -> dict[str, Any]:
    r = one(conn, "SELECT * FROM raises WHERE id = ?", (raise_id,))
    if r is None:
        raise RaiseError(f"Unknown raise {raise_id}", 404)
    return r


def acknowledge(conn: sqlite3.Connection, raise_id: str, picked_up_by: str, external_ref: str | None) -> tuple[dict[str, Any], bool]:
    """queued -> picked_up. Repeating it with the same agent is safe. Returns (raise, already)."""
    if not picked_up_by or not AGENT_RE.fullmatch(picked_up_by):
        raise RaiseError("picked_up_by must name the agent or channel (letters, digits, _ . : -), not a person")
    r = get(conn, raise_id)
    if r["status"] == "picked_up":
        if r["picked_up_by"] != picked_up_by:
            raise RaiseError(f"{raise_id} was already picked up by {r['picked_up_by']}", 409)
        if external_ref and not r["external_ref"]:
            conn.execute("UPDATE raises SET external_ref = ?, updated_at = ? WHERE id = ?", (external_ref, now_iso(), raise_id))
        return get(conn, raise_id), True
    if r["status"] == "held":
        raise RaiseError(f"{raise_id} is waiting for a person to approve {r['source_id']} in the portal; it can't be sent yet", 409)
    if r["status"] == "closed":
        raise RaiseError(f"{raise_id} is closed ({r['closed_reason']}); don't deliver it", 409)
    conn.execute("UPDATE raises SET status = 'picked_up', picked_up_by = ?, picked_up_at = ?, external_ref = ?, updated_at = ? "
                 "WHERE id = ?", (picked_up_by, now_iso(), external_ref, now_iso(), raise_id))
    _event(conn, raise_id, "picked_up", picked_up_by, f"ref {external_ref}" if external_ref else None)
    return get(conn, raise_id), False


def close_by_agent(conn: sqlite3.Connection, raise_id: str, outcome: str, by: str, note: str | None) -> tuple[dict[str, Any], bool]:
    """Amber reports delivery. delivered -> closed (done_by_amber); failed -> back to queued for a retry.
    It never resolves the flag or action behind the raise."""
    if outcome not in {"delivered", "failed"}:
        raise RaiseError("outcome must be delivered or failed")
    if not by or not AGENT_RE.fullmatch(by):
        raise RaiseError("by must name the agent or channel, not a person")
    r = get(conn, raise_id)
    if r["status"] == "closed":
        if r["closed_reason"] == "done_by_amber" and outcome == "delivered":
            return r, True
        raise RaiseError(f"{raise_id} is already closed ({r['closed_reason']})", 409)
    if r["status"] == "held":
        raise RaiseError(f"{raise_id} is waiting for approval; it can't have been delivered", 409)
    if outcome == "delivered":
        _close(conn, r, "done_by_amber", by, note)
    else:
        conn.execute("UPDATE raises SET status = 'queued', picked_up_by = NULL, picked_up_at = NULL, updated_at = ?, "
                     "webhook_state = ? WHERE id = ?", (now_iso(), "pending" if webhook_on() else "off", raise_id))
        _event(conn, raise_id, "delivery_failed", by, note)
    return get(conn, raise_id), False


def manual(conn: sqlite3.Connection, pid: str, flag_id: str, to_role: str, by_role: str, note: str | None,
           cc_roles: list[str] | None = None) -> str:
    """A person raises an open flag to a role from the portal."""
    for r in [to_role, by_role, *(cc_roles or [])]:
        if not r or not ROLE_RE.fullmatch(r):
            raise RaiseError("roles must be role labels like PROCUREMENT_LEAD (no personal names)")
    f = one(conn, "SELECT status, project_id FROM flags WHERE id = ?", (flag_id,))
    if f is None or f["project_id"] != pid:
        raise RaiseError(f"Unknown flag {flag_id}", 404)
    if f["status"] != "open":
        raise RaiseError(f"{flag_id} is {f['status']}; only open flags can be raised", 409)
    rid = create(conn, pid, "flag", flag_id, None, to_role=to_role, cc_roles=cc_roles, raised_by=by_role, note=note)
    if rid is None:
        raise RaiseError(f"{flag_id} couldn't be raised", 409)
    return rid
