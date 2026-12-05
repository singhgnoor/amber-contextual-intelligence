"""Install checks: a worker finishes a job, picks the room and sends 1-3 photos (or a short pan). What do they prove?

Each photo has already been through the normal photo pipeline (two independent readings of the printed text, an
extraction that must quote them, the nameplate check). This module only decides, in code, what was seen installed:

  installed            the unit is identified and is where the plan (with recorded moves) puts it: "Seen installed ✓"
  installed_with_issue identified and in the right room, but an open mismatch (e.g. it breaks the spec) is on it
  wrong_item           the unit at a planned item's spot carries a different model than drawn and ordered
  wrong_room           an identified unit was photographed in a room it isn't planned for (a ghost marker)
  against_decision     the unit was installed where the drawing puts it, but an open move decision sends it elsewhere:
                       the next trade followed the old drawing (a ghost marker with a line to where the decision puts it).
                       Critical when the move is approved, a warning while it still waits for a person
  unknown_unit         a readable model number that matches nothing drawn or ordered (a ghost marker)
  ambiguous            the model fits several planned units in the room and nothing says which (tap it or name it)
  unreadable           no model number or tag could be read reliably (retake, closer to the nameplate)
  not_processed        the photo couldn't be read at all (e.g. no model available): not the same as "not installed"
  in_storage           a planned unit photographed in a laydown area or store: delivered and waiting, not a wrong room

Identity comes only from printed text that both readings agree on: a tag sticker, or the model number together with
something that says which unit (the tap on the plan, the item the worker named, or the only unit of that model in
the room). Many rooms hold identical units (CH-1/CH-2, CRAH-A1/A2), so a nameplate alone never picks one.
A planned item that simply isn't in the photos is listed as not photographed, never as missing.
Statuses are derived on every read from the captures and open flags, so they can't go stale.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .db import dumps, next_id, now_iso, one, rows
from .grounding import appears_in_reading
from .normalize import compare_codes, norm_code
from .checks import in_storage_area, storage_note
from .resolve import element_position, find_codes, order_lines_for_element, zone_point

# a mismatch flag still open on the unit stops it showing as a clean ✓
ISSUE_CODES = {"OBSERVED_SPEC_CONFLICT", "WRONG_ITEM_AT_LOCATION", "DECISION_CONFLICTS_SPEC", "CONTRADICTORY_DECISIONS"}
CONCLUSIVE = {"installed", "installed_with_issue", "wrong_item", "wrong_room", "against_decision"}
GHOSTS = {"wrong_room", "unknown_unit", "against_decision"}
# the flag each mismatch opens (wrong unit keeps the code the photo pipeline uses for the same thing)
FLAG_CODES = {"wrong_item": "WRONG_ITEM_AT_LOCATION", "wrong_room": "INSTALLED_IN_WRONG_ROOM",
              "against_decision": "INSTALLED_AGAINST_DECISION"}
TAP_RADIUS_M = 3.0
CONFIDENCE = {"tag": 0.95, "tap": 0.9, "named": 0.9, "only_in_room": 0.85}
STATUS_TEXT = {
    "installed": "Seen installed",
    "installed_with_issue": "Seen installed, with an open issue",
    "wrong_item": "Wrong unit at this spot",
    "wrong_room": "Seen in another room",
    "against_decision": "Installed against a move decision",
    "unknown_unit": "Unit that matches nothing drawn or ordered",
    "ambiguous": "Seen, but can't tell which unit",
    "unreadable": "Couldn't read the nameplate",
    "not_processed": "Photo not processed",
    "in_storage": "Seen in storage, not installed",
}


def zone_label(conn: sqlite3.Connection, zone_id: str | None) -> str | None:
    z = one(conn, "SELECT code, name FROM zones WHERE id = ?", (zone_id,)) if zone_id else None
    return f"{z['name']} {z['code']}" if z else None


def models_of(conn: sqlite3.Connection, el: dict[str, Any]) -> list[str]:
    """What the unit is drawn and ordered as."""
    return sorted({m for m in [el.get("model_no"), *(ol["model_no"] for ol in order_lines_for_element(conn, el))] if m})


def model_fits(conn: sqlite3.Connection, el: dict[str, Any], model: str) -> bool:
    return any(compare_codes(model, ref).method in {"exact", "normalized", "ocr"} for ref in models_of(conn, el))


def _span_cite(span: dict[str, Any], cap: dict[str, Any]) -> dict[str, Any]:
    from .pipeline import span_citation
    return span_citation(span, cap)


def _printed_tags(conn: sqlite3.Connection, cap: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Equipment tags printed in the photo (a tag sticker), only where the second reading has them too.
    → [(element, citation)]"""
    first = rows(conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = 'ocr_verbatim' ORDER BY seq", (cap["id"],))
    second = rows(conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = 'ocr_second' ORDER BY seq", (cap["id"],))
    out: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for span in first:
        for hit in find_codes(conn, cap["project_id"], span["text"], ("element",)):
            el = one(conn, "SELECT * FROM elements WHERE id = ?", (hit["ref_id"],))
            # a tag counts only if it's printed as itself (not a fragment of a longer code) and read the same twice
            if el and norm_code(el["tag"]) == hit["code_norm"] and appears_in_reading(el["tag"], second)[0]:
                out.setdefault(el["id"], (el, _span_cite(span, cap)))
    return list(out.values())


def open_move(conn: sqlite3.Connection, el: dict[str, Any]) -> dict[str, Any] | None:
    """The latest move decision for this unit that nobody has rejected or replaced, if it sends the unit to another room
    than the drawing does. Counts decisions still waiting for a person too: installing against a move that is being
    decided is exactly what a superintendent wants to hear about before the unit is connected."""
    mv = one(conn, "SELECT * FROM decisions WHERE element_id = ? AND change_kind = 'move' AND status NOT IN ('rejected', 'superseded') "
                   "AND subject_zone_id IS NOT NULL ORDER BY observed_at DESC, id DESC LIMIT 1", (el["id"],))
    return mv if mv and mv["subject_zone_id"] != el["zone_id"] else None


def _decision_view(conn: sqlite3.Connection, mv: dict[str, Any]) -> dict[str, Any]:
    return {"id": mv["id"], "status": mv["status"], "approved": mv["status"] == "approved", "summary": mv["summary"],
            "decided_by_role": mv["decided_by_role"], "zone_id": mv["subject_zone_id"],
            "zone": zone_label(conn, mv["subject_zone_id"]), "x": mv["subject_x"], "y": mv["subject_y"]}


def _model_claim(obs: dict[str, Any] | None) -> dict[str, Any] | None:
    """The model number the photo pipeline read, only if both readings agree on it."""
    for c in (obs or {}).get("claims") or []:
        if c.get("attribute") == "model_no" and c.get("agreed") and c.get("value"):
            return c
    return None


def _open_issues(conn: sqlite3.Connection, element_id: str, zone_id: str) -> list[dict[str, Any]]:
    """Open mismatches about this unit at its own spot. A nameplate photo taken in another room names the unit it
    was drawn for ("is the unit drawn for CH-1, CH-2"); that's about the other room, not a fault at this unit's spot."""
    out = []
    for f in rows(conn, f"SELECT id, code, severity, message, citations, subject_type, subject_id FROM flags WHERE element_id = ? AND "
                        f"status = 'open' AND code IN ({','.join('?' * len(ISSUE_CODES))}) ORDER BY id", (element_id, *sorted(ISSUE_CODES))):
        if f["code"] == "WRONG_ITEM_AT_LOCATION" and f["subject_type"] == "observation":
            where = one(conn, "SELECT c.captured_zone_id FROM observations o JOIN captures c ON c.id = o.capture_id WHERE o.id = ?",
                        (f["subject_id"],))
            if where and where["captured_zone_id"] and where["captured_zone_id"] != zone_id:
                continue
        out.append(f)
    return out


GHOST_CLEARANCE_M = 3.0


def _place(conn: sqlite3.Connection, check: dict[str, Any]) -> dict[str, Any]:
    """Where the worker was: the tap if there is one. Otherwise somewhere in the room, marked approximate: the free spot
    nearest the room's middle, so the ghost never sits on a planned unit and reads as that unit."""
    if check["x"] is not None and check["y"] is not None:
        return {"x": check["x"], "y": check["y"], "approximate": False}
    from .geometry import distance, point_in_polygon
    z = one(conn, "SELECT polygon FROM zones WHERE id = ?", (check["zone_id"],))
    cx, cy = zone_point(z)
    poly = z["polygon"]
    taken = [(p["x"], p["y"]) for p in (element_position(conn, el) for el in
             rows(conn, "SELECT * FROM elements WHERE project_id = ?", (check["project_id"],))) if p["x"] is not None]
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    spots = [(min(xs) + 0.5 * i, min(ys) + 0.5 * j) for i in range(int((max(xs) - min(xs)) / 0.5) + 1)
             for j in range(int((max(ys) - min(ys)) / 0.5) + 1)]
    free = [s for s in spots if point_in_polygon(s, poly) and all(distance(s, t) >= GHOST_CLEARANCE_M for t in taken)]
    x, y = min(free, key=lambda s: distance(s, (cx, cy))) if free else (cx, cy)
    return {"x": round(x, 2), "y": round(y, 2), "approximate": True}


def _finding(status: str, cap: dict[str, Any], *, element: dict[str, Any] | None = None, how: str | None = None,
             message: str, citations: list[dict[str, Any]], confidence: float, needs_human: bool, reason: str | None,
             **extra: Any) -> dict[str, Any]:
    return {"status": status, "label": STATUS_TEXT[status], "element_id": element["id"] if element else None,
            "tag": element["tag"] if element else None, "identified_by": how, "capture_id": cap["id"],
            "captured_at": cap["captured_at"], "message": message, "citations": [c for c in citations if c],
            "confidence": confidence, "needs_human": needs_human, "needs_human_reason": reason, **extra}


def capture_finding(conn: sqlite3.Connection, check: dict[str, Any], cap: dict[str, Any]) -> dict[str, Any]:
    """What one photo of an install check proves. Pure: reads only."""
    pid, zone_id = check["project_id"], check["zone_id"]
    here = zone_label(conn, zone_id)
    if cap["status"] != "processed":
        why = cap.get("error") or f"This photo is still {cap['status']}."
        unavailable = cap["status"] == "not_read"
        return _finding("not_processed", cap, message=f"{why} Nothing is concluded from it about the install.",
                        citations=[], confidence=0.0, needs_human=True,
                        reason="model_unavailable" if unavailable else "processing_failed")
    obs = one(conn, "SELECT * FROM observations WHERE capture_id = ? ORDER BY id LIMIT 1", (cap["id"],))
    model = _model_claim(obs)
    tags = _printed_tags(conn, cap)
    evidence = ([model["citation"]] if model else []) + [c for _, c in tags]
    hint = one(conn, "SELECT * FROM elements WHERE id = ?", (check["element_id"],)) if check["element_id"] else None

    # 1. which unit is this?
    target, how = None, None
    if len(tags) == 1:
        target, how = tags[0][0], "tag"
    elif len(tags) > 1:
        return _finding("ambiguous", cap, message=f"The photo shows several tags ({', '.join(t['tag'] for t, _ in tags)}). "
                                                  "Photograph one unit at a time.", citations=evidence, confidence=0.4,
                        needs_human=True, reason="ambiguous", candidates=[t["tag"] for t, _ in tags])
    elif hint is not None:
        target, how = hint, "named"
    elif check["x"] is not None and check["y"] is not None:
        from .resolve import nearest_elements
        near = [el for _, el in nearest_elements(conn, pid, check["x"], check["y"], radius=TAP_RADIUS_M, zone_id=zone_id)]
        # a unit drawn here but moved elsewhere by a decision is still found at its drawn spot (installed from the old drawing)
        near += [el for el in rows(conn, "SELECT * FROM elements WHERE project_id = ? AND zone_id = ? AND x IS NOT NULL", (pid, zone_id))
                 if el["id"] not in {n["id"] for n in near} and open_move(conn, el)
                 and ((el["x"] - check["x"]) ** 2 + (el["y"] - check["y"]) ** 2) ** 0.5 <= TAP_RADIUS_M]
        # a tap between two units: the one whose model was read, else the nearest
        fit = [el for el in near if model and model_fits(conn, el, model["value"])]
        if near:
            target, how = (fit or near)[0], "tap"

    if target is None:
        if model is None:
            return _finding("unreadable", cap, message="No model number or tag could be read reliably, so nothing is "
                                                       "confirmed. Retake it closer to the nameplate.",
                            citations=evidence, confidence=0.0, needs_human=True, reason="illegible")
        fits = [el for el in rows(conn, "SELECT * FROM elements WHERE project_id = ? ORDER BY tag", (pid,))
                if model_fits(conn, el, model["value"])]
        in_room = [el for el in fits if element_position(conn, el)["zone_id"] == zone_id
                   or (el["zone_id"] == zone_id and open_move(conn, el))]
        if len(in_room) == 1:
            target, how = in_room[0], "only_in_room"
        elif len(in_room) > 1:
            tags_ = ", ".join(el["tag"] for el in in_room)
            return _finding("ambiguous", cap, message=f"Model {model['value']} is planned for {len(in_room)} units in {here} "
                                                      f"({tags_}). Tap the unit on the plan or name it to confirm which one.",
                            citations=evidence, confidence=0.4, needs_human=True, reason="ambiguous",
                            candidates=[el["tag"] for el in in_room], model_read=model["value"])
        elif fits and in_storage_area(conn, zone_id):
            return _in_storage(conn, cap, here, fits, evidence, model)
        elif fits:
            owners = ", ".join(f"{el['tag']} ({zone_label(conn, element_position(conn, el)['zone_id'])})" for el in fits)
            return _finding("wrong_room", cap, message=f"Model {model['value']} was photographed in {here}, but it is planned for "
                                                       f"{owners}. If it was moved on purpose, record the move.",
                            citations=evidence + [el["citation"] for el in fits[:3]], confidence=0.85, needs_human=True,
                            reason="mismatch", candidates=[el["tag"] for el in fits], model_read=model["value"],
                            planned_in=[zone_label(conn, element_position(conn, el)["zone_id"]) for el in fits])
        else:
            return _finding("unknown_unit", cap, message=f"Model {model['value']} was photographed in {here}, but it matches nothing "
                                                         "drawn or ordered. Check what was delivered and installed here.",
                            citations=evidence, confidence=0.8, needs_human=True, reason="unlinked", model_read=model["value"])

    # 2. it is `target`: is it the right unit, in the right room?
    pos = element_position(conn, target)
    planned = zone_label(conn, pos["zone_id"])
    expected = models_of(conn, target)
    if model is None and how != "tag":
        return _finding("unreadable", cap, element=target, how=how,
                        message=f"Couldn't read a model number or tag for {target['tag']}, so it isn't confirmed. "
                                "Retake it closer to the nameplate.", citations=evidence, confidence=0.0, needs_human=True,
                        reason="illegible")
    if model is not None and not model_fits(conn, target, model["value"]):
        return _finding("wrong_item", cap, element=target, how=how,
                        message=f"Nameplate reads {model['value']}, but {target['tag']} is drawn and ordered as "
                                f"{', '.join(expected) or 'another model'}.",
                        citations=evidence + [target["citation"]], confidence=0.9, needs_human=True, reason="mismatch",
                        model_read=model["value"], expected_models=expected)
    mv = open_move(conn, target)
    if mv and zone_id == target["zone_id"]:
        # where the drawing puts it, but a decision on site moved it: the next trade installed from the old drawing
        d = _decision_view(conn, mv)
        state = "approved" if d["approved"] else f"recorded on site, {mv['status'].replace('_', ' ')}"
        return _finding("against_decision", cap, element=target, how=how,
                        message=f"{target['tag']} was photographed installed in {here}, where the drawing puts it, but {mv['id']} "
                                f"({state}, {(mv['decided_by_role'] or 'site team').replace('_', ' ').lower()}) moves it to "
                                f"{d['zone']}: \"{(mv['summary'] or 'move').rstrip('.')}\". "
                                + ("Don't connect it: move it as decided, or reject the decision so the drawing stands."
                                   if d["approved"] else "Check with whoever decides the move before it is connected."),
                        citations=evidence + (mv["citations"] or [])[:2] + [target["citation"]],
                        confidence=CONFIDENCE[how], needs_human=True, reason="mismatch" if d["approved"] else "approval_required",
                        candidates=[target["tag"]], planned_in=[d["zone"]], decision=d,
                        severity="critical" if d["approved"] else "warning", model_read=model["value"] if model else None)
    if mv and zone_id == mv["subject_zone_id"] and pos["zone_id"] != zone_id:
        # where the move decision puts it, before anyone approved the move: installed, but the move still needs a person
        d = _decision_view(conn, mv)
        read = f"model {model['value']}" if model else "its tag"
        return _finding("installed", cap, element=target, how=how,
                        message=f"{target['tag']} seen installed in {here} ({read}), where {mv['id']} moves it. That move still "
                                f"waits for approval ({mv['status'].replace('_', ' ')}), so the drawing doesn't show it yet.",
                        citations=evidence + (mv["citations"] or [])[:2] + [target["citation"]],
                        confidence=CONFIDENCE[how] if model else 0.8, needs_human=True, reason="approval_required", decision=d)
    if pos["zone_id"] != zone_id and in_storage_area(conn, zone_id):
        return _in_storage(conn, cap, here, [target], evidence + [target["citation"]], model, how)
    if pos["zone_id"] != zone_id:
        return _finding("wrong_room", cap, element=target, how=how,
                        message=f"{target['tag']} is planned in {planned} but was photographed installed in {here}. "
                                "If it was moved on purpose, record the move so the drawing follows; otherwise move it.",
                        citations=evidence + [target["citation"]], confidence=CONFIDENCE[how], needs_human=True,
                        reason="mismatch", candidates=[target["tag"]], planned_in=[planned],
                        model_read=model["value"] if model else None)
    issues = _open_issues(conn, target["id"], zone_id)
    read = f"model {model['value']}" if model else "its tag (model number not read)"
    conf = CONFIDENCE[how] if model else 0.8
    if issues:
        return _finding("installed_with_issue", cap, element=target, how=how,
                        message=f"{target['tag']} seen installed in {here} ({read}), but {issues[0]['message']}",
                        citations=evidence + [target["citation"]] + issues[0]["citations"][:1], confidence=conf,
                        needs_human=True, reason="open_issue", issues=[{k: i[k] for k in ("id", "code", "severity")} for i in issues])
    by = {"tag": "its tag sticker", "named": "the item named by the worker", "tap": "the tap on the plan",
          "only_in_room": f"the only {target['type'].replace('_', ' ')} of that model in the room"}[how]
    matches = "matches the drawing and order" if model else "is where the plan puts it"
    return _finding("installed", cap, element=target, how=how,
                    message=f"{target['tag']} seen installed in {here}: {read} {matches} (identified by {by}).",
                    citations=evidence + [target["citation"]], confidence=conf, needs_human=False, reason=None)


def _in_storage(conn: sqlite3.Connection, cap: dict[str, Any], here: str, units: list[dict[str, Any]],
                evidence: list[dict[str, Any]], model: dict[str, Any] | None, how: str | None = None) -> dict[str, Any]:
    """A planned unit photographed in a laydown area or store: delivered and waiting, not installed in the wrong room.
    Not a mismatch and not a ghost; the unit's install status is unchanged."""
    planned = ", ".join(f"{el['tag']} ({zone_label(conn, element_position(conn, el)['zone_id'])})" for el in units)
    read = f"Model {model['value']}" if model else units[0]["tag"]
    return _finding("in_storage", cap, element=units[0] if len(units) == 1 else None, how=how,
                    message=f"{read} is in {here}, a storage area: delivered, not installed. {storage_note(conn, units)}",
                    citations=evidence, confidence=0.85, needs_human=False, reason=None,
                    candidates=[el["tag"] for el in units], model_read=model["value"] if model else None)


def check_view(conn: sqlite3.Connection, check: dict[str, Any]) -> dict[str, Any]:
    """An install check with what each photo proves, the planned items it didn't photograph, and its ghosts."""
    ids = check["capture_ids"] or []
    caps = [c for c in (one(conn, "SELECT * FROM captures WHERE id = ?", (cid,)) for cid in ids) if c]
    findings = [capture_finding(conn, check, c) for c in caps]
    seen = {f["element_id"] for f in findings if f["element_id"]}
    planned_here = [el for el in rows(conn, "SELECT * FROM elements WHERE project_id = ? ORDER BY tag", (check["project_id"],))
                    if element_position(conn, el)["zone_id"] == check["zone_id"]]
    place = _place(conn, check)
    ghosts = [ghost(f, check, place) for f in findings if f["status"] in GHOSTS]
    worst = [f for f in findings if f["needs_human"]]
    lines = summary_lines(conn, check, findings, [el["tag"] for el in planned_here if el["id"] not in seen])
    hint = one(conn, "SELECT tag FROM elements WHERE id = ?", (check["element_id"],)) if check["element_id"] else None
    return {"id": check["id"], "client_check_id": check["client_check_id"], "zone": {"id": check["zone_id"],
            "label": zone_label(conn, check["zone_id"])}, "named_element": hint["tag"] if hint else None,
            "tap": {"x": check["x"], "y": check["y"]} if check["x"] is not None else None,
            "reported_by_role": check["reported_by_role"], "captured_at": check["captured_at"], "note": check["note"],
            "capture_ids": ids, "findings": findings, "ghosts": ghosts, "summary": lines,
            "not_photographed": [el["tag"] for el in planned_here if el["id"] not in seen],
            "verdict": "confirmed" if findings and not worst else ("check" if findings else "nothing_read")}


def ghost(f: dict[str, Any], check: dict[str, Any], place: dict[str, Any]) -> dict[str, Any]:
    """A marker where a unit was actually seen. Placed at the worker's tap, else the room's middle (approximate)."""
    what = f["tag"] or (f.get("candidates") and "/".join(f["candidates"])) or f.get("model_read") or "unit"
    return {"id": f"{check['id']}:{f['capture_id']}", "check_id": check["id"], "capture_id": f["capture_id"],
            "status": f["status"], "label": what, "tags": f.get("candidates") or ([f["tag"]] if f["tag"] else []),
            "model_read": f.get("model_read"), "planned_in": f.get("planned_in") or [], "zone_id": check["zone_id"],
            "x": place["x"], "y": place["y"], "approximate": place["approximate"], "message": f["message"],
            "citations": f["citations"], "confidence": f["confidence"], "seen_at": f["captured_at"],
            "decision": f.get("decision"), "severity": f.get("severity") or ("critical" if f["status"] == "wrong_room" else "warning")}


def summary_lines(conn: sqlite3.Connection, check: dict[str, Any], findings: list[dict[str, Any]],
                  not_photographed: list[str]) -> list[str]:
    here = zone_label(conn, check["zone_id"])
    lines = [f"Install check {check['id']} in {here}: {len(findings)} photo{'s' * (len(findings) != 1)}."]
    for f in findings:
        mark = {"installed": "✓", "installed_with_issue": "!", "wrong_item": "✗", "wrong_room": "→",
                "against_decision": "⚠", "in_storage": "▢"}.get(f["status"], "?")
        lines.append(f"{mark} {f['message']}")
    if not_photographed:
        lines.append(f"Not in these photos (not checked, not assumed missing): {', '.join(not_photographed)}.")
    return lines


def element_statuses(conn: sqlite3.Connection, pid: str, zone_id: str | None = None) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Latest conclusive install finding per element, every ghost still standing, and every check (newest first).
    A later inconclusive photo (unreadable, ambiguous) never erases an earlier ✓: not reading it isn't removing it."""
    checks = rows(conn, "SELECT * FROM install_checks WHERE project_id = ?" + (" AND zone_id = ?" if zone_id else "") +
                  " ORDER BY captured_at, id", (pid, zone_id) if zone_id else (pid,))
    status: dict[str, dict[str, Any]] = {}
    pending: dict[str, dict[str, Any]] = {}
    ghosts: dict[str, dict[str, Any]] = {}
    views = []
    for ck in checks:
        v = check_view(conn, ck)
        views.append(v)
        for f in v["findings"]:
            row = {**f, "check_id": ck["id"], "zone_id": ck["zone_id"]}
            if f["element_id"] and f["status"] in CONCLUSIVE:
                status[f["element_id"]] = row
                pending.pop(f["element_id"], None)
                # a unit confirmed in its planned room later on retires the ghost of it seen elsewhere earlier
                for gk in [k for k, g in ghosts.items() if g["tags"] == [f["tag"]] and f["status"] not in GHOSTS]:
                    ghosts.pop(gk)
            elif f["element_id"] and f["element_id"] not in status:
                pending[f["element_id"]] = row
        for g in v["ghosts"]:
            ghosts[g["id"]] = g
    for eid, row in pending.items():
        status.setdefault(eid, row)
    return status, list(ghosts.values()), list(reversed(views))


def flags_for_check(conn: sqlite3.Connection, pid: str, check: dict[str, Any], view: dict[str, Any], run_id: str | None) -> list[str]:
    """Open a flag for what the photos show that the plan doesn't (wrong unit, unit in the wrong room), unless the
    photo pipeline already flagged the same unit from the same photo. Call inside a transaction. Safe to repeat."""
    made = []
    for f in view["findings"]:
        if f["status"] not in FLAG_CODES:
            continue
        el_id = f["element_id"]
        obs_ids = [o["id"] for o in rows(conn, "SELECT id FROM observations WHERE capture_id = ?", (f["capture_id"],))]
        if f["status"] != "against_decision" and obs_ids and conn.execute(
                f"SELECT 1 FROM flags WHERE code = 'WRONG_ITEM_AT_LOCATION' AND subject_id IN ({','.join('?' * len(obs_ids))}) "
                f"AND (element_id IS ? OR ? IS NULL)", (*obs_ids, el_id, el_id)).fetchone():
            continue
        key = f"INSTALL:{check['id']}:{f['capture_id']}:{f['status']}:{el_id or ''}"
        if conn.execute("SELECT 1 FROM flags WHERE dedupe_key = ?", (key,)).fetchone():
            continue
        place = _place(conn, check) if f["status"] in GHOSTS else None
        el = one(conn, "SELECT * FROM elements WHERE id = ?", (el_id,)) if el_id else None
        pos = element_position(conn, el) if el else None
        x, y, z = (place["x"], place["y"], check["zone_id"]) if place else ((pos["x"], pos["y"], pos["zone_id"]) if pos else (None, None, check["zone_id"]))
        suggested = {
            "wrong_room": "Don't connect it until it's sorted: move it to its planned room, or record the move so the drawing follows.",
            "wrong_item": "Don't commission it. Check with procurement whether the wrong unit was shipped.",
            "against_decision": "Don't connect it yet: move it where the decision puts it, or reject the decision in the portal so "
                                "the drawing stands.",
        }[f["status"]]
        severity = f.get("severity") or "critical"
        fid = next_id(conn, "FLG")
        conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, message, "
                     "suggested_action, subject_zone_id, subject_x, subject_y, confidence, needs_human, needs_human_reason, citations, "
                     "run_id, created_at, dedupe_key) VALUES (?,?,?,?, 'open', 'install_check', ?,?,?,?,?,?,?,?,1,?,?,?,?,?)",
                     (fid, pid, FLAG_CODES[f["status"]], severity, check["id"], el_id, f["message"], suggested, z, x, y, f["confidence"], f["needs_human_reason"] or "mismatch",
                      dumps(f["citations"]), run_id, now_iso(), key))
        made.append(fid)
    return made
