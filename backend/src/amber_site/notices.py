"""Notices: what the site tells the workers' phones (Eyes of Amber), the other way from a capture.

A decision is only useful on site once the people doing the work know it. Raises (raises.py) carry a flag or an
action to an office role for Amber to deliver; notices carry the outcome back to the floor:

  decision   A person approved or rejected an action. The phone that sent the capture behind it is told, and so is
             every phone in the room it is about (both rooms for a move), unless the action is office-only
             (orders, vendors): then only the sender hears.
  stop       A critical problem is open in a room (drill strike risk, a unit installed against a move decision, the
             wrong unit at a location...). Every phone in that room is told to hold that work, with the reason and
             what to do. Critical flags that are office business (a late delivery, stock, the schedule) are not
             sent to phones: they reach a role as a raise.
  retake     The portal couldn't read a photo it accepted (ILLEGIBLE, or a field too unclear to trust). The phone
             that sent it is asked to retake it, with the reason.
  message    A person on the dashboard wrote to the phones in a room, or to all of them.

Rules:
  * Phones are addressed by their random device ID and by the room a worker picked, never by a name. The room
    comes with each poll and is not stored, so the server keeps no record of where a phone has been. The only
    thing stored about a phone is that it tapped "Got it" on a notice (notice_reads), so the dashboard can show
    who has seen a stop.
  * Built by code from the records (`sync_notices`), idempotent on dedupe_key, so it is safe to run on every
    poll and it picks up flags from every path that opens one (pipeline, drill checks, installs, RFIs, site watch).
  * A notice is never a decision: approving still happens only in the dashboard, by a person.
  * A stop notice reports whether its problem is still open, so the phone can show it as cleared.
  * Delivery is a pull: the phone polls GET /api/projects/{id}/notices (every 15 s while open, about every 15 min
    in the background). The portal runs on a laptop behind a tunnel, so there is no push service to call.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from .db import next_id, now_iso, one, rows, tx

DEVICE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{2,39}")
# action types whose outcome is office business: the sender hears, the room doesn't
OFFICE_ONLY = {"order_change", "procurement_request", "vendor_notice"}
# Critical flags about orders, deliveries, the schedule, stock or paperwork are office business (they reach a role
# as a raise). Every other critical flag pinned to a room means work there must not go ahead as it is.
OFFICE_FLAGS = {"LATE_DELIVERY", "SHORT_DELIVERY", "DELIVERY_LOCATION_MISMATCH", "SCHEDULE_ZONE_STALE",
                "SCHEDULE_ZONE_MISMATCH", "NOT_IN_INVENTORY", "INSUFFICIENT_STOCK", "RFI_OPEN", "NOT_READ",
                "PROCESSING_FAILED", "ILLEGIBLE"}
_OFFICE_SQL = ", ".join(f"'{c}'" for c in sorted(OFFICE_FLAGS))
MAX_TEXT = 600


def _zone(conn: sqlite3.Connection, zid: str | None) -> dict[str, Any] | None:
    return one(conn, "SELECT id, code, name FROM zones WHERE id = ?", (zid,)) if zid else None


def _room(z: dict[str, Any] | None) -> str:
    return f"{z['name']} {z['code']}" if z else "the site"


def _capture_of(conn: sqlite3.Connection, decision_id: str | None, flag: dict[str, Any] | None) -> dict[str, Any] | None:
    """The capture a decision or flag came from, so its sender can be told."""
    cid = None
    if decision_id:
        d = one(conn, "SELECT capture_id FROM decisions WHERE id = ?", (decision_id,))
        cid = d and d["capture_id"]
    if not cid and flag:
        st, sid = flag.get("subject_type"), flag.get("subject_id")
        if st == "capture":
            cid = sid
        elif st in {"decision", "observation"}:
            r = one(conn, f"SELECT capture_id FROM {st}s WHERE id = ?", (sid,))
            cid = r and r["capture_id"]
    return one(conn, "SELECT id, device_id, kind, title, captured_zone_id, captured_at FROM captures WHERE id = ?",
               (cid,)) if cid else None


def _sentence(text: str) -> str:
    text = (text or "").strip()
    return text if not text or text[-1] in ".!?" else text + "."


def _phone(device_id: str | None) -> str | None:
    """Only real phone IDs are worth addressing (not the web form's shared label, not empty)."""
    return device_id if device_id and DEVICE_RE.fullmatch(device_id) and device_id != "WEB-FORM" else None


def _add(conn: sqlite3.Connection, pid: str, *, key: str, kind: str, urgency: str, title: str, body: str,
         source_type: str | None, source_id: str | None, zones: list[str], device_id: str | None = None,
         all_phones: bool = False, sent_by: str = "SYSTEM") -> str | None:
    if conn.execute("SELECT 1 FROM notices WHERE dedupe_key = ?", (key,)).fetchone():
        return None
    zones = list(dict.fromkeys(z for z in zones if z))
    if not zones and not device_id and not all_phones:
        return None  # nobody on site to tell
    nid = next_id(conn, "NTC")
    conn.execute("INSERT INTO notices(id, project_id, kind, urgency, title, body, source_type, source_id, device_id, "
                 "all_phones, sent_by, created_at, dedupe_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (nid, pid, kind, urgency, title[:160], body[:MAX_TEXT], source_type, source_id, device_id,
                  int(all_phones), sent_by, now_iso(), key))
    for z in zones:
        conn.execute("INSERT OR IGNORE INTO notice_zones(notice_id, zone_id) VALUES (?, ?)", (nid, z))
    return nid


