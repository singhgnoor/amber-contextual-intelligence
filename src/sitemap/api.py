"""Thin HTTP wrapper over the store. The MCP server will wrap the same calls."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .models import Amendment, IdealMap, VersionInfo
from .sources import resolve_citation
from .models import Citation
from .store import AmendmentRejected, list_projects, open_project
from . import site_memory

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


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
