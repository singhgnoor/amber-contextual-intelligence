"""HTTP API + web dashboard + MCP (streamable HTTP at /mcp), all in one process.

Routes are thin wrappers over services.py. The Android app and the web upload form both use
POST /api/projects/{id}/captures (multipart). Approvals are POST /api/actions/{id}/approve|reject.
The outbox for Amber is GET /api/projects/{id}/raises (+ /api/raises/{id}/ack|close, also over MCP).
"""

from __future__ import annotations

import contextlib
import logging
import secrets
from html import escape as html_escape
from pathlib import Path
from typing import Any

import os

import anyio
import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import services as S
from .camera_events import CameraEvent
from .config import BACKEND_DIR
from .mcp_server import _security, build_mcp

log = logging.getLogger("amber_site.api")
MAX_UPLOAD = 25 * 1024 * 1024
WEB_DIST = (BACKEND_DIR.parent / "web" / "dist").resolve()

mcp = build_mcp()
mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp", transport_security=_security())


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    a = await anyio.to_thread.run_sync(S.get_app)  # open DB, seed reference data
    if a.settings.grounding == "lettucedetect":  # load the grounding model in the background (~25 s on CPU)
        import threading
        threading.Thread(target=a.grounding_checker, name="lettuce-warmup", daemon=True).start()
    async with mcp.session_manager.run():  # the MCP session manager must run inside our lifespan
        yield


app = FastAPI(title="Amber site decision memory", version="0.1.0", lifespan=lifespan,
              description="Every site decision pinned to the spot it is about, with sources. MCP at /mcp.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"],
                   allow_headers=["*"])
for route in mcp_app.routes:  # serve MCP at /mcp from this same process
    app.router.routes.append(route)


@app.exception_handler(S.ServiceError)
async def service_error(_: Request, exc: S.ServiceError):
    return JSONResponse({"error": str(exc), "needs_human": True, **exc.details}, status_code=exc.status)


async def _t(fn, *args, **kwargs):
    return await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))


@app.get("/api/health")
async def health() -> dict[str, Any]:
    a = await _t(S.get_app)
    return {"ok": True, "llm_mode": a.settings.llm_mode, "llm_available": a.llm.available,
            "models": a.llm.models, "project": a.settings.default_project, "public_url": a.settings.public_url or None,
            "apk_available": a.settings.apk_path.is_file()}


@app.get("/api/projects")
async def projects() -> list[dict[str, Any]]:
    a = await _t(S.get_app)
    from .db import rows
    return rows(a.conn, "SELECT id, name, synthetic FROM projects ORDER BY id")


@app.get("/api/projects/{project_id}/map")
async def project_map(project_id: str):
    return await _t(S.map_state, project_id)


@app.post("/api/projects/{project_id}/captures")
async def create_capture(project_id: str, kind: str = Form(...), client_capture_id: str | None = Form(None),
                         text: str | None = Form(None), device_id: str | None = Form(None), captured_at: str | None = Form(None),
                         marker_id: str | None = Form(None), zone_code: str | None = Form(None), x: float | None = Form(None),
                         y: float | None = Form(None), title: str | None = Form(None), file: UploadFile | None = File(None),
                         uploaded_via: str | None = Form(None), quality_override: str | None = Form(None)):
    """uploaded_via=app marks the Eyes of Amber phone app; anything else is recorded as api. A photo that fails the
    quality gate is refused with 422 and {"retake": true, "problems": [...]}; quality_override=1 sends it anyway."""
    media = None
    if file is not None and file.filename:
        media = await file.read(MAX_UPLOAD + 1)
        if len(media) > MAX_UPLOAD:
            raise HTTPException(413, "File is larger than 25 MB")
    return await _t(S.ingest_capture, project_id=project_id, kind=kind, client_capture_id=client_capture_id or None,
                    text=text, media=media, filename=file.filename if file else None,
                    mime=file.content_type if file else None, device_id=device_id, captured_at=S.parse_time(captured_at),
                    marker_id=marker_id or None, zone_code=zone_code or None, x=x, y=y, title=title,
                    uploaded_via="app" if uploaded_via == "app" else "api",
                    check_quality=True, quality_override=(quality_override or "").strip().lower() in {"1", "true", "yes"})