def _decided(conn: sqlite3.Connection, pid: str) -> list[str]:
    made = []
    for a in rows(conn, "SELECT a.* FROM actions a WHERE a.project_id = ? AND a.status IN ('approved', 'rejected') "
                        "AND a.type != 'retake_photo' AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.dedupe_key = 'decided:' || a.id) ORDER BY a.decided_at, a.id",
                  (pid,)):
        flag = one(conn, "SELECT * FROM flags WHERE id = ?", (a["flag_id"],)) if a["flag_id"] else None
        dec = one(conn, "SELECT summary, subject_zone_id, target_zone_id FROM decisions WHERE id = ?",
                  (a["decision_id"],)) if a["decision_id"] else None
        cap = _capture_of(conn, a["decision_id"], flag)
        zones = [] if a["type"] in OFFICE_ONLY else \
            [(dec or {}).get("subject_zone_id"), (dec or {}).get("target_zone_id"), (flag or {}).get("subject_zone_id")]
        ok = a["status"] == "approved"
        what = _sentence((dec or {}).get("summary") or (flag or {}).get("message") or a["title"])
        if ok:
            body = f"{what} Approved by {a['decided_by_role']}. Work to this from now on."
        else:
            body = f"{what} Not approved by {a['decided_by_role']}. Keep to the current drawing and plan."
        if a.get("note"):
            body += f" Note: {a['note']}"
        nid = _add(conn, pid, key=f"decided:{a['id']}", kind="decision", urgency="normal",
                   title=("Approved: " if ok else "Not approved: ") + a["title"], body=body, source_type="action",
                   source_id=a["id"], zones=zones, device_id=_phone((cap or {}).get("device_id")))
        if nid:
            made.append(nid)
    return made


def _stops(conn: sqlite3.Connection, pid: str) -> list[str]:
    from .raises import FLAG_TITLES

    made = []
    for f in rows(conn, "SELECT * FROM flags f WHERE f.project_id = ? AND f.status = 'open' AND f.severity = 'critical' "
                        f"AND f.subject_zone_id IS NOT NULL AND f.code NOT IN ({_OFFICE_SQL}) AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.dedupe_key = "
                        "'stop:' || f.id) ORDER BY f.created_at, f.id", (pid,)):
        z = _zone(conn, f["subject_zone_id"])
        body = f["message"] + (f" What to do: {f['suggested_action']}" if f.get("suggested_action") else "")
        nid = _add(conn, pid, key=f"stop:{f['id']}", kind="stop", urgency="critical",
                   title=f"Hold work in {_room(z)}: {FLAG_TITLES.get(f['code'], f['code'].replace('_', ' ').capitalize())}",
                   body=body, source_type="flag", source_id=f["id"], zones=[f["subject_zone_id"]])
        if nid:
            made.append(nid)
    return made


def _retakes(conn: sqlite3.Connection, pid: str) -> list[str]:
    made = []
    cands = rows(conn, "SELECT a.id, a.decision_id, a.flag_id, a.payload FROM actions a WHERE a.project_id = ? "
                       "AND a.type = 'retake_photo' AND a.status = 'draft' AND NOT EXISTS (SELECT 1 FROM notices n "
                       "WHERE n.dedupe_key = 'retake:' || a.id) ORDER BY a.id", (pid,))
    for a in cands:
        flag = one(conn, "SELECT * FROM flags WHERE id = ?", (a["flag_id"],)) if a["flag_id"] else None
        cap = _capture_of(conn, a["decision_id"], flag)
        device = _phone((cap or {}).get("device_id"))
        if not cap or not device:
            continue
        z = _zone(conn, cap.get("captured_zone_id"))
        unclear = (a.get("payload") or {}).get("unclear")
        why = _sentence((flag or {}).get("message") or (f"The {unclear} couldn't be read" if unclear else "It couldn't be read"))
        todo = (flag or {}).get("suggested_action") or "Retake it closer, holding still, with less glare."
        nid = _add(conn, pid, key=f"retake:{a['id']}", kind="retake", urgency="normal",
                   title=f"Retake your photo from {_room(z)}" if z else "Retake your photo",
                   body=f"{why} {todo}", source_type="action", source_id=a["id"], zones=[], device_id=device)
        if nid:
            made.append(nid)
    return made


