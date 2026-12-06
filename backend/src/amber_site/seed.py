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
import os
import sqlite3
from pathlib import Path
from typing import Any

import yaml

from .db import dumps, next_id, now_iso, tx
from .normalize import norm_code
from .rag.loader import load_folder
from .rag.rules import check_rule, clause_sha, load_rules
from .rag.search import label_all_chunks
from .rag.spec_parser import parse_spec
from .rag.vectors import text_hash
from .vocab import attributes, canonical_attribute, canonical_unit, scope_for

REFERENCE_TABLES = ("plans", "zones", "elements", "spec_clauses", "requirements", "order_lines",
                    "schedule_tasks", "codes", "stock_items")


def _cite(source_type: str, ref_id: str, doc: str, locator: str, quote: str, row: int | None = None) -> dict[str, Any]:
    """Table rows are cited by their own key ('PO-1042 line 1'); `doc` and `row` keep the file position."""
    out = {"source_type": source_type, "ref_id": ref_id, "doc": doc, "locator": locator, "quote": quote}
    if row is not None:
        out["row"] = row
    return out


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
    h = hashlib.sha256(os.environ.get("AMBER_ROUTING", "routing.yaml").encode())  # another routing file is another project state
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

    # who gets raised what (role mailboxes only); kept with the project so raises can be routed in code
    # AMBER_ROUTING picks another routing file in the project folder, e.g. routing.autonomous.yaml: how much Amber
    # may send on its own is a setting, not code. Anything that commits money or changes a drawing waits for a
    # person in every shipped file, and no MCP tool can approve.
    routing_file = root / os.environ.get("AMBER_ROUTING", "routing.yaml")
    if routing_file.exists():
        meta["routing"] = yaml.safe_load(routing_file.read_text(encoding="utf-8")) or {}
        meta["routing_file"] = routing_file.name
    counts: dict[str, int] = {}
    result_extra: dict[str, Any] = {}
    element_types: set[str] = set()
    element_tags: set[str] = set()
    with tx(conn):
        # keep embeddings of spec chunks whose text doesn't change, so a reload doesn't pay to embed them again
        kept_vectors = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
            "SELECT id, text_hash, embedding, embedding_model FROM chunks WHERE project_id = ? AND kind = 'spec' "
            "AND embedding IS NOT NULL", (pid,)).fetchall()}
        for table in REFERENCE_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE project_id = ?", (pid,))
        conn.execute("DELETE FROM delivery_lines WHERE project_id = ? AND capture_id IS NULL", (pid,))
        conn.execute("DELETE FROM chunks_fts WHERE project_id = ? AND chunk_id IN "
                     "(SELECT id FROM chunks WHERE project_id = ? AND kind != 'transcript')", (pid, pid))
        conn.execute("DELETE FROM chunk_labels WHERE project_id = ? AND chunk_id IN "
                     "(SELECT id FROM chunks WHERE project_id = ? AND kind != 'transcript')", (pid, pid))
        conn.execute("DELETE FROM chunks WHERE project_id = ? AND kind != 'transcript'", (pid,))
        conn.execute("DELETE FROM flags WHERE project_id = ? AND subject_type = 'spec_clause'", (pid,))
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
            cite = _cite("zone", zid, "zones.json", f"Room {z['code']} ({z['name']})", f"{z['code']} {z['name']}")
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
            cite = _cite("element", eid, "elements.csv", f"{r['tag']} on {r.get('drawing_ref') or 'the equipment list'}", line, row_no)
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
            element_types.add(r["type"])
            element_tags.add(r["tag"])
            n += 1
        counts["elements"] = n

        # spec clauses (split by clause from docs/specs) + rules (spec_rules.json, each checked against its clause)
        spec = _seed_specs(conn, pid, root, {"types": element_types, "tags": element_tags}, kept_vectors)
        counts.update(spec["counts"])
        result_extra["spec"] = spec["report"]

        # order lines
        n = 0
        for row_no, r, line in _csv(root / "order_lines.csv"):
            oid = f"{pid}:{r['po_number']}/{r['line_no']}"
            cite = _cite("order_line", oid, "order_lines.csv", f"{r['po_number']} line {r['line_no']}", line, row_no)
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
                cite = _cite("delivery_line", did, "deliveries.csv", f"{r['note_no']} line {r['line_no']}", line, row_no)
                zone = zone_ids.get(r.get("zone") or "")  # where it was received, when the record says so
                conn.execute("INSERT OR REPLACE INTO delivery_lines(id, project_id, note_no, po_number, line_no, model_no, "
                             "description, qty_received, unit, received_at, citation, zone_id, located_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (did, pid, r["note_no"], r.get("po_number"), int(r["line_no"]) if r.get("line_no") else None,
                              r.get("model_no"), r.get("description"), float(r["qty_received"]) if r.get("qty_received") else None,
                              canonical_unit(r.get("unit")), r.get("received_at"), dumps(cite), zone, "recorded" if zone else None))
                _add_code(conn, pid, r["note_no"], "delivery", did)
                n += 1
        counts["delivery_lines"] = n

        # schedule
        n = 0
        if (root / "schedule.csv").exists():
            for row_no, r, line in _csv(root / "schedule.csv"):
                tid = f"{pid}:{r['code']}"
                cite = _cite("schedule_task", tid, "schedule.csv", f"Schedule task {r['code']}", line, row_no)
                tags = [t.strip() for t in r.get("tags", "").split(";") if t.strip()]
                conn.execute("INSERT INTO schedule_tasks(id, project_id, code, name, zone_id, tags, start, finish, citation) "
                             "VALUES (?,?,?,?,?,?,?,?,?)",
                             (tid, pid, r["code"], r.get("name"), zone_ids.get(r.get("zone", "")), dumps(tags),
                              r.get("start") or None, r.get("finish") or None, dumps(cite)))
                _add_code(conn, pid, r["code"], "task", tid)
                n += 1
        counts["schedule_tasks"] = n

        # site store: free stock that isn't tied to an order line
        n = 0
        if (root / "stock.csv").exists():
            from .inventory import identify_item
            for row_no, r, line in _csv(root / "stock.csv"):
                sid = f"{pid}:STK-{row_no}"
                cite = _cite("stock_item", sid, "stock.csv", f"Site store row {row_no} ({r['description']})", line, row_no)
                item = identify_item(f"{r['description']} {r.get('model_no') or ''}")
                conn.execute("INSERT INTO stock_items(id, project_id, model_no, description, item_type, qty, unit, zone_id, "
                             "attributes, note, citation) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             (sid, pid, r.get("model_no") or None, r["description"], item[0] if item else None,
                              float(r["qty"]), canonical_unit(r.get("unit")), zone_ids.get(r.get("zone", "")),
                              dumps(parse_attrs(r.get("attributes", ""))), r.get("note") or None, dumps(cite)))
                if r.get("model_no"):
                    _add_code(conn, pid, r["model_no"], "stock", sid)
                n += 1
        counts["stock_items"] = n

        # what went into the walls before they were closed (optional files)
        from .walls import seed_walls
        counts.update(seed_walls(conn, pid, root, zone_ids, _csv, _cite))

        # labels for every searchable chunk, now that all codes, rooms and clauses are loaded
        counts["labelled_chunks"] = label_all_chunks(conn, pid)

    return {"project_id": pid, "seeded": True, "counts": counts, **result_extra}