@app.get("/api/projects/{project_id}/notices")
async def notices(project_id: str, device_id: str | None = None, zone: str | None = None, after: int = 0, limit: int = 50):
    """With device_id: what that phone should be told (the Eyes of Amber app polls this). Without: every notice, for
    the dashboard."""
    if device_id:
        return await _t(S.phone_notices, project_id, device_id, zone or None, after, limit)
    return await _t(S.project_notices, project_id, limit)


class PhoneMessage(BaseModel):
    role: str
    body: str
    zone: str | None = None
    title: str | None = None
    urgent: bool = False


@app.post("/api/projects/{project_id}/notices")
async def message_phones(project_id: str, body: PhoneMessage):
    return await _t(S.message_phones, project_id, body.role, body.body, body.zone or None, body.title, body.urgent)


class Seen(BaseModel):
    device_id: str


@app.post("/api/notices/{notice_id}/seen")
async def notice_seen(notice_id: str, body: Seen):
    return await _t(S.notice_seen, notice_id, body.device_id)


@app.post("/api/projects/{project_id}/camera-events")
async def create_camera_event(project_id: str, request: Request):
    app = await _t(S.get_app)
    token = app.settings.camera_token
    if not token:
        raise HTTPException(503, "Camera intake is disabled")
    supplied = request.headers.get("authorization", "").encode("utf-8")
    if not secrets.compare_digest(supplied, f"Bearer {token}".encode("utf-8")):
        raise HTTPException(401, "Camera worker authentication required")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            raise HTTPException(413, "Camera event is larger than 4 KB")
        body.extend(chunk)
    try:
        event = CameraEvent.model_validate_json(body)
    except ValueError:
        raise HTTPException(422, "Invalid camera event") from None
    return await _t(S.ingest_camera_event, project_id, event)


def _camera_auth(app, request: Request) -> None:
    token = app.settings.camera_token
    if not token:
        raise HTTPException(503, "Camera intake is disabled")
    supplied = request.headers.get("authorization", "").encode("utf-8")
    if not secrets.compare_digest(supplied, f"Bearer {token}".encode("utf-8")):
        raise HTTPException(401, "Camera worker authentication required")


@app.post("/api/projects/{project_id}/scene-frames")
async def create_scene_frame(project_id: str, request: Request, camera_id: str = Form(...), file: UploadFile = File(...),
                             observed_at: str | None = Form(None), reason: str | None = Form(None),
                             stream_t: float | None = Form(None), change: float | None = Form(None),
                             sharpness: float | None = Form(None), client_capture_id: str | None = Form(None)):
    """One CCTV keyframe from the site watch worker (bearer AMBER_CAMERA_TOKEN). The worker sends a frame only when
    the view changed and settled, or on a slow heartbeat; the backend reads it and checks it against the records."""
    app = await _t(S.get_app)
    _camera_auth(app, request)
    data = await file.read(S.MAX_KEYFRAME_BYTES + 1)
    if len(data) > S.MAX_KEYFRAME_BYTES:
        raise HTTPException(413, "Keyframe is larger than 8 MB")
    return await _t(S.ingest_scene_frame, project_id, camera_id, data, S.parse_time(observed_at), None,
                    {"reason": reason, "stream_t": stream_t, "change": change, "sharpness": sharpness},
                    client_capture_id or None, "camera")


@app.get("/api/projects/{project_id}/site-activity")
async def get_site_activity(project_id: str, zone: str | None = None, camera_id: str | None = None,
                            since: str | None = None, limit: int = 20):
    return await _t(S.site_activity, project_id, zone, camera_id, since, limit)


@app.get("/api/projects/{project_id}/captures")
async def list_captures(project_id: str, limit: int = 30):
    return await _t(S.list_captures, project_id, limit)


@app.get("/api/captures/{capture_id}")
async def get_capture(capture_id: str):
    return await _t(S.capture_result, capture_id)


@app.api_route("/api/captures/{capture_id}/media", methods=["GET", "HEAD"])  # HEAD: the dashboard asks before playing
async def get_capture_media(capture_id: str):
    a = await _t(S.get_app)
    from .db import one
    cap = one(a.conn, "SELECT media_path, mime FROM captures WHERE id = ?", (capture_id,))
    if not cap or not cap["media_path"] or not Path(cap["media_path"]).is_file():
        raise HTTPException(404, "No media for this capture")
    return FileResponse(cap["media_path"], media_type=cap["mime"] or None)


