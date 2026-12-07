"""Match what people said or photographed to project records: elements, zones, order lines.

Order of evidence: exact code (DB-3C, spoken 'S B two' too) → alias ('the transfer switch') → nothing.
Several equally good candidates → ambiguous; we return them all and let a human pick. Never guess.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz

from .db import one, rows
from .geometry import centroid, distance, point_in_polygon
from .normalize import norm_code, simplify_text, words_to_numbers

ALIAS_MIN = 90.0


@dataclass
class Match:
    record: dict[str, Any] | None
    method: str  # exact | normalized | alias | marker | tap | none | ambiguous | relative (a move target beside a landmark)
    score: float
    candidates: list[dict[str, Any]] = field(default_factory=list)
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.record is not None


def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9]+", words_to_numbers(text))


def find_codes(conn: sqlite3.Connection, project_id: str, text: str, kinds: tuple[str, ...]) -> list[dict[str, Any]]:
    """Codes mentioned in free text. Joins up to 6 adjacent tokens so 'DB 3C', 'DB-3C', 'S B 2' and a tag spelled
    out letter by letter by speech recognition ('D B three C', 'C R A H B two') all hit."""
    toks = _tokens(text)
    grams: dict[str, str] = {}
    for n in (6, 5, 4, 3, 2, 1):
        for i in range(len(toks) - n + 1):
            joined = norm_code("".join(toks[i:i + n]))
            if len(joined) >= 2 and not joined.isdigit():
                grams.setdefault(joined, " ".join(toks[i:i + n]))
    if not grams:
        return []
    marks = ",".join("?" * len(grams))
    kind_marks = ",".join("?" * len(kinds))
    hits = rows(conn, f"SELECT code_norm, kind, ref_id, raw FROM codes WHERE project_id = ? AND code_norm IN ({marks}) "
                      f"AND kind IN ({kind_marks})", [project_id, *grams, *kinds])
    for h in hits:
        h["said"] = grams[h["code_norm"]]
    return hits


def get_element(conn: sqlite3.Connection, element_id: str) -> dict[str, Any] | None:
    return one(conn, "SELECT * FROM elements WHERE id = ?", (element_id,))


def resolve_element(conn: sqlite3.Connection, project_id: str, ref: str | None) -> Match:
    if not ref or not ref.strip():
        return Match(None, "none", 0.0, reason="no element named")
    hits = find_codes(conn, project_id, ref, ("element",))
    ids = sorted({h["ref_id"] for h in hits})
    if len(ids) == 1:
        el = get_element(conn, ids[0])
        literal = el["tag"].lower() in ref.lower()
        return Match(el, "exact" if literal else "normalized", 1.0 if literal else 0.95)
    if len(ids) > 1:
        cands = [get_element(conn, i) for i in ids]
        return Match(None, "ambiguous", 0.4, cands, f"'{ref}' names several elements: {', '.join(c['tag'] for c in cands)}")

    # model number spoken instead of a tag
    model_hits = [h for h in find_codes(conn, project_id, ref, ("model",)) if ":" in h["ref_id"] and "/" not in h["ref_id"]]
    model_ids = sorted({h["ref_id"] for h in model_hits})
    if len(model_ids) == 1:
        return Match(get_element(conn, model_ids[0]), "model", 0.8)

    # aliases and type names ('the transfer switch')
    simple = simplify_text(ref)
    scored: list[tuple[float, dict[str, Any]]] = []
    for el in rows(conn, "SELECT * FROM elements WHERE project_id = ?", (project_id,)):
        names = [*el["aliases"], el["type"].replace("_", " ")]
        best = max((fuzz.token_set_ratio(simple, simplify_text(n)) for n in names if n), default=0.0)
        if best >= ALIAS_MIN:
            scored.append((best, el))
    if not scored:
        return Match(None, "none", 0.0, reason=f"'{ref}' matches no element on the drawings")
    scored.sort(key=lambda t: -t[0])
    top = [el for s, el in scored if s >= scored[0][0] - 2]
    if len(top) > 1:
        return Match(None, "ambiguous", 0.4, top, f"'{ref}' could be {', '.join(e['tag'] for e in top)}")
    return Match(top[0], "alias", 0.8)


def resolve_zone(conn: sqlite3.Connection, project_id: str, ref: str | None) -> Match:
    if not ref or not ref.strip():
        return Match(None, "none", 0.0, reason="no room named")
    m = re.search(r"\b(?:room|rm|zone|area)\s*(?:no\.?|number)?\s*([A-Za-z]?\d{2,4}[A-Za-z]?)\b", words_to_numbers(ref), re.I)
    if m:
        z = one(conn, "SELECT * FROM zones WHERE project_id = ? AND code = ?", (project_id, m.group(1)))
        if z:
            return Match(z, "exact", 1.0)
    z = one(conn, "SELECT * FROM zones WHERE project_id = ? AND code = ?", (project_id, ref.strip()))
    if z:
        return Match(z, "exact", 1.0)
    simple = simplify_text(ref)
    scored = []
    for z in rows(conn, "SELECT * FROM zones WHERE project_id = ?", (project_id,)):
        best = max(fuzz.token_set_ratio(simple, simplify_text(n)) for n in [z["name"], *z["aliases"]])
        if best >= ALIAS_MIN:
            scored.append((best, z))
    if not scored:
        return Match(None, "none", 0.0, reason=f"'{ref}' matches no room on the plan")
    scored.sort(key=lambda t: -t[0])
    top = [z for s, z in scored if s >= scored[0][0] - 2]
    if len(top) > 1:
        # prefer the most specific name ('spine corridor' over 'corridor')
        exact = [z for z in top if any(simplify_text(n) in simple for n in [z["name"], *z["aliases"]] if len(n) > 8)]
        if len(exact) == 1:
            return Match(exact[0], "alias", 0.85)
        return Match(None, "ambiguous", 0.4, top, f"'{ref}' could be {', '.join(z['name'] for z in top)}")
    return Match(top[0], "alias", 0.85)


DIRECTION = re.compile(r"\b(?:north|south|east|west|left|right|forwards?|backwards?|up|down)\b|"
                       r"\b\d+(?:\.\d+)?\s*(?:mm|cm|m|metres?|meters?)\b|\b(?:a|one|half a|two)\s+(?:metre|meter|bit)\b", re.I)
# words that make what follows a landmark ('next to the riser door'), not where the thing goes
LANDMARK = re.compile(r"\b(?:next to|beside|by|near|towards?|against|opposite|behind|alongside|in front of|across from|"
                      r"outside)\b", re.I)
_OF = re.compile(r"\bof\b", re.I)  # 'north of the riser' is beside it; 'the back of the plant room' is in it


def resolve_target_zone(conn: sqlite3.Connection, project_id: str, ref: str | None) -> Match:
    """Where a move goes. A room named only as a landmark is not the destination: '300 mm left of the riser' and
    'two metres north, by the gate' are positions beside the Riser and the Loading Bay, not moves into them (method
    'relative', the landmark room in candidates). A place named before the landmark still wins ('the spine corridor,
    next to the riser door' → Spine Corridor), and 'of' only marks a landmark after a direction or distance, so 'the
    back of the plant room' stays in the plant room."""
    if not ref or not ref.strip():
        return resolve_zone(conn, project_id, ref)
    cut = LANDMARK.search(ref)
    of = _OF.search(ref)
    if of and DIRECTION.search(ref[:of.start()]) and (cut is None or of.start() < cut.start()):
        cut = of
    if cut is None:
        return resolve_zone(conn, project_id, ref)
    head, tail = ref[:cut.start()].strip(" ,;"), ref[cut.end():].strip(" ,;")
    if head:
        hm = resolve_zone(conn, project_id, head)
        if hm.record is not None or hm.method == "ambiguous":
            return hm
    landmark = resolve_zone(conn, project_id, tail).record if tail else None
    return Match(None, "relative", 0.0, [landmark] if landmark else [],
                 f"'{ref}' is a position relative to a landmark, not a room")


_GENERIC_ROOM_WORDS = {"corridor", "hallway", "gate", "hoist", "riser", "laydown"}


def rooms_named(conn: sqlite3.Connection, project_id: str, text: str | None) -> list[dict[str, Any]]:
    """Rooms a line names as a place: 'room 302', or a room's name or alias as whole words ('In Hall B, ...').
    Not a room named as a landmark ('next to the riser door'), and not the one-word generic aliases ('corridor',
    'gate'), which are too often just words. Used to catch a memo sent with the wrong room picked (voice eval V09)."""
    if not text:
        return []
    found: dict[str, dict[str, Any]] = {}
    for m in re.finditer(r"\b(?:room|rm)\s*(?:no\.?|number)?\s*([A-Za-z]?\d{3}[A-Za-z]?)\b", words_to_numbers(text), re.I):
        z = one(conn, "SELECT * FROM zones WHERE project_id = ? AND code = ?", (project_id, m.group(1)))
        if z:
            found[z["id"]] = z
    low = text.lower()
    for z in rows(conn, "SELECT * FROM zones WHERE project_id = ?", (project_id,)):
        for name in sorted({z["name"].lower(), *(a.lower() for a in z["aliases"])}, key=len, reverse=True):
            if name in _GENERIC_ROOM_WORDS:
                continue
            for m in re.finditer(rf"\b{re.escape(name)}\b", low):
                if not LANDMARK.search(low[max(0, m.start() - 14):m.start()]):
                    found[z["id"]] = z
                    break
    return list(found.values())


def zone_at(conn: sqlite3.Connection, project_id: str, x: float, y: float) -> dict[str, Any] | None:
    for z in rows(conn, "SELECT * FROM zones WHERE project_id = ?", (project_id,)):
        if point_in_polygon((x, y), z["polygon"]):
            return z
    return None


def capture_location(conn: sqlite3.Connection, project_id: str, marker: str | None, zone_code: str | None,
                     x: float | None, y: float | None) -> dict[str, Any]:
    """Where the person was. QR marker > room picked > tap. Never inferred from anything about the person."""
    zone, source = None, "none"
    if marker:
        hit = one(conn, "SELECT ref_id FROM codes WHERE project_id = ? AND code_norm = ? AND kind = 'marker'",
                  (project_id, norm_code(marker)))
        if hit:
            zone, source = one(conn, "SELECT * FROM zones WHERE id = ?", (hit["ref_id"],)), "qr"
    if zone is None and zone_code:
        zone = one(conn, "SELECT * FROM zones WHERE project_id = ? AND code = ?", (project_id, str(zone_code)))
        source = "picker" if zone else source
    if x is not None and y is not None:
        tapped = zone_at(conn, project_id, x, y)
        if zone is None:
            zone = tapped
        source = "tap" if source == "none" else source
    return {"zone_id": zone["id"] if zone else None, "zone": zone, "x": x, "y": y, "source": source,
            "marker": marker}


def element_position(conn: sqlite3.Connection, element: dict[str, Any]) -> dict[str, Any]:
    """Current position: as drawn, unless a recorded/approved move decision placed it elsewhere."""
    mv = one(conn, "SELECT * FROM decisions WHERE element_id = ? AND change_kind = 'move' "
                   "AND status IN ('recorded', 'approved') AND subject_x IS NOT NULL ORDER BY observed_at DESC LIMIT 1",
             (element["id"],))
    if mv:
        return {"x": mv["subject_x"], "y": mv["subject_y"], "zone_id": mv["subject_zone_id"], "moved_by": mv["id"],
                "drawn": {"x": element["x"], "y": element["y"], "zone_id": element["zone_id"]}}
    return {"x": element["x"], "y": element["y"], "zone_id": element["zone_id"], "moved_by": None, "drawn": None}


def nearest_elements(conn: sqlite3.Connection, project_id: str, x: float, y: float, radius: float = 4.0,
                     zone_id: str | None = None) -> list[tuple[float, dict[str, Any]]]:
    out = []
    for el in rows(conn, "SELECT * FROM elements WHERE project_id = ?", (project_id,)):
        pos = element_position(conn, el)
        if pos["x"] is None:
            continue
        if zone_id and pos["zone_id"] != zone_id:
            continue
        d = distance((x, y), (pos["x"], pos["y"]))
        if d <= radius:
            out.append((round(d, 2), el))
    return sorted(out, key=lambda t: t[0])


def zone_point(zone: dict[str, Any]) -> tuple[float, float]:
    return centroid(zone["polygon"])


def order_lines_for_element(conn: sqlite3.Connection, element: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for ol in rows(conn, "SELECT * FROM order_lines WHERE project_id = ? AND tag IS NOT NULL", (element["project_id"],)):
        if norm_code(ol["tag"]) == norm_code(element["tag"]):
            out.append(ol)
    return out


def resolve_material(conn: sqlite3.Connection, project_id: str, ref: str | None) -> Match:
    """Bulk material ('the 25 mm conduit') → order line. Numbers in the reference must also appear."""
    if not ref:
        return Match(None, "none", 0.0, reason="no material named")
    simple = simplify_text(ref)
    nums = set(re.findall(r"\d+(?:\.\d+)?", simple))
    scored = []
    for ol in rows(conn, "SELECT * FROM order_lines WHERE project_id = ?", (project_id,)):
        desc = simplify_text(f"{ol['description']} {ol['model_no'] or ''}")
        if nums and not nums <= set(re.findall(r"\d+(?:\.\d+)?", desc)):
            continue
        s = fuzz.token_set_ratio(simple, desc)
        if s >= 80:
            scored.append((s, ol))
    if not scored:
        return Match(None, "none", 0.0, reason=f"'{ref}' matches no order line")
    scored.sort(key=lambda t: -t[0])
    top = [ol for s, ol in scored if s >= scored[0][0] - 5]
    if len(top) > 1:
        return Match(None, "ambiguous", 0.4, top, f"'{ref}' could be {', '.join(o['po_number'] + ' line ' + str(o['line_no']) for o in top)}")
    return Match(top[0], "alias", round(scored[0][0] / 100, 2))
