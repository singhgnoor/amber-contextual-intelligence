"""Site photos and notes from Site Memory, shown on the 3D map, and the wall pins people place them with.

Notes are typed text captures recorded with a room: they show as note cards with what Amber did with them.

Photos are read from the backend's captures feed (read-only, same link as `site_memory`) and their
images are proxied through this server, so the viewer loads them same-origin: that works behind the
dashboard's /map/ tunnel and keeps the WebGL canvas untainted (Download PNG still works).

Pins live in runtime/<project>/photo_pins.json, keyed by the capture's client_capture_id (stable across
re-seeds). They are display context only and never touch the Ideal map or its event log.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote

from .models import PhotoPin
from .site_memory import BACKEND_URL, TIMEOUT_S, _get
from .store import ProjectStore

PIN_FILE = "photo_pins.json"
_SEVERITY = {"critical": 0, "warning": 1, "info": 2}


class PinRejected(ValueError):
    pass


def _pins_path(store: ProjectStore):
    return store.log.parent / PIN_FILE


def load_pins(store: ProjectStore) -> dict[str, PhotoPin]:
    path = _pins_path(store)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {k: PhotoPin.model_validate(v) for k, v in raw.items()}
    except (ValueError, TypeError):
        return {}  # a hand-broken file never breaks the map; pins can be placed again


def _save_pins(store: ProjectStore, pins: dict[str, PhotoPin]) -> None:
    path = _pins_path(store)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: v.model_dump(mode="json") for k, v in sorted(pins.items())}, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def check_pin(store: ProjectStore, pin: PhotoPin) -> None:
    """The pin must sit on a real wall of a real zone, inside the wall's length and height, with a usable crop."""
    ideal = store.ideal()
    zone = next((z for z in ideal.zones if z.id == pin.zone_id), None)
    if zone is None:
        raise PinRejected(f"Unknown zone {pin.zone_id}.")
    if ideal.plan.floor_height_m is None:
        raise PinRejected("This plan has no wall height, so photos can't be pinned to walls.")
    if pin.wall >= len(zone.polygon):
        raise PinRejected(f"Zone {zone.id} has {len(zone.polygon)} walls; wall {pin.wall} does not exist.")
    (x1, y1), (x2, y2) = zone.polygon[pin.wall], zone.polygon[(pin.wall + 1) % len(zone.polygon)]
    if pin.along_m > math.hypot(x2 - x1, y2 - y1) + 1e-6:
        raise PinRejected("The pin is past the end of that wall.")
    if pin.height_m > ideal.plan.floor_height_m + 1e-6:
        raise PinRejected("The pin is above the top of the wall.")
    x, y, w, h = pin.crop
    if w <= 0 or h <= 0 or x + w > 1 + 1e-6 or y + h > 1 + 1e-6:
        raise PinRejected("The crop must be a non-empty box inside the photo.")


_KEY = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def set_pin(store: ProjectStore, key: str, pin: PhotoPin) -> dict[str, PhotoPin]:
    if not _KEY.match(key):
        raise PinRejected("Photo keys use letters, digits and . _ : - only.")
    check_pin(store, pin)
    pins = load_pins(store)
    pins[key] = pin
    _save_pins(store, pins)
    return pins


def delete_pin(store: ProjectStore, key: str) -> dict[str, PhotoPin]:
    pins = load_pins(store)
    if pins.pop(key, None) is not None:
        _save_pins(store, pins)
    return pins


def _photo(project_id: str, c: dict[str, Any]) -> dict[str, Any]:
    flags = sorted(c.get("flags") or [], key=lambda f: _SEVERITY.get(f.get("severity"), 3))
    key = c.get("client_capture_id") or c["id"]
    return {
        "key": key,
        "capture_id": c["id"],
        "title": c.get("title") or ("Site note" if c.get("kind") == "text" else "Site photo"),
        "captured_at": c.get("captured_at"),
        "device_id": c.get("device_id"),
        "zone_id": c.get("zone_code"),
        "marker": c.get("captured_marker"),
        "position": [c["captured_x"], c["captured_y"]] if c.get("captured_x") is not None and c.get("captured_y") is not None else None,
        "severity": flags[0]["severity"] if flags else None,
        "flags": [{"code": f["code"], "severity": f["severity"], "message": f["message"]} for f in flags],
        "findings": [i["summary"] for i in (c.get("observations") or []) + (c.get("decisions") or []) if i.get("summary")],
        "raises": [{"to_role": r["to_role"], "status": r["status"], "subject": r["subject"]} for r in c.get("raises") or []],
        "kind": "note" if c.get("kind") == "text" else "photo",
        "text": c.get("text") if c.get("kind") == "text" else None,
        # CAP ids are reassigned on a re-seed; the stable key in the URL stops a cached image showing on another card.
        "image": f"api/projects/{project_id}/photos/{c['id']}/image?k={quote(key)}" if c.get("kind") == "photo" else None,
    }


def list_photos(store: ProjectStore) -> dict[str, Any]:
    """Photos with an image, newest first, plus saved pins. Never raises: offline -> no photos, pins kept."""
    project_id = store.src.meta["id"]
    pins = {k: v.model_dump(mode="json") for k, v in load_pins(store).items()}
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return {"linked": False, "connected": None, "photos": [], "pins": pins}
    try:
        caps = _get(f"/api/projects/{pid}/captures?limit=200")["captures"]
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
        return {"linked": True, "connected": False, "photos": [], "pins": pins,
                "error": f"Site Memory not reachable at {BACKEND_URL} ({exc.__class__.__name__})."}
    # photos with an image, and typed notes (context pinned to the spot it's about) left in a room
    photos = [_photo(project_id, c) for c in caps if (c.get("kind") == "photo" and c.get("has_media"))
              or (c.get("kind") == "text" and c.get("is_note", True) and (c.get("text") or "").strip() and c.get("zone_code"))]
    return {"linked": True, "connected": True, "photos": photos, "pins": pins}


_CAPTURE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def photo_image(store: ProjectStore, capture_id: str) -> tuple[bytes, str] | None:
    """The image bytes of one of this project's photos, or None if it isn't one (or the backend is down)."""
    if not _CAPTURE_ID.match(capture_id):
        return None
    pid = store.src.meta.get("site_memory_project")
    if not pid:
        return None
    try:
        info = _get(f"/api/captures/{capture_id}")["capture"]
        if info.get("kind") != "photo" or info.get("project_id") != pid:
            return None
        with urllib.request.urlopen(f"{BACKEND_URL}/api/captures/{capture_id}/media", timeout=TIMEOUT_S * 5) as r:  # noqa: S310
            return r.read(), r.headers.get("content-type") or "image/jpeg"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return None