@app.get("/api/projects/{project_id}/why")
async def why(project_id: str, element: str | None = None, x: float | None = None, y: float | None = None,
              zone: str | None = None, marker: str | None = None, question: str | None = None):
    return await _t(S.ask_why, project_id, element, x, y, zone, marker, question)


@app.get("/api/projects/{project_id}/spot")
async def spot(project_id: str, x: float | None = None, y: float | None = None, zone: str | None = None,
               marker: str | None = None, element: str | None = None, marker_id: str | None = None):
    # marker_id is the MCP tool's name for the same thing; both work so a REST caller copying MCP args isn't refused
    return await _t(S.check_spot, project_id, x, y, zone or None, marker or marker_id or None, element or None)


@app.get("/api/projects/{project_id}/flags")
async def flags(project_id: str, zone: str | None = None, severity: str | None = None):
    return await _t(S.list_open_flags, project_id, zone, severity)


@app.get("/api/projects/{project_id}/history")
async def history(project_id: str, element: str | None = None, zone: str | None = None):
    return await _t(S.spot_history, project_id, element, zone)


@app.get("/api/projects/{project_id}/actions")
async def actions(project_id: str, status: str | None = "draft"):
    return await _t(S.list_actions, project_id, status or None)


@app.get("/api/projects/{project_id}/decisions")
async def decisions(project_id: str):
    return await _t(S.list_decisions, project_id)


class Decide(BaseModel):
    role: str
    note: str | None = None


@app.post("/api/actions/{action_id}/approve")
async def approve(action_id: str, body: Decide):
    return await _t(S.decide_action, action_id, "approve", body.role, body.note)


@app.post("/api/actions/{action_id}/reject")
async def reject(action_id: str, body: Decide):
    return await _t(S.decide_action, action_id, "reject", body.role, body.note)


@app.get("/api/projects/{project_id}/raises")
async def raises(project_id: str, status: str | None = None, to_role: str | None = None, since: str | None = None,
                 kind: str | None = None, limit: int = 100):
    return await _t(S.list_raises, project_id, status or None, to_role or None, since or None, kind or None, limit)


@app.get("/api/raises/{raise_id}")
async def get_raise(raise_id: str):
    return await _t(S.get_raise, raise_id)


class Ack(BaseModel):
    picked_up_by: str
    external_ref: str | None = None


class CloseRaise(BaseModel):
    outcome: str
    by: str
    note: str | None = None


class RaiseFlag(BaseModel):
    to_role: str
    role: str
    note: str | None = None
    cc_roles: list[str] | None = None


@app.post("/api/raises/{raise_id}/ack")
async def ack_raise(raise_id: str, body: Ack):
    return await _t(S.acknowledge_raise, raise_id, body.picked_up_by, body.external_ref)


@app.post("/api/raises/{raise_id}/close")
async def close_raise(raise_id: str, body: CloseRaise):
    return await _t(S.close_raise, raise_id, body.outcome, body.by, body.note)


@app.post("/api/flags/{flag_id}/raise")
async def raise_flag(flag_id: str, body: RaiseFlag):
    return await _t(S.raise_flag, flag_id, body.to_role, body.role, body.note, body.cc_roles)


@app.get("/api/projects/{project_id}/inventory")
async def inventory(project_id: str, item: str | None = None, tag: str | None = None, po: str | None = None,
                    qty: float | None = None, unit: str | None = None):
    return await _t(S.inventory, project_id, item or None, tag or None, po or None, qty, unit or None)


@app.get("/api/projects/{project_id}/impact")
async def impact(project_id: str, element: str, zone: str):
    return await _t(S.change_impact, project_id, element, zone)


@app.get("/api/runs/{run_id}")
async def run(run_id: str):
    return await _t(S.run_info, run_id)


@app.get("/api/projects/{project_id}/cost")
async def cost(project_id: str):
    return await _t(S.cost_summary, project_id)


@app.get("/api/projects/{project_id}/search")
async def search(project_id: str, q: str, limit: int = 5):
    return await _t(S.search, project_id, q, limit)


@app.get("/api/projects/{project_id}/spec")
async def spec(project_id: str, q: str | None = None, clause: str | None = None, element: str | None = None,
               answer: bool = False, limit: int = 5):
    return await _t(S.lookup_spec, project_id, q, clause, element, answer, limit)


# ------------------------------------------------------------------ what is behind the wall + room brief (door QR)

class DrillSpot(BaseModel):
    x: float
    y: float
    z: float | None = None


