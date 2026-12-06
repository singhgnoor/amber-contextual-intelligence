"""Site watch: what fixed CCTV cameras show, checked against what the project records say should be happening.

The edge worker (site_watch.py) sends a keyframe only when a camera's view changes and settles, or on a slow
heartbeat. Here, one vision call reads that keyframe into a closed vocabulary (SceneReading: objects with their
placement, printed tags copied verbatim, work activities, a few safety conditions, an anonymous head count). The
model reports what is visible; code decides what it means:

  scene memory   each thing a camera sees becomes a scene_items row; a second keyframe that shows it again is the
                 confirmation (two independent readings, minutes apart). A thing the latest readable keyframe doesn't
                 show is 'not_seen', never 'gone', and an unreadable keyframe changes nothing.
  context checks a printed tag is resolved to a drawn element and compared with where the drawing or a move decision
                 puts it; work is compared with the schedule for that room on that day; drilling with the room's
                 wall records; deliveries with the order lines due around that day; objects in a keep-clear zone with
                 how long they have stayed there.

Every flag cites the keyframe (camera, time, clip position) plus the record it was checked against. Nothing here
changes a design, stock or delivery record: camera sightings are evidence for a person to act on.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from . import checks as C
from .db import dumps, now_iso, one, rows
from .normalize import norm_code
from .installs import open_move
from .resolve import element_position, resolve_element

# ------------------------------------------------------------------ what the model is asked to report

ObjectCategory = Literal["equipment", "material", "vehicle", "tool", "container", "waste", "barrier", "fixture", "other"]
Placement = Literal["walkway", "doorway", "installed_in_position", "against_wall", "on_rack_or_shelf", "on_vehicle",
                    "being_carried", "other"]
ActivityKind = Literal["installing_equipment", "cable_or_conduit_work", "drilling_or_cutting", "welding_or_hot_work",
                       "delivering_or_unloading", "moving_material", "cleaning", "other_work"]
Condition = Literal["smoke_or_fire", "water_leak_or_pooling", "sparks", "unguarded_opening"]


class SceneObject(BaseModel):
    category: ObjectCategory = Field(description="fixture = a permanent part of the building (door, sign, light, wall, "
                                                 "window, pipe run); equipment = plant or machinery being installed or used.")
    label: str = Field(description="A short plain noun phrase, e.g. 'pallet of cable drums', 'panelboard'.")
    placement: Placement = Field(description="walkway = standing in the clear path people walk along (inside marked "
                                             "walkway lines if there are any), narrowing it; against_wall = on the floor "
                                             "but pushed to the side, against a wall and outside any marked walkway; "
                                             "doorway = standing in an opening so it blocks passage (never the door "
                                             "itself).")
    printed_text: list[str] = Field(description="Text printed on this object that you can read clearly, copied "
                                                "character for character (tags, model numbers). Empty if none.")
    count: int = Field(ge=1, le=500)


class SceneActivity(BaseModel):
    kind: ActivityKind
    evidence: str = Field(description="What in the image shows this activity, without describing any person.")


class SceneReading(BaseModel):
    readable: bool = Field(description="False if the frame is too dark, blurred, covered or empty to say anything.")
    people_count: int = Field(ge=0, le=300, description="How many people are visible. A number only.")
    objects: list[SceneObject]
    activities: list[SceneActivity]
    conditions: list[Condition]
    caption: str = Field(description="One neutral sentence about the scene. Never describe a person.")


SCENE_SYSTEM = (
    "You read one still frame from a fixed CCTV camera on a construction site. Report only what is visible in this "
    "frame. Do not guess what is outside it or what happened before. People: give a count only. Never describe a "
    "person's face, body, clothing, skin, age, gender or anything else that could identify them. Never copy vehicle "
    "licence plates or any personal names. printed_text: copy only text you can read clearly on an object, exactly as "
    "printed (equipment tags such as 'DB-3C', model numbers); leave it empty rather than guess a character. An "
    "activity is reported only when the frame shows it happening (a tool in use, a load being moved). Conditions are "
    "reported only when clearly visible. If the frame is too dark, blurred or blocked, set readable to false.")
SCENE_PROMPT = "Read this CCTV keyframe into the schema. Report only what is visible."

WORK = {"installing_equipment", "cable_or_conduit_work", "drilling_or_cutting", "welding_or_hot_work", "moving_material"}
HOT = {"welding_or_hot_work"}
IMMEDIATE = {"smoke_or_fire", "water_leak_or_pooling"}  # raised on the first keyframe: waiting costs more than a false alarm
ACTIVITY_WORDS = {"installing_equipment": "equipment being installed", "cable_or_conduit_work": "cable or conduit work",
                  "drilling_or_cutting": "drilling or cutting", "welding_or_hot_work": "welding or other hot work",
                  "delivering_or_unloading": "a delivery being unloaded", "moving_material": "material being moved",
                  "cleaning": "cleaning", "other_work": "other work"}
CONDITION_WORDS = {"smoke_or_fire": "smoke or fire", "water_leak_or_pooling": "water leaking or pooling",
                   "sparks": "sparks", "unguarded_opening": "an unguarded opening"}
TAG_RE = re.compile(r"^[A-Z]{1,5}-?\d{1,4}[A-Z]?$")  # what a drawn element tag looks like after norm (SB-2, DB-3C, CH-1)
DELIVERY_WINDOW_DAYS = 7


# ------------------------------------------------------------------ cameras

@dataclass(frozen=True)
class CameraSpec:
    camera_id: str
    zone: str
    source: str | None = None  # file path, rtsp/http URL or "env:VAR" (stream URLs stay out of Git)
    keep_clear: bool = False  # an egress route or access way: objects left in the walkway are flagged
    dwell_seconds: float = 120.0  # how long an object must stay in a keep-clear walkway before it is flagged
    heartbeat_seconds: float = 300.0  # a keyframe at least this often, so something that stays still is seen again
    max_keyframes_per_hour: int = 60  # spend cap per camera
    note: str | None = None

    def resolved_source(self) -> str | None:
        import os
        if self.source and self.source.startswith("env:"):
            return os.environ.get(self.source[4:]) or None
        return self.source


def load_cameras(projects_dir: Path, project_id: str) -> dict[str, CameraSpec]:
    """projects/<id>/cameras.yaml: one entry per fixed camera and the room its view covers."""
    path = Path(projects_dir) / project_id / "cameras.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = {}
    for c in data.get("cameras", []):
        spec = CameraSpec(**{k: v for k, v in c.items() if k in CameraSpec.__dataclass_fields__})
        out[spec.camera_id] = spec
    return out


# ------------------------------------------------------------------ scene memory

def _norm_label(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def reading_items(reading: dict[str, Any]) -> list[dict[str, Any]]:
    """The things one reading shows, keyed so the same thing in the next keyframe gets the same key. Objects are keyed
    by category and placement (the model's wording of a label varies between frames; 'a material in the walkway'
    doesn't), printed tags by the normalised text."""
    items: dict[str, dict[str, Any]] = {}
    for o in reading.get("objects", []):
        key = f"object:{o['category']}:{o['placement']}"
        it = items.setdefault(key, {"item_key": key, "kind": "object", "label": o["label"],
                                    "detail": {"category": o["category"], "placement": o["placement"], "count": 0,
                                               "labels": []}})
        it["detail"]["count"] += o["count"]
        it["detail"]["labels"].append(o["label"])
        for t in o.get("printed_text") or []:
            code = norm_code(t)
            if code:
                tk = f"tag:{code}"
                items.setdefault(tk, {"item_key": tk, "kind": "tag", "label": t.strip(),
                                      "detail": {"text": t.strip(), "on": o["label"], "placement": o["placement"],
                                                 "category": o["category"]}})
    for a in reading.get("activities", []):
        key = f"activity:{a['kind']}"
        items.setdefault(key, {"item_key": key, "kind": "activity", "label": ACTIVITY_WORDS[a["kind"]],
                               "detail": {"activity": a["kind"], "evidence": a["evidence"]}})
    for c in reading.get("conditions", []):
        key = f"condition:{c}"
        items.setdefault(key, {"item_key": key, "kind": "condition", "label": CONDITION_WORDS[c], "detail": {"condition": c}})
    return list(items.values())


def update_memory(conn: sqlite3.Connection, pid: str, camera_id: str, zone_id: str | None, capture_id: str,
                  observed_at: str, reading: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Fold one reading into the camera's scene memory. Returns {'seen': rows now present (with sightings and
    first_seen), 'appeared': keys new this keyframe, 'not_seen': rows the keyframe no longer shows}. Safe to run twice
    for the same capture (a resumed run): a capture is counted once per item."""
    from .db import next_id
    seen, appeared, gone = [], [], []
    current = {it["item_key"]: it for it in reading_items(reading)}
    for key, it in current.items():
        row = one(conn, "SELECT * FROM scene_items WHERE project_id = ? AND camera_id = ? AND item_key = ?", (pid, camera_id, key))
        if row is None:
            iid = next_id(conn, "SCN")
            conn.execute("INSERT INTO scene_items(id, project_id, camera_id, zone_id, item_key, kind, label, detail, first_seen, "
                         "last_seen, first_capture_id, last_capture_id, sightings, status, updated_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 1, 'present', ?)",
                         (iid, pid, camera_id, zone_id, key, it["kind"], it["label"], dumps(it["detail"]), observed_at,
                          observed_at, capture_id, capture_id, now_iso()))
            appeared.append(key)
        elif row["last_capture_id"] != capture_id:
            if row["status"] == "present":
                conn.execute("UPDATE scene_items SET last_seen = ?, last_capture_id = ?, sightings = sightings + 1, label = ?, "
                             "detail = ?, updated_at = ? WHERE id = ?",
                             (observed_at, capture_id, it["label"], dumps(it["detail"]), now_iso(), row["id"]))
            else:  # back after a keyframe that didn't show it: a new episode
                conn.execute("UPDATE scene_items SET status = 'present', first_seen = ?, last_seen = ?, first_capture_id = ?, "
                             "last_capture_id = ?, sightings = 1, label = ?, detail = ?, updated_at = ? WHERE id = ?",
                             (observed_at, observed_at, capture_id, capture_id, it["label"], dumps(it["detail"]), now_iso(),
                              row["id"]))
                appeared.append(key)
        seen.append(one(conn, "SELECT * FROM scene_items WHERE project_id = ? AND camera_id = ? AND item_key = ?",
                        (pid, camera_id, key)))
    for row in rows(conn, "SELECT * FROM scene_items WHERE project_id = ? AND camera_id = ? AND status = 'present'",
                    (pid, camera_id)):
        if row["item_key"] not in current and row["last_capture_id"] != capture_id and row["last_seen"] <= observed_at:
            conn.execute("UPDATE scene_items SET status = 'not_seen', updated_at = ? WHERE id = ?", (now_iso(), row["id"]))
            gone.append(row)
    return {"seen": seen, "appeared": appeared, "not_seen": gone}


# ------------------------------------------------------------------ checks against the project's records

def _seconds(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


def _hms(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def _record_cite(row: dict[str, Any], quote: str) -> dict[str, Any]:
    c = dict(row.get("citation") or {})
    return {**c, "quote": quote} if c else {"source_type": "record", "ref_id": row["id"], "locator": row["id"], "quote": quote}


def _episode_key(code: str, camera_id: str, item: dict[str, Any], extra: str = "") -> str:
    """One flag per condition per episode: a pallet that stays put for an hour is one flag, not one per keyframe."""
    return f"{code}:{camera_id}:{item['item_key']}:{item['first_capture_id']}{':' + extra if extra else ''}"


def check_scene(conn: sqlite3.Connection, pid: str, cam: CameraSpec, zone: dict[str, Any] | None, reading: dict[str, Any],
                memory: dict[str, list[dict[str, Any]]], observed_at: str, frame_cite: dict[str, Any],
                obstruction_zones: frozenset[str] = frozenset()) -> tuple[C.Outcome, list[dict[str, Any]], float]:
    """Compare what the keyframe shows with the records. Returns the outcome, the elements a printed tag resolved to,
    and the temporal agreement (share of reported things seen in at least two keyframes)."""
    out = C.Outcome(verdict="seen")
    out.citations.append(frame_cite)
    day = observed_at[:10]
    zname = f"{zone['name']} {zone['code']}" if zone else f"zone {cam.zone}"
    seen = {r["item_key"]: r for r in memory["seen"]}
    confirmed = {k for k, r in seen.items() if r["sightings"] >= 2}
    elements: list[dict[str, Any]] = []

    def flag(code: str, sev: str, item: dict[str, Any], msg: str, cites: list[dict[str, Any]], todo: str,
             element_id: str | None = None, extra: str = "") -> None:
        out.flag(code, sev, msg, [frame_cite, *cites], todo, element_id=element_id)
        out.flags[-1]["dedupe_key"] = _episode_key(code, cam.camera_id, item, extra)

    def when_seen(item: dict[str, Any]) -> str:
        if item["sightings"] < 2:
            return "in one keyframe so far, unconfirmed"
        return f"in {item['sightings']} keyframes over {_hms(_seconds(item['first_seen'], observed_at))}"

    # 1. printed tags -> the drawn element, and where it is meant to be
    for key, item in seen.items():
        if item["kind"] != "tag":
            continue
        text = item["detail"]["text"]
        if not TAG_RE.match(norm_code(text) or ""):
            out.notes.append(f"Printed text '{text}' doesn't look like an equipment tag; not matched.")
            continue
        m = resolve_element(conn, pid, text)
        if not m.ok or m.method not in {"exact", "normalized"}:
            out.notes.append(f"Printed tag '{text}' matches no drawn element; nothing assumed.")
            continue
        el = m.record
        elements.append(el)
        out.link("element", el["id"], "seen_by_camera", m.method, m.score)
        pos = element_position(conn, el)
        mv = open_move(conn, el)
        if zone is not None and mv and zone["id"] == el["zone_id"]:
            # at its drawn room, but a move decision (approved or still being decided) sends it elsewhere
            dest = one(conn, "SELECT code, name FROM zones WHERE id = ?", (mv["subject_zone_id"],))
            dest_s = f"{dest['name']} {dest['code']}" if dest else "another room"
            if item["detail"].get("placement") != "installed_in_position":
                out.notes.append(f"{el['tag']} seen in {zname} (not installed); {mv['id']} moves it to {dest_s}.")
            elif key not in confirmed:
                out.notes.append(f"{el['tag']} looks installed in {zname}, but {mv['id']} moves it to {dest_s}; "
                                 "waiting for a second keyframe.")
                out.reasons.append("needs_info")
            else:
                approved = mv["status"] == "approved"
                flag("INSTALLED_AGAINST_DECISION", "critical" if approved else "warning", item,
                     f"Camera {cam.camera_id} shows {el['tag']} installed in {zname}, where the drawing puts it "
                     f"({when_seen(item)}), but {mv['id']} ({'approved' if approved else mv['status'].replace('_', ' ')}) "
                     f"moves it to {dest_s}: \"{(mv['summary'] or 'move').rstrip('.')}\".",
                     [*(mv.get("citations") or [])[:1], _record_cite(el, f"{el['tag']} drawn in {zname} ({el.get('drawing_ref') or 'drawing'})")],
                     "Don't connect it yet: move it as decided, or reject the decision so the drawing stands."
                     if approved else "Check with whoever decides the move before it is connected.", element_id=el["id"])
            continue
        if zone is None or pos["zone_id"] == zone["id"]:
            out.notes.append(f"{el['tag']} seen in {zname}, where it is meant to be.")
            continue
        if item["detail"].get("placement") != "installed_in_position":
            # delivered or stored equipment waits in a loading bay or laydown before it is set: only an installed unit
            # in the wrong room is a problem
            out.notes.append(f"{el['tag']} seen in {zname}, not installed ({item['detail'].get('placement', 'other').replace('_', ' ')}); "
                             "it is planned for another room.")
            continue
        if key not in confirmed:
            out.notes.append(f"{el['tag']} seen in {zname}, which is not its room; waiting for a second keyframe.")
            out.reasons.append("needs_info")
            continue
        meant = one(conn, "SELECT code, name FROM zones WHERE id = ?", (pos["zone_id"],))
        meant_s = f"{meant['name']} {meant['code']}" if meant else "another room"
        if mv and zone["id"] == mv["subject_zone_id"]:
            out.notes.append(f"{el['tag']} seen in {zname}, where {mv['id']} moves it (still {mv['status'].replace('_', ' ')}).")
            continue
        flag("CAMERA_ITEM_IN_WRONG_ROOM", "warning", item,
             f"Camera {cam.camera_id} reads tag {el['tag']} in {zname} ({when_seen(item)}); the "
             f"{'move decision' if pos['moved_by'] else 'drawing'} puts it in {meant_s}.",
             [_record_cite(el, f"{el['tag']} drawn in its room ({el.get('drawing_ref') or 'drawing'})")],
             f"Check the tag on site. If {el['tag']} is in the wrong room, have it moved before it is set.",
             element_id=el["id"])

    # 2. keep-clear zones: an object left in the walkway or a doorway
    keep_clear = cam.keep_clear or cam.zone in obstruction_zones
    for key, item in seen.items():
        if item["kind"] != "object" or item["detail"].get("placement") not in {"walkway", "doorway"}:
            continue
        if item["detail"].get("category") in {"barrier", "fixture"}:  # the guard, or the door itself, isn't the hazard
            continue
        stayed = _seconds(item["first_seen"], observed_at)
        if not keep_clear:
            continue
        if key in confirmed and stayed >= cam.dwell_seconds:
            what = ", ".join(sorted(set(item["detail"].get("labels") or [item["label"]])))
            flag("CAMERA_POSSIBLE_OBSTRUCTION", "warning", item,
                 f"{what.capitalize()} in the {item['detail']['placement']} of {zname}, a keep-clear route, "
                 f"seen {when_seen(item)}.", [],
                 "Check the route and have it cleared or moved to the laydown area.")
        else:
            out.notes.append(f"{item['label']} in the {item['detail']['placement']} of {zname} for {_hms(stayed)}; "
                             f"flagged if still there after {_hms(cam.dwell_seconds)}.")

    # 3. safety conditions
    for key, item in seen.items():
        if item["kind"] != "condition":
            continue
        cond = item["detail"]["condition"]
        if cond in IMMEDIATE:
            flag("CAMERA_SAFETY_CONDITION", "critical", item,
                 f"Camera {cam.camera_id} shows {item['label']} in {zname} ({when_seen(item)}).", [],
                 "Check the area now. This is one camera's reading, not an alarm system.")
        elif cond == "unguarded_opening" and key in confirmed:
            flag("CAMERA_SAFETY_CONDITION", "warning", item,
                 f"Camera {cam.camera_id} shows {item['label']} in {zname} ({when_seen(item)}).", [],
                 "Check the opening and have it guarded or covered.")

    # 4. work vs the schedule and the room's wall records
    tasks = [t for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ? AND zone_id = ?",
                             (pid, zone["id"] if zone else ""))
             if (t["start"] or "") <= day <= (t["finish"] or "")]
    task_cites = [_record_cite(t, f"{t['code']} {t['name']}: {t['start']} to {t['finish']}") for t in tasks]
    for key, item in seen.items():
        if item["kind"] != "activity" or item["detail"]["activity"] not in WORK:
            continue
        act = item["detail"]["activity"]
        if tasks:
            out.notes.append(f"{item['label'].capitalize()} in {zname} is consistent with "
                             f"{', '.join(t['code'] for t in tasks)} on {day}.")
            for t in tasks:
                out.link("schedule_task", t["id"], "consistent_with", "zone_and_date", 0.6)
            out.citations.extend(c for c in task_cites if c not in out.citations)
        elif key in confirmed or act in HOT:
            flag("CAMERA_UNSCHEDULED_WORK", "warning" if act in HOT else "info", item,
                 f"Camera {cam.camera_id} shows {item['label']} in {zname} on {day} ({when_seen(item)}); the schedule has "
                 f"no task in this room that day." + (" Hot work needs a permit." if act in HOT else ""),
                 [], "Check who is working there and under which task; update the schedule if the work is planned.")
    drilling = seen.get("activity:drilling_or_cutting")
    if drilling and zone:
        walls = rows(conn, "SELECT * FROM wall_records WHERE project_id = ? AND zone_id = ? AND (closed_on IS NULL OR closed_on <= ?)",
                     (pid, zone["id"], day))
        svc = rows(conn, f"SELECT * FROM hidden_services WHERE project_id = ? AND criticality = 'critical' AND record_id IN "
                         f"({','.join('?' * len(walls))})", [pid, *[w["id"] for w in walls]]) if walls else []
        if svc:
            labels = "; ".join(s["label"] for s in svc[:3])
            flag("CAMERA_DRILLING_NEAR_SERVICES", "warning", drilling,
                 f"Camera {cam.camera_id} shows drilling or cutting in {zname} ({when_seen(drilling)}). Its walls were "
                 f"closed over live services: {labels}.",
                 [_record_cite(w, f"{w['id']}: walls closed {w['closed_on']}, {w.get('method') or ''}") for w in walls[:1]]
                 + [_record_cite(s, f"{s['id']} {s['label']}") for s in svc[:2]],
                 "Stop and check the spot with check_drill before drilling further.", extra="walls")
    # 5. deliveries vs order lines due around this day
    unloading = seen.get("activity:delivering_or_unloading")
    if unloading and (unloading["sightings"] >= 2):
        d0 = date.fromisoformat(day)
        lo, hi = (d0 - timedelta(days=DELIVERY_WINDOW_DAYS)).isoformat(), (d0 + timedelta(days=DELIVERY_WINDOW_DAYS)).isoformat()
        due = []
        for ol in rows(conn, "SELECT * FROM order_lines WHERE project_id = ? AND promised_date BETWEEN ? AND ?", (pid, lo, hi)):
            got = conn.execute("SELECT COALESCE(SUM(qty_received), 0) FROM delivery_lines WHERE project_id = ? AND "
                               "po_number = ? AND line_no = ?", (pid, ol["po_number"], ol["line_no"])).fetchone()[0]
            if got < (ol["qty"] or 0):
                due.append(ol)
        if due:
            out.notes.append(f"A delivery is being unloaded in {zname}. Due within {DELIVERY_WINDOW_DAYS} days: "
                             + ", ".join(f"{o['po_number']}/{o['line_no']} {o['description']}" for o in due[:4])
                             + ". Photograph the delivery note so it is checked line by line; nothing is marked received.")
            for o in due[:4]:
                out.link("order_line", o["id"], "possible_delivery", "date_window", 0.4)
        else:
            flag("CAMERA_UNEXPECTED_DELIVERY", "info", unloading,
                 f"Camera {cam.camera_id} shows a delivery being unloaded in {zname} on {day}; no open order line is "
                 f"due within {DELIVERY_WINDOW_DAYS} days.", [],
                 "Check the delivery note against the orders before it is signed for.")

    if out.flags:
        out.verdict = "attention"
    if any(f["code"] in {"INSTALLED_AGAINST_DECISION", "CAMERA_ITEM_IN_WRONG_ROOM"} for f in out.flags):
        out.reasons.append("mismatch")
    reported = memory["seen"]
    agreement = (sum(1 for r in reported if r["sightings"] >= 2) / len(reported)) if reported else None
    return out, elements, agreement


def summarize(reading: dict[str, Any], camera_id: str, zname: str) -> str:
    if not reading.get("readable", True):
        return f"{camera_id}: keyframe unreadable (dark, blurred or blocked); nothing assumed"
    parts = [reading.get("caption") or "scene"]
    if reading.get("people_count"):
        parts.append(f"{reading['people_count']} people (count only)")
    return f"{camera_id} in {zname}: " + "; ".join(parts)
