"""Compile the Ideal map from source records, then fold approved amendments.

Pure functions: same sources + same amendments -> same IdealMap. FastAPI and the
MCP server only wrap these.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from typing import Any

from .models import (
    Amendment,
    Citation,
    Flag,
    IdealMap,
    ItemGeometry,
    ItemStatus,
    PlanFrame,
    PlannedItem,
    POLink,
    Requirement,
    ScheduleLink,
    UnplacedRecord,
    Zone,
)
from .sources import ProjectSources, Record, normalise_tag, parse_attributes, parse_value

CONF_EXACT = 1.0
CONF_NORMALISED_TAG = 0.85
CONF_POSITION_OUTSIDE_ZONE = 0.6


# ---------------------------------------------------------------- geometry


def point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    """Ray casting; points on an edge count as inside."""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if min(y1, y2) <= y <= max(y1, y2) and min(x1, x2) <= x <= max(x1, x2):
            cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
            if abs(cross) < 1e-9:
                return True
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xi:
                inside = not inside
    return inside


# ---------------------------------------------------------------- requirement checks


def check(req: Requirement, actual: Any) -> bool:
    if req.op == "eq":
        return actual == req.value
    if req.op == "in":
        return actual in req.value
    try:
        a, v = float(actual), float(req.value)
    except (TypeError, ValueError):
        return False
    return a >= v if req.op == "gte" else a <= v


OP_TEXT = {"eq": "=", "gte": ">=", "lte": "<=", "in": "in"}


def _req_text(req: Requirement) -> str:
    return f"{req.attribute} {OP_TEXT[req.op]} {req.value}{(' ' + req.unit) if req.unit else ''}"


def _date(raw: str, fmt: str | None = None) -> date | None:
    """ISO dates by default. A project may declare `date_format` (a strptime pattern such as '%d/%m/%Y')
    for exports that use another layout. It is declared, never guessed: 03/04 is ambiguous."""
    if not raw:
        return None
    return datetime.strptime(raw, fmt).date() if fmt else date.fromisoformat(raw)


# ---------------------------------------------------------------- baseline


class _Baseline:
    def __init__(self) -> None:
        self.zones: dict[str, Zone] = {}
        self.items: dict[str, PlannedItem] = {}  # key: normalised tag
        self.unplaced_tags: set[str] = set()  # normalised tags drawn but not placeable
        self.unplaced: list[UnplacedRecord] = []
        self.flags: list[Flag] = []

    def flag(self, code: str, severity: str, subject: str, message: str, citations: list[Citation]) -> None:
        self.flags.append(Flag(code=code, severity=severity, subject=subject, message=message, citations=citations))

    @contextmanager
    def guard(self, rec):
        """One malformed record becomes a BAD_RECORD flag; it never breaks the whole map."""
        try:
            yield
        except (KeyError, ValueError, TypeError) as exc:
            ref = rec.data.get("tag") or rec.data.get("id") or f"{rec.citation.doc} {rec.citation.locator}"
            self.unplace(str(ref), f"Could not read {rec.citation.doc} {rec.citation.locator}: {type(exc).__name__}: {exc}"[:300],
                         [rec.citation], "BAD_RECORD")

    def unplace(self, ref: str, reason: str, citations: list[Citation], code: str, severity: str = "warning") -> None:
        self.unplaced.append(UnplacedRecord(ref=ref, reason=reason, citations=citations))
        self.flag(code, severity, ref, reason, citations)


def _load_zones(src: ProjectSources, b: _Baseline) -> None:
    for rec in src.zones:
        with b.guard(rec):
            d = rec.data
            if d["id"] in b.zones:
                b.flag("DUPLICATE_ZONE", "warning", d["id"], f"Zone {d['id']} is defined twice; kept the first.", [rec.citation])
                continue
            b.zones[d["id"]] = Zone(
                id=d["id"],
                name=d["name"],
                kind=d.get("kind", "other"),
                polygon=[tuple(p) for p in d["polygon"]],
                marker_id=d.get("marker_id"),
                citations=[rec.citation],
            )


def _geometry_defaults(src: ProjectSources, b: _Baseline) -> dict[str, tuple[ItemGeometry, Citation]]:
    defaults = {}
    if src.geometry_error:
        b.flag("BAD_RECORD", "warning", src.meta["id"], src.geometry_error, [src.project_citation])
    for rec in src.geometry_defaults:
        with b.guard(rec):
            category = rec.data["id"]
            if category in defaults:
                raise ValueError(f"Geometry defaults are already defined for {category}.")
            defaults[category] = (ItemGeometry.model_validate(rec.data["dimensions"]), rec.citation)
    return defaults


def _item_geometry(rec: Record, b: _Baseline) -> dict[str, Any]:
    d = rec.data
    geometry = {}
    fields = {
        "footprint_m": (d.get("width_m"), d.get("depth_m")),
        "height_m": d.get("height_m"),
        "rotation_deg": d.get("rotation_deg"),
    }
    for field, value in fields.items():
        if not (any(value) if field == "footprint_m" else value):
            continue
        try:
            geometry[field] = getattr(ItemGeometry.model_validate({field: value}), field)
        except ValueError:
            b.flag("BAD_RECORD", "warning", d["tag"], f"Invalid {field} in the equipment schedule.", [rec.citation])
    return geometry


def _load_items(src: ProjectSources, b: _Baseline) -> None:
    defaults = _geometry_defaults(src, b)
    for rec in src.equipment:
        with b.guard(rec):
            d, cite = rec.data, rec.citation
            tag, key = d["tag"], normalise_tag(d["tag"])
            if key in b.items or key in b.unplaced_tags:
                b.unplace(tag, f"Tag {tag} appears more than once on the equipment schedule; only the first is placed.", [cite], "DUPLICATE_TAG")
                continue
            zone = b.zones.get(d.get("zone_id", ""))
            if zone is None:
                b.unplaced_tags.add(key)
                where = (f"Zone '{d['zone_id']}' is not on plan {src.meta['plan']['drawing_ref']}" if d.get("zone_id")
                         else f"{tag} has no zone: it is drawn outside every room on plan {src.meta['plan']['drawing_ref']}")
                b.unplace(tag, f"{where}, so {tag} cannot be placed.", [cite], "UNKNOWN_ZONE")
                continue
            try:
                pos = (float(d["x_m"]), float(d["y_m"]))
            except (KeyError, ValueError):
                b.unplaced_tags.add(key)
                b.unplace(tag, f"{tag} has no usable x_m/y_m position.", [cite], "NO_POSITION")
                continue
            category = d.get("category", "")
            geometry = _item_geometry(rec, b)
            citations = [cite]
            assumed = False
            if category in defaults:
                default, default_citation = defaults[category]
                fallback = default.model_dump(exclude_none=True, exclude=set(geometry))
                if fallback:
                    geometry.update(fallback)
                    citations.append(default_citation)
                    assumed = True
            b.items[key] = PlannedItem(
                tag=tag,
                description=d.get("description", ""),
                category=category,
                zone_id=zone.id,
                position=pos,
                confidence=CONF_EXACT,
                citations=citations,
                geometry_assumed=assumed,
                **geometry,
            )


def _load_spec(src: ProjectSources, b: _Baseline) -> None:
    known = set(b.items) | b.unplaced_tags
    for rec in src.spec:
        with b.guard(rec):
            d, cite = rec.data, rec.citation
            applies = d.get("applies_to", {})
            targets: set[str] = set()
            for t in applies.get("tags", []):
                key = normalise_tag(t)
                if key not in known:
                    b.flag("SPEC_REF_UNRESOLVED", "warning", t, f"Spec {d['id']} names {t}, which is not on the equipment schedule.", [cite])
                elif key in b.items:
                    targets.add(key)
            cats = set(applies.get("categories", []))
            targets |= {k for k, it in b.items.items() if it.category in cats}
            if not targets:
                b.flag("SPEC_NO_TARGET", "info", d["id"], f"Spec {d['id']} does not apply to any placed item.", [cite])
            for key in sorted(targets):
                item = b.items[key]
                for r in d.get("requirements", []):
                    item.requirements.append(
                        Requirement(
                            attribute=r["attribute"],
                            op=r["op"],
                            value=r["value"],
                            unit=r.get("unit"),
                            scope=r.get("scope", "product"),
                            clause=d["id"],
                            text=d["text"],
                            citations=[cite],
                        )
                    )


def _load_po(src: ProjectSources, b: _Baseline) -> None:
    for rec in src.po:
        with b.guard(rec):
            d, cite = rec.data, rec.citation
            raw_tag, key = d["tag"], normalise_tag(d["tag"])
            ref = f"{d['po_id']} line {d['line']}"
            item = b.items.get(key)
            if item is None:
                if key in b.unplaced_tags:
                    b.unplace(ref, f"{ref} is for {raw_tag}, which could not be placed on the plan.", [cite], "PO_LINE_UNPLACED", "info")
                else:
                    b.unplace(ref, f"{ref} is for '{raw_tag}', which is not on the equipment schedule. Not matched.", [cite], "PO_LINE_UNPLACED")
                continue
            if item.po is not None:
                b.flag("MULTIPLE_PO_LINES", "warning", item.tag, f"{item.tag} has more than one PO line; using {item.po.po_id} line {item.po.line}.", [cite, *item.po.citations])
                continue
            exact = raw_tag == item.tag
            if not exact:
                b.flag("TAG_NORMALISED", "info", item.tag, f"{ref} writes the tag as '{raw_tag}'; matched to {item.tag} after normalising.", [cite, item.citations[0]])
            item.po = POLink(
                po_id=d["po_id"],
                line=int(parse_value(d["line"])),
                vendor=d.get("vendor", ""),
                manufacturer=d.get("manufacturer", ""),
                model=d.get("model", ""),
                qty=float(parse_value(d.get("qty", "0") or "0")),
                unit=d.get("unit", ""),
                promised_date=_date(d.get("promised_date", ""), src.meta.get("date_format")),
                attributes=parse_attributes(d.get("attributes", "")),
                match_confidence=CONF_EXACT if exact else CONF_NORMALISED_TAG,
                citations=[cite],
            )
            item.expected_status = ItemStatus.ordered


def _load_schedule(src: ProjectSources, b: _Baseline) -> None:
    if "schedule" in src.missing_optional:
        b.flag("NO_SCHEDULE", "info", src.meta["id"], "No construction schedule provided; need-by dates and late-delivery checks are skipped.", [src.project_citation])
        return
    fmt = src.meta.get("date_format")
    for rec in src.schedule:
        with b.guard(rec):
            d, cite = rec.data, rec.citation
            link = ScheduleLink(
                activity_id=d["activity_id"], name=d["name"], start=_date(d["start"], fmt), finish=_date(d["finish"], fmt), citations=[cite]
            )
            for t in filter(None, (s.strip() for s in d.get("tags", "").split(";"))):
                item = b.items.get(normalise_tag(t))
                if item is None:
                    b.flag("SCHEDULE_REF_UNRESOLVED", "warning", t, f"Activity {link.activity_id} uses {t}, which is not placed on the plan.", [cite])
                    continue
                item.activities.append(link)
                zone_id = d.get("zone_id", "")
                if zone_id and zone_id != item.zone_id:
                    b.flag("SCHEDULE_ZONE_MISMATCH", "warning", item.tag,
                           f"Activity {link.activity_id} is in {zone_id} but {item.tag} is drawn in {item.zone_id}.", [cite, item.citations[0]])
    for item in b.items.values():
        if item.activities:
            item.need_by = min(a.start for a in item.activities)


def compile_baseline(src: ProjectSources) -> _Baseline:
    b = _Baseline()
    _load_zones(src, b)
    _load_items(src, b)
    _load_spec(src, b)
    _load_po(src, b)
    _load_schedule(src, b)
    return b


# ---------------------------------------------------------------- amendments


def apply_amendment(items: dict[str, PlannedItem], zones: dict[str, Zone], am: Amendment) -> None:
    """Apply one approved amendment in place. Raises ValueError if it cannot apply."""
    item = items.get(normalise_tag(am.tag))
    if item is None:
        raise ValueError(f"Amendment {am.id}: {am.tag} is not on the Ideal map.")
    if am.kind == "move_item":
        zone_id = am.params.get("zone_id", item.zone_id)
        if zone_id not in zones:
            raise ValueError(f"Amendment {am.id}: zone {zone_id} does not exist.")
        pos = am.params.get("position", item.position)
        item.zone_id, item.position = zone_id, (float(pos[0]), float(pos[1]))
        item.citations = [*item.citations, *am.decision]
    elif am.kind == "set_requirement":
        p = am.params
        for key in ("attribute", "op", "value"):
            if key not in p:
                raise ValueError(f"Amendment {am.id}: set_requirement needs '{key}'.")
        old = [r for r in item.requirements if r.attribute == p["attribute"]]
        item.requirements = [r for r in item.requirements if r.attribute != p["attribute"]]
        item.requirements.append(
            Requirement(
                attribute=p["attribute"],
                op=p["op"],
                value=p["value"],
                unit=p.get("unit", old[0].unit if old else None),
                scope=p.get("scope", old[0].scope if old else "product"),
                clause=f"amendment {am.id}",
                text=f"{am.reason} (approved by {am.approved_by})",
                citations=am.decision,
                supersedes=[c for r in old for c in r.citations],
            )
        )


# ---------------------------------------------------------------- derived flags


def derive_flags(items: dict[str, PlannedItem], zones: dict[str, Zone]) -> list[Flag]:
    flags: list[Flag] = []
    for item in items.values():
        zone = zones[item.zone_id]
        if not point_in_polygon(item.position, zone.polygon):
            item.confidence = min(item.confidence, CONF_POSITION_OUTSIDE_ZONE)
            flags.append(Flag(code="POSITION_OUTSIDE_ZONE", severity="warning", subject=item.tag,
                              message=f"{item.tag} is drawn at {item.position} m, outside its zone {zone.name}. Check the drawing.",
                              citations=[item.citations[0], zone.citations[0]]))
        if item.po is None:
            flags.append(Flag(code="NOT_ORDERED", severity="warning", subject=item.tag,
                              message=f"{item.tag} is on the drawings but no PO line matches it.", citations=[item.citations[0]]))
        else:
            item.confidence = min(item.confidence, item.po.match_confidence)
            for req in item.requirements:
                if req.scope != "product":
                    continue
                actual = item.po.attributes.get(req.attribute)
                if actual is None:
                    flags.append(Flag(code="SPEC_UNVERIFIABLE", severity="info", subject=item.tag,
                                      message=f"{item.po.po_id} line {item.po.line} does not state {req.attribute}; cannot check {req.clause}.",
                                      citations=[*req.citations, *item.po.citations]))
                elif not check(req, actual):
                    flags.append(Flag(code="PO_SPEC_CONFLICT", severity="critical", subject=item.tag,
                                      message=f"{item.tag}: ordered {req.attribute} = {actual}, but {req.clause} requires {_req_text(req)}.",
                                      citations=[*req.citations, *item.po.citations]))
            if item.need_by:
                if item.po.promised_date is None:
                    flags.append(Flag(code="PROMISE_DATE_MISSING", severity="info", subject=item.tag,
                                      message=f"{item.po.po_id} line {item.po.line} has no promised date.", citations=item.po.citations))
                elif item.po.promised_date > item.need_by:
                    days = (item.po.promised_date - item.need_by).days
                    first = min(item.activities, key=lambda a: a.start)
                    flags.append(Flag(code="LATE_DELIVERY", severity="critical" if days > 14 else "warning", subject=item.tag,
                                      message=f"{item.tag} is promised {item.po.promised_date}, {days} days after {first.activity_id} needs it ({item.need_by}).",
                                      citations=[*item.po.citations, *first.citations]))
    return flags


# ---------------------------------------------------------------- build


def build_ideal(src: ProjectSources, amendments: list[Amendment], version: int, as_of: datetime,
                extra_flags: list[Flag] | None = None, strict: bool = False) -> IdealMap:
    """strict=True raises if an amendment cannot apply (used before approving one).
    strict=False flags it instead, so past versions still build after source edits."""
    b = compile_baseline(src)
    for am in amendments:
        try:
            apply_amendment(b.items, b.zones, am)
        except ValueError as exc:
            if strict:
                raise
            b.flag("AMENDMENT_NOT_APPLICABLE", "critical", am.tag, f"{exc} It no longer applies to the current source files.", am.decision)
    flags = [*b.flags, *derive_flags(b.items, b.zones), *(extra_flags or [])]
    order = {"critical": 0, "warning": 1, "info": 2}
    flags.sort(key=lambda f: (order[f.severity], f.subject, f.code))
    plan = PlanFrame(**src.meta["plan"])
    if plan.geometry_citation is None and (plan.floor_height_m is not None or plan.elevation_m is not None):
        plan.geometry_citation = src.project_citation
    return IdealMap(
        project_id=src.meta["id"],
        project_name=src.meta["name"],
        synthetic=bool(src.meta.get("synthetic", False)),
        version=version,
        as_of=as_of,
        plan=plan,
        zones=list(b.zones.values()),
        items=sorted(b.items.values(), key=lambda i: i.tag),
        unplaced=b.unplaced,
        flags=flags,
        amendments=amendments,
    )