class UnitMove(BaseModel):
    element: str
    moved_by_role: str
    zone: str | None = None
    marker_id: str | None = None
    moved_at: str | None = None
    photo_capture_id: str | None = None
    note: str | None = None
    client_move_id: str | None = None


class WallContents(BaseModel):
    zone: str | None = None
    marker_id: str | None = None
    services: list[dict[str, Any]] = []
    recorded_by_role: str
    closed_on: str | None = None
    method: str | None = None
    note: str | None = None
    photo_capture_id: str | None = None
    client_record_id: str | None = None


@app.get("/api/projects/{project_id}/hidden-services")
async def hidden_services(project_id: str, zone: str | None = None, marker: str | None = None):
    return await _t(S.hidden_services, project_id, zone, marker)


@app.get("/api/projects/{project_id}/drill-check")
async def drill_check(project_id: str, x: float, y: float, z: float | None = None):
    """Read-only: is it safe to drill at this spot? Saves nothing."""
    return await _t(S.drill_check, project_id, x, y, z)


@app.post("/api/projects/{project_id}/drill-checks")
async def drill_check_flag(project_id: str, body: DrillSpot):
    """The same check, and a risky result is recorded as a DRILL_STRIKE_RISK flag raised to the site team."""
    return await _t(S.drill_check, project_id, body.x, body.y, body.z, True)


@app.post("/api/projects/{project_id}/wall-records")
async def wall_records(project_id: str, body: WallContents):
    return await _t(S.record_wall_contents, project_id, body.zone, body.marker_id, body.services, body.recorded_by_role,
                    body.closed_on, body.method, body.note, body.photo_capture_id, body.client_record_id)


@app.post("/api/projects/{project_id}/unit-moves")
async def unit_moves(project_id: str, body: UnitMove):
    """A delivered unit was taken to another room; where_is follows it from the newest record."""
    return await _t(S.record_unit_move, project_id, body.element, body.zone, body.marker_id, body.moved_by_role,
                    body.moved_at, body.photo_capture_id, body.note, body.client_move_id, "api")


@app.get("/api/projects/{project_id}/rooms/{room}/brief")
async def room_brief(project_id: str, room: str, limit: int = 5):
    return await _t(S.room_brief, project_id, None, room, limit)


# ------------------------------------------------------------------ install checks ("Seen installed ✓") and RFIs

@app.post("/api/projects/{project_id}/install-checks")
async def create_install_check(project_id: str, files: list[UploadFile] = File(...), zone_code: str | None = Form(None),
                               marker_id: str | None = Form(None), element: str | None = Form(None),
                               x: float | None = Form(None), y: float | None = Form(None),
                               reported_by_role: str | None = Form(None), device_id: str | None = Form(None),
                               captured_at: str | None = Form(None), client_check_id: str | None = Form(None),
                               note: str | None = Form(None)):
    """A worker finished a job: 1-3 photos (field `files`, repeated) or one short pan video, and the room."""
    photos = []
    for f in files:
        if not f.filename:
            continue
        data = await f.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "File is larger than 25 MB")
        photos.append((data, f.filename, f.content_type))
    return await _t(S.log_install_check, project_id, zone_code or None, marker_id or None, photos, element or None, x, y,
                    reported_by_role or None, device_id or None, S.parse_time(captured_at), client_check_id or None,
                    note or None, "api")


@app.get("/api/projects/{project_id}/installs")
async def installs(project_id: str, zone: str | None = None, marker: str | None = None, element: str | None = None):
    """Read-only: what's been seen installed per planned item, and ghost markers where units were seen instead."""
    return await _t(S.install_status, project_id, zone or None, marker or None, element or None)


@app.get("/api/install-checks/{check_id}")
async def install_check(check_id: str):
    return await _t(S.get_install_check, check_id)


class RfiIn(BaseModel):
    question: str
    raised_by_role: str
    element: str | None = None
    zone: str | None = None
    marker_id: str | None = None
    needed_by: str | None = None
    ask_person: bool = False
    client_rfi_id: str | None = None


class RfiAnswer(BaseModel):
    answer: str
    role: str
    note: str | None = None


class RfiEscalate(BaseModel):
    role: str
    note: str | None = None


