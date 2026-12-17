"""Test Data Centre: a four-floor, 44-space demonstration building, kept apart from Project Alpha.

Everything is generated here in plain Python from one fixed layout, so the web view, the Blender model and the chat
all read the same records. Two states per piece of equipment:

- Ideal: where the drawings put it, plus drawing revisions a person approved.
- Current: the newest install check or CCTV sighting. No evidence is "unchecked", never "missing", and a position is
  "last recorded", never "is at".

Approvals are the only thing written, to `centre_approvals` in the app database, and always by a person (a role).
All data is synthetic.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .db import now_iso, rows, tx

PROJECT_ID = "test-dc"
NAME = "Test Data Centre (synthetic)"
WIDTH, DEPTH = 48.0, 30.0
FLOOR_HEIGHT, WALL_HEIGHT = 4.5, 4.0
CORRIDOR = (13.0, 17.0)  # y range of the east-west corridor on every floor
DOOR = 1.6  # door width, metres
NORTH_X = [0, 14, 28, 36, 42, 48]
SOUTH_X = [0, 10, 20, 30, 40, 48]
ROLES = ("PROJECT_MANAGER", "SITE_MANAGER", "ENGINEER_OF_RECORD")
SERVICE_KINDS = ("power", "data", "water", "sprinkler", "drainage")

# name, kind for the five rooms north of the corridor, then the five south of it
FLOORS: dict[str, dict[str, Any]] = {
    "L1": {"name": "Ground: power and logistics", "rooms": [
        ("Loading Bay", "logistics"), ("Generator Hall", "generator"), ("Main Switchgear", "electrical"),
        ("Fuel & Pump Room", "mechanical"), ("Stair & Lift Core", "stair"),
        ("Security & Entry", "office"), ("Fire Control Room", "office"), ("Staging Store", "storage"),
        ("Water Treatment", "mechanical"), ("MV Intake", "electrical")]},
    "L2": {"name": "Data hall level 2", "rooms": [
        ("Data Hall 2A", "data_hall"), ("Data Hall 2B", "data_hall"), ("Meet-Me Room 2", "network"),
        ("Network Room 2", "network"), ("Stair & Lift Core", "stair"),
        ("Electrical Room 2", "electrical"), ("UPS Room 2", "ups"), ("Battery Room 2", "battery"),
        ("CRAH Gallery 2", "cooling"), ("Site Office 2", "office")]},
    "L3": {"name": "Data hall level 3", "rooms": [
        ("Data Hall 3A", "data_hall"), ("Data Hall 3B", "data_hall"), ("Meet-Me Room 3", "network"),
        ("Network Room 3", "network"), ("Stair & Lift Core", "stair"),
        ("Electrical Room 3", "electrical"), ("UPS Room 3", "ups"), ("Battery Room 3", "battery"),
        ("CRAH Gallery 3", "cooling"), ("Site Office 3", "office")]},
    "L4": {"name": "Roof plant", "rooms": [
        ("Chiller Plant", "chiller"), ("Pump Room", "mechanical"), ("Cooling Water Tanks", "tanks"),
        ("BMS Control", "network"), ("Stair & Lift Core", "stair"),
        ("Electrical Room 4", "electrical"), ("Sprinkler Valve Room", "mechanical"), ("Roof Store", "storage"),
        ("Workshop", "storage"), ("Mechanical Plant 4", "mechanical")]},
}

# kind -> (tag code, description, footprint w x d, height, positions as fractions of the room)
EQUIPMENT: dict[str, list[tuple[str, str, float, float, float, list[tuple[float, float]]]]] = {
    "generator": [("GEN", "Diesel generator 2.5 MVA", 4.5, 1.8, 2.4, [(0.3, 0.35), (0.7, 0.35)])],
    "electrical": [("SB", "Switchboard 480 V", 2.4, 0.9, 2.1, [(0.3, 0.3), (0.7, 0.3)])],
    "ups": [("UPS", "UPS module 750 kVA", 1.8, 1.0, 1.9, [(0.3, 0.35), (0.7, 0.35)])],
    "battery": [("BAT", "Battery string", 2.2, 0.9, 1.8, [(0.3, 0.35), (0.7, 0.35)])],
    "cooling": [("CRAH", "Computer room air handler", 1.8, 0.9, 2.0, [(0.2, 0.4), (0.5, 0.4), (0.8, 0.4)])],
    "network": [("NR", "Network rack", 0.8, 1.1, 2.2, [(0.35, 0.4), (0.65, 0.4)])],
    "chiller": [("CH", "Air-cooled chiller 1.2 MW", 3.8, 1.6, 2.3, [(0.3, 0.35), (0.7, 0.35)])],
    "tanks": [("TK", "Cooling water tank", 2.5, 2.5, 3.0, [(0.5, 0.4)])],
    "mechanical": [("PMP", "Pump set", 1.4, 0.8, 1.2, [(0.35, 0.35), (0.65, 0.35)])],
}

# Drawing revisions change the Ideal map once a person approves them. `approved` ones are already on the drawings.
REVISIONS = [
    {"id": "REV-101", "tag": "L2-UPS-2", "dx": 1.0, "dy": 0.0, "date": "2026-11-20", "approved": True,
     "drawing": "E-202 rev C", "summary": "Shift L2-UPS-2 1.0 m east to give 1.2 m front clearance"},
    {"id": "REV-102", "tag": "L3-CRAH-2", "dx": -1.5, "dy": 0.0, "date": "2026-12-10", "approved": False,
     "drawing": "M-303 rev B", "summary": "Move L3-CRAH-2 1.5 m west to clear the sprinkler riser"},
    {"id": "REV-103", "tag": "L1-GEN-2", "dx": -1.0, "dy": 0.0, "date": "2026-12-12", "approved": False,
     "drawing": "E-101 rev D", "summary": "Move L1-GEN-2 1.0 m west so its exhaust clears the intake louvre"},
]


# ------------------------------------------------------------------ building

def _rooms(level: str) -> list[dict[str, Any]]:
    spec, out = FLOORS[level], []
    for row, (xs, y0, y1) in enumerate(((NORTH_X, 0.0, CORRIDOR[0]), (SOUTH_X, CORRIDOR[1], DEPTH))):
        for i in range(5):
            name, kind = spec["rooms"][row * 5 + i]
            x0, x1 = float(xs[i]), float(xs[i + 1])
            out.append({"id": f"{level}-{'N' if row == 0 else 'S'}{i + 1}", "level": level, "name": name, "kind": kind,
                        "polygon": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                        "door": [(x0 + x1) / 2, CORRIDOR[0] if row == 0 else CORRIDOR[1]]})
    out.append({"id": f"{level}-C", "level": level, "name": f"Corridor {level}", "kind": "corridor",
                "polygon": [[0, CORRIDOR[0]], [WIDTH, CORRIDOR[0]], [WIDTH, CORRIDOR[1]], [0, CORRIDOR[1]]], "door": None})
    return out


def _walls(rooms: list[dict[str, Any]]) -> list[list[list[float]]]:
    """Wall segments [[x1, y1], [x2, y2]] for one floor: the outside, the corridor walls with a door gap per room,
    and the partitions between rooms. The walkthrough collides with these and Blender extrudes them."""
    w: list[list[list[float]]] = [[[0, 0], [WIDTH, 0]], [[WIDTH, 0], [WIDTH, DEPTH]], [[WIDTH, DEPTH], [0, DEPTH]],
                                  [[0, DEPTH], [0, 0]]]
    for xs, y in ((NORTH_X, CORRIDOR[0]), (SOUTH_X, CORRIDOR[1])):
        doors = sorted(r["door"][0] for r in rooms if r["door"] and r["door"][1] == y)
        x = 0.0
        for d in doors:
            w.append([[x, y], [d - DOOR / 2, y]])
            x = d + DOOR / 2
        w.append([[x, y], [WIDTH, y]])
    w += [[[x, 0], [x, CORRIDOR[0]]] for x in NORTH_X[1:-1]]
    w += [[[x, CORRIDOR[1]], [x, DEPTH]] for x in SOUTH_X[1:-1]]
    return [[[float(a), float(b)] for a, b in seg] for seg in w]


def _equipment(room: dict[str, Any], counter: dict[str, int]) -> list[dict[str, Any]]:
    (x0, y0), (x1, _), (_, y1) = room["polygon"][0], room["polygon"][1], room["polygon"][2]
    north = y0 == 0
    out: list[dict[str, Any]] = []

    def add(tag, desc, category, x, y, w, d, h):
        out.append({"tag": tag, "description": desc, "category": category, "level": room["level"], "room": room["id"],
                    "drawn": [round(x, 2), round(y, 2)], "size": [w, d, h]})

    if room["kind"] == "data_hall":
        hall = room["name"][-1]  # A or B
        rows_y = [y0 + 3, y0 + 6.5, y0 + 10] if north else [y1 - 3, y1 - 6.5, y1 - 10]
        n = 0
        for ry in rows_y:
            for k in range(8):
                n += 1
                add(f"{room['level']}-RK-{hall}{n:02d}", "Server rack 42U", "rack", x0 + 3.3 + k * 1.0, ry, 0.6, 1.2, 2.2)
        for k, fy in enumerate((0.25, 0.7), start=1):
            add(f"{room['level']}-PDU-{hall}{k}", "Power distribution unit", "pdu", x0 + 1.4, y0 + fy * (y1 - y0), 1.0, 0.8, 1.8)
            add(f"{room['level']}-CRAH-{hall}{k}", "Computer room air handler", "crah", x1 - 1.4, y0 + fy * (y1 - y0), 0.9, 1.8, 2.0)
        return out
    for code, desc, w, d, h, spots in EQUIPMENT.get(room["kind"], []):
        for fx, fy in spots:
            fy = fy if north else 1 - fy  # keep equipment off the corridor door wall
            counter[code] = k = counter.get(code, 0) + 1  # numbered per floor, so two pump rooms don't share tags
            add(f"{room['level']}-{code}-{k}", desc, code.lower(), x0 + fx * (x1 - x0), y0 + fy * (y1 - y0), w, d, h)
    return out


def _services(level: str, rooms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Concealed services as 3D polylines (x, y, z above the floor). Mains run along the corridor ceiling and a
    branch goes through each room's door to the middle of the room."""
    by_kind = {r["kind"] for r in rooms}
    out: list[dict[str, Any]] = []

    def branch(kind, r, y_main, z):
        dx, dy = r["door"]
        (x0, y0), (_, _), (x1, y1) = r["polygon"][0], r["polygon"][1], r["polygon"][2]
        return {"id": f"{level}-{kind.upper()}-{r['id'][-2:]}", "kind": kind, "level": level, "room": r["id"],
                "points": [[dx, y_main, z], [dx, dy, z], [dx, (y0 + y1) / 2, z], [(x0 + x1) / 2, (y0 + y1) / 2, z]]}

    real = [r for r in rooms if r["door"]]
    mains = {"power": (14.0, 3.4), "data": (16.0, 3.0), "water": (15.0, 3.7), "sprinkler": (15.5, 3.9)}
    for kind, (y, z) in mains.items():
        out.append({"id": f"{level}-{kind.upper()}-MAIN", "kind": kind, "level": level, "room": f"{level}-C",
                    "points": [[1.0, y, z], [WIDTH - 1.0, y, z]]})
    for r in real:
        out.append(branch("power", r, 14.0, 3.4))
        out.append(branch("sprinkler", r, 15.5, 3.9))
        if r["kind"] in ("data_hall", "network", "office"):
            out.append(branch("data", r, 16.0, 3.0))
        if r["kind"] in ("data_hall", "cooling", "chiller", "tanks", "mechanical"):
            out.append(branch("water", r, 15.0, 3.7))
            out.append({**branch("drainage", r, 15.2, 0.05), "id": f"{level}-DRAIN-{r['id'][-2:]}"})
    if by_kind & {"cooling", "chiller", "tanks", "mechanical", "data_hall"}:
        out.append({"id": f"{level}-DRAIN-MAIN", "kind": "drainage", "level": level, "room": f"{level}-C",
                    "points": [[1.0, 15.2, 0.05], [WIDTH - 1.0, 15.2, 0.05]]})
    # sprinkler heads on a 3 m grid in every space
    heads = []
    for r in rooms:
        (x0, y0), (_, _), (x1, y1) = r["polygon"][0], r["polygon"][1], r["polygon"][2]
        nx, ny = max(1, int((x1 - x0) // 3)), max(1, int((y1 - y0) // 3))
        heads += [[round(x0 + (i + 0.5) * (x1 - x0) / nx, 2), round(y0 + (j + 0.5) * (y1 - y0) / ny, 2), 3.95]
                  for i in range(nx) for j in range(ny)]
    out.append({"id": f"{level}-SPR-HEADS", "kind": "sprinkler", "level": level, "room": None, "points": heads, "heads": True})
    return out


@lru_cache(maxsize=1)
def building() -> dict[str, Any]:
    floors, rooms, walls, equipment, services = [], [], {}, [], []
    for i, level in enumerate(FLOORS):
        rs = _rooms(level)
        floors.append({"id": level, "name": FLOORS[level]["name"], "elevation": i * FLOOR_HEIGHT})
        rooms += rs
        walls[level] = _walls(rs)
        counter: dict[str, int] = {}
        for r in rs:
            equipment += _equipment(r, counter)
        services += _services(level, rs)
    return {"id": PROJECT_ID, "name": NAME, "synthetic": True, "width": WIDTH, "depth": DEPTH,
            "floor_height": FLOOR_HEIGHT, "wall_height": WALL_HEIGHT, "floors": floors, "rooms": rooms, "walls": walls,
            "equipment": equipment, "services": services, "service_kinds": list(SERVICE_KINDS)}


# ------------------------------------------------------------------ evidence (install checks and CCTV)

def evidence() -> list[dict[str, Any]]:
    """Synthetic site evidence. Each record says what was seen, where and when, and by which source."""
    b = building()
    eq = {e["tag"]: e for e in b["equipment"]}
    out: list[dict[str, Any]] = []

    def rec(tag, source, date, status, pos=None, note=None, ref=None):
        out.append({"id": f"EV-{len(out) + 1:03d}", "tag": tag, "source": source, "date": date, "status": status,
                    "position": pos, "note": note, "ref": ref})

    def drawn_after_approved(tag):
        x, y = eq[tag]["drawn"]
        for r in REVISIONS:
            if r["approved"] and r["tag"] == tag:
                x, y = x + r["dx"], y + r["dy"]
        return [round(x, 2), round(y, 2)]

    for e in b["equipment"]:
        level, tag = e["level"], e["tag"]
        if level == "L4" or tag == "L1-GEN-2":
            continue  # roof plant not walked yet (unchecked, not missing); GEN-2 is only on CCTV
        if level == "L3" and "-RK-B" in tag:
            rec(tag, "install_check", "2026-12-14", "not_installed", None, "Rack position empty; awaiting delivery",
                "IC-L3-3B")
            continue
        day = {"L1": "2026-12-02", "L2": "2026-12-08", "L3": "2026-12-14"}[level]
        rec(tag, "install_check", day, "installed", drawn_after_approved(tag), None, f"IC-{level}")
    # exceptions on top of the walk-throughs (newer, so they win)
    ux, uy = eq["L2-UPS-2"]["drawn"]
    rec("L2-UPS-2", "install_check", "2026-12-09", "installed", [ux, uy],
        "Set on the original drawn spot, not where revision REV-101 puts it", "IC-L2-UPS")
    px, py = eq["L2-PDU-A2"]["drawn"]
    rec("L2-PDU-A2", "install_check", "2026-12-09", "installed", [px + 1.2, py], "Set 1.2 m east of the drawn spot",
        "IC-L2-PDU")
    sx, sy = eq["L3-SB-2"]["drawn"]
    rec("L3-SB-2", "install_check", "2026-12-15", "installed_with_issue", [sx, sy],
        "Front clearance measured 0.8 m; the spec asks for 1.2 m", "IC-L3-SB")
    lb = next(r for r in b["rooms"] if r["name"] == "Loading Bay")
    rec("L1-GEN-2", "cctv", "2026-12-15", "delivered", [lb["polygon"][0][0] + 5, lb["polygon"][0][1] + 5],
        "Seen on the loading bay on its transport skid, not yet on its pad", "CAM-L1-01")
    cx, cy = eq["L3-CRAH-2"]["drawn"]
    rec("L3-CRAH-2", "cctv", "2026-12-16", "installed", [cx, cy], "Seen fixed at the drawn spot (east end)", "CAM-L3-02")
    hx, hy = eq["L4-CH-1"]["drawn"]
    rec("L4-CH-1", "cctv", "2026-12-16", "installed", [hx, hy], "Seen craned onto its plinth", "CAM-L4-01")
    return out


# ------------------------------------------------------------------ state

def approvals(conn) -> dict[str, dict[str, Any]]:
    return {r["revision_id"]: r for r in rows(conn, "SELECT * FROM centre_approvals")}


def revisions(conn) -> list[dict[str, Any]]:
    done = approvals(conn)
    out = []
    for r in REVISIONS:
        rec = done.get(r["id"])
        status = "approved" if r["approved"] else (rec["decision"] if rec else "pending")
        out.append({**r, "status": status, "decided_by_role": rec["role"] if rec else ("DRAWINGS" if r["approved"] else None),
                    "decided_at": rec["decided_at"] if rec else None, "note": rec["note"] if rec else None})
    return out


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def state(conn) -> dict[str, Any]:
    """Ideal and Current for every piece of equipment, and how they differ."""
    b, revs = building(), revisions(conn)
    latest: dict[str, dict[str, Any]] = {}
    history: dict[str, list[dict[str, Any]]] = {}
    for ev in sorted(evidence(), key=lambda e: (e["date"], e["id"])):
        latest[ev["tag"]] = ev
        history.setdefault(ev["tag"], []).append(ev)
    items, counts = [], {}
    for e in b["equipment"]:
        x, y = e["drawn"]
        applied = [r for r in revs if r["tag"] == e["tag"] and r["status"] == "approved"]
        for r in applied:
            x, y = x + r["dx"], y + r["dy"]
        ideal = [round(x, 2), round(y, 2)]
        ev = latest.get(e["tag"])
        current = ev["position"] if ev else None
        if ev is None:
            diff = "unchecked"
        elif ev["status"] == "not_installed":
            diff = "not_installed"
        elif ev["status"] == "installed_with_issue":
            diff = "issue"
        elif ev["status"] == "delivered" or (current and _dist(current, ideal) > 0.3):
            diff = "moved"
        else:
            diff = "matches"
        counts[diff] = counts.get(diff, 0) + 1
        items.append({**e, "ideal": ideal, "current": current, "current_status": ev["status"] if ev else "unchecked",
                      "last_evidence": ev, "diff": diff, "revisions": [r["id"] for r in revs if r["tag"] == e["tag"]],
                      "history": history.get(e["tag"], [])})
    return {"items": items, "counts": counts, "revisions": revs}


def issues(st: dict[str, Any]) -> list[dict[str, Any]]:
    words = {"moved": "Last recorded away from its Ideal position", "issue": "Installed with an open issue",
             "not_installed": "Not installed yet"}
    out = []
    for it in st["items"]:
        if it["diff"] not in words:
            continue
        ev = it["last_evidence"]
        extra = f" ({_dist(it['current'], it['ideal']):.1f} m away)" if it["diff"] == "moved" and it["current"] else ""
        out.append({"tag": it["tag"], "level": it["level"], "room": it["room"], "kind": it["diff"],
                    "severity": "critical" if it["diff"] == "issue" else "warning",
                    "message": f"{words[it['diff']]}{extra}." + (f" {ev['note']}." if ev and ev.get("note") else ""),
                    "evidence": ev["id"] if ev else None, "source": ev["ref"] if ev else None})
    # many empty positions in one room are one issue, not one per rack
    grouped, seen = [], {}
    for i in out:
        if i["kind"] != "not_installed":
            grouped.append(i)
            continue
        if i["room"] in seen:
            seen[i["room"]]["tags"].append(i["tag"])
            continue
        seen[i["room"]] = g = {**i, "tags": [i["tag"]]}
        grouped.append(g)
    for g in seen.values():
        if len(g["tags"]) > 1:
            g["tag"] = f"{g['tags'][0]} to {g['tags'][-1]}"
            g["message"] = f"{len(g['tags'])} items not installed yet." + g["message"].split("yet.", 1)[1]
    return sorted(grouped, key=lambda i: (i["severity"] != "critical", i["tag"]))


def updates(conn, limit: int = 12) -> list[dict[str, Any]]:
    """Newest first: exception evidence and revision decisions (the routine walk-through ticks are summarised)."""
    out = [{"date": e["date"], "kind": e["source"], "tag": e["tag"], "text": e["note"], "ref": e["ref"], "id": e["id"]}
           for e in evidence() if e["note"] and e["status"] != "not_installed"]
    walks = {}
    for e in evidence():
        if e["source"] == "install_check" and not e["note"]:
            walks.setdefault((e["date"], e["ref"]), 0)
            walks[(e["date"], e["ref"])] += 1
    out += [{"date": d, "kind": "install_check", "tag": None, "text": f"Install walk-through {ref}: {n} items seen installed",
             "ref": ref, "id": ref} for (d, ref), n in walks.items()]
    racks = [e for e in evidence() if e["status"] == "not_installed"]
    if racks:
        out.append({"date": racks[0]["date"], "kind": "install_check", "tag": None, "id": racks[0]["ref"], "ref": racks[0]["ref"],
                    "text": f"{len(racks)} racks in Data Hall 3B not installed yet (awaiting delivery)"})
    for r in revisions(conn):
        out.append({"date": (r["decided_at"] or r["date"])[:10], "kind": "revision", "tag": r["tag"], "id": r["id"],
                    "ref": r["drawing"], "text": f"{r['id']} {r['status']}: {r['summary']}"})
    return sorted(out, key=lambda u: (u["date"], u["id"]), reverse=True)[:limit]


def overview(conn) -> dict[str, Any]:
    st = state(conn)
    b = building()
    return {**{k: b[k] for k in ("id", "name", "synthetic", "width", "depth", "floor_height", "wall_height", "floors",
                                 "rooms", "walls", "services", "service_kinds")},
            "equipment": st["items"], "counts": st["counts"], "revisions": st["revisions"], "issues": issues(st),
            "updates": updates(conn)}


def decide_revision(conn, lock, revision_id: str, decision: str, role: str, note: str | None = None) -> dict[str, Any]:
    """A person approves or rejects a pending drawing revision. Recorded with a role, never a name."""
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be approved or rejected")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    rev = next((r for r in revisions(conn) if r["id"] == revision_id), None)
    if rev is None:
        raise KeyError(f"No revision {revision_id}")
    if rev["status"] != "pending":
        raise ValueError(f"{revision_id} is already {rev['status']}")
    with lock, tx(conn):
        conn.execute("INSERT INTO centre_approvals(revision_id, decision, role, note, decided_at) VALUES (?,?,?,?,?)",
                     (revision_id, decision, role, note, now_iso()))
    return next(r for r in revisions(conn) if r["id"] == revision_id)


# ------------------------------------------------------------------ Blender

BLENDER_SCRIPT = Path(__file__).resolve().parents[2] / "blender" / "build_centre.py"


def find_blender() -> str | None:
    """AMBER_BLENDER, then blender on PATH, then the usual Windows install folders (newest first)."""
    if os.environ.get("AMBER_BLENDER"):
        p = Path(os.environ["AMBER_BLENDER"])
        return str(p) if p.is_file() else None
    if shutil.which("blender"):
        return shutil.which("blender")
    roots = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs", Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"]
    hits = [p for root in roots if root.is_dir() for p in root.glob("[Bb]lender*/blender.exe")]
    return str(sorted(hits)[-1]) if hits else None


DIFF_WORDS = {"matches": "Matches the plan", "moved": "Differs from the plan", "issue": "Installed with an open issue",
              "not_installed": "Not installed yet", "unchecked": "Unchecked: no evidence yet (not missing)"}


def _equipment_flags(e: dict[str, Any], issue: dict[str, Any] | None) -> list[str]:
    cur = f"last recorded at ({e['current'][0]}, {e['current'][1]})" if e["current"] else "no position recorded"
    out = [f"{e['description']} in {e['room']} ({e['level']})", f"State: {DIFF_WORDS[e['diff']]}",
           f"Ideal ({e['ideal'][0]}, {e['ideal'][1]}); Current {cur}"]
    if issue:
        out.append(f"Issue ({issue['severity']}): {issue['message']}")
    out += [f"{ev['date']} {ev['source'].replace('_', ' ')}: {ev['status'].replace('_', ' ')}"
            + (f". {ev['note']}" if ev["note"] else "") for ev in e["history"][-3:]]
    return out


def scene_spec(conn, mode: str, levels: list[str], layers: list[str]) -> dict[str, Any]:
    """What Blender should build: one state (ideal or current), some floors and service layers, each object's flags."""
    if mode not in ("ideal", "current"):
        raise ValueError("mode must be ideal or current")
    bad = [lv for lv in levels if lv not in FLOORS] + [k for k in layers if k not in SERVICE_KINDS]
    if bad or not levels:
        raise ValueError(f"Unknown floors or layers: {', '.join(bad) or 'no floors chosen'}")
    ov = overview(conn)
    issue_by_tag = {i["tag"]: i for i in ov["issues"]}
    for i in ov["issues"]:
        for t in i.get("tags", []):
            issue_by_tag[t] = i
    revs = {r["tag"]: r for r in ov["revisions"]}
    equip = []
    for e in ov["equipment"]:
        if e["level"] not in levels:
            continue
        flags = _equipment_flags(e, issue_by_tag.get(e["tag"]))
        if e["tag"] in revs:
            r = revs[e["tag"]]
            flags.insert(2, f"Revision {r['id']} ({r['status']}): {r['summary']}")
        equip.append({"tag": e["tag"], "category": e["category"], "level": e["level"], "ideal": e["ideal"],
                      "current": e["current"], "size": e["size"], "diff": e["diff"], "flags": flags})
    rooms = []
    for r in ov["rooms"]:
        if r["level"] not in levels:
            continue
        items = [e for e in ov["equipment"] if e["room"] == r["id"]]
        states: dict[str, int] = {}
        for e in items:
            states[e["diff"]] = states.get(e["diff"], 0) + 1
        svc = sorted({x["kind"] for x in ov["services"] if x["room"] == r["id"]})
        flags = [f"{r['kind'].replace('_', ' ')} on {r['level']}, {len(items)} items: "
                 + (", ".join(f"{n} {DIFF_WORDS[k].split(':')[0].lower()}" for k, n in states.items()) or "no equipment"),
                 f"Hidden services: {', '.join(svc) or 'none recorded'}"]
        flags += [f"Issue ({i['severity']}) {i['tag']}: {i['message']}" for i in ov["issues"] if i["room"] == r["id"]]
        rooms.append({**r, "flags": flags})
    services = [{**x, "flags": [f"Concealed {x['kind']} on {x['level']}, {x['points'][0][2]} m above the floor",
                                "Recorded before the walls and ceiling were closed: check before drilling."]}
                for x in ov["services"] if x["level"] in levels and x["kind"] in layers]
    return {"name": NAME, "mode": mode, "wall_height": WALL_HEIGHT, "width": WIDTH, "depth": DEPTH,
            "floors": [f for f in ov["floors"] if f["id"] in levels], "rooms": rooms,
            "walls": {lv: ov["walls"][lv] for lv in levels}, "equipment": equip, "services": services}


def site_map_spec(map_result: dict[str, Any], flags: list[dict[str, Any]]) -> dict[str, Any]:
    """Project Alpha's site map for Blender: zones, equipment and the open flags on each (from services.map_state)."""
    plan = map_result.get("plan") or {}
    by_el, by_zone = {}, {}
    for f in flags:
        line = f"Open {f['severity']} {f['code']}: {f['message']}"
        if f.get("element_id"):
            by_el.setdefault(f["element_id"], []).append(line)
        elif f.get("subject_zone_id"):
            by_zone.setdefault(f["subject_zone_id"], []).append(line)
    elements = []
    for e in map_result["elements"]:
        fl = [f"{e['type']} {e.get('model_no') or ''}".strip(), f"Status: {e['status'].replace('_', ' ')}"]
        if e.get("install"):
            fl.append(f"Install check: {e['install']['label']}")
        fl += by_el.get(e["id"], []) or ["No open flags."]
        if e.get("moved_by"):
            fl.insert(2, f"Moved by decision {e['moved_by']}; wireframe shows where it was first drawn")
        elements.append({"tag": e["tag"], "x": e["x"], "y": e["y"], "status": e["status"], "flags": fl,
                         "drawn": [e["drawn"]["x"], e["drawn"]["y"]] if e.get("moved_by") and e.get("drawn") else None})
    seen = [{"name": f"Seen: {', '.join(g.get('tags') or []) or g['id']}", "x": g["x"], "y": g["y"],
             "flags": [f"Install check {g.get('check_id')}: {g.get('label')}", g.get("message") or "",
                       f"Planned in: {g.get('planned_in') or 'not planned here'}"]}
            for g in map_result.get("ghosts", []) if g.get("x") is not None]
    zones = [{"code": z["code"], "name": z["name"], "polygon": z["polygon"],
              "flags": by_zone.get(z["id"], []) or ["No open flags on this room."]} for z in map_result["zones"] if z["polygon"]]
    return {"name": map_result["project"]["name"], "width": plan.get("width_m") or 40, "zones": zones, "elements": elements,
            "seen": seen}


_GUI: subprocess.Popen | None = None  # the Blender window this server opened


def blender_running() -> bool:
    return _GUI is not None and _GUI.poll() is None


def blender_dir(var_dir: Path) -> Path:
    d = Path(var_dir) / "blender"
    d.mkdir(parents=True, exist_ok=True)
    return d


def blender_build(conn, var_dir: Path, mode: str, levels: list[str], layers: list[str], timeout: int = 300,
                  site_map: dict[str, Any] | None = None, gui: bool = False, server: str | None = None,
                  focus_seq: int = 0) -> dict[str, Any]:
    """Headless: build centre.blend and a preview. gui=True: open Blender itself with the model and the flags panel."""
    exe = find_blender()
    if not exe:
        return {"ok": False, "error": "Blender not found. Install Blender 4.5 LTS or set AMBER_BLENDER to blender.exe."}
    out = blender_dir(var_dir)
    spec = scene_spec(conn, mode, levels, layers)
    if site_map:
        spec["site_map"] = site_map
    spec["server"], spec["focus_seq"] = server, focus_seq  # Blender polls the server for what the dashboard opens next
    (out / "scene.json").write_text(json.dumps(spec), encoding="utf-8")
    args = [exe, "--factory-startup", "--python", str(BLENDER_SCRIPT), "--", str(out / "scene.json"), str(out)]
    if gui:
        global _GUI
        _GUI = subprocess.Popen(args + ["--gui"])
        return {"ok": True, "blender": exe, "opened": True}
    for f in ("centre.blend", "preview.png"):
        (out / f).unlink(missing_ok=True)
    proc = subprocess.run([args[0], "--background", *args[1:]], capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")
    ok = proc.returncode == 0 and (out / "centre.blend").is_file()
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-6:])
    return {"ok": ok, "blender": exe, "mode": mode, "levels": levels, "layers": layers,
            "objects": len(spec["equipment"]) + len(spec["services"]), "preview": (out / "preview.png").is_file(),
            "error": None if ok else (tail or f"Blender exited with code {proc.returncode}")}
