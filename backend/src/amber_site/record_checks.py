"""Checks on the project's own records (orders, deliveries, schedule), kept as flags so Amber sees them over MCP.

Amber is a procurement agent: a delivery that will miss the work it is for is the most useful thing the site records
can tell it, and until now it was visible only on the map. Two flags come from the records alone, no model:

  LATE_DELIVERY           an order line not fully received that
                            - is promised after the earliest schedule task that needs its tag starts ("late for need"):
                              warning up to 14 days late, critical beyond (the Ideal map's own rule, src/sitemap/compiler.py), or
                            - is past its promised date on the project's clock ("overdue"): the vendor slipped. Critical
                              once the work that needs it has started, a warning before. No new arrival date is ever made
                              up; the flag says none is on record and asks procurement for one.
  SCHEDULE_ZONE_MISMATCH  a schedule task plans a tagged element in a room other than the one it is drawn in (elements a
                          site decision moved are left to SCHEDULE_ZONE_STALE, which the pipeline raises).

`sync_record_flags` recomputes both and brings the flags table in line: a new problem opens a flag (and a raise, through
routing.yaml), a changed one is updated in place, one that has gone away is resolved, and one that comes back reopens.
Call it after anything that changes orders, deliveries, approvals or the clock: seeding, each processed capture, each
approval, and server start. Never from a read path.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from .db import dumps, next_id, now_iso, one, project_today, rows
from .normalize import norm_code
from .resolve import element_position

LATE_CRITICAL_DAYS = 14
# planning and procurement issues: real, but they make a spot "check", never "stop", and never the room's most serious
# site issue (the SB-2 board being late doesn't make room 304 unsafe to enter)
PLAN_FLAGS = ("LATE_DELIVERY", "SCHEDULE_ZONE_MISMATCH")


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days


def lateness(promised: str | None, need_start: str | None, outstanding: float, today: str) -> dict[str, Any] | None:
    """Is this order line late? None when it is on time, fully received, or has no promised date."""
    if outstanding <= 1e-9 or not promised:
        return None
    late = max(0, _days(promised, need_start)) if need_start else 0
    overdue = max(0, _days(today, promised))
    if not late and not overdue:
        return None
    started = bool(need_start) and need_start[:10] <= today[:10]
    critical = late > LATE_CRITICAL_DAYS or (overdue > 0 and started)
    return {"days_late_for_need": late, "days_overdue": overdue, "need_started": started,
            "severity": "critical" if critical else "warning"}


def _today(conn: sqlite3.Connection, pid: str) -> str:
    return project_today(conn, pid) or now_iso()[:10]


def need_tasks(conn: sqlite3.Connection, pid: str) -> dict[str, dict[str, Any]]:
    """The earliest schedule task that needs each tag."""
    out: dict[str, dict[str, Any]] = {}
    for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ? AND start IS NOT NULL ORDER BY start, code", (pid,)):
        for tag in t["tags"]:
            out.setdefault(norm_code(tag), t)
    return out


def delivery_status(conn: sqlite3.Connection, pid: str) -> list[dict[str, Any]]:
    """Every order line with what has arrived, the work that needs it and whether it is late (one rule, used by the
    flag, check_inventory and RFI answers alike)."""
    from .inventory import _order_changes
    today, need = _today(conn, pid), need_tasks(conn, pid)
    approved, _ = _order_changes(conn, pid)
    got: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for d in rows(conn, "SELECT * FROM delivery_lines WHERE project_id = ? AND po_number IS NOT NULL ORDER BY received_at", (pid,)):
        if d["line_no"] is not None:
            got.setdefault((norm_code(d["po_number"]), int(d["line_no"])), []).append(d)
    out = []
    for ol in rows(conn, "SELECT * FROM order_lines WHERE project_id = ? ORDER BY po_number, line_no", (pid,)):
        k = (norm_code(ol["po_number"]), int(ol["line_no"]))
        ordered = approved[k]["to_qty"] if k in approved else float(ol["qty"] or 0)
        deliveries = got.get(k, [])
        received = sum(float(d["qty_received"] or 0) for d in deliveries)
        task = need.get(norm_code(ol["tag"])) if ol["tag"] else None
        out.append({"order_line": ol, "ordered": ordered, "received": received, "outstanding": max(0.0, ordered - received),
                    "deliveries": deliveries, "task": task, "today": today,
                    "late": lateness(ol["promised_date"], task["start"] if task else None, max(0.0, ordered - received), today)})
    return out


def late_sentence(s: dict[str, Any]) -> str:
    """One plain sentence for a late line, as the flag, the RFI answer and the room brief all say it."""
    ol, late, task, u = s["order_line"], s["late"], s["task"], s["order_line"]["unit"] or ""
    what = f"{ol['tag'] or ol['description']} ({ol['po_number']} line {ol['line_no']}, {ol['vendor']})"
    got = f"{s['received']:g} of {s['ordered']:g} {u} received".replace("  ", " ")
    need = f"{task['code']} {task['name']} needs it from {task['start']}" if task else "no schedule task names it"
    if late["days_overdue"]:
        return (f"{what} was promised {ol['promised_date']} and is {late['days_overdue']} day(s) overdue ({got}); {need}. "
                "No new delivery date is on record.")
    return f"{what} is promised {ol['promised_date']}, {late['days_late_for_need']} day(s) after {need} ({got})."


def _desired(conn: sqlite3.Connection, pid: str) -> dict[str, dict[str, Any]]:
    """The record flags that should be open now, by dedupe key."""
    from .resolve import get_element
    want: dict[str, dict[str, Any]] = {}
    for s in delivery_status(conn, pid):
        if not s["late"]:
            continue
        ol, task = s["order_line"], s["task"]
        el = get_element(conn, f"{pid}:{ol['tag']}") if ol["tag"] else None
        vendor = ol["vendor"] or "the vendor"
        want[f"LATE_DELIVERY:{ol['id']}"] = {
            "code": "LATE_DELIVERY", "severity": s["late"]["severity"], "subject_type": "order_line", "subject_id": ol["id"],
            "element": el, "message": late_sentence(s),
            "suggested_action": (f"Ask {vendor} for a firm delivery date" if s["late"]["days_overdue"] else f"Ask {vendor} to expedite")
                                + (f"; if it can't arrive before {task['start']}, tell the planner about {task['code']}." if task else "."),
            "reason": "overdue" if s["late"]["days_overdue"] else "late_for_need",
            "citations": [ol["citation"], *([task["citation"]] if task else []), *(d["citation"] for d in s["deliveries"][:2])]}
    moved = {r["element_id"] for r in rows(conn, "SELECT element_id FROM decisions WHERE project_id = ? AND change_kind = 'move' "
                                                 "AND status NOT IN ('rejected', 'superseded') AND element_id IS NOT NULL", (pid,))}
    zones = {z["id"]: f"{z['name']} {z['code']}" for z in rows(conn, "SELECT id, code, name FROM zones WHERE project_id = ?", (pid,))}
    for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ? AND zone_id IS NOT NULL ORDER BY code", (pid,)):
        for tag in t["tags"]:
            el = one(conn, "SELECT * FROM elements WHERE project_id = ? AND tag = ?", (pid, tag))
            if el is None or el["id"] in moved or el["zone_id"] == t["zone_id"]:
                continue
            want[f"SCHEDULE_ZONE_MISMATCH:{t['id']}:{el['id']}"] = {
                "code": "SCHEDULE_ZONE_MISMATCH", "severity": "warning", "subject_type": "schedule_task", "subject_id": t["id"],
                "element": el, "reason": "schedule_mismatch",
                "message": f"Schedule task {t['code']} ({t['name']}) plans {tag} in {zones.get(t['zone_id'])}, but {tag} is drawn in "
                           f"{zones.get(el['zone_id'])} on {el['drawing_ref']}.",
                "suggested_action": f"Ask the planner which is right: the schedule or {el['drawing_ref']}.",
                "citations": [t["citation"], el["citation"]]}
    return want


def sync_record_flags(conn: sqlite3.Connection, pid: str) -> dict[str, int]:
    """Open, update, resolve or reopen the record flags so they match the records now. Call inside a transaction."""
    from . import raises as R
    want = _desired(conn, pid)
    have = {r["dedupe_key"]: r for r in rows(conn, f"SELECT * FROM flags WHERE project_id = ? AND code IN ({','.join('?' * len(PLAN_FLAGS))})",
                                             (pid, *PLAN_FLAGS)) if r["dedupe_key"]}
    counts = {"opened": 0, "updated": 0, "resolved": 0}
    for key, f in want.items():
        el, row = f["element"], have.get(key)
        pos = element_position(conn, el) if el else {"zone_id": None, "x": None, "y": None}
        if row is None:
            fid = next_id(conn, "FLG")
            conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, message, "
                         "suggested_action, subject_zone_id, subject_x, subject_y, confidence, needs_human, needs_human_reason, "
                         "citations, run_id, created_at, dedupe_key) VALUES (?,?,?,?, 'open', ?,?,?,?,?,?,?,?, 0.95, 1, ?,?, NULL, ?,?)",
                         (fid, pid, f["code"], f["severity"], f["subject_type"], f["subject_id"], el["id"] if el else None,
                          f["message"], f["suggested_action"], pos["zone_id"], pos["x"], pos["y"], f["reason"],
                          dumps(f["citations"]), now_iso(), key))
            R.create(conn, pid, "flag", fid)
            counts["opened"] += 1
        elif row["status"] != "open" or row["message"] != f["message"] or row["severity"] != f["severity"]:
            conn.execute("UPDATE flags SET status = 'open', severity = ?, message = ?, suggested_action = ?, needs_human_reason = ?, "
                         "citations = ?, reopen_count = reopen_count + ? WHERE id = ?",
                         (f["severity"], f["message"], f["suggested_action"], f["reason"], dumps(f["citations"]),
                          int(row["status"] != "open"), row["id"]))
            if row["status"] != "open":
                R.create(conn, pid, "flag", row["id"])
            counts["updated"] += 1
    for key, row in have.items():
        if key not in want and row["status"] == "open":
            conn.execute("UPDATE flags SET status = 'resolved' WHERE id = ?", (row["id"],))
            counts["resolved"] += 1
    R.sync_raises(conn, pid)
    return counts