@app.post("/api/projects/{project_id}/rfis")
async def create_rfi(project_id: str, body: RfiIn):
    return await _t(S.raise_rfi, project_id, body.question, body.raised_by_role, body.element, body.zone, body.marker_id,
                    body.needed_by, body.ask_person, body.client_rfi_id)


@app.get("/api/projects/{project_id}/rfis")
async def rfis(project_id: str, status: str | None = None, since: str | None = None, limit: int = 100):
    return await _t(S.list_rfis, project_id, status or None, since or None, limit)


@app.get("/api/rfis/{rfi_id}")
async def get_rfi(rfi_id: str):
    return await _t(S.get_rfi, rfi_id)


@app.post("/api/rfis/{rfi_id}/answer")
async def answer_rfi(rfi_id: str, body: RfiAnswer):
    """A person answers (portal only; there is no answer tool over MCP, like approvals)."""
    return await _t(S.answer_rfi, rfi_id, body.answer, body.role, body.note)


@app.post("/api/rfis/{rfi_id}/escalate")
async def escalate_rfi(rfi_id: str, body: RfiEscalate):
    return await _t(S.escalate_rfi, rfi_id, body.role, body.note)


# ---------------------------------------------------------------- Test Data Centre, Blender, Ask Amber


class RevisionDecision(BaseModel):
    role: str
    note: str | None = None


class ChatMessage(BaseModel):
    project: str = "alpha-l3"
    message: str
    history: list[dict[str, str]] = []
    mode: str | None = None  # auto | openai | ollama | records
    model: str | None = None
    api_key: str | None = None  # an OpenAI key typed in the chat panel; used for this call only, never stored


@app.get("/api/centre")
async def centre_overview():
    from . import centre
    a = await _t(S.get_app)
    return await _t(centre.overview, a.conn)


@app.post("/api/centre/revisions/{revision_id}/{decision}")
async def centre_decide(revision_id: str, decision: str, body: RevisionDecision):
    """A person approves or rejects a drawing revision (the chat cannot; there is no MCP tool for it either)."""
    from . import centre
    a = await _t(S.get_app)
    try:
        return await _t(centre.decide_revision, a.conn, a.lock, revision_id, {"approve": "approved", "reject": "rejected"}.get(decision, decision), body.role, body.note)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


class BlenderOpen(BaseModel):
    project: str
    theme: str = "light"
    map: dict[str, Any] | None = None  # the Ideal map exactly as the page shows it (version included)


@app.post("/api/centre/blender/open")
async def blender_open(request: Request, body: BlenderOpen):
    """Open this project's site map in Blender on this computer, as a copy of the 3D view. Only from this computer:
    a phone can't start programs here."""
    from . import blender
    if request.client is None or request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "Blender can only be opened from the computer running the server.")
    ideal = body.map
    if ideal is None:  # the dashboard sends only the project: take the map the 3D view would show now
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                r = await client.get(f"{SITEMAP_URL}/api/projects/{body.project}/ideal")
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"The site map isn't running ({exc.__class__.__name__}).") from exc
        if r.status_code != 200:
            raise HTTPException(404, f"No site map for project {body.project}.")
        ideal = r.json()
    if ideal.get("project_id") != body.project:
        raise HTTPException(422, "The map sent is for another project.")
    services = []  # the pipes and conduits the 3D view draws (recorded in Site Memory); none is fine
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(f"{SITEMAP_URL}/api/projects/{body.project}/hidden-services")
        if r.status_code == 200:
            services = [s for s in r.json().get("services", []) if len(s.get("path") or []) >= 2]
    except httpx.HTTPError:
        pass
    a = await _t(S.get_app)
    out = await _t(blender.open_project, a.settings.var_dir, {
        "project": body.project, "theme": "dark" if body.theme == "dark" else "light", "map": ideal, "services": services,
        "server": f"http://127.0.0.1:{request.url.port or 80}", "focus_seq": _FOCUS["seq"]})
    if not out["ok"]:
        raise HTTPException(409, out["error"])
    return out


_FOCUS: dict[str, Any] = {"seq": 0, "project": None, "tag": None}


class BlenderFocus(BaseModel):
    project: str | None = None
    tag: str


@app.post("/api/centre/blender/focus")
async def blender_focus_set(body: BlenderFocus):
    """The dashboard says which unit is open; Blender (polling the GET) selects and frames it."""
    _FOCUS.update(seq=_FOCUS["seq"] + 1, project=body.project, tag=body.tag)
    return _FOCUS


