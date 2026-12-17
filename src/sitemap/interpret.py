"""Turn a sheet (words + drawn lines, from drawing.py or vision.py) into the Ideal map's rooms and equipment.

Plain code, no model. The rules are the same as the manual tracer's:
- Scale: from the title block ratio (1:200 on a vector PDF) and from a dimension line ('10 000' over its drawn
  line). When both exist they must agree within 1%, or the build stops and asks. One source alone is used and
  flagged as unchecked. None at all: the build stops and hands over to the manual tracer.
- Rooms: a room label ('304 ELECTRICAL') becomes a room when exactly one smallest closed outline contains it.
  A label with no outline, or two labels in one outline, is flagged, never guessed.
- Equipment: a tag ('SB-1') is pinned to the centre of the small drawn symbol it labels; the symbol gives its
  footprint. A tag with no symbol near it, or with two symbols equally near, is flagged and not placed.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from .drawing import (DIMENSION_RE, DRAWING_REF_RE, HEIGHT_RE, LEVEL_RE, SCALE_RE, Sheet, Word, dimension_metres)
from .sources import normalise_tag

PT_TO_M = 0.0254 / 72  # one PDF point on paper, in metres
SCALE_TOLERANCE = 0.01  # title-block ratio and dimension line must agree within 1%
MIN_ROOM_M2 = 1.0
MAX_SYMBOL_M2 = 40.0
MIN_SYMBOL_M2 = 0.04
TAG_RE = re.compile(r"^[A-Z]{1,6}(?:[- ]?[A-Z]?\d{1,3}[A-Z]?)(?:[-/.][A-Z0-9]{1,3})?$")
ROOM_RE = re.compile(r"^(\d{2,4}[A-Z]?)(?:\s+(.*[A-Za-z].*))?$")
ROOM_WORDS = re.compile(r"\b(ROOM|HALL|CORRIDOR|LOBBY|PLANT|STORE|OFFICE|RISER|YARD|LAYDOWN|STAIR|LIFT|TOILET|WC|SHAFT)\b", re.I)
KINDS = [("corridor", r"CORRIDOR|LOBBY|PASSAGE|HALLWAY"), ("laydown", r"LAYDOWN|LOADING"), ("exterior", r"YARD|EXTERNAL|EXTERIOR|TERRACE")]


@dataclass
class Review:
    code: str
    severity: str  # info | warning | critical
    subject: str
    message: str
    where: str = ""  # where on the drawing, for the citation

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "severity": self.severity, "subject": self.subject, "message": self.message, "where": self.where}


@dataclass
class Proposal:
    source: str
    units: str
    m_per_unit: float | None = None
    width_m: float = 0
    height_m: float = 0
    title: dict[str, Any] = field(default_factory=dict)
    scale: dict[str, Any] = field(default_factory=dict)
    zones: list[dict[str, Any]] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)
    review: list[Review] = field(default_factory=list)
    question: dict[str, Any] | None = None  # set when the build must stop and ask a person
    crop_units: tuple[float, float, float, float] | None = None  # the plan's extent on the sheet: x0, y0, x1, y1


# ---------------------------------------------------------------- geometry helpers


def faces(sheet: Sheet, gap: float = 0.0) -> list[Polygon]:
    """Every closed area the drawn lines enclose.

    Vector drawings: the lines are exact, so they are noded where they cross and polygonised.
    Scans: a model's lines stop a few pixels short of each other. Each line is thickened by `gap`, the areas left
    enclosed by the ink are taken, then grown back by `gap`: a gap narrower than twice `gap` closes, and each
    face comes back to the walls' centre lines. An outline left open wider than that stays open (and its room
    label is flagged), never closed by guesswork."""
    lines = [LineString(s) for s in sheet.segments if s[0] != s[1]]
    if not lines:
        return []
    if gap <= 0:
        return [Polygon(p.exterior) for p in polygonize(unary_union(lines)) if p.area > 0]
    ink = unary_union([ln.buffer(gap, quad_segs=2) for ln in lines])
    out = []
    for part in getattr(ink, "geoms", [ink]):
        for hole in part.interiors:
            face = Polygon(hole).buffer(gap, join_style="mitre")
            if face.area > 0 and face.geom_type == "Polygon":
                out.append(Polygon(face.exterior))
    return out


def _word_box(w: Word) -> Polygon:
    return box(w.x0, w.y0, w.x1, w.y1)


# ---------------------------------------------------------------- title block and scale


def read_title(sheet: Sheet) -> dict[str, Any]:
    text = " \n".join(p.text for p in sheet.phrases)
    out: dict[str, Any] = {}
    if m := DRAWING_REF_RE.search(text):
        out["drawing_ref"] = f"{m.group(1).upper()} rev {m.group(2).upper()}"
    if m := LEVEL_RE.search(text):
        lv = m.group(1).upper()
        out["level"] = f"L{lv}" if lv.isdigit() else lv
    ratios = sorted({int(m.group(1)) for m in SCALE_RE.finditer(text) if int(m.group(1)) > 1})
    if ratios:
        out["scale_ratios"] = ratios
    if m := HEIGHT_RE.search(text):
        value = float(m.group(1)) / (1000 if m.group(2).upper() == "MM" else 1)
        out["floor_height_m"] = value
        out["floor_height_text"] = m.group(0)
    for p in sheet.phrases:
        if (pm := re.match(r"^(?:PROJECT|SITE)\s*[:\-]\s*(.+)$", p.text, re.I)):
            out["project_name"] = pm.group(1).strip()
            break
    return out


def _ticked(a: tuple, b: tuple, segments: list, size: float) -> bool:
    """Both ends of a candidate dimension line carry a short mark across it (a tick, slash or arrow side)."""
    seg = LineString([a, b])
    def marked(end: tuple) -> bool:
        pt = Point(end)
        for s0, s1 in segments:
            other = LineString([s0, s1])
            if 0 < other.length <= 3 * size and other.distance(pt) < max(0.5, 0.3 * size) and not other.equals(seg):
                dx, dy = s1[0] - s0[0], s1[1] - s0[1]
                ux, uy = b[0] - a[0], b[1] - a[1]
                cos = abs(dx * ux + dy * uy) / (math.hypot(dx, dy) * math.hypot(ux, uy))
                if cos < 0.9:  # not just a continuation of the line itself
                    return True
        return False
    return marked(a) and marked(b)


def _dimension_readings(sheet: Sheet) -> list[dict[str, Any]]:
    """Each printed dimension with the drawn line it labels: the parallel line centred under or over the text."""
    found = []
    for p in sheet.phrases:
        metres = dimension_metres(p.text)
        if metres is None:
            continue
        cx, cy = p.center
        best = None
        for (x0, y0), (x1, y1) in sheet.segments:
            length = math.hypot(x1 - x0, y1 - y0)
            if length < (p.x1 - p.x0):
                continue
            if abs(y1 - y0) <= 0.02 * length:  # horizontal dimension line
                along, across, mid = (cx - (x0 + x1) / 2), abs(cy - (y0 + y1) / 2), (x0 + x1) / 2
            elif abs(x1 - x0) <= 0.02 * length:  # vertical
                along, across, mid = (cy - (y0 + y1) / 2), abs(cx - (x0 + x1) / 2), (y0 + y1) / 2
            else:
                continue
            if abs(along) > 0.15 * length or across > 3 * p.size:
                continue
            ticked = _ticked((x0, y0), (x1, y1), sheet.segments, p.size)
            score = across + (0 if ticked else 1e6)  # a real dimension line has ticks or arrows at both ends
            if best is None or score < best[0]:
                best = (score, length)
        if best and best[0] < 1e6:
            found.append({"text": p.text, "metres": metres, "length_units": round(best[1], 3),
                          "m_per_unit": metres / best[1], "at": [round(cx, 1), round(cy, 1)]})
    return found


def decide_scale(sheet: Sheet, title: dict[str, Any], choice: str | None = None) -> tuple[float | None, dict[str, Any], list[Review], dict | None]:
    """(metres per sheet unit, what was found, review notes, question to ask or None)."""
    found: dict[str, Any] = {"dimensions": _dimension_readings(sheet)}
    reviews: list[Review] = []
    ratio_mpu = None
    if sheet.units == "pt" and title.get("scale_ratios"):
        if len(title["scale_ratios"]) > 1:
            reviews.append(Review("AUTO_SCALE_SEVERAL", "info", "drawing", f"The drawing prints several scales "
                                  f"({', '.join('1:%d' % r for r in title['scale_ratios'])}); the plan scale was taken from the dimension line.", "title block"))
        else:
            ratio_mpu = title["scale_ratios"][0] * PT_TO_M
            found["title_ratio"] = f"1:{title['scale_ratios'][0]}"
    dims = found["dimensions"]
    dim_mpu = median(d["m_per_unit"] for d in dims) if dims else None
    spread = 0.0
    if dims and len(dims) > 1:
        spread = (max(d["m_per_unit"] for d in dims) - min(d["m_per_unit"] for d in dims)) / dim_mpu
        if spread > SCALE_TOLERANCE:
            q = {"code": "SCALE_DIMENSIONS_DISAGREE", "message": "The dimension lines on the drawing disagree with each other "
                 f"by {spread:.1%}. Set the scale by hand on a length you trust.", "options": ["trace"]}
            return None, found, reviews, q
    if ratio_mpu and dim_mpu:
        diff = abs(ratio_mpu - dim_mpu) / dim_mpu
        found["agreement"] = round(diff, 5)
        if diff > SCALE_TOLERANCE and choice not in ("title", "dimension"):
            q = {"code": "SCALE_MISMATCH", "options": ["title", "dimension", "trace"],
                 "message": f"The title block says {found['title_ratio']}, but the {dims[0]['text']} dimension line measures "
                            f"{diff:.1%} differently. Which one is right? (A drawing printed at the wrong paper size does this.)"}
            return None, found, reviews, q
        found["method"] = "dimension line (chosen by a person)" if choice == "dimension" else "title block, checked against the dimension line"
        return (dim_mpu if choice == "dimension" else ratio_mpu), found, reviews, None
    if not ratio_mpu and len(dims) >= 2:  # a scan: no paper scale, but its dimension lines check each other
        found["agreement"] = round(spread, 5)
        found["method"] = f"{len(dims)} dimension lines ({', '.join(d['text'] for d in dims)}), which agree"
        return dim_mpu, found, reviews, None
    if ratio_mpu or dim_mpu:
        which = "the title block ratio" if ratio_mpu else f"the {dims[0]['text']} dimension line"
        found["method"] = which
        reviews.append(Review("AUTO_SCALE_UNCHECKED", "warning", "drawing",
                              f"The scale comes from {which} alone; there was nothing to check it against. "
                              "Measure one known length on the map to confirm it.", "title block" if ratio_mpu else f"dimension at {dims[0]['at']}"))
        return ratio_mpu or dim_mpu, found, reviews, None
    q = {"code": "NO_SCALE", "options": ["trace"],
         "message": "The drawing has no readable scale (no 1:N in the title block and no dimension line with its value). "
                    "Set the scale by clicking a known length in the tracer."}
    return None, found, reviews, q


# ---------------------------------------------------------------- rooms and equipment


def _room_label(text: str) -> tuple[str, str] | None:
    if DIMENSION_RE.match(text.strip()) or SCALE_RE.search(text) or DRAWING_REF_RE.search(text):
        return None
    if m := ROOM_RE.match(text.strip()):
        return m.group(1), (m.group(2) or "").strip()
    words = text.split()
    if (ROOM_WORDS.search(text) and len(words) <= 3 and all(w.isalpha() for w in words)
            and not TAG_RE.match(text.strip().upper())):
        return "", text.strip()  # a name with no number ('PLANT ROOM'); never a sentence or a title-block line
    return None


def _stacked(label: Word, phrases: list[Word]) -> list[Word]:
    """Words printed under a bare room number in a narrow room ('303' / 'SPINE' / 'CORRIDOR')."""
    out, bottom = [], label.y1
    for p in sorted(phrases, key=lambda p: p.y0):
        if p is label or not all(w.isalpha() for w in p.text.split()):
            continue
        if abs(p.x0 - label.x0) < 1.5 * label.size and 0 <= p.y0 - bottom < 1.0 * label.size and len(out) < 3:
            out.append(p)
            bottom = p.y1
    return out


ACRONYMS = {"UPS", "LV", "HV", "MV", "CRAH", "CRAC", "AHU", "IT", "WC", "BMS", "MEP", "DB", "MCC", "PDU", "TX"}


def _pretty(name: str) -> str:
    return " ".join(w if w.upper() in ACRONYMS or not w.isalpha() or len(w) == 1 else w.capitalize() for w in name.split())


def _kind(name: str) -> str:
    return next((k for k, pat in KINDS if re.search(pat, name, re.I)), "room")


def _tags_in(text: str, known: dict[str, str]) -> list[tuple[str, int, int]]:
    """Tags in a phrase: (tag, first word, last word). Known tags (from the PO, programme and lists) first,
    in their two-word spelling too ('SB 2'), then anything shaped like a tag."""
    words = text.split()
    out, i = [], 0
    while i < len(words):
        two = " ".join(words[i:i + 2]) if i + 1 < len(words) else None
        if two and normalise_tag(two) in known and normalise_tag(words[i]) not in known:
            out.append((two, i, i + 1)); i += 2; continue
        if normalise_tag(words[i]) in known or TAG_RE.match(words[i].upper()):
            out.append((words[i], i, i)); i += 1; continue
        i += 1
    return out


def interpret(sheet: Sheet, known_tags: dict[str, dict[str, str]] | None = None, scale_choice: str | None = None) -> Proposal:
    """known_tags: normalised tag -> {"tag", "description", "category", "height_m"?, "sources"} from the site's lists."""
    known = known_tags or {}
    prop = Proposal(source=sheet.source, units=sheet.units)
    prop.title = read_title(sheet)
    mpu, prop.scale, reviews, question = decide_scale(sheet, prop.title, scale_choice)
    prop.review.extend(reviews)
    if question:
        prop.question = question
        return prop
    prop.m_per_unit = mpu
    prop.width_m, prop.height_m = sheet.width * mpu, sheet.height * mpu
    at = lambda x, y: f"page {sheet.page} at ({x * mpu:.1f}, {y * mpu:.1f}) m"  # noqa: E731
    scan = sheet.source == "vision"

    tol = (0.0011 if scan else 0.0005) * math.hypot(sheet.width, sheet.height)
    all_faces = faces(sheet, tol if scan else 0.0)
    area_m2 = lambda poly: poly.area * mpu * mpu  # noqa: E731

    # --- rooms
    labels: list[tuple[Word, str, str]] = []
    absorbed: set[int] = set()
    for p in sheet.phrases:  # first a bare number with its name stacked under it, so those words aren't read twice
        lab = _room_label(p.text)
        if lab and lab[0] and not lab[1] and normalise_tag(p.text) not in known:
            under = _stacked(p, sheet.phrases)
            absorbed |= {id(p), *(id(u) for u in under)}
            name = " ".join(u.text for u in under)
            labels.append((Word(" ".join([p.text, name]).strip(), p.x0, p.y0, p.x1, p.y1), lab[0], name))
    tag_phrases: list[Word] = []
    for p in sheet.phrases:
        if id(p) in absorbed:
            continue
        lab = _room_label(p.text)
        if lab and normalise_tag(p.text) not in known:
            labels.append((p, *lab))
        else:
            tag_phrases.append(p)
    containing: dict[int, list[int]] = {}
    label_face: dict[int, int | None] = {}
    for li, (w, number, name) in enumerate(labels):
        pt = Point(w.center)
        inside = [fi for fi, f in enumerate(all_faces) if area_m2(f) >= MIN_ROOM_M2 and f.contains(pt)]
        fi = min(inside, key=lambda k: all_faces[k].area) if inside else None
        label_face[li] = fi
    # a label whose smallest outline holds other labelled outlines sits outside the rooms (on the sheet border's
    # area, say): it has no room outline of its own
    chosen = {fi for fi in label_face.values() if fi is not None}
    for li, fi in label_face.items():
        if fi is not None and any(fj != fi and all_faces[fj].area < all_faces[fi].area
                                  and all_faces[fi].contains(all_faces[fj].representative_point()) for fj in chosen):
            label_face[li] = None
    for li, fi in label_face.items():
        if fi is not None:
            containing.setdefault(fi, []).append(li)
    # a loose room word printed right beside the one numbered label in an outline is part of its name
    # ('306 BATTERY' + 'ROOM' read as two pieces); anything further away still makes the outline ambiguous
    for fi, lis in list(containing.items()):
        numbered = [li for li in lis if labels[li][1]]
        loose = [li for li in lis if not labels[li][1]]
        if len(numbered) != 1 or not loose:
            continue
        w0, number, name = labels[numbered[0]]
        near = [li for li in loose if _word_box(labels[li][0]).distance(_word_box(w0)) < 1.5 * w0.size]
        if len(near) != len(loose):
            continue
        parts = sorted([labels[numbered[0]], *(labels[li] for li in near)], key=lambda lab: (lab[0].y0 > w0.y1 - 0.2 * w0.size, lab[0].x0))
        full = " ".join(lab[0].text for lab in parts)
        joined = " ".join(filter(None, [name, *(labels[li][2] for li in sorted(near, key=lambda k: (labels[k][0].y0, labels[k][0].x0)))]))
        labels[numbered[0]] = (Word(full, w0.x0, w0.y0, max(lab[0].x1 for lab in parts), max(lab[0].y1 for lab in parts)), number, joined)
        for li in near:
            label_face[li] = None
            lis.remove(li)
            labels[li] = (labels[li][0], "", "")  # consumed: no outline flag for it either
    room_faces: set[int] = set()
    used_ids: set[str] = set()
    for li, (w, number, name) in enumerate(labels):
        fi = label_face[li]
        label_text = w.text
        if fi is None:
            if number and (name or len(number) >= 3):  # a stray word or a short number in a note is not worth a flag
                prop.review.append(Review("AUTO_ROOM_NO_OUTLINE", "warning", number or name, f"Room label '{label_text}' "
                                          "has no closed outline around it on the drawing, so it was not made a room. Trace it by hand.", at(*w.center)))
            continue
        if len(containing[fi]) > 1:
            others = [labels[k][0].text for k in containing[fi]]
            if li == containing[fi][0]:
                prop.review.append(Review("AUTO_ROOM_AMBIGUOUS", "warning", number or name, "One outline holds several room labels "
                                          f"({', '.join(repr(o) for o in others)}); it was not made a room. Trace it by hand.", at(*w.center)))
            continue
        zid = number or f"Z{len(prop.zones) + 1:02d}"
        if zid in used_ids:
            prop.review.append(Review("AUTO_ROOM_AMBIGUOUS", "warning", zid, f"Room number {zid} is printed twice; the second one was skipped.", at(*w.center)))
            continue
        used_ids.add(zid)
        room_faces.add(fi)
        poly = all_faces[fi].simplify(tol * 0.5)
        coords = [(round(x * mpu, 3), round(y * mpu, 3)) for x, y in list(poly.exterior.coords)[:-1]]
        pretty = _pretty(name) if name else f"Room {zid}"
        if not name:
            prop.review.append(Review("AUTO_ROOM_UNNAMED", "info", zid, f"Room {zid} has a number but no name on the drawing.", at(*w.center)))
        prop.zones.append({"id": zid, "name": pretty, "kind": _kind(name), "polygon": coords, "area_m2": round(area_m2(poly), 1),
                           "evidence": {"read_from": "scan (vision model)" if scan else "vector PDF", "label": label_text, "where": at(*w.center)}})

    # --- equipment symbols: small closed outlines that aren't rooms and hold no room label
    label_points = [Point(w.center) for w, _, _ in labels]
    symbols = [fi for fi, f in enumerate(all_faces) if fi not in room_faces and MIN_SYMBOL_M2 <= area_m2(f) <= MAX_SYMBOL_M2
               and not any(f.contains(lp) for lp in label_points)]
    tags: list[tuple[str, Word]] = []
    for p in tag_phrases:
        words = p.text.split()
        span = (p.x1 - p.x0) / max(len(p.text), 1)
        for tag, a, b in _tags_in(p.text, known):
            start = len(" ".join(words[:a])) + (1 if a else 0)
            end = len(" ".join(words[:b + 1]))
            tags.append((tag, Word(tag, p.x0 + start * span, p.y0, p.x0 + end * span, p.y1)))
    pairs = []
    for ti, (tag, w) in enumerate(tags):
        wb = _word_box(w)
        reach = max(1.0, 2.5 * w.size * mpu) / mpu
        near = sorted((wb.distance(all_faces[fi]), fi) for fi in symbols if wb.distance(all_faces[fi]) <= reach)
        if not near:
            if normalise_tag(tag) in known:
                prop.review.append(Review("AUTO_TAG_NO_SYMBOL", "warning", tag, f"{tag} is printed on the drawing but no "
                                          "equipment symbol is drawn next to it, so it was not placed. Place it by hand.", at(*w.center)))
            continue
        if len(near) > 1 and near[1][0] - near[0][0] < 0.25 / mpu:
            prop.review.append(Review("AUTO_TAG_AMBIGUOUS", "warning", tag, f"{tag} sits between two symbols at about the same "
                                      "distance, so it was not placed. Place it by hand.", at(*w.center)))
            continue
        pairs.append((near[0][0], ti, near[0][1]))
    taken_sym: set[int] = set()
    placed: set[str] = set()
    for _, ti, fi in sorted(pairs):
        tag, w = tags[ti]
        key = normalise_tag(tag)
        if key in placed:
            prop.review.append(Review("AUTO_TAG_TWICE", "warning", tag, f"{tag} is printed twice on the drawing; only the first was placed.", at(*w.center)))
            continue
        if fi in taken_sym:
            prop.review.append(Review("AUTO_TAG_AMBIGUOUS", "warning", tag, f"The symbol next to {tag} is already labelled by "
                                      "another tag, so it was not placed. Place it by hand.", at(*w.center)))
            continue
        taken_sym.add(fi)
        placed.add(key)
        f = all_faces[fi]
        c = f.centroid
        rect = f.minimum_rotated_rectangle
        rc = list(rect.exterior.coords)
        e1 = (rc[1][0] - rc[0][0], rc[1][1] - rc[0][1])
        e2 = (rc[2][0] - rc[1][0], rc[2][1] - rc[1][1])
        long_e, short_e = (e1, e2) if math.hypot(*e1) >= math.hypot(*e2) else (e2, e1)
        angle = math.degrees(math.atan2(long_e[1], long_e[0])) % 180
        if min(angle, 180 - angle) < 1 or abs(angle - 90) < 1:  # drawn square to the sheet
            minx, miny, maxx, maxy = f.bounds
            width, depth, rot = (maxx - minx) * mpu, (maxy - miny) * mpu, 0.0
        else:
            width, depth, rot = math.hypot(*long_e) * mpu, math.hypot(*short_e) * mpu, round(angle, 1)
        info = known.get(key, {})
        prop.items.append({
            "tag": tag, "description": info.get("description", ""), "category": info.get("category", ""),
            "x_m": round(c.x * mpu, 3), "y_m": round(c.y * mpu, 3),
            "width_m": round(width, 3), "depth_m": round(depth, 3), "rotation_deg": rot,
            "height_m": info.get("height_m") or "",
            "evidence": {"read_from": "scan (vision model)" if scan else "vector PDF", "label": tag, "where": at(*w.center),
                         "symbol_m": [round(width, 2), round(depth, 2)]},
        })
    for key, info in known.items():
        if key not in placed and not any(normalise_tag(t) == key for t, _ in tags):
            srcs = info.get("sources", "")
            if "PO register" not in srcs and "programme" not in srcs:  # those already flag a tag nobody drew
                prop.review.append(Review("AUTO_TAG_NOT_DRAWN", "warning", info["tag"], f"{info['tag']} is on the {srcs or 'lists'} "
                                          "but isn't printed on the drawing, so it has no place on the map.", "equipment list"))
    prop.zones.sort(key=lambda z: z["id"])
    order = {z["id"]: n for n, z in enumerate(prop.zones)}
    polys = {z["id"]: Polygon(z["polygon"]) for z in prop.zones}
    def room_of(it: dict) -> int:
        pt = Point(it["x_m"], it["y_m"])
        return next((order[zid] for zid, poly in polys.items() if poly.contains(pt)), len(order))
    prop.items.sort(key=lambda it: (room_of(it), it["tag"]))  # room by room, so the map fills in the order people read it
    _crop(prop, mpu)
    if scan:
        for z in prop.zones:
            prop.review.append(Review("AUTO_READ_FROM_SCAN", "warning", z["id"], f"Room {z['id']} was read from a scan by a "
                                      "vision model. Check its outline against the drawing.", z["evidence"]["where"]))
        for it in prop.items:
            prop.review.append(Review("AUTO_READ_FROM_SCAN", "warning", it["tag"], f"{it['tag']} was placed from a scan read by a "
                                      "vision model. Check its position against the drawing.", it["evidence"]["where"]))
    return prop