_PENDING = (
    "SELECT 1 FROM actions a WHERE a.project_id = :p AND a.status IN ('approved', 'rejected') AND a.type != 'retake_photo' "
    "AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.dedupe_key = 'decided:' || a.id) "
    "UNION ALL SELECT 1 FROM flags f WHERE f.project_id = :p AND f.status = 'open' AND f.severity = 'critical' "
    f"AND f.subject_zone_id IS NOT NULL AND f.code NOT IN ({_OFFICE_SQL}) "
    "AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.dedupe_key = 'stop:' || f.id) "
    "UNION ALL SELECT 1 FROM actions a WHERE a.project_id = :p AND a.type = 'retake_photo' AND a.status = 'draft' "
    "AND NOT EXISTS (SELECT 1 FROM notices n WHERE n.dedupe_key = 'retake:' || a.id) LIMIT 1")


def sync_notices(conn: sqlite3.Connection, pid: str) -> list[str]:
    """Create the notices the records call for and haven't got yet. Runs on every poll, so when there is nothing
    new it only reads (no write lock). A retake whose photo came from no phone is checked again each time; cheap."""
    if not conn.execute(_PENDING, {"p": pid}).fetchone():
        return []
    with tx(conn):
        return _decided(conn, pid) + _stops(conn, pid) + _retakes(conn, pid)


def send_message(conn: sqlite3.Connection, pid: str, role: str, body: str, zone_id: str | None,
                 title: str | None = None, urgent: bool = False) -> str:
    """A person writes to the phones in one room, or to every phone on the project."""
    z = _zone(conn, zone_id)
    with tx(conn):
        nid = _add(conn, pid, key=f"message:{uuid.uuid4().hex}", kind="message", urgency="critical" if urgent else "normal",
                   title=(title or f"From the {role.replace('_', ' ').lower()}")[:160], body=body.strip(),
                   source_type=None, source_id=None, zones=[zone_id] if zone_id else [], all_phones=zone_id is None,
                   sent_by=role)
    if nid is None:
        raise ValueError("message has no recipients")
    return nid


def _decorate(conn: sqlite3.Connection, items: list[dict[str, Any]], device_id: str | None) -> list[dict[str, Any]]:
    for n in items:
        zs = rows(conn, "SELECT z.code, z.name FROM notice_zones nz JOIN zones z ON z.id = nz.zone_id WHERE nz.notice_id = ? "
                        "ORDER BY z.code", (n["id"],))
        n["rooms"] = zs
        n["all_phones"] = bool(n["all_phones"])
        n["still_open"] = True
        if n["source_type"] == "flag":
            f = one(conn, "SELECT status FROM flags WHERE id = ?", (n["source_id"],))
            n["still_open"] = bool(f and f["status"] == "open")
        elif n["kind"] == "retake":
            a = one(conn, "SELECT status FROM actions WHERE id = ?", (n["source_id"],))
            n["still_open"] = bool(a and a["status"] == "draft")
        reads = rows(conn, "SELECT device_id, read_at FROM notice_reads WHERE notice_id = ? ORDER BY read_at", (n["id"],))
        n["seen_by"] = len(reads)
        if device_id:
            n["seen"] = any(r["device_id"] == device_id for r in reads)
        else:
            n["seen_by_devices"] = [r["device_id"] for r in reads]
    return items


def for_phone(conn: sqlite3.Connection, pid: str, device_id: str, zone_id: str | None, after: int = 0,
              limit: int = 50) -> list[dict[str, Any]]:
    """What this phone should see: notices for it, for the room it says it is in, or for every phone. Oldest first
    after the cursor `after` (a notice's seq), so the phone can page forward and never miss one."""
    items = rows(conn, "SELECT n.* FROM notices n WHERE n.project_id = ? AND n.seq > ? AND (n.device_id = ? OR n.all_phones = 1 "
                       "OR EXISTS (SELECT 1 FROM notice_zones nz WHERE nz.notice_id = n.id AND nz.zone_id = ?)) "
                       "ORDER BY n.seq LIMIT ?", (pid, after, device_id, zone_id or "-", limit))
    return _decorate(conn, items, device_id)


def all_for_project(conn: sqlite3.Connection, pid: str, limit: int = 100) -> list[dict[str, Any]]:
    items = rows(conn, "SELECT * FROM notices WHERE project_id = ? ORDER BY seq DESC LIMIT ?", (pid, limit))
    return _decorate(conn, items, None)


def mark_read(conn: sqlite3.Connection, notice_id: str, device_id: str) -> bool:
    """A phone tapped "Got it". Returns False when it had already."""
    with tx(conn):
        cur = conn.execute("INSERT OR IGNORE INTO notice_reads(notice_id, device_id, read_at) VALUES (?,?,?)",
                           (notice_id, device_id, now_iso()))
    return cur.rowcount == 1