SPEC_DIR = Path("docs") / "specs"


def spec_citation(clause_id: str, c: Any, quote: str | None = None) -> dict[str, Any]:
    lines = f"{c.start_line}" if c.start_line == c.end_line else f"{c.start_line}-{c.end_line}"
    return {"source_type": "spec", "ref_id": clause_id, "doc": c.doc, "lines": lines, "locator": c.citation_label,
            "quote": quote or c.text}


def _seed_specs(conn: sqlite3.Connection, pid: str, root: Path, known: dict[str, set[str]],
                kept_vectors: dict[str, tuple[str, bytes, str]] | None = None) -> dict[str, Any]:
    """Clauses from every spec file, one row and one search chunk per clause; rules checked by code."""
    docs, ingest = load_folder(root / SPEC_DIR, root)
    rules_file = load_rules(root)
    by_loc = rules_file.by_locator() if rules_file else {}
    report: dict[str, Any] = {"files": ingest.files_ok, "skipped": ingest.skipped, "issues": [],
                              "rules_source": rules_file.extracted_by if rules_file else None,
                              "not_extracted": [], "stale": [], "rejected": [], "unclear": []}
    n_clauses = n_active = 0
    for src in docs:
        parsed = parse_spec(src)
        report["issues"] += parsed.issues
        for c in parsed.clauses:
            cid = f"{pid}:{c.locator}"
            sha = clause_sha(c.text)
            cite = spec_citation(cid, c)
            cr = by_loc.get(c.locator)
            rule_rows: list[tuple[dict[str, Any], str, list[str], Any]] = []
            if cr is None:
                rule_status = "not_extracted"
                report["not_extracted"].append(c.locator)
            elif cr.clause_sha != sha:
                rule_status = "stale"
                report["stale"].append(c.locator)
                rule_rows = [(r, "stale", ["the clause text changed after these rules were extracted"], None) for r in cr.rules]
            else:
                for r in cr.rules:
                    chk = check_rule(r, c.text, parsed.section_title or "", known["types"], known["tags"])
                    rule_rows.append((r, "active" if chk.ok else "rejected", chk.problems, chk))
                ok = sum(1 for _, st, _, _ in rule_rows if st == "active")
                rule_status = cr.status if ok == len(rule_rows) else ("partial" if ok else "unclear")
            conn.execute("INSERT INTO spec_clauses(id, project_id, locator, title, text, citation, section, section_title, "
                         "article, article_title, label, level, parent_locator, lead_in, doc, start_line, end_line, "
                         "clause_sha, rule_status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (cid, pid, c.locator, f"{c.section_title.title()}: {c.article_title.title()}", c.text, dumps(cite),
                          c.section, c.section_title, c.article, c.article_title, c.label, c.level, c.parent_locator,
                          dumps(c.lead_in), c.doc, c.start_line, c.end_line, sha, rule_status))
            _add_code(conn, pid, c.locator, "spec", cid)
            _add_code(conn, pid, c.section, "spec_section", cid)
            for i, (r, status, problems, chk) in enumerate(rule_rows, start=1):
                attr = canonical_attribute(r.get("attribute")) or r.get("attribute") or "?"
                value = chk.value if chk is not None and chk.ok else r.get("value")
                if isinstance(value, float) and value.is_integer():
                    value = int(value)
                unit = chk.unit if chk is not None and chk.ok else canonical_unit(r.get("unit"))
                rid = f"{cid}#{i}"
                conn.execute("INSERT INTO requirements(id, project_id, clause_id, applies_tags, applies_types, attribute, op, "
                             "value, unit, scope, status, quote, problems) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (rid, pid, cid, dumps(r.get("applies_tags", [])), dumps(r.get("applies_types", [])), attr,
                              r.get("op") or "?", dumps(value), unit, scope_for(attr) if attr in attributes() else "product",
                              status, r.get("quote"), dumps(problems)))
                if status == "active":
                    n_active += 1
                    continue
                if status == "rejected":
                    report["rejected"].append(f"{rid}: {'; '.join(problems)}")
                code = "SPEC_RULE_UNCLEAR" if status == "rejected" else "SPEC_RULE_STALE"
                what = f"{attr} {r.get('op')} {r.get('value')} {r.get('unit') or ''}".strip()
                msg = (f"{c.citation_label}: extracted rule '{what}' failed the check ({'; '.join(problems)}). It is not used; "
                       f"check this clause by hand." if status == "rejected" else
                       f"{c.citation_label} changed after its rules were extracted; rule '{what}' is not used until "
                       f"extraction runs again.")
                fid = next_id(conn, "FLG")
                conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, "
                             "message, suggested_action, confidence, needs_human, needs_human_reason, citations, created_at, "
                             "dedupe_key) VALUES (?,?,?,?, 'open', 'spec_clause', ?, NULL, ?, ?, 1.0, 1, 'low_confidence', ?, ?, ?)",
                             (fid, pid, code, "warning", cid, msg, "Review the clause and re-run `amber-site extract-rules`.",
                              dumps([cite]), now_iso(), f"{pid}:{code}:{rid}"))
            if cr is not None and cr.status == "unclear" and cr.clause_sha == sha:
                report["unclear"].append(f"{c.locator}: {cr.note}")
                fid = next_id(conn, "FLG")
                conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, "
                             "message, suggested_action, confidence, needs_human, needs_human_reason, citations, created_at, "
                             "dedupe_key) VALUES (?,?,?,?, 'open', 'spec_clause', ?, NULL, ?, ?, 1.0, 1, 'ambiguous', ?, ?, ?)",
                             (fid, pid, "SPEC_RULE_UNCLEAR", "warning", cid,
                              f"{c.citation_label}: the requirement could not be captured as a checkable rule ({cr.note}). "
                              f"Decisions on it are not checked automatically; check this clause by hand.",
                              "Review the clause; add the attribute to the vocabulary if it should be checked.",
                              dumps([cite]), now_iso(), f"{pid}:SPEC_RULE_UNCLEAR:{cid}"))
            th = text_hash(c.search_text)
            old_hash, vec, vec_model = (kept_vectors or {}).get(f"{cid}#text", (None, None, None))
            keep = old_hash == th
            conn.execute("INSERT INTO chunks(id, project_id, kind, ref_id, locator, text, text_hash, embedding, embedding_model) "
                         "VALUES (?,?,?,?,?,?,?,?,?)",
                         (f"{cid}#text", pid, "spec", cid, c.citation_label, c.search_text, th,
                          vec if keep else None, vec_model if keep else None))
            conn.execute("INSERT INTO chunks_fts(text, chunk_id, project_id) VALUES (?,?,?)",
                         (c.search_text, f"{cid}#text", pid))
            n_clauses += 1
    return {"counts": {"spec_clauses": n_clauses, "requirements": n_active}, "report": report}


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
