"""Load a project folder (backend/projects/<id>/) into SQLite.

Every reference row keeps a citation to its file and row, so any answer can point back to the exact
source line. Reference IDs are stable (`<project>:<tag>`), so reseeding never breaks links from decisions.
Reseeding happens only when the source files change (content hash).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

import yaml

from .db import dumps, tx
from .normalize import norm_code
from .vocab import canonical_attribute, canonical_unit

REFERENCE_TABLES = ("plans", "zones", "elements", "spec_clauses", "requirements", "order_lines",
                    "schedule_tasks", "codes")


def _cite(source_type: str, ref_id: str, doc: str, locator: str, quote: str) -> dict[str, Any]:
    return {"source_type": source_type, "ref_id": ref_id, "doc": doc, "locator": locator, "quote": quote}


def _csv(path: Path) -> list[tuple[int, dict[str, str], str]]:
    """(row number, row, raw line). Handles Excel's BOM. Row numbers are 1-based data rows."""
    text = path.read_text(encoding="utf-8-sig")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    out = []
    for n, row in enumerate(reader, start=1):
        clean = {k.strip(): (v or "").strip() for k, v in row.items() if isinstance(k, str)}
        out.append((n, clean, lines[n]))
    return out


def parse_attrs(raw: str) -> dict[str, Any]:
    """'sccr_kA=50;voltage_V=480' -> {'sccr_kA': 50, 'voltage_V': 480}. Keys are canonicalised."""
    out: dict[str, Any] = {}
    for part in (raw or "").split(";"):
        if "=" not in part:
            continue
        key, val = (s.strip() for s in part.split("=", 1))
        key = canonical_attribute(key) or key
        try:
            num = float(val)
            out[key] = int(num) if num.is_integer() else num
        except ValueError:
            out[key] = val
    return out


def project_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and "captures" not in p.parts:
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def _add_code(conn: sqlite3.Connection, project_id: str, raw: str, kind: str, ref_id: str) -> None:
    code = norm_code(raw)
    if code:
        conn.execute("INSERT OR IGNORE INTO codes(project_id, code_norm, kind, ref_id, raw) VALUES (?,?,?,?,?)",
                     (project_id, code, kind, ref_id, raw))


