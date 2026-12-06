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

from .db import one, rows
from .normalize import norm_code, simplify_text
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
    """'one 32 amp isolator' -> ('isolator', 'isolator'). Longest synonym wins; unknown -> None (never guessed)."""
    if not text:
        return None
    simple = simplify_text(text)
    for syn, key, pat in _synonyms():
        if pat.search(simple):
            return key, syn
    return None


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


def numbers(text: str | None) -> set[str]:
    """Numbers in a description, as written after number words become digits ('thirty two amp' -> {'32'})."""
    return {n.rstrip(".") for n in re.findall(r"\d+(?:\.\d+)?", simplify_text(text or ""))}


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


def _needed_by_tags(conn: sqlite3.Connection, pid: str) -> dict[str, dict[str, Any]]:
    """Earliest schedule task per element tag."""
    out: dict[str, dict[str, Any]] = {}
    for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ? ORDER BY start", (pid,)):
        for tag in t["tags"]:
            out.setdefault(norm_code(tag), t)
    return out


def _key(model_no: str | None, description: str, unit: str | None) -> str:
    return norm_code(model_no) if model_no else f"{simplify_text(description)}|{unit or ''}"


def ledger(conn: sqlite3.Connection, pid: str, *, exclude_subject: str | None = None) -> list[dict[str, Any]]:
    """One row per item (model number, else description + unit), orders and site stock together."""
    approved, pending = _order_changes(conn, pid)
    received = _received(conn, pid)
    reserved = _reservations(conn, pid, exclude_subject)
    need = _needed_by_tags(conn, pid)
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
        late = bool(task and task["start"] and ol["promised_date"] and ol["promised_date"] > task["start"] and got < qty)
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
                            "outstanding": max(0.0, qty - got), "promised_date": ol["promised_date"], "late_for_need": late,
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
    if row["in_stock"]:
        parts.append(f"site store {_fmt(row['free_stock'])} {u} free" + (f" ({_fmt(row['reserved'])} {u} reserved)" if row["reserved"] else ""))
    elif row["lines"]:
        parts.append("nothing in the site store")
    return "; ".join(parts).replace("  ", " ")


# ------------------------------------------------------------------ "we need N of X here"

def check_need(conn: sqlite3.Connection, pid: str, item_text: str, qty: float | None, unit: str | None,
               exclude_subject: str | None = None) -> dict[str, Any]:
    """Can we cover this need from what's on order or in the store?

    status: in_stock | insufficient | not_in_inventory | unclear_item | needs_size | needs_quantity
    """
    item_text = strip_count(item_text)
    found = identify_item(item_text)
    if found is None:
        return {"status": "unclear_item", "item_type": None, "item_text": item_text,
                "message": f"'{item_text}' isn't an item type we know, so nothing is checked or ordered."}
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
    exact = [r for r in same_type if want <= numbers(f"{r['description']} {r['model_no'] or ''}")]
    near = [r for r in same_type if r not in exact]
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