WHERE_RE = re.compile(r"page (\d+) at \((-?[\d.]+), (-?[\d.]+)\) m")


def _crop(prop: Proposal, mpu: float) -> None:
    """Frame the map on the plan itself (rooms and placed items), not the paper: the sheet margin, dimension lines
    and title block fall outside, and coordinates start at the plan's own corner, as the drawing's grid does."""
    xs = [x for z in prop.zones for x, _ in z["polygon"]] + [i["x_m"] + s * i["width_m"] / 2 for i in prop.items for s in (-1, 1)]
    ys = [y for z in prop.zones for _, y in z["polygon"]] + [i["y_m"] + s * i["depth_m"] / 2 for i in prop.items for s in (-1, 1)]
    if not xs:
        prop.crop_units = (0, 0, prop.width_m / mpu, prop.height_m / mpu)
        return
    ox, oy, ex, ey = min(xs), min(ys), max(xs), max(ys)
    prop.crop_units = (ox / mpu, oy / mpu, ex / mpu, ey / mpu)
    prop.width_m, prop.height_m = round(ex - ox, 3), round(ey - oy, 3)
    for z in prop.zones:
        z["polygon"] = [(round(x - ox, 3), round(y - oy, 3)) for x, y in z["polygon"]]
    for i in prop.items:
        i["x_m"], i["y_m"] = round(i["x_m"] - ox, 3), round(i["y_m"] - oy, 3)

    def shift(text: str) -> str:
        return WHERE_RE.sub(lambda m: f"page {m.group(1)} at ({float(m.group(2)) - ox:.1f}, {float(m.group(3)) - oy:.1f}) m on the map", text)

    for r in prop.review:
        r.where = shift(r.where)
    for rec in [*prop.zones, *prop.items]:
        rec["evidence"]["where"] = shift(rec["evidence"]["where"])