@app.get("/api/centre/blender/focus")
async def blender_focus_get():
    return _FOCUS


@app.post("/api/chat")
async def chat(body: ChatMessage):
    from . import chat as C
    a = await _t(S.get_app)
    return await _t(C.ask, a, body.project, body.message, body.history, body.mode, body.model, body.api_key)


@app.get("/api/chat/options")
async def chat_options():
    from . import chat as C
    a = await _t(S.get_app)
    return await _t(C.options, a)


def _base_url(request: Request, a) -> str:
    return a.settings.public_url or str(request.base_url).rstrip("/")


@app.get("/room/{room}", response_class=HTMLResponse, include_in_schema=False)
async def room_page(room: str, request: Request, project: str | None = None):
    """What the QR code on a room's door opens: the room brief, readable on a phone without the app."""
    from .pages import room_page as render
    a = await _t(S.get_app)
    pid = project or a.settings.default_project
    try:
        env = await _t(S.room_brief, pid, None, room)
    except S.ServiceError as exc:
        # a room this project doesn't have may be a Site Foresight room: its own door brief (not for other errors,
        # such as an unknown project)
        foresight = await _t(_foresight_room, room) if exc.status == 404 and project is None else None
        if foresight and "error" in foresight:
            from .foresight.report import error_page
            return HTMLResponse(error_page(room, foresight["error"]))
        if foresight:
            from .foresight.report import door_page
            return HTMLResponse(door_page(foresight, foresight.get("forecast_made_at")))
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                            f"<body style='font:16px system-ui;padding:20px'><h1>Room not found</h1><p>{html_escape(str(exc))}</p>", status_code=exc.status)
    z = env["result"]["zone"]["code"]
    foresight = await _t(_foresight_room, z, pid)
    card = ""
    if foresight:
        from .foresight.report import CSS, error_card, foresight_card
        card = f"<style>{CSS}</style>" + (error_card(foresight["error"]) if "error" in foresight else
                                          foresight_card(foresight, foresight.get("forecast_made_at")))
    return render(env, pid, f"/map/?project={pid}&zone={z}&view=3d", card)


def _foresight_room(room: str, project: str | None = None) -> dict[str, Any] | None:
    """Site Foresight's live view of a room (gate now, forecast from the last `site-foresight run`), or None when the
    Foresight site has no such room. With `project`, only if the Foresight site belongs to that Amber project (site.yaml
    `project`): the stand-alone demo site never adds its card to Amber's rooms, even where room numbers coincide.
    Never breaks the room brief: any failure is logged and the brief shows without it."""
    from .foresight.engine import DEFAULT_SITE, NoSuchRoom, live_room, site_project
    from .foresight.site import load_site
    if project is not None and site_project(DEFAULT_SITE) != project:
        return None
    try:
        return live_room(DEFAULT_SITE, room)
    except NoSuchRoom:
        return None
    except Exception as exc:  # noqa: BLE001 - the door brief must render even if the Foresight side is broken
        log.exception("site foresight unavailable for room %s", room)
        try:  # only say so on rooms the Foresight site has (or when its data can't be read at all)
            if room not in load_site(DEFAULT_SITE).rooms():
                return None
        except Exception:  # noqa: BLE001
            pass
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


@app.get("/api/foresight/rooms/{room}")
async def foresight_room(room: str):
    """Site Foresight for one room: the gate (HOLD / UNVERIFIED / CLEAR) recomputed now, coverage, and the options and
    decide-by date from the last `site-foresight run`."""
    rep = await _t(_foresight_room, room)
    if rep is None:
        raise HTTPException(404, f"no room {room!r} in the Site Foresight site")
    if "error" in rep:
        raise HTTPException(500, f"Site Foresight could not read its site data: {rep['error']}. Treat the room as "
                                 "UNVERIFIED — scan before covering.")
    return rep


@app.get("/foresight/room/{room}", response_class=HTMLResponse, include_in_schema=False)
async def foresight_door(room: str):
    """The Site Foresight door brief for a room, on its own."""
    from .foresight.report import door_page, error_page
    rep = await _t(_foresight_room, room)
    if rep is None:
        raise HTTPException(404, f"no room {room!r} in the Site Foresight site")
    if "error" in rep:
        return HTMLResponse(error_page(room, rep["error"]))
    return HTMLResponse(door_page(rep, rep.get("forecast_made_at")))


