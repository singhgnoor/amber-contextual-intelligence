"""Thin HTTP wrapper over the store. The MCP server will wrap the same calls."""

from __future__ import annotations

import json
from pathlib import Path

from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .models import Amendment, IdealMap, PhotoPin, VersionInfo
from .sources import resolve_citation
from .models import Citation
from .store import AmendmentRejected, list_projects, open_project
from . import autobuild, photos, setup, site_memory, walls

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Site Maps for Amber", version="0.1.0")


@app.middleware("http")
async def no_stale_viewer(request: Request, call_next):
    """The viewer is plain files with no build step; make browsers re-check them so an update shows on reload."""
    response = await call_next(request)
    if request.url.path in ("/", "/setup", "/build") or request.url.path.startswith("/static/"):
        response.headers["cache-control"] = "no-cache"
    return response


def _store(project_id: str):
    try:
        return open_project(project_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/projects")
def projects() -> list[dict]:
    return list_projects()


@app.get("/api/projects/{project_id}/ideal")
def ideal(project_id: str, version: int | None = None) -> IdealMap:
    store = _store(project_id)
    site_memory.sync(store)  # mirror any new approvals from Site Memory first (throttled, never raises)
    try:
        m = store.ideal(version)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    if m.version != len(store.events()):
        return m  # a past version shows what was planned then, not today's site findings
    # the map works out some flags itself (late delivery, programme room) from the same records: show those once
    own = {(f.subject, f.code) for f in m.flags}
    extra = [f for f in site_memory.site_flags(store) if (f.subject, f.code) not in own]
    if not extra:
        return m
    rank = {"critical": 0, "warning": 1, "info": 2}
    flags = sorted([*m.flags, *extra], key=lambda f: (rank[f.severity], f.subject, f.code))
    return m.model_copy(update={"flags": flags})


@app.get("/api/projects/{project_id}/ideal/versions")
def versions(project_id: str) -> list[VersionInfo]:
    store = _store(project_id)
    site_memory.sync(store)
    return store.versions()


@app.get("/api/projects/{project_id}/site-memory")
def site_memory_status(project_id: str, sync: bool = False) -> dict:
    """Link status to the Site Memory backend: connected, last sync, which approvals were applied or skipped."""
    store = _store(project_id)
    st = site_memory.sync(store, force=sync)
    if st.get("linked"):
        st = {**st, "site_flags": site_memory.flags_signature(site_memory.site_flags(store))}
    return st


@app.post("/api/projects/{project_id}/ideal/amendments", status_code=201)
def approve(project_id: str, amendment: Amendment) -> IdealMap:
    try:
        return _store(project_id).approve(amendment)
    except AmendmentRejected as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/projects/{project_id}/citations/resolve")
def resolve(project_id: str, citation: Citation) -> dict:
    store = _store(project_id)
    text = resolve_citation(store.root, citation)
    return {"resolved": text is not None, "source_text": text}


# ---------------------------------------------------------------- site photos on walls (3D view)


@app.get("/api/projects/{project_id}/photos")
def project_photos(project_id: str) -> dict:
    """Photos captured in Site Memory for this project, and where people pinned them on walls."""
    return photos.list_photos(_store(project_id))


@app.get("/api/projects/{project_id}/photos/{capture_id}/image")
def photo_image(project_id: str, capture_id: str) -> Response:
    hit = photos.photo_image(_store(project_id), capture_id)
    if hit is None:
        raise HTTPException(404, "No such photo for this project, or Site Memory is not reachable.")
    data, mime = hit
    return Response(data, media_type=mime, headers={"cache-control": "private, max-age=86400"})


@app.put("/api/projects/{project_id}/photos/{key}/pin")
def pin_photo(project_id: str, key: str, pin: PhotoPin) -> dict:
    try:
        pins = photos.set_pin(_store(project_id), key, pin)
    except photos.PinRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    return {k: v.model_dump(mode="json") for k, v in pins.items()}


@app.delete("/api/projects/{project_id}/photos/{key}/pin")
def unpin_photo(project_id: str, key: str) -> dict:
    return {k: v.model_dump(mode="json") for k, v in photos.delete_pin(_store(project_id), key).items()}


# ---------------------------------------------------------------- behind the walls, drill check, room brief


@app.get("/api/projects/{project_id}/hidden-services")
def hidden_services(project_id: str) -> dict:
    """Pipes and conduits recorded in the walls before they were closed (from Site Memory)."""
    return walls.hidden_services(_store(project_id))


@app.get("/api/projects/{project_id}/drill-check")
def drill_check(project_id: str, x: float, y: float, z: float | None = None) -> dict:
    return walls.drill_check(_store(project_id), x, y, z)


@app.post("/api/projects/{project_id}/drill-checks")
def drill_check_flag(project_id: str, body: dict[str, Any] = Body(...)) -> dict:
    try:
        x, y = float(body["x"]), float(body["y"])
        z = None if body.get("z") is None else float(body["z"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, "Give x and y in metres (and z, the height above the floor).") from exc
    return walls.drill_check(_store(project_id), x, y, z, flag=True)


@app.get("/api/projects/{project_id}/rooms/{zone_id}/brief")
def room_brief(project_id: str, zone_id: str) -> dict:
    return walls.room_brief(_store(project_id), zone_id)


@app.get("/api/projects/{project_id}/installs")
def installs(project_id: str) -> dict:
    """Install checks from Site Memory: "Seen installed ✓" per planned item and ghost markers (read-only)."""
    return walls.installs(_store(project_id))


# ---------------------------------------------------------------- project setup (/setup page and `sitemap init`)


def _setup_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except setup.ProjectExists as exc:
        raise HTTPException(409, str(exc)) from exc
    except setup.SetupError as exc:
        raise HTTPException(422, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/setup/options")
def setup_options() -> dict:
    return {"zone_kinds": list(setup.ZONE_KINDS), "date_formats": list(setup.DATE_FORMATS), "file_kinds": setup.FILE_KINDS,
            "max_upload_mb": setup.MAX_UPLOAD_BYTES // (1024 * 1024)}


@app.post("/api/setup/projects", status_code=201)
def setup_create(body: dict[str, Any] = Body(...)) -> dict:
    return _setup_call(setup.create_project, str(body.get("name", "")), str(body.get("drawing_ref", "")),
                       body.get("id") or None, level=str(body.get("level") or "L1"),
                       date_format=str(body.get("date_format") or "iso"))


@app.get("/api/setup/projects/{project_id}")
def setup_status(project_id: str) -> dict:
    return _setup_call(setup.status, project_id)


@app.put("/api/setup/projects/{project_id}/files/{kind}")
async def setup_attach(project_id: str, kind: str, filename: str, request: Request) -> dict:
    """Raw file body (no multipart dependency). `filename` is the name on the person's computer."""
    data = await request.body()
    return _setup_call(setup.attach_file, project_id, kind, filename, data)


@app.delete("/api/setup/projects/{project_id}/files/{kind}", status_code=204)
def setup_detach(project_id: str, kind: str) -> None:
    _setup_call(setup.delete_upload, project_id, kind)


@app.put("/api/setup/projects/{project_id}/date-format")
def setup_date_format(project_id: str, body: dict[str, Any] = Body(...)) -> dict:
    _setup_call(setup.set_date_format, project_id, str(body.get("date_format", "")))
    return _setup_call(setup.status, project_id)


@app.post("/api/setup/projects/{project_id}/trace")
def setup_trace(project_id: str, body: dict[str, Any] = Body(...)) -> dict:
    return _setup_call(setup.save_trace, project_id, body)


@app.get("/api/projects/{project_id}/files/{kind}")
def setup_file(project_id: str, kind: str) -> FileResponse:
    """The drawing as received (`drawing`) or its rendered page shown under the trace (`underlay`)."""
    if kind not in ("drawing", "underlay"):
        raise HTTPException(404, "Only the drawing and its underlay image are served.")
    path = _setup_call(setup.upload_path, project_id, kind)
    if path is None:
        raise HTTPException(404, f"No {kind} for this project.")
    return FileResponse(path, headers={"cache-control": "no-cache"})


# ---------------------------------------------------------------- automatic build (/build page)


@app.post("/api/autobuild/projects", status_code=201)
def autobuild_create(body: dict[str, Any] = Body(default={})) -> dict:
    return _setup_call(autobuild.create, str(body.get("name") or ""))


@app.put("/api/autobuild/projects/{project_id}/files")
async def autobuild_add(project_id: str, filename: str, request: Request) -> dict:
    """Raw file body. The build works out what the file is; a file it can't place is refused with the reason."""
    return _setup_call(autobuild.add_file, project_id, filename, await request.body())


@app.get("/api/autobuild/projects/{project_id}/files")
def autobuild_files(project_id: str) -> list[dict]:
    return _setup_call(autobuild.files, project_id)


def _build_args(pace: float, date_format: str | None, scale: str | None) -> dict:
    if date_format and date_format not in setup.DATE_FORMATS:
        raise HTTPException(422, f"Unknown date format '{date_format}'.")
    if scale and scale not in ("title", "dimension"):
        raise HTTPException(422, "scale must be 'title' or 'dimension'.")
    return {"pace": max(0.0, min(pace, 3.0)), "date_format": date_format or None, "scale": scale or None}


@app.get("/api/autobuild/projects/{project_id}/build")
def autobuild_stream(project_id: str, pace: float = 0.0, date_format: str | None = None, scale: str | None = None) -> StreamingResponse:
    """Server-sent events, one per build step, paced so people can watch the map grow."""
    args = _build_args(pace, date_format, scale)

    def events():
        for ev in autobuild.run(project_id, **args):
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})


@app.post("/api/autobuild/projects/{project_id}/build")
def autobuild_run(project_id: str, date_format: str | None = None, scale: str | None = None) -> list[dict]:
    return autobuild.run_all(project_id, **_build_args(0.0, date_format, scale))


@app.get("/build")
def build_page() -> FileResponse:
    return FileResponse(STATIC / "build.html")


@app.get("/setup")
def setup_page() -> FileResponse:
    return FileResponse(STATIC / "setup.html")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
