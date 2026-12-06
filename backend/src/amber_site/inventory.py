"""Inventory for contextual intelligence: what we've ordered, what has arrived, what's spoken for, and what's
free on site. Computed from reference data and the decision log on every call (nothing cached, nothing
model-made), so it can't drift from the records it cites.

  ordered     order_lines.qty, or the to_qty of the latest *approved* order_change for that line
  received    delivery_lines (seeded + read from delivery-note photos)
  allocated   each order line is for something already planned: a tagged element, or the designed run of a
              bulk material. So an order line is spare only when more arrived than was ordered.
  in_stock    stock.csv (the site store), minus quantities reserved by issue_from_stock actions (draft or approved)
  free        free stock + spare received

`check_need()` answers "we need N of X here": in stock, insufficient, not in inventory, or "can't tell what X
is / what size". Only a confidently identified item with a size and quantity can come back not_in_inventory;
everything else asks a person. A wrong procurement request is worse than a question.
"""

from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .db import now_iso, one, project_today, rows
from .normalize import norm_code, simplify_text
from .record_checks import lateness, need_tasks
from .resolve import element_position
from .vocab import convert

_ITEMS = Path(__file__).parent / "vocab" / "items.yaml"


@lru_cache(maxsize=1)
def item_types() -> dict[str, dict[str, Any]]:
    return yaml.safe_load(_ITEMS.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _synonyms() -> list[tuple[str, str, re.Pattern]]:
    out = []
    for key, spec in item_types().items():
        for syn in {spec["label"], *spec.get("synonyms", [])}:
            s = simplify_text(syn)
            alt = r"\s+".join(re.escape(w) for w in s.split())
            out.append((s, key, re.compile(rf"\b{alt}(?:s|es)?\b")))
    return sorted(out, key=lambda t: -len(t[0]))


def identify_item(text: str | None) -> tuple[str, str] | None:
    """'one 32 amp isolator' -> ('isolator', 'isolator'). A longer synonym covers the words inside it ('cable tray' is
    not also 'cable'); two different item types named apart ('generator cable', 'socket outlet cable') -> None, as is
    an unknown item: which one is meant is never guessed."""
    found = _named(text)
    return found[0] if len({k for k, _ in found}) == 1 else None


def _named(text: str | None) -> list[tuple[str, str]]:
    simple, found, taken = simplify_text(text or ""), [], []
    for syn, key, pat in _synonyms():  # longest first
        for m in pat.finditer(simple):
            if not any(a <= m.start() and m.end() <= b for a, b in taken):
                taken.append((m.start(), m.end()))
                found.append((key, syn))
    return found


def unclear_reason(text: str | None) -> str:
    """Why an item wasn't identified, in words: two kinds named, or a kind we don't know."""
    kinds = list(dict.fromkeys(item_types()[k]["label"] for k, _ in _named(text)))
    if len(kinds) > 1:
        return f"'{text}' names more than one kind of item ({', '.join(kinds)}) and which one is meant isn't guessed"
    return f"'{text}' isn't an item type we know"


_RATING = re.compile(r"\b(\d+(?:\.\d+)?)\s*(amps?|a|kva|kw|mm2?|sq\s?mm|core|pole|way|gang)\b")


def item_in_line(text: str | None) -> str | None:
    """The item an install names, read from the spoken line when the model left it out. Only one known item type may
    be in the line ('2 socket outlets ..., 16 amp wale' -> '16 amp socket outlet'), else None. The rating is kept
    only when exactly one is said, and only if its digits are in the line as spoken ('one thirty two amp' is left for
    check_need to ask about, not read as 33 A), so a size is never picked for the speaker."""
    simple = simplify_text(text or "")
    keys = {key for _, key, pat in _synonyms() if pat.search(simple)}
    if len(keys) != 1:
        return None
    label = item_types()[keys.pop()]["label"]
    said = set(re.findall(r"\d+(?:\.\d+)?", text or ""))
    ratings = {f"{n} {u}" for n, u in _RATING.findall(simple) if n in said}
    return f"{ratings.pop()} {label}" if len(ratings) == 1 else label


def strip_count(text: str) -> str:
    """'two 32 amp isolators' -> '32 amp isolators': a leading count isn't part of the item's size. A leading
    number followed by a unit ('32 amp isolator', '300 mm tray') is the size and stays."""
    from .normalize import words_to_numbers
    from .vocab import UNIT_ALIASES
    t = words_to_numbers(text).strip()
    # a count right before the size: 'two 63 amp isolators' -> '2 63 amp ...', '2 x 63 A isolators'
    m = re.match(r"^\d+(?:\.\d+)?\s*(?:[x×]\s*)?(?=\d)", t)
    if m and m.end() > 0 and not t[m.end() - 1:m.end()].isdigit():
        return t[m.end():].strip()
    # a count before a word that isn't a unit: 'two isolators', '3 sockets' (but '32 amp ...', '4 core ...' stay)
    m = re.match(r"^(\d+(?:\.\d+)?)\s+([A-Za-z]+)", t)
    if m and m.group(2).lower() not in UNIT_ALIASES and m.group(2).lower() not in {"pole", "core", "way", "gang"}:
        return t[m.end(1):].strip()
    return t


# a number and the unit said with it. Lengths are compared in mm (30 cm = 0.3 m = 300 mm); a size in one unit never
# matches the same digits in another (63 kW is not 63 A, 63 mm is not 63 A)
_SIZE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(mm2|sq\s?mm|mm|millimet(?:re|er)s?|cm|centimet(?:re|er)s?|m|met(?:re|er)s?|mtrs?|"
                   r"ft|feet|foot|ka|amps?|amperes?|a|kva|va|kw|w|kv|v|cores?|poles?|ways?|gangs?)\b")
_UNIT_TO = {"mm2": ("mm2", 1.0), "sq mm": ("mm2", 1.0), "sqmm": ("mm2", 1.0),
            "mm": ("mm", 1.0), "cm": ("mm", 10.0), "m": ("mm", 1000.0), "ft": ("mm", 304.8),
            "ka": ("a", 1000.0), "a": ("a", 1.0), "kva": ("kva", 1.0), "va": ("kva", 0.001), "kw": ("kw", 1.0),
            "w": ("kw", 0.001), "kv": ("v", 1000.0), "v": ("v", 1.0),
            "core": ("core", 1.0), "pole": ("pole", 1.0), "way": ("way", 1.0), "gang": ("gang", 1.0)}


_UNIT_SAY = {"a": "A", "kva": "kVA", "kw": "kW", "v": "V", "mm2": "mm²"}


def _unit_key(u: str) -> str:
    u = re.sub(r"\s+", " ", u.lower())
    if u.startswith("millimet"):
        return "mm"
    if u.startswith("centimet"):
        return "cm"
    if u.startswith("met") or u.startswith("mtr"):
        return "m"
    if u in {"feet", "foot"}:
        return "ft"
    if u.startswith("amp"):
        return "a"
    return {"cores": "core", "poles": "pole", "ways": "way", "gangs": "gang"}.get(u, u)


def _g(v: float) -> str:
    return f"{round(v, 3):g}"


def numbers(text: str | None) -> set[str]:
    """Sizes in a description, after number words become digits: each number said with a unit becomes that size in a
    common unit ('thirty two amp' -> {'32a', '32'}, '30 cm' -> {'300mm', '300'}), plus the bare number so an ask with
    no unit ('isolator 63') or a model number ('EMT-25') still lines up. Compare with `want <= have`: a unit said in
    the ask must be on the row in the same unit, so '63 kW' never matches a 63 A isolator."""
    simple = simplify_text(text or "")
    out: set[str] = set()
    spans = []
    for m in _SIZE.finditer(simple):
        unit, factor = _UNIT_TO[_unit_key(m.group(2))]
        v = float(m.group(1)) * factor
        out |= {f"{_g(v)}{unit}", _g(v)}
        spans.append((m.start(), m.end()))
    for m in re.finditer(r"\d+(?:\.\d+)?", simple):
        if not any(a <= m.start() < b for a, b in spans):
            out.add(m.group().rstrip("."))
    return out


def size_units(text: str | None) -> set[str]:
    """The units sizes are given in ('63 A 3-pole' -> {'a', 'pole'})."""
    return {_UNIT_TO[_unit_key(m.group(2))][0] for m in _SIZE.finditer(simplify_text(text or ""))}


def kinds(itype: str, text: str | None) -> set[str]:
    """Kinds of an item type named in a description, from the `kinds` words in items.yaml ('PVC conduit' -> {'pvc'},
    'EMT conduit 25 mm' -> {'emt'}, 'cable ladder' -> {'ladder'}). A different kind is a different thing."""
    simple = simplify_text(text or "")
    out = set()
    for kind, words in (item_types()[itype].get("kinds") or {}).items():
        for w in words:
            alt = r"\s+".join(re.escape(x) for x in simplify_text(w).split())
            if re.search(rf"\b{alt}(?:s|es)?\b", simple):
                out.add(kind)
                break
    return out


def _fmt(v: float | None) -> str:
    return "0" if not v else f"{v:g}"


# ------------------------------------------------------------------ the ledger

def _order_changes(conn: sqlite3.Connection, pid: str) -> tuple[dict[tuple[str, int], dict], dict[tuple[str, int], dict]]:
    """Latest approved and latest pending order_change per (PO, line)."""
    approved: dict[tuple[str, int], dict] = {}
    pending: dict[tuple[str, int], dict] = {}
    for a in rows(conn, "SELECT id, status, payload, decided_at, created_at FROM actions WHERE project_id = ? "
                        "AND type = 'order_change' AND status IN ('approved', 'draft') ORDER BY COALESCE(decided_at, created_at), id",
                  (pid,)):
        p = a["payload"] or {}
        if p.get("po_number") is None or p.get("line_no") is None or p.get("to_qty") is None:
            continue
        key = (norm_code(p["po_number"]), int(p["line_no"]))
        (approved if a["status"] == "approved" else pending)[key] = {"action_id": a["id"], "to_qty": float(p["to_qty"])}
    return approved, pending


def _reservations(conn: sqlite3.Connection, pid: str, exclude_subject: str | None = None) -> dict[str, float]:
    """Stock reserved by issue_from_stock actions that are drafted or approved (rejected ones give it back)."""
    out: dict[str, float] = {}
    for a in rows(conn, "SELECT payload, decision_id FROM actions WHERE project_id = ? AND type = 'issue_from_stock' "
                        "AND status IN ('draft', 'approved')", (pid,)):
        if exclude_subject and a["decision_id"] == exclude_subject:
            continue
        for part in (a["payload"] or {}).get("from_stock", []):
            out[part["stock_item_id"]] = out.get(part["stock_item_id"], 0.0) + float(part["qty"])
    return out


def _received(conn: sqlite3.Connection, pid: str) -> dict[tuple[str, int], float]:
    out: dict[tuple[str, int], float] = {}
    for d in rows(conn, "SELECT po_number, line_no, COALESCE(SUM(qty_received), 0) AS q FROM delivery_lines "
                        "WHERE project_id = ? AND po_number IS NOT NULL GROUP BY po_number, line_no", (pid,)):
        if d["line_no"] is not None:
            out[(norm_code(d["po_number"]), int(d["line_no"]))] = float(d["q"])
    return out


def _key(model_no: str | None, description: str, unit: str | None) -> str:
    return norm_code(model_no) if model_no else f"{simplify_text(description)}|{unit or ''}"


def ledger(conn: sqlite3.Connection, pid: str, *, exclude_subject: str | None = None) -> list[dict[str, Any]]:
    """One row per item (model number, else description + unit), orders and site stock together."""
    approved, pending = _order_changes(conn, pid)
    received = _received(conn, pid)
    reserved = _reservations(conn, pid, exclude_subject)
    need = need_tasks(conn, pid)
    today = project_today(conn, pid) or now_iso()[:10]
    places = where_is(conn, pid)
    into = _received_into(conn, pid)
    items: dict[str, dict[str, Any]] = {}

    def item(model_no: str | None, description: str, unit: str | None) -> dict[str, Any]:
        k = _key(model_no, description, unit)
        if k not in items:
            it = identify_item(f"{description} {model_no or ''}")
            items[k] = {"key": k, "model_no": model_no, "description": description, "unit": unit,
                        "item_type": it[0] if it else None, "tags": [], "ordered": 0.0, "ordered_original": 0.0,
                        "pending_to": None, "received": 0.0, "allocated": 0.0, "in_stock": 0.0, "reserved": 0.0,
                        "lines": [], "stock": [], "needed_by": None, "citations": []}
        return items[k]

    for ol in rows(conn, "SELECT * FROM order_lines WHERE project_id = ? ORDER BY po_number, line_no", (pid,)):
        it = item(ol["model_no"], ol["description"] or ol["model_no"] or "", ol["unit"])
        k = (norm_code(ol["po_number"]), int(ol["line_no"]))
        orig = float(ol["qty"] or 0)
        qty = approved[k]["to_qty"] if k in approved else orig
        got = received.get(k, 0.0)
        task = need.get(norm_code(ol["tag"])) if ol["tag"] else None
        late = lateness(ol["promised_date"], task["start"] if task else None, max(0.0, qty - got), today)
        it["ordered"] += qty
        it["ordered_original"] += orig
        it["received"] += got
        it["allocated"] += qty
        if ol["tag"]:
            it["tags"].append(ol["tag"])
        if k in pending:
            it["pending_to"] = (it["pending_to"] or 0.0) + pending[k]["to_qty"] - qty
        if task and (it["needed_by"] is None or task["start"] < it["needed_by"]["start"]):
            it["needed_by"] = {"task": task["code"], "name": task["name"], "start": task["start"], "citation": task["citation"]}
        it["lines"].append({"order_line_id": ol["id"], "po_number": ol["po_number"], "line_no": ol["line_no"], "tag": ol["tag"],
                            "vendor": ol["vendor"], "ordered": qty, "ordered_original": orig, "received": got,
                            "outstanding": max(0.0, qty - got), "promised_date": ol["promised_date"],
                            "late_for_need": bool(late and late["days_late_for_need"]), "overdue": bool(late and late["days_overdue"]),
                            "late": late, "received_into": into.get(k, []),
                            "where": places.get(norm_code(ol["tag"])) if ol["tag"] else None,
                            "approved_change": approved.get(k, {}).get("action_id"),
                            "pending_change": pending.get(k, {}).get("action_id"), "citation": ol["citation"]})
        it["citations"].append(ol["citation"])

    for s in rows(conn, "SELECT * FROM stock_items WHERE project_id = ? ORDER BY id", (pid,)):
        it = item(s["model_no"], s["description"], s["unit"])
        res = reserved.get(s["id"], 0.0)
        z = one(conn, "SELECT code, name FROM zones WHERE id = ?", (s["zone_id"],)) if s["zone_id"] else None
        it["in_stock"] += s["qty"]
        it["reserved"] += res
        it["stock"].append({"stock_item_id": s["id"], "description": s["description"], "qty": s["qty"], "reserved": res,
                            "free": max(0.0, s["qty"] - res), "where": f"{z['name']} {z['code']}" if z else None,
                            "note": s["note"], "citation": s["citation"]})
        it["citations"].append(s["citation"])

    out = []
    for it in items.values():
        it["outstanding"] = max(0.0, it["ordered"] - it["received"])
        it["spare_received"] = max(0.0, it["received"] - it["allocated"])
        it["free_stock"] = max(0.0, it["in_stock"] - it["reserved"])
        it["free"] = it["free_stock"] + it["spare_received"]
        if any(ln["late_for_need"] for ln in it["lines"]):
            it["status"] = "late_for_need"
        elif any(ln["overdue"] for ln in it["lines"]):
            it["status"] = "overdue"
        elif it["lines"] and it["outstanding"] > 0:
            it["status"] = "awaiting_delivery"
        elif it["lines"]:
            it["status"] = "received"
        else:
            it["status"] = "site_stock"
        out.append(it)
    return sorted(out, key=lambda r: (r["item_type"] or "~", r["description"].lower()))


def ledger_row_for_order_line(conn: sqlite3.Connection, pid: str, order_line: dict[str, Any]) -> dict[str, Any] | None:
    k = _key(order_line["model_no"], order_line["description"] or order_line["model_no"] or "", order_line["unit"])
    return next((r for r in ledger(conn, pid) if r["key"] == k), None)


def summary_line(row: dict[str, Any]) -> str:
    u = row["unit"] or ""
    parts = []
    if row["lines"]:
        parts.append(f"{_fmt(row['ordered'])} {u} ordered, {_fmt(row['received'])} {u} received")
    rooms: dict[str, float] = {}
    for ln in row["lines"]:
        for d in ln.get("received_into") or []:
            rooms[d["zone"] or "a room not recorded"] = rooms.get(d["zone"] or "a room not recorded", 0.0) + d["qty"]
    if rooms:
        parts.append("received into " + ", ".join(f"{room} ({_fmt(q)} {u})" for room, q in rooms.items()))
    if row["in_stock"]:
        parts.append(f"site store {_fmt(row['free_stock'])} {u} free" + (f" ({_fmt(row['reserved'])} {u} reserved)" if row["reserved"] else ""))
    elif row["lines"]:
        parts.append("nothing in the site store")
    return "; ".join(parts).replace("  ", " ")


# ------------------------------------------------------------------ "where is it?"

def _zone_labels(conn: sqlite3.Connection, pid: str) -> dict[str, str]:
    return {z["id"]: f"{z['name']} {z['code']}" for z in rows(conn, "SELECT id, code, name FROM zones WHERE project_id = ?", (pid,))}


def _received_into(conn: sqlite3.Connection, pid: str) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """Each delivery against an order line: how much, into which room, when, and how we know the room."""
    labels, out = _zone_labels(conn, pid), {}
    for d in rows(conn, "SELECT * FROM delivery_lines WHERE project_id = ? AND po_number IS NOT NULL AND line_no IS NOT NULL "
                        "ORDER BY received_at", (pid,)):
        out.setdefault((norm_code(d["po_number"]), int(d["line_no"])), []).append(
            {"note": d["note_no"], "qty": float(d["qty_received"] or 0), "at": (d["received_at"] or "")[:10],
             "zone_id": d["zone_id"], "zone": labels.get(d["zone_id"]), "located_by": d["located_by"], "citation": d["citation"]})
    return out


LOCATED_BY = {"photo_location": "photographed there", "delivery_note": "from the note's 'Deliver to' line",
              "recorded": "from the delivery record", "order": "the receiving point; not confirmed on site"}


def where_is(conn: sqlite3.Connection, pid: str) -> dict[str, dict[str, Any]]:
    """Where each tagged unit last was, from the newest of: an install check that saw it installed, its nameplate
    photographed (at its spot, or in a storage area), a move recorded from site, or the delivery that brought it. Always "last recorded at", never "is at": nothing is assumed
    past the record. A unit not installed and not where it is planned gets `move_to`: the room, and the schedule task
    that needs it there by its start date (the warehouse lead's "what do I send where, by when")."""
    from .installs import element_statuses
    labels, need, today = _zone_labels(conn, pid), need_tasks(conn, pid), project_today(conn, pid) or now_iso()[:10]
    seen: dict[str, dict[str, Any]] = {}

    def note(tag: str, rec: dict[str, Any]) -> None:
        if tag not in seen or (rec["at"] or "") >= (seen[tag]["at"] or ""):
            seen[tag] = rec

    tags = {(norm_code(ol["po_number"]), int(ol["line_no"])): ol["tag"]
            for ol in rows(conn, "SELECT po_number, line_no, tag FROM order_lines WHERE project_id = ?", (pid,))}
    for k, ds in _received_into(conn, pid).items():
        last = next((d for d in reversed(ds) if d["zone_id"]), None)
        if tags.get(k) and last:
            note(norm_code(tags[k]),{"state": "received", "zone_id": last["zone_id"], "at": last["at"],
                                        "source": f"delivery {last['note']}, {LOCATED_BY.get(last['located_by'], 'recorded')}",
                                        "citation": last["citation"]})
    for o in rows(conn, "SELECT o.*, c.captured_at FROM observations o JOIN captures c ON c.id = o.capture_id WHERE o.project_id = ? "
                        "AND o.element_id IS NOT NULL", (pid,)):
        # its own nameplate photographed in storage, or matching at its spot ("seen"; not an install check). A mismatch
        # is left out: the BL-CR120 photographed at CRAH-A1 is not CRAH-A1's unit
        verdict = (o["confidence_breakdown"] or {}).get("verdict")
        if verdict in ("in_storage", "match") and o["subject_zone_id"]:
            tag = norm_code(o["element_id"].split(":", 1)[1])
            note(tag, {"state": "in_storage" if verdict == "in_storage" else "seen", "zone_id": o["subject_zone_id"],
                       "at": (o["captured_at"] or "")[:10],
                       "source": f"nameplate photo {o['id']}", "citation": (o["citations"] or [None])[0]})
    installed = element_statuses(conn, pid)[0]
    for eid, s in installed.items():
        if s["status"] == "in_storage":
            note(norm_code(s["tag"]), {"state": "in_storage", "zone_id": s["zone_id"], "at": (s["captured_at"] or "")[:10],
                                       "source": f"install check {s['check_id']}", "citation": (s["citations"] or [None])[0]})
    # a recorded move (the laydown to its room) is noted last, so on the same day it wins over the delivery or a photo
    for m in rows(conn, "SELECT * FROM unit_moves WHERE project_id = ? ORDER BY moved_at, id", (pid,)):
        note(norm_code(m["element_id"].split(":", 1)[1]),
             {"state": "moved", "zone_id": m["to_zone_id"], "at": m["moved_at"][:10],
              "source": f"move {m['id']} by {m['moved_by_role'].replace('_', ' ').lower()}", "citation": m["citation"]})
    out = {}
    for el in rows(conn, "SELECT * FROM elements WHERE project_id = ?", (pid,)):
        tag, s = norm_code(el["tag"]), installed.get(el["id"])
        planned = element_position(conn, el)["zone_id"]
        if s and s["status"] in {"installed", "installed_with_issue"}:
            rec = {"state": "installed", "zone_id": s["zone_id"], "at": (s["captured_at"] or "")[:10], "source": f"install check {s['check_id']}",
                   "citation": None}
        elif tag in seen:
            rec = dict(seen[tag])
        else:
            continue
        rec.update(tag=el["tag"], zone=labels.get(rec["zone_id"]), planned_zone=labels.get(planned), move_to=None)
        task = need.get(tag)
        if rec["state"] != "installed" and rec["zone_id"] != planned:
            rec["move_to"] = {"zone": labels.get(planned), "task": task["code"] if task else None,
                              "task_name": task["name"] if task else None, "by": task["start"] if task else None,
                              "overdue": bool(task) and task["start"] <= today}
        rec["sentence"] = where_sentence(rec)
        out[tag] = rec
    return out


def where_sentence(w: dict[str, Any]) -> str:
    verb = {"installed": "seen installed in", "seen": "photographed in", "in_storage": "seen in storage in",
            "received": "received into", "moved": "recorded moved to"}[w["state"]]
    s = f"{w['tag']}: {verb} {w['zone']} on {w['at']} ({w['source']})."
    if w["state"] != "installed":
        s += " Not seen installed yet."
    return s + move_to_sentence(w.get("move_to"))


def move_to_sentence(m: dict[str, Any] | None) -> str:
    """' It goes to Hoist Landing 311: A-370 … needs it there from 2027-02-15.' Empty when it is where it is planned."""
    if not m:
        return ""
    if not m["task"]:
        return f" It goes to {m['zone']}."
    return (f" It goes to {m['zone']}: {m['task']} {m['task_name']} "
            + (f"started {m['by']} and needs it there now." if m["overdue"] else f"needs it there from {m['by']}."))


def move_said(move: dict[str, Any]) -> str:
    """The move said out loud with what was known before it: 'Recorded MOV-0001: GEN-1 moved from Loading Bay 308 (last
    recorded there 2027-01-29: delivery DN-7741, …) to Hoist Landing 311 on 2027-02-03, by site engineer.'"""
    by, on = move["moved_by_role"].replace("_", " ").lower(), move["moved_at"][:10]
    if move["from"] is None:
        frm = "from a place not on record (no delivery, photo, install check or move for it yet)"
    elif move["from"] == move["to"]:
        return (f"Recorded {move['id']}: {move['element']} confirmed in {move['to']} on {on}, by {by} (it was already "
                f"last recorded there {move['from_record']}).")
    else:
        frm = f"from {move['from']} (last recorded there {move['from_record']})"
    return f"Recorded {move['id']}: {move['element']} moved {frm} to {move['to']} on {on}, by {by}."


# ------------------------------------------------------------------ "we need N of X here"

def check_need(conn: sqlite3.Connection, pid: str, item_text: str, qty: float | None, unit: str | None,
               exclude_subject: str | None = None) -> dict[str, Any]:
    """Can we cover this need from what's on order or in the store?

    status: in_stock | insufficient | not_in_inventory | unclear_item | needs_size | needs_quantity
    """
    item_text = strip_count(item_text)
    # '20 m of 25 mm conduit': the length before 'of' is how much, not which size
    item_text = re.sub(r"^\s*\d+(?:\.\d+)?\s*(?:m|metres?|meters?|mtrs?)\s+of\s+", "", item_text, flags=re.I)
    found = identify_item(item_text)
    if found is None:
        return {"status": "unclear_item", "item_type": None, "item_text": item_text,
                "message": f"{unclear_reason(item_text)}, so nothing is checked or ordered."}
    itype, _ = found
    spec = item_types()[itype]
    want = numbers(item_text)
    same_type = [r for r in ledger(conn, pid, exclude_subject=exclude_subject) if r["item_type"] == itype]
    base = {"item_type": itype, "item_label": spec["label"], "item_text": item_text, "unit": spec["unit"]}
    if not want and (spec.get("rating") or any(numbers(r["description"]) for r in same_type)):
        return {**base, "status": "needs_size", "options": [_option(r) for r in same_type],
                "message": f"No size or rating was said for the {spec['label']}, so nothing is matched or ordered."}
    if qty is None:
        return {**base, "status": "needs_quantity", "message": f"No quantity was said for the {spec['label']}."}
    q = qty if unit is None and spec["unit"] == "ea" else convert(qty, unit, spec["unit"])
    if q is None or (unit is None and spec["unit"] != "ea"):
        return {**base, "status": "needs_quantity",
                "message": f"The quantity ({_fmt(qty)} {unit or 'no unit'}) can't be read as {spec['unit']} of {spec['label']}."}
    def row_text(r: dict[str, Any]) -> str:
        return f"{r['description']} {r['model_no'] or ''}"

    want_kinds = kinds(itype, item_text)
    sized = [r for r in same_type if want <= numbers(row_text(r))]
    exact = [r for r in sized if want_kinds <= kinds(itype, row_text(r))]
    near = [r for r in same_type if r not in exact]
    if not exact:
        # the size fits but the kind doesn't (PVC asked, steel EMT in store; ladder asked, tray in store): offered as
        # similar, never counted as the same thing; a person decides whether it will do
        other_kind = [r for r in sized if r not in exact]
        # a size in a unit no row of this type is sized in ('63 kW isolator' when isolators are recorded in A): the
        # ask doesn't line up with anything we hold, so which item was meant is asked, not answered 'not in inventory'
        row_units = set().union(*(size_units(row_text(r)) for r in same_type)) if same_type else set()
        odd_units = sorted(size_units(item_text) - row_units) if same_type else []
        if other_kind or odd_units:
            have = "; ".join(r["description"] + (f" ({r['model_no']})" if r["model_no"] else "") for r in (other_kind or same_type))
            if other_kind:
                named = " / ".join(sorted(want_kinds))
                why = (f"No {spec['label']} of the kind asked for ({named}) is recorded in that size. We have {have}: a different kind, not "
                       "assumed to fit. A person decides whether it will do.")
            else:
                why = (f"'{item_text}' gives a size in {', '.join(_UNIT_SAY.get(u, u) for u in odd_units)}, which no recorded {spec['label']} is sized in "
                       f"(we have {have}), so it isn't matched to any of them. A person should confirm what is meant.")
            pool = other_kind or same_type
            return {**base, "status": "needs_size", "qty": q, "options": [_option(r) for r in pool], "matches": [],
                    "near": [_option(r) for r in pool], "free": 0.0, "message": why,
                    "citations": [c for r in pool for c in r["citations"]][:3]}
    free = sum(r["free"] for r in exact)
    out = {**base, "qty": q, "matches": [_option(r) for r in exact], "near": [_option(r) for r in near], "free": free,
           "citations": [c for r in exact for c in r["citations"]] or [c for r in near for c in r["citations"]][:3]}
    if exact and free >= q - 1e-9:
        out.update(status="in_stock", short=0.0, from_stock=_take(exact, q))
    elif exact:
        out.update(status="insufficient", short=q - free, from_stock=_take(exact, free) if free > 0 else [])
    else:
        out.update(status="not_in_inventory", short=q, from_stock=[])
    return out


def _option(r: dict[str, Any]) -> dict[str, Any]:
    return {"key": r["key"], "description": r["description"], "model_no": r["model_no"], "unit": r["unit"],
            "free": r["free"], "ordered": r["ordered"], "received": r["received"], "in_stock": r["in_stock"],
            "summary": summary_line(r)}


def _take(exact: list[dict[str, Any]], q: float) -> list[dict[str, Any]]:
    """Which store rows to draw `q` from (store first; spare received stock isn't tied to a store row)."""
    left, out = q, []
    for r in exact:
        for s in r["stock"]:
            take = min(left, s["free"])
            if take > 1e-9:
                out.append({"stock_item_id": s["stock_item_id"], "description": s["description"], "qty": take,
                            "unit": r["unit"], "where": s["where"], "citation": s["citation"]})
                left -= take
    return out


# ------------------------------------------------------------------ context for a request

def clauses_for_item(conn: sqlite3.Connection, pid: str, itype: str, limit: int = 3) -> list[dict[str, Any]]:
    """Spec clauses that name this kind of item, so a procurement request says what it must meet. None found
    is reported as none found, never filled in. Only clauses in the item's own spec sections count: the same word
    in another discipline is another thing ('isolator' in a chiller clause is a vibration isolator)."""
    terms = item_types()[itype].get("spec_terms", [])
    sections = tuple(str(x).strip() for x in item_types()[itype].get("spec_sections") or [])
    if not terms or not sections:
        return []
    pat = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in terms) + r")(?:s|es)?\b", re.I)
    from .db import loads
    out = []
    for c in rows(conn, "SELECT locator, text, citation FROM spec_clauses WHERE project_id = ? ORDER BY doc, start_line", (pid,)):
        if c["locator"].startswith(sections) and pat.search(c["text"]):
            cite = c["citation"] if isinstance(c["citation"], dict) else loads(c["citation"])
            out.append({"clause": f"Spec {c['locator']}", "text": c["text"], "citation": cite})
            if len(out) >= limit:
                break
    return out


def needed_by_in_zone(conn: sqlite3.Connection, pid: str, zone_id: str | None, on_date: str | None) -> dict[str, Any] | None:
    """The next schedule task in the room where the item is needed: its start is when the item must be there."""
    if not zone_id:
        return None
    tasks = rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ? AND zone_id = ? AND start IS NOT NULL ORDER BY start",
                 (pid, zone_id))
    day = (on_date or "")[:10]
    upcoming = [t for t in tasks if not day or (t["finish"] or t["start"]) >= day]
    return upcoming[0] if upcoming else None
