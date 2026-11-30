"""Thin HTTP wrapper over the store. The MCP server will wrap the same calls."""

from __future__ import annotations

from pathlib import Path

from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .models import Amendment, IdealMap, PhotoPin, VersionInfo
from .sources import resolve_citation
from .models import Citation
from .store import AmendmentRejected, list_projects, open_project
from . import photos, setup, site_memory

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Site Maps for Amber", version="0.1.0")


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
        return store.ideal(version)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/projects/{project_id}/ideal/versions")
def versions(project_id: str) -> list[VersionInfo]:
    store = _store(project_id)
    site_memory.sync(store)
    return store.versions()


@app.get("/api/projects/{project_id}/site-memory")
def site_memory_status(project_id: str, sync: bool = False) -> dict:
    """Link status to the Site Memory backend: connected, last sync, which approvals were applied or skipped."""
    return site_memory.sync(_store(project_id), force=sync)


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


@app.get("/setup")
def setup_page() -> FileResponse:
    return FileResponse(STATIC / "setup.html")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
