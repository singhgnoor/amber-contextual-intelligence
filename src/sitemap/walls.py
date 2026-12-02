"""What is behind the walls, the drill check and the room brief, read from Site Memory for the 3D map.

Site Memory (the backend) holds the wall records and the code that decides; this module only relays them, so
the 3D view and Amber's MCP tools (`whats_behind_wall`, `check_drill`, `room_brief`) give the same answer.
Offline: no services are drawn and a drill check says it couldn't ask, never "clear".
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlencode, quote

from .site_memory import BACKEND_URL, TIMEOUT_S, _get
from .store import ProjectStore

_ERRORS = (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError)


def _envelope(path: str, body: dict | None = None) -> dict[str, Any]:
    """The backend's full envelope (result + confidence + sources), GET or POST JSON."""
    req = urllib.request.Request(BACKEND_URL + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"content-type": "application/json"}, method="GET" if body is None else "POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S * 3) as r:  # noqa: S310 (local URL from config)
        return json.loads(r.read().decode("utf-8"))


def _offline(exc: Exception) -> str:
    return f"Site Memory not reachable at {BACKEND_URL} ({exc.__class__.__name__})."


def hidden_services(store: ProjectStore) -> dict[str, Any]:
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return {"linked": False, "connected": None, "services": [], "records": [], "undocumented_zones": []}
    try:
        res = _get(f"/api/projects/{quote(pid)}/hidden-services")
    except _ERRORS as exc:
        return {"linked": True, "connected": False, "services": [], "records": [], "undocumented_zones": [], "error": _offline(exc)}
    return {"linked": True, "connected": True, **res}


def drill_check(store: ProjectStore, x: float, y: float, z: float | None, flag: bool = False) -> dict[str, Any]:
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return {"linked": False, "result": None, "needs_human": True,
                "error": "This project isn't linked to Site Memory, which holds the wall records."}
    try:
        if flag:
            return {"linked": True, **_envelope(f"/api/projects/{quote(pid)}/drill-checks", {"x": x, "y": y, "z": z})}
        q = {"x": x, "y": y} | ({} if z is None else {"z": z})
        return {"linked": True, **_envelope(f"/api/projects/{quote(pid)}/drill-check?{urlencode(q)}")}
    except _ERRORS as exc:
        return {"linked": True, "result": None, "needs_human": True,
                "error": _offline(exc) + " Not saying it's clear: scan before drilling."}


def _zone_code(zone_id: str | None) -> str | None:
    """Site Memory zone id ('alpha-l3:Z302') → this map's zone id ('302')."""
    return zone_id.split(":")[-1].lstrip("Z") if zone_id else None


def installs(store: ProjectStore) -> dict[str, Any]:
    """What install checks have seen, per planned item, and ghost markers where units were photographed instead.
    Read-only, and never written into the Ideal map: seen-on-site is evidence, not design. Offline: nothing is shown."""
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return {"linked": False, "connected": None, "elements": [], "ghosts": []}
    try:
        res = _get(f"/api/projects/{quote(pid)}/installs")
    except _ERRORS as exc:
        return {"linked": True, "connected": False, "elements": [], "ghosts": [], "error": _offline(exc)}
    keep = ("status", "label", "message", "check_id", "captured_at", "identified_by", "confidence", "needs_human", "citations")
    elements = [{"tag": e["tag"], **{k: e.get(k) for k in keep}} for e in res.get("elements", [])]
    ghosts = [{**g, "zone_id": _zone_code(g.get("zone_id"))} for g in res.get("ghosts", [])]
    return {"linked": True, "connected": True, "elements": elements, "ghosts": ghosts}


def room_brief(store: ProjectStore, zone: str) -> dict[str, Any]:
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return {"linked": False, "result": None}
    try:
        return {"linked": True, **_envelope(f"/api/projects/{quote(pid)}/rooms/{quote(zone)}/brief")}
    except urllib.error.HTTPError as exc:
        return {"linked": True, "result": None, "error": f"Site Memory has no room '{zone}' ({exc.code})."}
    except _ERRORS as exc:
        return {"linked": True, "result": None, "error": _offline(exc)}
