"""Pull approved decisions from Site Memory (the backend) and apply them as Ideal-map amendments.

Direction is one way and read-only: the site map polls the backend's REST API; the backend never calls
the site map, so its approval code and tests are untouched. Only a person approves in the dashboard;
this module just mirrors those approvals onto the Ideal map, one amendment per approved action
(amendment id = action id, so replays are idempotent).

    drawing_revision (a move)      -> move_item to the decision's target room and position
    deviation_request              -> set_requirement to the approved value
    resolve_contradiction          -> set_requirement to the newer decision's value
    anything else / rejected       -> skipped, with a reason

If the backend is down the map keeps the last synced version and reports `connected: false`.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any

from .models import Amendment, Citation, Flag
from .sources import normalise_tag
from .store import AmendmentRejected, ProjectStore

BACKEND_URL = os.environ.get("SITE_MEMORY_URL", "http://127.0.0.1:8000").rstrip("/")
MIN_INTERVAL_S = 3.0
TIMEOUT_S = 2.0

_lock = threading.Lock()
_status: dict[str, dict[str, Any]] = {}
_flag_cache: dict[str, tuple[float, list[Flag]]] = {}


def _get(path: str) -> Any:
    with urllib.request.urlopen(BACKEND_URL + path, timeout=TIMEOUT_S) as r:  # noqa: S310 (local URL from config)
        return json.loads(r.read().decode("utf-8"))["result"]


def _number(raw: str | None) -> float | int | None:
    m = re.search(r"-?\d+(?:\.\d+)?", raw or "")
    if not m:
        return None
    v = float(m.group())
    return int(v) if v.is_integer() else v


def _citations(action: dict, decision: dict | None) -> list[Citation]:
    """The decision's own spoken/written evidence, labelled as coming from Site Memory.
    One citation per source location; several quotes from the same moment are joined."""
    by_loc: dict[str, list[str]] = {}
    for c in (decision or {}).get("citations") or action.get("citations") or []:
        quote = c.get("quote")
        if quote and c.get("source_type") in {"span", "photo", "text", "note", "ocr"}:
            quotes = by_loc.setdefault(c.get("locator") or "", [])
            if quote not in quotes:
                quotes.append(quote)
    prefix = f"{action['id']} · {decision['id']}" if decision else action["id"]
    out = [Citation(source_type="decision", doc="Site Memory", locator=f"{prefix} · {loc}".rstrip(" ·"), excerpt=" … ".join(q))
           for loc, q in by_loc.items()]
    return out or [Citation(source_type="decision", doc="Site Memory", locator=prefix,
                            excerpt=(decision or {}).get("summary") or action.get("title") or action["id"])]


def translate(action: dict, decisions: dict[str, dict], store: ProjectStore) -> Amendment | str:
    """One approved backend action -> an Amendment, or a string saying why it does not change the Ideal map."""
    dec = decisions.get(action.get("decision_id") or "")
    p = action.get("payload") or {}
    base = dict(id=action["id"], approved_by=action.get("decided_by_role") or "UNKNOWN",
                approved_at=action.get("decided_at") or datetime.now(UTC).isoformat(),
                decision=_citations(action, dec))
    kind = action["type"]

    if kind == "drawing_revision":
        if not dec or dec.get("change_kind") != "move":
            return "drawing revision is not a move"
        tag = dec.get("element_ref") or p.get("element")
        zone = (dec.get("target_zone_id") or "").split(":")[-1].lstrip("Z")  # 'alpha-l3:Z303' -> '303'
        if not tag or not zone:
            return "move has no element or target room"
        params: dict[str, Any] = {"zone_id": zone}
        if dec.get("subject_x") is not None and dec.get("subject_y") is not None:
            params["position"] = [dec["subject_x"], dec["subject_y"]]
        return Amendment(kind="move_item", tag=tag, params=params,
                         reason=f"{dec['summary']} (position as recorded in Site Memory)", **base)

    if kind in {"deviation_request", "resolve_contradiction"}:
        if not dec:
            return "no decision attached"
        tag = dec.get("element_ref") or p.get("element")
        attribute = dec.get("attribute") or p.get("attribute")
        to = p.get("to") if kind == "deviation_request" and isinstance(p.get("to"), dict) else None
        value = to["value"] if to else _number(dec.get("to_value"))
        unit = (to or {}).get("unit") or dec.get("unit")
        if not tag or not attribute or value is None:
            return "decision has no attribute value to set"
        item = next((i for i in store.ideal().items if normalise_tag(i.tag) == normalise_tag(tag)), None)
        old = next((r for r in (item.requirements if item else []) if r.attribute == attribute), None)
        params = {"attribute": attribute, "op": old.op if old else "eq", "value": value}
        if unit:
            params["unit"] = unit
        return Amendment(kind="set_requirement", tag=tag, params=params, reason=dec["summary"], **base)

    return f"{kind} does not change the Ideal map"


def sync(store: ProjectStore, force: bool = False) -> dict[str, Any]:
    """Apply any newly approved backend actions. Cheap to call often: throttled, and never raises."""
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return {"linked": False}
    with _lock:
        st = _status.setdefault(store.src.meta["id"], {"linked": True, "backend": BACKEND_URL, "connected": None,
                                                       "last_sync": None, "applied": [], "skipped": {}, "error": None})
        if not force and time.monotonic() - st.get("last_try", float("-inf")) < MIN_INTERVAL_S:
            return _public(st)
        st["last_try"] = time.monotonic()
        try:
            actions = _get(f"/api/projects/{pid}/actions?status=approved")["actions"]
            decisions = {d["id"]: d for d in _get(f"/api/projects/{pid}/decisions")["decisions"]}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
            st.update(connected=False, error=f"Site Memory not reachable at {BACKEND_URL} ({exc.__class__.__name__}). "
                                             "Showing the last synced version.")
            return _public(st)
        done = {a.id for a in store.amendments()}
        for act in sorted(actions, key=lambda a: (a.get("decided_at") or "", a["id"])):
            if act["id"] in done or act["id"] in st["skipped"]:
                continue
            am = translate(act, decisions, store)
            if isinstance(am, str):
                st["skipped"][act["id"]] = am
                continue
            try:
                store.approve(am)
                st["applied"].append(act["id"])
            except AmendmentRejected as exc:
                st["skipped"][act["id"]] = str(exc)
        st.update(connected=True, error=None, last_sync=datetime.now(UTC).isoformat())
        return _public(st)


def _public(st: dict) -> dict:
    return {k: v for k, v in st.items() if k != "last_try"}


# ---------------------------------------------------------------- open problems found on site

_SITE_TYPES = {"span": "recording", "photo": "photo", "ocr": "photo", "capture": "photo", "text": "message", "note": "message",
               "spec": "spec", "order_line": "po", "delivery_line": "po", "schedule_task": "schedule",
               "element": "equipment_schedule", "zone": "zones"}


def _site_citations(f: dict) -> list[Citation]:
    out = []
    for c in f.get("citations") or []:
        excerpt = (c.get("quote") or c.get("locator") or "").strip()
        if not excerpt:
            continue
        doc = c.get("doc") or "Site Memory"
        out.append(Citation(source_type=_SITE_TYPES.get(c.get("source_type"), "decision"), doc=doc,
                            locator=c.get("locator") or f["id"], excerpt=excerpt))
    return out or [Citation(source_type="decision", doc="Site Memory", locator=f["id"], excerpt=f["message"])]


def to_map_flag(f: dict, tags: dict[str, str] | None = None) -> Flag:
    """A Site Memory flag on the map: tied to the item's tag (as the map spells it), else its room, else the flag."""
    tag = (f.get("element_id") or "").split(":")[-1]
    zone = (f.get("subject_zone_id") or "").split(":")[-1].lstrip("Z")
    subject = (tags or {}).get(normalise_tag(tag), tag) if tag else zone or f["id"]
    return Flag(code=f["code"], severity=f["severity"], subject=subject,
                message=f"{_origin(f)}: {f['message']}", citations=_site_citations(f))