def seed_project(conn: sqlite3.Connection, root: Path, force: bool = False) -> dict[str, Any]:
    root = Path(root)
    meta = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    pid = meta["id"]
    digest = project_hash(root)
    existing = conn.execute("SELECT source_hash FROM projects WHERE id = ?", (pid,)).fetchone()
    if existing and existing[0] == digest and not force:
        return {"project_id": pid, "seeded": False, "reason": "sources unchanged"}

    counts: dict[str, int] = {}
    with tx(conn):
        for table in REFERENCE_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE project_id = ?", (pid,))
        conn.execute("DELETE FROM delivery_lines WHERE project_id = ? AND capture_id IS NULL", (pid,))
        conn.execute("DELETE FROM chunks_fts WHERE project_id = ? AND chunk_id IN "
                     "(SELECT id FROM chunks WHERE project_id = ? AND kind != 'transcript')", (pid, pid))
        conn.execute("DELETE FROM chunks WHERE project_id = ? AND kind != 'transcript'", (pid,))
        conn.execute("INSERT INTO projects(id, name, synthetic, meta, source_hash) VALUES (?,?,?,?,?) "
                     "ON CONFLICT(id) DO UPDATE SET name=excluded.name, synthetic=excluded.synthetic, "
                     "meta=excluded.meta, source_hash=excluded.source_hash",
                     (pid, meta["name"], int(bool(meta.get("synthetic"))), dumps(meta), digest))

        plan = meta["plan"]
        plan_id = f"{pid}:{plan['id']}"
        conn.execute("INSERT INTO plans(id, project_id, sheet, revision, level, width_m, height_m) VALUES (?,?,?,?,?,?,?)",
                     (plan_id, pid, plan.get("sheet"), plan.get("revision"), plan.get("level"),
                      float(plan["width_m"]), float(plan["height_m"])))

        # zones
        zones = json.loads((root / "zones.json").read_text(encoding="utf-8-sig"))
        zone_ids: dict[str, str] = {}
        for z in zones:
            zid = f"{pid}:Z{z['code']}"
            zone_ids[str(z["code"])] = zid
            cite = _cite("zone", zid, "zones.json", f"code {z['code']}", f"{z['code']} {z['name']}")
            conn.execute("INSERT INTO zones(id, project_id, plan_id, code, name, kind, polygon, aliases, marker_id, citation) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (zid, pid, plan_id, str(z["code"]), z["name"], z.get("kind"), dumps(z["polygon"]),
                          dumps(z.get("aliases", [])), z.get("marker_id"), dumps(cite)))
            _add_code(conn, pid, str(z["code"]), "zone", zid)
            if z.get("marker_id"):
                _add_code(conn, pid, z["marker_id"], "marker", zid)
        counts["zones"] = len(zones)

        # elements (as drawn)
        n = 0
        for row_no, r, line in _csv(root / "elements.csv"):
            eid = f"{pid}:{r['tag']}"
            zone_id = zone_ids.get(r.get("zone", ""))
            cite = _cite("element", eid, "elements.csv", f"row {row_no}", line)
            x = float(r["x_m"]) if r.get("x_m") else None
            y = float(r["y_m"]) if r.get("y_m") else None
            aliases = [a.strip() for a in r.get("aliases", "").split("|") if a.strip()]
            conn.execute("INSERT INTO elements(id, project_id, plan_id, zone_id, tag, type, x, y, manufacturer, model_no, "
                         "design, drawing_ref, aliases, citation) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (eid, pid, plan_id, zone_id, r["tag"], r["type"], x, y, r.get("manufacturer"),
                          r.get("model_no"), dumps(parse_attrs(r.get("design", ""))), r.get("drawing_ref"),
                          dumps(aliases), dumps(cite)))
            _add_code(conn, pid, r["tag"], "element", eid)
            if r.get("model_no"):
                _add_code(conn, pid, r["model_no"], "model", eid)
            n += 1
        counts["elements"] = n

        # spec clauses + requirements
        clauses = json.loads((root / "spec_clauses.json").read_text(encoding="utf-8-sig"))
        nreq = 0
        for c in clauses:
            cid = f"{pid}:{c['locator']}"
            cite = _cite("spec", cid, "spec_clauses.json", c["locator"], c["text"])
            conn.execute("INSERT INTO spec_clauses(id, project_id, locator, title, text, citation) VALUES (?,?,?,?,?,?)",
                         (cid, pid, c["locator"], c.get("title"), c["text"], dumps(cite)))
            _add_code(conn, pid, c["locator"], "spec", cid)
            _add_code(conn, pid, c["locator"].split("§")[0], "spec_section", cid)
            for i, req in enumerate(c.get("requirements", []), start=1):
                attr = canonical_attribute(req["attribute"]) or req["attribute"]
                conn.execute("INSERT INTO requirements(id, project_id, clause_id, applies_tags, applies_types, attribute, op, "
                             "value, unit, scope) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (f"{cid}#{i}", pid, cid, dumps(req.get("applies_tags", [])), dumps(req.get("applies_types", [])),
                              attr, req["op"], dumps(req["value"]), canonical_unit(req.get("unit")), req.get("scope", "product")))
                nreq += 1
            chunk_id = f"{cid}#text"
            conn.execute("INSERT INTO chunks(id, project_id, kind, ref_id, locator, text) VALUES (?,?,?,?,?,?)",
                         (chunk_id, pid, "spec", cid, c["locator"], f"{c['locator']} {c.get('title', '')}. {c['text']}"))
            conn.execute("INSERT INTO chunks_fts(text, chunk_id, project_id) VALUES (?,?,?)",
                         (f"{c['locator']} {c.get('title', '')}. {c['text']}", chunk_id, pid))
        counts["spec_clauses"], counts["requirements"] = len(clauses), nreq

        # order lines
        n = 0
        for row_no, r, line in _csv(root / "order_lines.csv"):
            oid = f"{pid}:{r['po_number']}/{r['line_no']}"
            cite = _cite("order_line", oid, "order_lines.csv", f"row {row_no}", line)
            conn.execute("INSERT INTO order_lines(id, project_id, po_number, line_no, tag, vendor, manufacturer, model_no, "
                         "description, qty, unit, promised_date, attributes, citation) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (oid, pid, r["po_number"], int(r["line_no"]), r.get("tag") or None, r.get("vendor"),
                          r.get("manufacturer"), r.get("model_no"), r.get("description"),
                          float(r["qty"]) if r.get("qty") else None, canonical_unit(r.get("unit")),
                          r.get("promised_date") or None, dumps(parse_attrs(r.get("attributes", ""))), dumps(cite)))
            _add_code(conn, pid, r["po_number"], "po", oid)
            if r.get("model_no"):
                _add_code(conn, pid, r["model_no"], "model", oid)
            n += 1
        counts["order_lines"] = n

        # deliveries already recorded in the system
        n = 0
        if (root / "deliveries.csv").exists():
            for row_no, r, line in _csv(root / "deliveries.csv"):
                did = f"{pid}:{r['note_no']}/{r['line_no']}"
                cite = _cite("delivery_line", did, "deliveries.csv", f"row {row_no}", line)
                conn.execute("INSERT OR REPLACE INTO delivery_lines(id, project_id, note_no, po_number, line_no, model_no, "
                             "description, qty_received, unit, received_at, citation) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             (did, pid, r["note_no"], r.get("po_number"), int(r["line_no"]) if r.get("line_no") else None,
                              r.get("model_no"), r.get("description"), float(r["qty_received"]) if r.get("qty_received") else None,
                              canonical_unit(r.get("unit")), r.get("received_at"), dumps(cite)))
                _add_code(conn, pid, r["note_no"], "delivery", did)
                n += 1
        counts["delivery_lines"] = n

        # schedule
        n = 0
        if (root / "schedule.csv").exists():
            for row_no, r, line in _csv(root / "schedule.csv"):
                tid = f"{pid}:{r['code']}"
                cite = _cite("schedule_task", tid, "schedule.csv", f"row {row_no}", line)
                tags = [t.strip() for t in r.get("tags", "").split(";") if t.strip()]
                conn.execute("INSERT INTO schedule_tasks(id, project_id, code, name, zone_id, tags, start, finish, citation) "
                             "VALUES (?,?,?,?,?,?,?,?,?)",
                             (tid, pid, r["code"], r.get("name"), zone_ids.get(r.get("zone", "")), dumps(tags),
                              r.get("start") or None, r.get("finish") or None, dumps(cite)))
                _add_code(conn, pid, r["code"], "task", tid)
                n += 1
        counts["schedule_tasks"] = n

    return {"project_id": pid, "seeded": True, "counts": counts}


def seed_all(conn: sqlite3.Connection, projects_dir: Path, force: bool = False) -> list[dict[str, Any]]:
    return [seed_project(conn, p.parent, force) for p in sorted(Path(projects_dir).glob("*/project.yaml"))]


def seed_captures(projects_dir: Path, project_id: str) -> list[dict[str, Any]]:
    """The scripted seed captures for a project (used by `amber-site seed --captures` and the eval)."""
    folder = Path(projects_dir) / project_id / "captures"
    out = []
    for p in sorted(folder.glob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        data["_file"] = p.name
        out.append(data)
    return out
