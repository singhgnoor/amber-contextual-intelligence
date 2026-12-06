"""What is behind this wall: a record of what went into a wall before it was closed, and a drill check.

Two kinds of rows, both with citations:

  wall_records     one close-up of a room's walls (who recorded it, when, how, the pre-close photo)
  hidden_services  each pipe or conduit that close-up found: kind, size, and its path in plan metres
                   (x, y on the wall line; z = height above the finished floor)

Reference rows come from `wall_records.csv` + `hidden_services.csv` in the project folder (re-seeded when the
files change). Site rows are recorded over MCP/REST (`record_wall_contents`) and survive a re-seed.

`drill_check` answers "is it safe to drill/fix/cut here?" by distance from the spot to every recorded service.
The rules are the same as everywhere else: the code decides, not a model; and **no record is not the same as
nothing there**. A wall nobody recorded before close-up gets `unknown`, never `clear`.
"""

from __future__ import annotations

import math
import re
import sqlite3
from typing import Any

from .db import dumps, next_id, now_iso, one, project_now, rows

# kind -> (default criticality, plain words)
SERVICE_KINDS: dict[str, tuple[str, str]] = {
    "water_pipe": ("critical", "water pipe"),
    "gas_pipe": ("critical", "gas pipe"),
    "sprinkler_pipe": ("critical", "sprinkler pipe"),
    "electrical_conduit": ("critical", "electrical conduit"),
    "drain_pipe": ("warning", "drain pipe"),
    "data_conduit": ("warning", "data conduit"),
    "other": ("warning", "service"),
}
WALL_TOL_M = 0.3     # a point this close to a room edge is "on that wall"
RECORD_TOL_M = 0.5   # recorded service points must be this close to a wall of the room they were recorded in
STOP_M = 0.15        # clearance (surface to surface) at or under which drilling must stop
CHECK_M = 0.40       # clearance under which someone should look before drilling
MAX_HEIGHT_M = 10.0
ROLE_RE = re.compile(r"[A-Z][A-Z0-9_]{1,40}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class WallError(ValueError):
    pass


# ------------------------------------------------------------------ geometry (plan metres, z = height)

def _seg_dist(p: tuple[float, ...], a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """Distance from point p to segment ab, in as many dimensions as the tuples have."""
    ab = [bb - aa for aa, bb in zip(a, b)]
    ap = [pp - aa for aa, pp in zip(a, p)]
    denom = sum(v * v for v in ab)
    t = 0.0 if denom == 0 else max(0.0, min(1.0, sum(x * y for x, y in zip(ap, ab)) / denom))
    return math.sqrt(sum((aa + t * v - pp) ** 2 for aa, v, pp in zip(a, ab, p)))


def path_distance(p: tuple[float, ...], path: list[list[float]]) -> float:
    dims = len(p)
    pts = [tuple(q[:dims]) for q in path]
    if len(pts) == 1:
        return math.dist(p, pts[0])
    return min(_seg_dist(p, a, b) for a, b in zip(pts, pts[1:]))


def edge_distance(x: float, y: float, polygon: list[list[float]]) -> float:
    n = len(polygon)
    return min(_seg_dist((x, y), tuple(polygon[i]), tuple(polygon[(i + 1) % n])) for i in range(n))


def _edges(polygon: list[list[float]]) -> list[tuple[str, tuple[float, float], tuple[float, float]]]:
    """Each wall of a room as (side, a, b). Plan north is min y, west is min x; a wall's side is the direction of its
    outward face (axis-aligned rooms: the four compass walls)."""
    n = len(polygon)
    cx = sum(p[0] for p in polygon) / n
    cy = sum(p[1] for p in polygon) / n
    out = []
    for i in range(n):
        a, b = (polygon[i][0], polygon[i][1]), (polygon[(i + 1) % n][0], polygon[(i + 1) % n][1])
        mx, my = (a[0] + b[0]) / 2 - cx, (a[1] + b[1]) / 2 - cy
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        side = ("north" if my < 0 else "south") if dx >= dy else ("west" if mx < 0 else "east")
        out.append((side, a, b))
    return out


def _same_line(e: tuple, f: tuple, tol: float) -> bool:
    """Two wall segments lie on the same wall line (parallel, and f's ends within tol of e's line)."""
    (ax, ay), (bx, by) = e[1], e[2]
    (cx, cy), (dx, dy) = f[1], f[2]
    ux, uy, vx, vy = bx - ax, by - ay, dx - cx, dy - cy
    lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
    if lu == 0 or lv == 0 or abs(ux * vy - uy * vx) / (lu * lv) > 0.05:
        return False
    return all(abs((px - ax) * uy - (py - ay) * ux) / lu <= tol for px, py in ((cx, cy), (dx, dy)))


_SIDE = r"(?:north|south|east|west)"
# a note that names the walls it recorded ('West wall of Data Hall A recorded ...') limits the record to those walls;
# 'Only the south wall carries services' says where services are, not what was recorded, so it doesn't
_SCOPE_RE = re.compile(rf"\b({_SIDE}(?:(?:\s*,\s*|\s+and\s+|\s*&\s*){_SIDE})*)\s+walls?\b(?:\s+of\s+[^.;]*?)?\s+"
                       r"(?:(?:was|were)\s+)?recorded\b", re.I)


def record_sides(note: str | None) -> set[str] | None:
    """Which walls a close-up covers: the sides its note names as recorded, else None (all of the room's walls)."""
    m = _SCOPE_RE.search(note or "")
    return {s.lower() for s in re.findall(_SIDE, m.group(1), re.I)} if m else None


def _on_walls(path: list[list[float]], polygon: list[list[float]], tol: float) -> bool:
    """Every point and segment midpoint of the path lies on the room's outline."""
    pts = [(p[0], p[1]) for p in path]
    mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(pts, pts[1:])]
    return all(edge_distance(x, y, polygon) <= tol for x, y in pts + mids)


def parse_path(raw: str) -> list[list[float]]:
    """'18 27 1.1|18 39 1.1' -> [[18, 27, 1.1], [18, 39, 1.1]]"""
    out = []
    for part in (raw or "").split("|"):
        nums = [float(v) for v in part.replace(",", " ").split()]
        if len(nums) != 3:
            raise WallError(f"path point '{part.strip()}' needs x y z in metres")
        out.append(nums)
    if len(out) < 2:
        raise WallError("a service path needs at least two points")
    return out


# ------------------------------------------------------------------ seed (reference rows)

def seed_walls(conn: sqlite3.Connection, pid: str, root, zone_ids: dict[str, str], read_csv, cite) -> dict[str, int]:
    """Load wall_records.csv + hidden_services.csv. Called inside seed_project's transaction."""
    conn.execute("DELETE FROM hidden_services WHERE project_id = ? AND origin = 'reference'", (pid,))
    conn.execute("DELETE FROM wall_records WHERE project_id = ? AND origin = 'reference'", (pid,))
    n_rec = n_svc = 0
    if (root / "wall_records.csv").exists():
        for row_no, r, line in read_csv(root / "wall_records.csv"):
            rid = f"{pid}:{r['record_id']}"
            c = cite("wall_record", rid, "wall_records.csv",
                     f"{r['record_id']}: room {r['zone']} walls recorded {r.get('closed_on') or '(no date)'}", line, row_no)
            conn.execute("INSERT INTO wall_records(id, project_id, zone_id, closed_on, recorded_by_role, method, capture_id, "
                         "note, origin, citation, created_at, dedupe_key) VALUES (?,?,?,?,?,?,NULL,?, 'reference', ?,?,?)",
                         (rid, pid, zone_ids.get(r.get("zone", "")), r.get("closed_on") or None, r.get("recorded_by") or None,
                          r.get("method") or None, r.get("note") or None, dumps(c), now_iso(), f"ref:{rid}"))
            n_rec += 1
    if (root / "hidden_services.csv").exists():
        for row_no, r, line in read_csv(root / "hidden_services.csv"):
            sid = f"{pid}:{r['service_id']}"
            kind = r["kind"] if r.get("kind") in SERVICE_KINDS else "other"
            c = cite("hidden_service", sid, "hidden_services.csv", f"{r['service_id']} ({r.get('label') or kind})", line, row_no)
            conn.execute("INSERT INTO hidden_services(id, project_id, record_id, kind, label, path, diameter_mm, material, carries, "
                         "criticality, note, origin, citation, created_at, dedupe_key) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'reference', ?,?,?)",
                         (sid, pid, f"{pid}:{r['record_id']}" if r.get("record_id") else None, kind, r.get("label") or kind,
                          dumps(parse_path(r["path"])), float(r["diameter_mm"]) if r.get("diameter_mm") else None,
                          r.get("material") or None, r.get("carries") or None,
                          r.get("criticality") if r.get("criticality") in {"critical", "warning"} else SERVICE_KINDS[kind][0],
                          r.get("note") or None, dumps(c), now_iso(), f"ref:{sid}"))
            n_svc += 1
    return {"wall_records": n_rec, "hidden_services": n_svc}


# ------------------------------------------------------------------ reading

def _zones(conn: sqlite3.Connection, pid: str) -> list[dict[str, Any]]:
    return rows(conn, "SELECT id, code, name, kind, polygon, marker_id, citation FROM zones WHERE project_id = ?", (pid,))


def _label(z: dict[str, Any] | None) -> str | None:
    return f"{z['name']} {z['code']}" if z else None


def _view(svc: dict[str, Any], records: dict[str, dict[str, Any]], zones: list[dict[str, Any]]) -> dict[str, Any]:
    rec = records.get(svc["record_id"] or "")
    walls_of = [z for z in zones if _on_walls(svc["path"], z["polygon"], WALL_TOL_M)]
    heights = [p[2] for p in svc["path"]]
    cites = [svc["citation"]] + ([rec["citation"]] if rec else []) + ([rec["photo_citation"]] if rec and rec.get("photo_citation") else [])
    return {"id": svc["id"], "kind": svc["kind"], "kind_label": SERVICE_KINDS.get(svc["kind"], SERVICE_KINDS["other"])[1],
            "label": svc["label"], "path": svc["path"], "diameter_mm": svc["diameter_mm"], "material": svc["material"],
            "carries": svc["carries"], "criticality": svc["criticality"], "note": svc["note"], "origin": svc["origin"],
            "height_m": [min(heights), max(heights)],
            "in_walls_of": [{"id": z["id"], "code": z["code"], "name": z["name"]} for z in walls_of],
            "record": ({"id": rec["id"], "zone": rec["zone_label"], "closed_on": rec["closed_on"],
                        "recorded_by_role": rec["recorded_by_role"], "method": rec["method"], "capture_id": rec["capture_id"],
                        "note": rec["note"]} if rec else None),
            "citations": cites}


def _records(conn: sqlite3.Connection, pid: str, zones: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_id = {z["id"]: z for z in zones}
    out = {}
    for r in rows(conn, "SELECT * FROM wall_records WHERE project_id = ? ORDER BY closed_on, id", (pid,)):
        r["zone_label"] = _label(by_id.get(r["zone_id"]))
        r["photo_citation"] = None
        if r["capture_id"]:
            cap = one(conn, "SELECT id, title, captured_at, client_capture_id FROM captures WHERE id = ?", (r["capture_id"],))
            if cap:
                r["photo_citation"] = {"source_type": "photo", "ref_id": cap["id"], "doc": "Site Memory",
                                       "locator": f"{cap['id']} ({cap['title'] or 'pre-close photo'}, {cap['captured_at'][:10]})",
                                       "quote": cap["title"] or "pre-close photo"}
        out[r["id"]] = r
    return out


def list_hidden(conn: sqlite3.Connection, pid: str, zone: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every recorded service (optionally only those in one room's walls) and the close-ups behind them."""
    zones = _zones(conn, pid)
    records = _records(conn, pid, zones)
    services = [_view(s, records, zones) for s in rows(conn, "SELECT * FROM hidden_services WHERE project_id = ? ORDER BY id", (pid,))]
    recs = list(records.values())
    if zone is not None:
        services = [s for s in services if any(w["id"] == zone["id"] for w in s["in_walls_of"])
                    or (s["record"] and records[s["record"]["id"]]["zone_id"] == zone["id"])]
        recs = [r for r in recs if r["zone_id"] == zone["id"]]
    documented = {r["zone_id"] for r in records.values() if r["zone_id"]}
    return {"services": services,
            "records": [{"id": r["id"], "zone_id": r["zone_id"], "zone": r["zone_label"], "closed_on": r["closed_on"],
                         "recorded_by_role": r["recorded_by_role"], "method": r["method"], "capture_id": r["capture_id"],
                         "note": r["note"], "origin": r["origin"], "citations": [c for c in (r["citation"], r["photo_citation"]) if c]}
                        for r in recs],
            "documented_zones": sorted(documented),
            "undocumented_zones": [{"id": z["id"], "code": z["code"], "name": z["name"]} for z in zones
                                   if z["id"] not in documented and z["kind"] in {"room", "corridor"}]}


# ------------------------------------------------------------------ drill check

def drill_check(conn: sqlite3.Connection, pid: str, x: float, y: float, z: float | None = None) -> dict[str, Any]:
    """Before drilling, fixing or cutting at plan point (x, y), height z: what's recorded nearby?"""
    zones = _zones(conn, pid)
    on_walls = [zn for zn in zones if edge_distance(x, y, zn["polygon"]) <= WALL_TOL_M]
    inside = next((zn for zn in zones if _inside(x, y, zn["polygon"])), None)
    records = _records(conn, pid, zones)
    by_id = {zn["id"]: zn for zn in zones}
    # the wall lines at this spot (a corner has two), and which of them a close-up recorded. A record covers its room's
    # walls (or only the sides its note names); a partition is covered if either room's record covers that line.
    here = [(zn, e) for zn in zones for e in _edges(zn["polygon"]) if _seg_dist((x, y), e[1], e[2]) <= WALL_TOL_M]
    covered: list[tuple[dict[str, Any], tuple]] = []
    for r in records.values():
        zr = by_id.get(r["zone_id"])
        if zr is None:
            continue
        sides = record_sides(r["note"])
        covered += [(r, f) for f in _edges(zr["polygon"])
                    if (sides is None or f[0] in sides) and _seg_dist((x, y), f[1], f[2]) <= WALL_TOL_M]

    def covering_of(e: tuple) -> list[dict[str, Any]]:
        return [r for r, f in covered if _same_line(e, f, WALL_TOL_M)]

    line_cover = [(zn, e, covering_of(e)) for zn, e in here]
    covering = list({r["id"]: r for _, _, rs in line_cover for r in rs}.values())
    zone_documented = {zn["id"]: all(rs for z2, _, rs in line_cover if z2["id"] == zn["id"]) for zn in on_walls}
    hits = []
    for s in rows(conn, "SELECT * FROM hidden_services WHERE project_id = ?", (pid,)):
        radius = (s["diameter_mm"] or 0) / 2000
        if z is None:
            clearance = path_distance((x, y), s["path"]) - radius
        else:
            clearance = path_distance((x, y, z), s["path"]) - radius
        if clearance > CHECK_M:
            continue
        v = _view(s, records, zones)
        level = "stop" if clearance <= STOP_M and z is not None else "check"
        lo, hi = v["height_m"]
        at = f"{lo:g} m" if lo == hi else f"{lo:g}–{hi:g} m"
        if z is None:
            words = f"{v['label']} ({v['kind_label']}) runs in this wall at {at} above the floor"
        else:
            words = f"{v['label']} ({v['kind_label']}) is {max(0, round(clearance * 1000))} mm away"
        hits.append({**v, "clearance_mm": max(0, round(clearance * 1000)), "level": level, "message": words})
    hits.sort(key=lambda h: (h["level"] != "stop", h["criticality"] != "critical", h["clearance_mm"]))
    # documented = every wall line at this spot is covered by a close-up record (not merely: one of the rooms has one)
    documented = bool(line_cover) and all(rs for _, _, rs in line_cover)
    partial = [r for r in records.values() if r["zone_id"] in {zn["id"] for zn in on_walls} and r not in covering]
    where = ", ".join(_label(zn) for zn in on_walls) if on_walls else (_label(inside) or "outside every room")

    if any(h["level"] == "stop" for h in hits):
        verdict, conf, reason = "stop", 0.9, "strike_risk"
        msg = f"Stop. {hits[0]['message']} (recorded before the wall was closed). Don't drill here; move the fixing or get the trade to confirm."
    elif hits:
        verdict, conf, reason = "check", 0.8, "strike_risk"
        msg = (f"Check first. {hits[0]['message']}." + ("" if z is not None else " Give the drilling height for a firm answer.")
               + " Use a detector or ask the trade before drilling.")
    elif documented:
        verdict, conf, reason = "clear", 0.8, None
        msg = (f"Nothing recorded within {int(CHECK_M * 1000)} mm of this spot on the wall of {where}. Records only hold what was "
               "logged before close-up, so still scan with a detector.")
    else:
        verdict, conf, reason = "unknown", 0.3, ("no_wall_record" if on_walls else "not_on_a_wall")
        other = "; ".join(f"{r['id'].split(':', 1)[-1]} for {r['zone_label']} covers "
                          + (" and ".join(sorted(record_sides(r["note"]) or [])) + " wall only" if record_sides(r["note"])
                             else "other walls") for r in partial)
        msg = (f"No record of what went into this wall ({where}) before it was closed"
               + (f" ({other}, not this one)" if other else "")
               + ". That doesn't mean it's empty: scan it or ask the MEP coordinator before drilling." if on_walls else
               f"This spot isn't on a wall ({where}); we only keep records of what goes into walls. Scan before drilling.")
    return {"verdict": verdict, "message": msg, "point": {"x": x, "y": y, "z": z}, "on_wall_of": [
                {"id": zn["id"], "code": zn["code"], "name": zn["name"], "documented": zone_documented[zn["id"]]} for zn in on_walls],
            "documented": documented, "nearby": hits,
            "records": [{"id": r["id"], "zone": r["zone_label"], "closed_on": r["closed_on"], "recorded_by_role": r["recorded_by_role"]}
                        for r in covering],
            "thresholds_mm": {"stop": int(STOP_M * 1000), "check": int(CHECK_M * 1000)},
            "_confidence": conf, "_reason": reason,
            "_sources": [c for h in hits for c in h["citations"]] + [r["citation"] for r in covering]}


def _inside(x: float, y: float, polygon: list[list[float]]) -> bool:
    from .geometry import point_in_polygon
    return point_in_polygon((x, y), polygon)


def flag_drill_risk(conn: sqlite3.Connection, pid: str, check: dict[str, Any]) -> str | None:
    """Record a risky drill check as an open DRILL_STRIKE_RISK flag (idempotent per spot and services). Call inside tx()."""
    if check["verdict"] not in {"stop", "check"} or not check["nearby"]:
        return None
    p = check["point"]
    top = check["nearby"][0]
    severity = "critical" if check["verdict"] == "stop" and top["criticality"] == "critical" else "warning"
    zone_id = (check["on_wall_of"] or [{}])[0].get("id")
    key = (f"{pid}:DRILL_STRIKE_RISK:{round(p['x'], 1)}:{round(p['y'], 1)}:{'-' if p['z'] is None else round(p['z'], 1)}:"
           + ",".join(sorted(h["id"] for h in check["nearby"])))
    hit = one(conn, "SELECT id FROM flags WHERE dedupe_key = ?", (key,))
    if hit:
        return hit["id"]
    fid = next_id(conn, "FLG")
    at = f"x {p['x']:g} m, y {p['y']:g} m" + ("" if p["z"] is None else f", {p['z']:g} m up")
    conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, message, "
                 "suggested_action, subject_zone_id, subject_x, subject_y, confidence, needs_human, needs_human_reason, citations, "
                 "created_at, dedupe_key) VALUES (?,?, 'DRILL_STRIKE_RISK', ?, 'open', 'drill_check', ?, NULL, ?, ?, ?, ?, ?, ?, 1, "
                 "'strike_risk', ?, ?, ?)",
                 (fid, pid, severity, top["id"], f"Drilling at {at}: {check['message']}",
                  "Move the fixing or have the trade confirm the route before drilling.", zone_id, p["x"], p["y"],
                  check["_confidence"], dumps(check["_sources"]), now_iso(), key))
    return fid


# ------------------------------------------------------------------ recording a close-up from site

def record_wall(conn: sqlite3.Connection, pid: str, zone: dict[str, Any], services: list[dict[str, Any]], *,
                recorded_by_role: str, closed_on: str | None, method: str | None, note: str | None,
                capture: dict[str, Any] | None, client_record_id: str | None) -> tuple[str, bool]:
    """Store one close-up of a room's walls and what it found. Call inside tx(). Returns (record id, duplicate)."""
    if not recorded_by_role or not ROLE_RE.fullmatch(recorded_by_role):
        raise WallError("recorded_by_role must be a role label like ELECTRICAL_FOREMAN (no personal names)")
    if closed_on and not DATE_RE.fullmatch(closed_on):
        raise WallError("closed_on must be a date like 2027-01-11")
    key = f"{pid}:wall:{client_record_id}" if client_record_id else None
    if key:
        hit = one(conn, "SELECT id FROM wall_records WHERE dedupe_key = ?", (key,))
        if hit:
            return hit["id"], True
    plan = one(conn, "SELECT width_m, height_m FROM plans WHERE project_id = ?", (pid,))
    clean = []
    for i, s in enumerate(services or [], start=1):
        kind = s.get("kind")
        if kind not in SERVICE_KINDS:
            raise WallError(f"service {i}: kind must be one of {', '.join(SERVICE_KINDS)}")
        path = s.get("path")
        if isinstance(path, str):
            path = parse_path(path)
        if not isinstance(path, list) or len(path) < 2 or not all(isinstance(p, (list, tuple)) and len(p) == 3 for p in path):
            raise WallError(f"service {i}: path needs at least two [x, y, z] points in metres")
        path = [[float(v) for v in p] for p in path]
        for x, y, zz in path:
            if not (0 <= x <= plan["width_m"] and 0 <= y <= plan["height_m"] and 0 <= zz <= MAX_HEIGHT_M):
                raise WallError(f"service {i}: point ({x:g}, {y:g}, {zz:g}) is off the plan or above {MAX_HEIGHT_M:g} m")
        if not _on_walls(path, zone["polygon"], RECORD_TOL_M):
            raise WallError(f"service {i}: its path isn't along a wall of {zone['name']} {zone['code']}. Give points on the "
                            "wall line (not guessing which wall was meant).")
        dia = s.get("diameter_mm")
        if dia is not None and not (0 < float(dia) <= 1000):
            raise WallError(f"service {i}: diameter_mm must be between 0 and 1000")
        crit = s.get("criticality") if s.get("criticality") in {"critical", "warning"} else SERVICE_KINDS[kind][0]
        clean.append({**s, "path": path, "kind": kind, "criticality": crit, "diameter_mm": float(dia) if dia is not None else None})
    rid = next_id(conn, "WRC")
    zl = _label(zone)
    quote = note or f"{len(clean)} service(s) recorded in the walls of {zl} before close-up"
    cite = {"source_type": "wall_record", "ref_id": rid, "doc": "Site Memory",
            "locator": f"{rid}: {zl} walls recorded {closed_on or project_now(conn, pid)[:10]} by {recorded_by_role.replace('_', ' ').lower()}",
            "quote": quote}
    conn.execute("INSERT INTO wall_records(id, project_id, zone_id, closed_on, recorded_by_role, method, capture_id, note, origin, "
                 "citation, created_at, dedupe_key) VALUES (?,?,?,?,?,?,?,?, 'site', ?,?,?)",
                 (rid, pid, zone["id"], closed_on or project_now(conn, pid)[:10], recorded_by_role, method, (capture or {}).get("id"), note,
                  dumps(cite), now_iso(), key))
    for s in clean:
        sid = next_id(conn, "HSV")
        label = s.get("label") or f"{SERVICE_KINDS[s['kind']][1]}" + (f" {s['diameter_mm']:g} mm" if s["diameter_mm"] else "")
        scite = {"source_type": "hidden_service", "ref_id": sid, "doc": "Site Memory", "locator": f"{sid} ({label}) in {rid}",
                 "quote": s.get("note") or label}
        conn.execute("INSERT INTO hidden_services(id, project_id, record_id, kind, label, path, diameter_mm, material, carries, "
                     "criticality, note, origin, citation, created_at, dedupe_key) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'site', ?,?, NULL)",
                     (sid, pid, rid, s["kind"], label, dumps(s["path"]), s["diameter_mm"], s.get("material"), s.get("carries"),
                      s["criticality"], s.get("note"), dumps(scite), now_iso()))
    return rid, False