@app.get("/rooms/qr", response_class=HTMLResponse, include_in_schema=False)
async def rooms_qr(request: Request, project: str | None = None):
    """A printable sheet: one door sign with a QR code per room that has a marker."""
    from .db import one, rows
    from .pages import qr_sheet
    a = await _t(S.get_app)
    pid = project or a.settings.default_project
    proj = one(a.conn, "SELECT id, name FROM projects WHERE id = ?", (pid,))
    if not proj:
        raise HTTPException(404, f"Unknown project '{pid}'")
    zones = rows(a.conn, "SELECT code, name, marker_id FROM zones WHERE project_id = ?", (pid,))
    return qr_sheet(proj, zones, _base_url(request, a))


UPLOAD_FORM = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eyes of Amber</title><link rel=icon href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='7' fill='%23c2571a'/><path d='M16 6c-4.4 0-8 3.4-8 7.7C8 19.5 16 26 16 26s8-6.5 8-12.3C24 9.4 20.4 6 16 6zm0 10.6a2.9 2.9 0 110-5.8 2.9 2.9 0 010 5.8z' fill='white'/></svg>"><style>
:root{--bg:#f6f5f2;--fg:#1c1b19;--muted:#6b6862;--card:#fff;--line:#dedbd4;--accent:#b4531f}
@media (prefers-color-scheme:dark){:root{--bg:#161513;--fg:#ecebe7;--muted:#a19d95;--card:#201f1c;--line:#34322e;--accent:#e08a50}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.45 system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:20px 16px}h1{font-size:1.3rem;margin:0 0 4px}p{color:var(--muted);margin:0 0 16px}
fieldset{border:1px solid var(--line);border-radius:10px;background:var(--card);margin:0 0 14px;padding:12px 14px}
legend{font-weight:600;padding:0 6px}label{display:block;margin:8px 0 4px;font-size:.92rem}
input,select,textarea{width:100%;box-sizing:border-box;padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
button{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:12px 18px;font:inherit;font-weight:600;width:100%}
pre{white-space:pre-wrap;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px;font-size:.82rem;max-height:50vh;overflow:auto}
</style></head><body><main><h1>Eyes of Amber</h1><p>Send a photo, a voice memo or a note to the site manager.
<span id="apk" hidden>Android: <a href="/app.apk">get the Eyes of Amber app</a>, then scan the site manager's QR code in it.</span></p>
<form id="f"><fieldset><legend>What</legend>
<label>Photo (nameplate, delivery note)</label><input type="file" name="photo" accept="image/*" capture="environment">
<label>Voice memo</label><input type="file" name="audio" accept="audio/*">
<label>Or type it</label><textarea name="text" rows="3" placeholder="e.g. We moved DB-3C to the spine corridor because..."></textarea></fieldset>
<fieldset><legend>Where you are</legend><label>Room</label><select name="zone_code" id="zone"><option value="">(pick a room)</option></select>
<label>QR marker (optional)</label><input name="marker_id" placeholder="QR-L3-304"></fieldset>
<button>Send</button></form><pre id="out" hidden></pre></main><script>
const P=new URLSearchParams(location.search).get('project')||'alpha-l3';
fetch('/api/health').then(r=>r.json()).then(h=>{if(h.apk_available)document.getElementById('apk').hidden=false}).catch(()=>{});
fetch('/api/projects/'+P+'/map').then(r=>r.json()).then(m=>{const s=document.getElementById('zone');
m.result.zones.sort((a,b)=>a.code.localeCompare(b.code)).forEach(z=>{const o=document.createElement('option');o.value=z.code;o.textContent=z.code+' '+z.name;s.appendChild(o)});
const zq=new URLSearchParams(location.search).get('zone');if(zq)s.value=zq});
document.getElementById('f').onsubmit=async e=>{e.preventDefault();const f=e.target,fd=new FormData(),out=document.getElementById('out');
const photo=f.photo.files[0],audio=f.audio.files[0];
if(photo){fd.append('kind','photo');fd.append('file',photo)}else if(audio){fd.append('kind','audio');fd.append('file',audio)}
else if(f.text.value.trim()){fd.append('kind','text');fd.append('text',f.text.value)}else{alert('Add a photo, a voice memo or text');return}
fd.append('client_capture_id','web-'+crypto.randomUUID());fd.append('device_id','WEB-FORM');
if(f.zone_code.value)fd.append('zone_code',f.zone_code.value);if(f.marker_id.value)fd.append('marker_id',f.marker_id.value);
out.hidden=false;out.textContent='Processing…';
const r=await fetch('/api/projects/'+P+'/captures',{method:'POST',body:fd});const j=await r.json();
if(r.status===422&&j.retake){f.photo.value='';out.style.color='#c0392b';out.textContent=j.error+' Choose or take the photo again.';return}
out.style.color='';out.textContent=JSON.stringify(j.result?{decisions:j.result.decisions.map(d=>[d.id,d.summary,d.status,d.confidence]),
observations:j.result.observations.map(o=>[o.id,o.summary,o.confidence]),flags:j.result.flags.map(x=>[x.code,x.message]),
actions:j.result.actions.map(a=>a.title),needs_human:j.needs_human,cost_usd:j.cost_usd}:j,null,2)}</script></body></html>"""


@app.get("/upload", response_class=HTMLResponse)
async def upload_form() -> str:
    return UPLOAD_FORM


@app.get("/app.apk", include_in_schema=False)
async def app_apk():
    a = await _t(S.get_app)
    if not a.settings.apk_path.is_file():
        raise HTTPException(404, "The Eyes of Amber app hasn't been built on this server yet (see mobile/README.md)")
    return FileResponse(a.settings.apk_path, media_type="application/vnd.android.package-archive",
                        filename="eyes-of-amber.apk")


# The Ideal site map (`uv run sitemap`, port 8001) is served through this app at /map/, so one tunnel
# (cloudflared --url localhost:8000) carries both. Override the target with SITEMAP_URL.
SITEMAP_URL = os.environ.get("SITEMAP_URL", f"http://127.0.0.1:{os.environ.get('SITEMAP_PORT', '8001')}").rstrip("/")
_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
        "proxy-authenticate", "host", "content-length", "content-encoding"}


@app.get("/map", include_in_schema=False)
async def map_root(request: Request):
    return RedirectResponse(f"/map/{'?' + request.url.query if request.url.query else ''}", status_code=307)


@app.api_route("/map/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"], include_in_schema=False)
async def map_proxy(path: str, request: Request):
    url = f"{SITEMAP_URL}/{path}" + (f"?{request.url.query}" if request.url.query else "")
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
    client = httpx.AsyncClient(timeout=120)
    try:
        r = await client.send(client.build_request(request.method, url, headers=headers, content=await request.body()), stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        return HTMLResponse(f"<!doctype html><meta charset=utf-8><body style='font:16px system-ui;padding:24px'>"
                            f"<h1>Ideal map is not running</h1><p>Couldn't reach the site map at <code>{SITEMAP_URL}</code> "
                            f"({exc.__class__.__name__}). Start it with <code>uv run sitemap</code> at the repo root.</p>",
                            status_code=502)
    out = {k: v for k, v in r.headers.items() if k.lower() not in _HOP}
    if loc := out.get("location"):
        if loc.startswith(SITEMAP_URL):
            loc = loc[len(SITEMAP_URL):] or "/"
        if loc.startswith("/") and not loc.startswith("/map/"):
            out["location"] = "/map" + loc
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        # the map's automatic build streams one event per step: pass each on as it comes, so the page shows the
        # map growing instead of everything at the end
        async def events():
            try:
                async for chunk in r.aiter_raw():
                    yield chunk
            finally:
                await r.aclose()
                await client.aclose()

        return StreamingResponse(events(), status_code=r.status_code, headers=out)
    try:
        content = await r.aread()
    finally:
        await r.aclose()
        await client.aclose()
    return Response(content=content, status_code=r.status_code, headers=out)


if WEB_DIST.is_dir() and (WEB_DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        target = (WEB_DIST / path).resolve()
        if path and target.is_file() and target.is_relative_to(WEB_DIST):
            return FileResponse(target)
        return FileResponse(WEB_DIST / "index.html")
else:
    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def root() -> str:
        return ("<!doctype html><meta charset=utf-8><title>Amber site memory</title><body style='font:16px system-ui;"
                "padding:24px'><h1>Amber site decision memory</h1><p>The dashboard isn't built yet "
                "(<code>cd web && npm install && npm run build</code>).</p><ul><li><a href=/upload>Capture upload form</a></li>"
                "<li><a href=/docs>API docs</a></li><li>MCP endpoint: <code>/mcp</code></li></ul>")
