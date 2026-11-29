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

from .models import Amendment, Citation
from .sources import normalise_tag
from .store import AmendmentRejected, ProjectStore

BACKEND_URL = os.environ.get("SITE_MEMORY_URL", "http://127.0.0.1:8000").rstrip("/")
MIN_INTERVAL_S = 3.0
TIMEOUT_S = 2.0

_lock = threading.Lock()
_status: dict[str, dict[str, Any]] = {}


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