# Findings that only come from a photo (a nameplate, a delivery note). Photo text is cited as a span like speech is,
# so the code says which it was.
_SEEN_CODES = {"OBSERVED_SPEC_CONFLICT", "WRONG_ITEM_AT_LOCATION", "INSTALLED_IN_WRONG_ROOM", "INSTALLED_AGAINST_DECISION",
               "LOCATION_MISMATCH", "ILLEGIBLE", "CRITICAL_PHOTO_ATTRS", "SHORT_DELIVERY", "OVER_DELIVERY",
               "UNMATCHED_DELIVERY_LINE", "DELIVERY_LOCATION_MISMATCH"}


def _origin(f: dict) -> str:
    """Say where the finding comes from: a photo of the unit, something said or written on site, or the records
    (orders, deliveries, programme). A late delivery was never 'seen on site'."""
    kinds = {c.get("source_type") for c in f.get("citations") or []}
    if f.get("code") in _SEEN_CODES or kinds & {"photo", "ocr", "capture"}:
        return "Seen on site"
    if kinds & {"span", "text", "note"}:
        return "Decided on site"
    return "From the records"


def site_flags(store: ProjectStore) -> list[Flag]:
    """The backend's open flags (photos, memos, deliveries), so the map shows what the site found, not only what the
    drawings and orders say. Throttled like sync; if the backend is away, the map shows its own flags only."""
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return []
    key = store.src.meta["id"]
    with _lock:
        at, cached = _flag_cache.get(key, (float("-inf"), []))
        if time.monotonic() - at < MIN_INTERVAL_S:
            return cached
        try:
            raw = _get(f"/api/projects/{pid}/flags")["flags"]
            tags = {normalise_tag(i.tag): i.tag for i in store.ideal().items}
            flags = [to_map_flag(f, tags) for f in raw]
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            flags = cached
        _flag_cache[key] = (time.monotonic(), flags)
        return flags


def flags_signature(flags: list[Flag]) -> str:
    return "|".join(sorted(f"{f.subject}:{f.code}:{f.severity}" for f in flags))
