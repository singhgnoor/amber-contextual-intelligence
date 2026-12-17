"""Shared data model for both site maps (Ideal and Current).

Design rules:
- Every fact carries at least one Citation. An uncited fact cannot be built.
- Geometry is in metres in a single plan frame: origin top-left, x to the right,
  y downward (matches SVG, so the viewer uses the plan frame directly as viewBox).
- The Ideal map is never mutated. A new version is produced by folding approved
  Amendments over the baseline compiled from source records.
- Observation is defined here so the Current map reuses this exact model.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Point = tuple[float, float]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- provenance

SourceType = Literal[
    "zones",  # zone register traced from the architectural drawing
    "drawing",  # the plan drawing itself, as read by the automatic build (autobuild.py)
    "equipment_schedule",  # equipment schedule on the drawings (what is drawn where)
    "geometry_defaults",  # disclosed display placeholders by category
    "spec",  # specification clause
    "po",  # purchase order line
    "schedule",  # construction schedule activity
    "decision",  # an approved site decision (from Site Memory)
    "message",  # WhatsApp / chat message
    "recording",  # voice note or call recording
    "photo",  # site photo
    "camera",  # fixed camera snapshot
]


class Citation(Strict):
    """Where a fact came from. `locator` points inside `doc`:
    'row N' (1-based data row of a CSV), 'id X' (record in a JSON file),
    '§X' (spec clause), 'msg <timestamp>', 'frame <n>', 't=<seconds>'."""

    source_type: SourceType
    doc: str
    locator: str
    excerpt: str = Field(min_length=1)


Citations = Annotated[list[Citation], Field(min_length=1)]


# ---------------------------------------------------------------- plan + zones

PositiveMetres = Annotated[float, Field(gt=0, allow_inf_nan=False)]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]


class PlanFrame(Strict):
    level: str
    width_m: float = Field(gt=0)
    height_m: float = Field(gt=0)
    drawing_ref: str
    floor_height_m: PositiveMetres | None = None
    elevation_m: FiniteNumber | None = None
    geometry_citation: Citation | None = None


class Zone(Strict):
    id: str
    name: str
    kind: Literal["room", "corridor", "laydown", "exterior", "other"]
    polygon: Annotated[list[Point], Field(min_length=3)]
    marker_id: str | None = None  # printed QR/AprilTag that photos use to localise
    citations: Citations


# ---------------------------------------------------------------- items


class ItemStatus(StrEnum):
    planned = "planned"
    ordered = "ordered"
    delivered = "delivered"
    in_laydown = "in_laydown"
    installed = "installed"
    verified = "verified"
    disputed = "disputed"  # observations disagree
    unknown = "unknown"  # no evidence yet


Op = Literal["eq", "gte", "lte", "in"]


class Requirement(Strict):
    attribute: str  # e.g. rated_kA, kVA, front_clearance_m
    op: Op
    value: Any
    unit: str | None = None
    scope: Literal["product", "installation"] = "product"
    clause: str  # e.g. '26 24 13 §2.3.C' or 'amendment A-001'
    text: str
    citations: Citations
    supersedes: list[Citation] = Field(default_factory=list)


class POLink(Strict):
    po_id: str
    line: int
    vendor: str
    manufacturer: str
    model: str
    qty: float
    unit: str
    promised_date: date | None
    attributes: dict[str, Any]
    match_confidence: float = Field(ge=0, le=1)
    citations: Citations


class ScheduleLink(Strict):
    activity_id: str
    name: str
    start: date
    finish: date
    citations: Citations


class ItemGeometry(Strict):
    footprint_m: tuple[PositiveMetres, PositiveMetres] | None = None  # width, depth
    height_m: PositiveMetres | None = None
    rotation_deg: FiniteNumber | None = None  # clockwise in plan view


class PlannedItem(ItemGeometry):
    tag: str
    description: str
    category: str
    zone_id: str
    position: Point
    requirements: list[Requirement] = Field(default_factory=list)
    po: POLink | None = None
    activities: list[ScheduleLink] = Field(default_factory=list)
    need_by: date | None = None  # earliest start of an activity that uses the item
    expected_status: ItemStatus = ItemStatus.planned
    confidence: float = Field(ge=0, le=1)
    citations: Citations
    geometry_assumed: bool = False


class UnplacedRecord(Strict):
    """A record we could not put on the map. Flagged, never guessed."""

    ref: str
    reason: str
    citations: Citations


Severity = Literal["info", "warning", "critical"]


class Flag(Strict):
    code: str
    severity: Severity
    subject: str  # item tag, zone id or record ref
    message: str
    citations: Citations


# ---------------------------------------------------------------- amendments + events


class Amendment(Strict):
    """An approved change to the Ideal map. Always cites the decision behind it."""

    id: str
    kind: Literal["set_requirement", "move_item"]
    tag: str
    params: dict[str, Any]
    reason: str
    approved_by: str  # synthetic role id, e.g. ENG-01
    approved_at: datetime
    decision: Citations


class Event(Strict):
    seq: int
    at: datetime
    kind: Literal["baseline", "amendment_approved"]
    payload: dict[str, Any]


class VersionInfo(Strict):
    version: int
    at: datetime
    kind: Literal["baseline", "amendment_approved"]
    summary: str


# ---------------------------------------------------------------- the Ideal map


class IdealMap(Strict):
    project_id: str
    project_name: str
    synthetic: bool
    version: int
    as_of: datetime
    plan: PlanFrame
    zones: list[Zone]
    items: list[PlannedItem]
    unplaced: list[UnplacedRecord]
    flags: list[Flag]
    amendments: list[Amendment]


# ---------------------------------------------------------------- Current map input


class Observation(Strict):
    """One piece of site evidence. Every source (photo, chat, voice, camera)
    produces these; the Current map is a fold over them."""

    id: str
    observed_at: datetime
    source_type: SourceType
    zone_id: str | None = None
    item_tag: str | None = None
    status: ItemStatus | None = None
    claims: dict[str, Any] = Field(default_factory=dict)  # attribute -> observed value
    confidence: float = Field(ge=0, le=1)
    citations: Citations


# ---------------------------------------------------------------- photo pins (display only)


Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class PhotoPin(Strict):
    """Where a person pinned a site photo on a wall in the 3D view. Display context, not a plan fact:
    it never changes the Ideal map. `wall` is the index of the zone polygon edge (point i -> i+1),
    `along_m` the distance from point i, `height_m` the card centre above the floor. `crop` is the
    visible part of the photo as fractions of its width and height: [x, y, w, h]."""

    zone_id: str
    wall: int = Field(ge=0)
    along_m: FiniteNumber = Field(ge=0)
    height_m: FiniteNumber = Field(ge=0)
    width_m: PositiveMetres | None = None  # card width; None sizes the card from the crop (longest side 1.2 m)
    crop: tuple[Unit, Unit, Unit, Unit] = (0, 0, 1, 1)
