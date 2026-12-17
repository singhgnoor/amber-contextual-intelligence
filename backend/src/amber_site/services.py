"""The one service layer. FastAPI routes and MCP tools are thin wrappers over these functions.

Every public function returns the same envelope:
  {result, confidence, confidence_breakdown, needs_human, needs_human_reason, sources[], run_id,
   cost_usd, latency_ms, models[]}
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .camera_events import CameraEvent
from .checks import MISMATCH_CODES
from .config import Settings, get_settings
from .db import connect, dumps, init_schema, next_id, now_iso, one, project_now, project_today, rows, tx
from .llm import LLMUnavailable, build_llm, current_node, current_run
from .media_meta import UnsupportedMedia, strip_metadata
from .normalize import norm_code
from .pipeline import CAPTURE_FLAGS, Ctx, Pipeline
from . import notices as N
from . import photo_quality as PQ
from . import raises as R
from .record_checks import PLAN_FLAGS, delivery_status, sync_record_flags
from .resolve import (capture_location, element_position, get_element, nearest_elements, resolve_element, resolve_zone,
                      zone_at, zone_point)
from .schemas import WHY_SYSTEM
from .seed import seed_all, seed_captures

log = logging.getLogger("amber_site.services")
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
OP_SYMBOL = {"gte": "≥", "lte": "≤", "eq": "=", "in": "in"}


class ServiceError(ValueError):
    def __init__(self, message: str, status: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.details = details or {}


class App:
    """Process-wide state: settings, the database, the LLM client and the pipeline."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.settings.var_dir.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        init_schema(self.conn)
        self.lock = threading.RLock()
        self.llm = build_llm(self.settings, sink=self._log_call)
        self.pipeline = Pipeline(self._ctx, self.settings.checkpoint_db)
        seed_all(self.conn, self.settings.projects_dir)
        with tx(self.conn):  # the clock moves on between runs, so lateness is recomputed at every start
            for (pid,) in self.conn.execute("SELECT id FROM projects").fetchall():
                sync_record_flags(self.conn, pid)

    @property
    def conn(self) -> sqlite3.Connection:
        """This thread's connection. API and MCP calls run in a pool of worker threads; one shared connection let two
        reads use the same cursor at once (500s, and 'not found' for rows that exist). WAL lets each thread read on
        its own connection; writes still queue on `lock` and BEGIN IMMEDIATE."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._local.conn = connect(self.settings.app_db)
        return conn

    def _log_call(self, row: dict[str, Any]) -> None:
        conn = connect(self.settings.app_db)
        try:
            with tx(conn):
                conn.execute("INSERT INTO model_calls(run_id, node, provider, model, purpose, input_tokens, output_tokens, "
                             "audio_seconds, cost_usd, latency_ms, cached, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (row["run_id"], row["node"], row["provider"], row["model"], row["purpose"], row["input_tokens"],
                              row["output_tokens"], row["audio_seconds"], row["cost_usd"], row["latency_ms"],
                              int(row["cached"]), now_iso()))
        finally:
            conn.close()

    def _ctx(self) -> Ctx:
        return Ctx(connect(self.settings.app_db), self.llm, self.settings)

    # grounding check for model-written answers (LettuceDetect loads once per process, ~25 s on CPU)
    detector: Any = None
    detector_error: str | None = None

    def grounding_checker(self):
        from .rag.grounding.checker import GroundingChecker
        from .rag.grounding.lettuce import LettuceUnavailable, get_detector
        if self.settings.grounding != "lettucedetect":
            return GroundingChecker(self.detector, None if self.detector else "turned off (AMBER_GROUNDING=off)")
        if self.detector is None and self.detector_error is None:
            try:
                self.detector = get_detector(self.settings.lettuce_model)
            except LettuceUnavailable as exc:
                self.detector_error = str(exc)
                log.warning("grounding check runs without LettuceDetect: %s", exc)
        return GroundingChecker(self.detector, self.detector_error)


_APP: App | None = None
_APP_LOCK = threading.Lock()


def get_app() -> App:
    global _APP
    with _APP_LOCK:
        if _APP is None:
            _APP = App()
        return _APP


def set_app(app: App | None) -> None:
    global _APP
    _APP = app


# ------------------------------------------------------------------ envelope

def _run_cost(conn, run_ids: list[str]) -> tuple[float, list[str]]:
    """What these runs spent: live calls only. A replayed call (cached) logs what its recorded live call cost, but
    nothing was spent now, so it isn't counted here (run_info and the cost summary show it, labelled as recorded)."""
    if not run_ids:
        return 0.0, []
    marks = ",".join("?" * len(run_ids))
    r = one(conn, f"SELECT COALESCE(SUM(cost_usd), 0) AS c FROM model_calls WHERE cached = 0 AND run_id IN ({marks})", run_ids)
    models = [x["model"] for x in rows(conn, f"SELECT DISTINCT model FROM model_calls WHERE run_id IN ({marks})", run_ids)]
    return round(r["c"], 6), models


def envelope(app: App, result: Any, *, confidence: float, needs_human: bool, reason: str | None,
             sources: list[dict[str, Any]], t0: float, run_ids: list[str] | None = None,
             breakdown: dict[str, Any] | None = None) -> dict[str, Any]:
    cost, models = _run_cost(app.conn, [r for r in (run_ids or []) if r])
    seen, srcs = set(), []
    for s in sources:
        if not s:
            continue
        k = (s.get("source_type"), s.get("ref_id"), s.get("quote"))
        if k not in seen:
            seen.add(k)
            srcs.append(s)
    return {"result": result, "confidence": round(confidence, 3), "confidence_breakdown": breakdown,
            "needs_human": needs_human, "needs_human_reason": reason, "sources": srcs,
            "run_id": (run_ids or [None])[0] if run_ids else None, "cost_usd": cost,
            "latency_ms": int((time.perf_counter() - t0) * 1000), "models": models}


def _project(app: App, project_id: str | None) -> str:
    pid = project_id or app.settings.default_project
    if not one(app.conn, "SELECT id FROM projects WHERE id = ?", (pid,)):
        raise ServiceError(f"Unknown project '{pid}'", 404)
    return pid


# ------------------------------------------------------------------ captures

EXT_BY_KIND = {"audio": ".m4a", "photo": ".jpg"}


# Times that come from a script or a sensor (seeded walks and photos, eval cases, the camera) are kept as given.
SCRIPTED_INPUT = {"seed", "eval", "camera"}


def _when(app: App, pid: str, captured_at: str | None, uploaded_via: str,
          meta: dict[str, Any] | None) -> tuple[str, dict[str, Any] | None]:
    """When a capture happened, on the project's clock (panel review B10). With `demo_today` set, anything sent live
    (phone app, upload form, API, MCP) takes the project's time, so it lands after the scripted story instead of before
    it; the device's own clock is kept in meta.device_captured_at. Scripted input keeps its time. No clock: as sent."""
    if uploaded_via in SCRIPTED_INPUT or not project_today(app.conn, pid):
        return captured_at or now_iso(), meta
    return project_now(app.conn, pid), ({**(meta or {}), "device_captured_at": captured_at} if captured_at else meta)


def ingest_capture(*, project_id: str | None, kind: str, client_capture_id: str | None = None, text: str | None = None,
                   media: bytes | None = None, filename: str | None = None, mime: str | None = None,
                   device_id: str | None = None, captured_at: str | None = None, marker_id: str | None = None,
                   zone_code: str | None = None, x: float | None = None, y: float | None = None,
                   title: str | None = None, meta: dict[str, Any] | None = None, uploaded_via: str = "api",
                   process: bool = True, check_quality: bool = False, quality_override: bool = False) -> dict[str, Any]:
    """Store a capture (idempotent on client_capture_id) and run the pipeline on it. With `check_quality` (the upload
    route people use: the app and the web form) a photo must pass the photo quality gate first, or it is refused
    with a 422 that says how to retake it (photo_quality.py). `quality_override` sends it anyway, marked, after the
    phone has refused it twice. Scripted inputs (seed walks, eval cases) aren't gated: one is blurred on purpose, to
    test the ILLEGIBLE path behind the gate."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    if kind not in {"audio", "photo", "text"} and not (kind == "camera" and uploaded_via == "camera") \
            and not (kind == "scene" and uploaded_via in {"camera", "seed", "eval"}):
        raise ServiceError("kind must be audio, photo or text")
    if kind == "text" and not (text and text.strip()) and not (meta or {}).get("segments"):
        raise ServiceError("text capture needs text")
    if kind in {"audio", "photo"} and not media:
        raise ServiceError(f"{kind} capture needs a media file")
    if kind == "photo" and check_quality:
        meta = {**(meta or {}), "photo_quality": _photo_gate(media, quality_override)}
    if media and kind in {"audio", "photo"}:
        # GPS, device serials and owner names never reach the disk or a model (media_meta.py)
        try:
            media, removed = strip_metadata(media, kind, filename)
        except UnsupportedMedia as exc:
            raise ServiceError(str(exc), 415) from exc
        if removed:
            meta = {**(meta or {}), "metadata_removed": removed}
    sha =hashlib.sha256(media).hexdigest() if media else hashlib.sha256((text or dumps(meta)).encode()).hexdigest()
    client_capture_id = client_capture_id or f"auto-{sha[:16]}"
    existing = one(app.conn, "SELECT * FROM captures WHERE project_id = ? AND client_capture_id = ?", (pid, client_capture_id))
    if existing:
        if existing["status"] in {"processed", "processing"} or not process:
            return capture_result(existing["id"], duplicate=True, t0=t0)
        return _process(app, existing["id"], uploaded_via, t0, duplicate=True)

    loc = capture_location(app.conn, pid, marker_id, zone_code, x, y)
    captured_at, meta = _when(app, pid, captured_at, uploaded_via, meta)
    with app.lock, tx(app.conn):
        cid = next_id(app.conn, "CAP")
        media_path = None
        if media:
            ext = Path(filename or "").suffix.lower() or mimetypes.guess_extension(mime or "") or EXT_BY_KIND[kind]
            media_path = app.settings.media_dir / f"{cid}{ext}"
            media_path.parent.mkdir(parents=True, exist_ok=True)
            media_path.write_bytes(media)
        app.conn.execute(
            "INSERT INTO captures(id, project_id, client_capture_id, kind, title, media_path, media_sha256, mime, text, device_id, "
            "captured_at, received_at, uploaded_via, captured_zone_id, captured_x, captured_y, captured_marker, "
            "captured_loc_source, status, meta) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'received', ?)",
            (cid, pid, client_capture_id, kind, title, str(media_path) if media_path else None, sha, mime, text, device_id,
             captured_at or now_iso(), now_iso(), uploaded_via, loc["zone_id"], x, y, marker_id, loc["source"],
             dumps(meta or {})))
    if not process:
        return capture_result(cid, t0=t0)
    return _process(app, cid, uploaded_via, t0)


def _photo_gate(media: bytes, override: bool) -> dict[str, Any]:
    q = PQ.assess(media)
    codes = [p["code"] for p in q["problems"]]
    if not q["ok"] and not override:
        raise ServiceError(PQ.retake_message(q["problems"]), 422,
                           {"retake": True, "problems": q["problems"], "metrics": q["metrics"]})
    return {"ok": q["ok"], "problems": codes, "override": bool(override and codes), "metrics": q["metrics"]}


def _process(app: App, capture_id: str, trigger: str, t0: float, duplicate: bool = False) -> dict[str, Any]:
    run = app.pipeline.run(capture_id, trigger=trigger)
    kick_webhooks(app)
    return capture_result(capture_id, duplicate=duplicate, t0=t0, run=run)


def ingest_camera_event(project_id: str, event: CameraEvent) -> dict[str, Any]:
    app = get_app()
    pid = _project(app, project_id)
    if not one(app.conn, "SELECT id FROM zones WHERE project_id = ? AND code = ?", (pid, event.zone_code)):
        raise ServiceError("Camera zone does not exist in this project", 422)
    observation = event.model_dump(mode="json", exclude_none=True)
    # Serialize concurrent retries of the same ID through the existing capture path.
    with app.lock:
        return ingest_capture(project_id=pid, kind="camera", client_capture_id=f"camera:{event.camera_id}:{event.event_id}",
                              device_id=event.camera_id, title=event.camera_id, zone_code=event.zone_code,
                              captured_at=event.observed_at.isoformat(), meta={"camera": observation}, uploaded_via="camera")


# ------------------------------------------------------------------ site watch (CCTV keyframes, scene.py)

MAX_KEYFRAME_BYTES = 8_000_000


def ingest_scene_frame(project_id: str | None, camera_id: str, frame: bytes, observed_at: str | None = None,
                       zone_code: str | None = None, frame_meta: dict[str, Any] | None = None,
                       client_capture_id: str | None = None, uploaded_via: str = "camera") -> dict[str, Any]:
    """One keyframe from a fixed camera (site_watch.py picks it). Stored like a photo and read by the scene nodes:
    the model reports what is visible, code checks it against scene memory and the records. The camera must be listed
    in projects/<id>/cameras.yaml (its room comes from there). Idempotent on client_capture_id."""
    from . import scene as SC
    from .media_meta import sniff
    app = get_app()
    pid = _project(app, project_id)
    cams = SC.load_cameras(app.settings.projects_dir, pid)
    cam = cams.get(camera_id)
    if cam is None:
        raise ServiceError(f"Unknown camera {camera_id}: list it in projects/{pid}/cameras.yaml with the room it covers", 422)
    if zone_code and zone_code != cam.zone:
        raise ServiceError(f"Camera {camera_id} covers zone {cam.zone}, not {zone_code}", 422)
    if not frame or len(frame) > MAX_KEYFRAME_BYTES or sniff(frame) not in {"png", "jpeg"}:
        raise ServiceError("A keyframe must be a PNG or JPEG image under 8 MB", 422)
    meta = {"frame": {k: v for k, v in (frame_meta or {}).items() if k in {"reason", "stream_t", "change", "sharpness", "source"}}}
    ext = ".png" if sniff(frame) == "png" else ".jpg"
    captured_at = observed_at or now_iso()
    today = project_today(app.conn, pid)
    if uploaded_via == "camera" and today and not captured_at.startswith(today):
        # a live camera runs on the real clock; a sample project runs on its own calendar. Keep the camera's time of
        # day (so the gaps between keyframes, and how long something stayed, are real) on the project's date.
        meta["frame"]["device_observed_at"] = captured_at
        captured_at = f"{today}{captured_at[10:]}"
    sha = hashlib.sha256(frame).hexdigest()
    with app.lock:
        return ingest_capture(project_id=pid, kind="scene", media=frame, filename=f"{camera_id}{ext}",
                              mime="image/png" if ext == ".png" else "image/jpeg",
                              client_capture_id=client_capture_id or f"scene:{camera_id}:{sha[:16]}", device_id=camera_id,
                              title=f"{camera_id} keyframe", zone_code=cam.zone, captured_at=captured_at, meta=meta,
                              uploaded_via=uploaded_via)


def site_activity(project_id: str | None = None, zone: str | None = None, camera_id: str | None = None,
                  since: str | None = None, limit: int = 20) -> dict[str, Any]:
    """What the fixed cameras see now and what changed: per camera, the things in view (with how long and in how many
    keyframes), then the latest keyframe readings with their flags. Reads only; no model calls."""
    from . import scene as SC
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    cams = SC.load_cameras(app.settings.projects_dir, pid)
    zrow = _zone_ref(app, pid, zone, None) if zone else None
    chosen = [c for c in cams.values() if (not camera_id or c.camera_id == camera_id) and (not zrow or c.zone == zrow["code"])]
    if camera_id and not chosen:
        raise ServiceError(f"Unknown camera {camera_id}", 404)
    limit = max(1, min(int(limit), 100))
    out, sources, confs, needs = [], [], [], False
    for cam in chosen:
        z = one(app.conn, "SELECT id, code, name FROM zones WHERE project_id = ? AND code = ?", (pid, cam.zone))
        in_view = rows(app.conn, "SELECT item_key, kind, label, detail, first_seen, last_seen, sightings, last_capture_id "
                                 "FROM scene_items WHERE project_id = ? AND camera_id = ? AND status = 'present' ORDER BY first_seen",
                       (pid, cam.camera_id))
        for it in in_view:
            it["confirmed"] = it["sightings"] >= 2
        q = ("SELECT o.id, o.capture_id, o.summary, o.confidence, o.needs_human, o.needs_human_reason, o.citations, "
             "o.confidence_breakdown, c.captured_at, c.status FROM observations o JOIN captures c ON c.id = o.capture_id "
             "WHERE o.project_id = ? AND c.kind = 'scene' AND c.device_id = ?")
        params: list[Any] = [pid, cam.camera_id]
        if since:
            q += " AND c.captured_at >= ?"
            params.append(since)
        events = rows(app.conn, q + " ORDER BY c.captured_at DESC, o.id DESC LIMIT ?", [*params, limit])
        for e in events:
            e["notes"] = (e.pop("confidence_breakdown") or {}).get("notes", [])
            e["flags"] = rows(app.conn, "SELECT id, code, severity, status, message FROM flags WHERE subject_id = ? ORDER BY id",
                              (e["id"],))
            sources += e["citations"][:1]
            confs.append(e["confidence"])
            needs = needs or any(f["status"] == "open" for f in e["flags"])
        unread = rows(app.conn, "SELECT id, captured_at, error FROM captures WHERE project_id = ? AND kind = 'scene' AND device_id = ? "
                                "AND status IN ('not_read', 'failed') ORDER BY captured_at DESC LIMIT 5", (pid, cam.camera_id))
        open_flags = rows(app.conn, "SELECT f.id, f.code, f.severity, f.message, f.created_at FROM flags f JOIN observations o "
                                    "ON o.id = f.subject_id JOIN captures c ON c.id = o.capture_id WHERE f.project_id = ? "
                                    "AND f.status = 'open' AND c.kind = 'scene' AND c.device_id = ? ORDER BY f.id", (pid, cam.camera_id))
        out.append({"camera_id": cam.camera_id, "zone": {"code": cam.zone, "name": z["name"] if z else None},
                    "keep_clear": cam.keep_clear, "in_view": in_view, "open_flags": open_flags,
                    "keyframes": events, "not_read": unread,
                    "last_keyframe_at": events[0]["captured_at"] if events else None})
    nothing_read = not any(c["keyframes"] for c in out)
    return envelope(app, {"cameras": out, "watched_zones": sorted({c.zone for c in chosen})},
                    confidence=min(confs) if confs else 0.0, needs_human=needs or nothing_read,
                    reason=("open_flags" if needs else "no_keyframes_read" if nothing_read else None),
                    sources=sources, t0=t0)


def seed_demo_scenes(project_id: str | None = None, trigger: str = "seed") -> list[dict[str, Any]]:
    """Feed the scripted CCTV keyframes in projects/<id>/scenes.yaml through the scene pipeline, in time order."""
    import yaml
    app = get_app()
    pid = _project(app, project_id)
    manifest = app.settings.projects_dir / pid / "scenes.yaml"
    if not manifest.exists():
        return []
    out = []
    for sc in yaml.safe_load(manifest.read_text(encoding="utf-8")) or []:
        f = app.settings.projects_dir / pid / sc["file"]
        if not f.exists():
            continue
        r = ingest_scene_frame(pid, sc["camera_id"], f.read_bytes(), observed_at=sc["observed_at"],
                               frame_meta={"reason": sc.get("reason", "scene_change"), "stream_t": sc.get("stream_t"),
                                           "source": sc["file"]},
                               client_capture_id=sc["client_capture_id"], uploaded_via=trigger)
        res = r["result"]
        out.append({"file": sc["file"], "camera_id": sc["camera_id"], "capture_id": res["capture"]["id"],
                    "status": res["capture"]["status"], "flags": [f["code"] for f in res["flags"]]})
    return out


def capture_result(capture_id: str, *, duplicate: bool = False, t0: float | None = None,
                   run: dict[str, Any] | None = None) -> dict[str, Any]:
    app = get_app()
    t0 = t0 or time.perf_counter()
    cap = one(app.conn, "SELECT * FROM captures WHERE id = ?", (capture_id,))
    if not cap:
        raise ServiceError(f"Unknown capture {capture_id}", 404)
    decisions = rows(app.conn, "SELECT * FROM decisions WHERE capture_id = ? ORDER BY id", (capture_id,))
    observations = rows(app.conn, "SELECT * FROM observations WHERE capture_id = ? ORDER BY id", (capture_id,))
    derived_ids = [d["id"] for d in decisions] + [o["id"] for o in observations]
    flags = rows(app.conn, f"SELECT * FROM flags WHERE subject_id IN ({','.join('?' * len(derived_ids))}) "
                           "OR (subject_type = 'capture' AND subject_id = ?) ORDER BY id", [*derived_ids, capture_id]) if derived_ids else \
        rows(app.conn, "SELECT * FROM flags WHERE subject_type = 'capture' AND subject_id = ?", (capture_id,))
    actions = rows(app.conn, f"SELECT * FROM actions WHERE decision_id IN ({','.join('?' * len(derived_ids))}) "
                             f"OR flag_id IN ({','.join('?' * max(1, len(flags)))}) ORDER BY id",
                   [*derived_ids, *([f["id"] for f in flags] or ["-"])]) if derived_ids else []
    spans = rows(app.conn, "SELECT id, kind, seq, text, t_start_ms, t_end_ms, speaker_role FROM spans WHERE capture_id = ? ORDER BY kind, seq",
                 (capture_id,))
    src_ids = [f["id"] for f in flags] + [a["id"] for a in actions]
    raised = rows(app.conn, f"SELECT id, kind, source_type, source_id, to_role, status, urgency, subject FROM raises WHERE source_id IN "
                            f"({','.join('?' * len(src_ids))}) ORDER BY id", src_ids) if src_ids else []
    items = decisions + observations
    conf = min((i["confidence"] for i in items), default=0.0)
    needs = any(i["needs_human"] for i in items) or cap["status"] in {"failed", "not_read"} or not items
    reason = next((i["needs_human_reason"] for i in items if i["needs_human"]), None) or \
        {"failed": "processing_failed", "not_read": "not_read"}.get(cap["status"]) or ("no_decision_found" if not items else None)
    sources = [s for i in items for s in i["citations"]]
    cap.pop("media_path", None)
    result = {"capture": cap, "duplicate": duplicate, "decisions": decisions, "observations": observations,
              "flags": flags, "actions": actions, "raises": raised, "spans": spans, "run": run}
    return envelope(app, result, confidence=conf, needs_human=needs, reason=reason, sources=sources, t0=t0,
                    run_ids=[cap["run_id"]] if cap["run_id"] else None)


def list_captures(project_id: str | None = None, limit: int = 30) -> dict[str, Any]:
    """Newest captures first, with what each one produced. Feeds the dashboard's live Feed tab (phones upload,
    the site manager watches). Reads only: no model calls, safe to poll."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    limit = max(1, min(int(limit), 200))
    caps = rows(app.conn, "SELECT c.id, c.kind, c.title, c.text, c.mime, c.device_id, c.captured_at, c.received_at, "
                          "c.uploaded_via, c.status, c.error, c.captured_marker, c.captured_x, c.captured_y, c.client_capture_id, c.meta, "
                          "c.media_path IS NOT NULL AS has_media, "
                          "z.code AS zone_code, z.name AS zone_name FROM captures c LEFT JOIN zones z ON z.id = c.captured_zone_id "
                          "WHERE c.project_id = ? ORDER BY c.received_at DESC, c.id DESC LIMIT ?", (pid, limit))
    for c in caps:
        c["has_media"] = bool(c["has_media"])
        # a note: something typed (or one spoken line) left in a room, as opposed to a recorded walk or call
        c["is_note"] = c["kind"] == "text" and len((c.pop("meta") or {}).get("segments") or []) <= 1
        c["decisions"] = rows(app.conn, "SELECT id, summary, status, confidence, needs_human FROM decisions "
                                        "WHERE capture_id = ? ORDER BY id", (c["id"],))
        c["observations"] = rows(app.conn, "SELECT id, summary, confidence, needs_human FROM observations "
                                           "WHERE capture_id = ? ORDER BY id", (c["id"],))
        ids = [d["id"] for d in c["decisions"]] + [o["id"] for o in c["observations"]] + [c["id"]]
        c["flags"] = rows(app.conn, f"SELECT id, code, severity, message FROM flags WHERE subject_id IN "
                                    f"({','.join('?' * len(ids))}) ORDER BY id", ids)
        src_ids = [f["id"] for f in c["flags"]] + [a["id"] for a in rows(
            app.conn, f"SELECT id FROM actions WHERE decision_id IN ({','.join('?' * len(ids))})", ids)]
        c["raises"] = rows(app.conn, f"SELECT id, to_role, status, subject FROM raises WHERE source_id IN "
                                     f"({','.join('?' * len(src_ids))}) ORDER BY id", src_ids) if src_ids else []
        c["transcript"] = " ".join(s["text"] for s in rows(
            app.conn, "SELECT text FROM spans WHERE capture_id = ? AND kind = 'transcript' ORDER BY seq", (c["id"],)))
    total = one(app.conn, "SELECT COUNT(*) AS n FROM captures WHERE project_id = ?", (pid,))["n"]
    return envelope(app, {"captures": caps, "total": total}, confidence=1.0, needs_human=False, reason=None,
                    sources=[], t0=t0)


def seed_demo_captures(project_id: str | None = None, trigger: str = "seed", include_photos: bool = True) -> list[dict[str, Any]]:
    """Run the scripted seed captures (site walks/calls) through the pipeline. Uses audio when it has been
    generated (tools/make_audio.py), otherwise the script text."""
    app = get_app()
    pid = _project(app, project_id)
    out = []
    for sc in seed_captures(app.settings.projects_dir, pid):
        loc = sc.get("location", {})
        audio = app.settings.projects_dir / pid / "captures" / "audio" / (Path(sc["_file"]).stem + ".m4a")
        timeline_file = audio.with_suffix(".timeline.json")
        common = dict(project_id=pid, client_capture_id=sc["client_capture_id"], device_id=sc.get("device_id"),
                      captured_at=sc.get("captured_at"), marker_id=loc.get("marker_id"), zone_code=loc.get("zone_code"),
                      x=loc.get("x_m"), y=loc.get("y_m"), title=sc.get("title"), uploaded_via=trigger)
        if audio.exists() and timeline_file.exists():
            import json
            r = ingest_capture(kind="audio", media=audio.read_bytes(), filename=audio.name, mime="audio/mp4",
                               meta={"timeline": json.loads(timeline_file.read_text(encoding="utf-8"))}, **common)
        else:
            segs, t = [], 0
            for s in sc["segments"]:
                dur = max(1500, int(len(s["text"].split()) / 2.6 * 1000))  # script time estimate, ~2.6 words/s
                segs.append({**s, "t_start_ms": t, "t_end_ms": t + dur})
                t += dur + 400
            r = ingest_capture(kind="text", text="\n".join(s["text"] for s in sc["segments"]),
                               meta={"segments": segs, "timing": "estimated from script"}, **common)
        out.append({"file": sc["_file"], "capture_id": r["result"]["capture"]["id"], "status": r["result"]["capture"]["status"],
                    "decisions": len(r["result"]["decisions"]), "flags": len(r["result"]["flags"])})
    if include_photos:
        out += seed_demo_photos(pid, trigger)
    return out


def seed_demo_photos(project_id: str | None = None, trigger: str = "seed") -> list[dict[str, Any]]:
    """Run the sample photos listed in projects/<id>/photos.yaml through the photo pipeline."""
    import yaml
    app = get_app()
    pid = _project(app, project_id)
    manifest = app.settings.projects_dir / pid / "photos.yaml"
    if not manifest.exists():
        return []
    out = []
    for ph in yaml.safe_load(manifest.read_text(encoding="utf-8")) or []:
        f = app.settings.projects_dir / pid / ph["file"]
        if not f.exists():
            continue
        loc = ph.get("location", {})
        r = ingest_capture(project_id=pid, kind="photo", media=f.read_bytes(), filename=f.name, mime="image/jpeg",
                           client_capture_id=ph["client_capture_id"], device_id=ph.get("device_id"),
                           captured_at=ph.get("captured_at"), marker_id=loc.get("marker_id"), zone_code=loc.get("zone_code"),
                           x=loc.get("x_m"), y=loc.get("y_m"), title=ph.get("title"), uploaded_via=trigger)
        out.append({"file": ph["file"], "capture_id": r["result"]["capture"]["id"], "status": r["result"]["capture"]["status"],
                    "observations": len(r["result"]["observations"]), "flags": len(r["result"]["flags"])})
    return out


# ------------------------------------------------------------------ the map

def _zone_label(app: App, zone_id: str | None) -> str | None:
    if not zone_id:
        return None
    z = one(app.conn, "SELECT code, name FROM zones WHERE id = ?", (zone_id,))
    return f"{z['name']} {z['code']}" if z else None


def map_state(project_id: str | None = None) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    plan = one(app.conn, "SELECT * FROM plans WHERE project_id = ?", (pid,))
    zones = rows(app.conn, "SELECT id, code, name, kind, polygon, marker_id FROM zones WHERE project_id = ?", (pid,))
    open_flags = rows(app.conn, "SELECT * FROM flags WHERE project_id = ? AND status = 'open'", (pid,))
    from .installs import element_statuses
    installs, ghosts, _ = element_statuses(app.conn, pid)
    elements = []
    for el in rows(app.conn, "SELECT * FROM elements WHERE project_id = ? ORDER BY tag", (pid,)):
        pos = element_position(app.conn, el)
        mine = [f for f in open_flags if f["element_id"] == el["id"]]
        worst = min((SEVERITY_ORDER[f["severity"]] for f in mine), default=None)
        decisions = one(app.conn, "SELECT COUNT(*) AS n FROM decisions WHERE element_id = ?", (el["id"],))["n"]
        status = {0: "conflict", 1: "needs_review", 2: "info"}.get(worst, "decided" if decisions else "as_drawn")
        elements.append({"id": el["id"], "tag": el["tag"], "type": el["type"], "model_no": el["model_no"],
                         "x": pos["x"], "y": pos["y"], "zone_id": pos["zone_id"], "drawn": pos["drawn"],
                         "moved_by": pos["moved_by"], "status": status, "open_flags": len(mine), "decisions": decisions,
                         "drawing_ref": el["drawing_ref"],
                         "install": {k: installs[el["id"]][k] for k in ("status", "label", "message", "check_id", "captured_at",
                                                                        "confidence")} if el["id"] in installs else None})
    pins = []
    for d in rows(app.conn, "SELECT * FROM decisions WHERE project_id = ? ORDER BY observed_at", (pid,)):
        pins.append({"type": "decision", "id": d["id"], "x": d["subject_x"], "y": d["subject_y"], "zone_id": d["subject_zone_id"],
                     "status": d["status"], "summary": d["summary"], "confidence": d["confidence"], "needs_human": d["needs_human"],
                     "element_id": d["element_id"], "observed_at": d["observed_at"]})
    for o in rows(app.conn, "SELECT * FROM observations WHERE project_id = ? AND kind != 'scene'", (pid,)):
        # CCTV keyframe readings live in the Cameras tab (site_activity); their flags are placed below
        pins.append({"type": "observation", "id": o["id"], "x": o["subject_x"], "y": o["subject_y"], "zone_id": o["subject_zone_id"],
                     "status": "needs_review" if o["needs_human"] else "recorded", "summary": o["summary"],
                     "confidence": o["confidence"], "needs_human": o["needs_human"], "element_id": o["element_id"]})
    for f in open_flags:
        if f["element_id"] is None and f["subject_type"] != "spec_clause":  # document issues aren't places
            pins.append({"type": "flag", "id": f["id"], "x": f["subject_x"], "y": f["subject_y"], "zone_id": f["subject_zone_id"],
                         "status": f["severity"], "summary": f["message"], "confidence": f["confidence"], "needs_human": True,
                         "element_id": None})
    centres = {z["id"]: zone_point(z) for z in zones if z["polygon"]}
    for p in pins:  # known room, no exact point (a delivery photographed at a marker): the room's centre, marked approximate
        p["approximate"] = p["x"] is None and p["zone_id"] in centres
        if p["approximate"]:
            p["x"], p["y"] = centres[p["zone_id"]]
    placed = [p for p in pins if p["x"] is not None]
    unplaced = [p for p in pins if p["x"] is None]
    result = {"project": one(app.conn, "SELECT id, name, synthetic FROM projects WHERE id = ?", (pid,)), "plan": plan,
              "zones": zones, "elements": elements, "pins": placed, "unplaced": unplaced,
              "ghosts": [{k: g[k] for k in ("id", "check_id", "status", "label", "tags", "model_read", "planned_in", "zone_id", "x", "y",
                                            "approximate", "message", "seen_at", "decision", "severity")} for g in ghosts],
              "counts": {"open_flags": len(open_flags), "critical": sum(f["severity"] == "critical" for f in open_flags),
                         "pending_actions": one(app.conn, "SELECT COUNT(*) AS n FROM actions WHERE project_id = ? AND status = 'draft'",
                                                (pid,))["n"],
                         "raises_queued": one(app.conn, "SELECT COUNT(*) AS n FROM raises WHERE project_id = ? AND status = 'queued'",
                                              (pid,))["n"],
                         "raises_held": one(app.conn, "SELECT COUNT(*) AS n FROM raises WHERE project_id = ? AND status = 'held'",
                                            (pid,))["n"]},
              "raised_elements": [r["element_id"] for r in rows(
                  app.conn, "SELECT DISTINCT element_id FROM raises WHERE project_id = ? AND status IN ('held', 'queued', 'picked_up') "
                            "AND element_id IS NOT NULL", (pid,))]}
    return envelope(app, result, confidence=1.0, needs_human=False, reason=None, sources=[], t0=t0)


# ------------------------------------------------------------------ ask why / check spot

def _resolve_target(app: App, pid: str, element: str | None, x: float | None, y: float | None, zone: str | None,
                    marker: str | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    """→ (element, zone, how). Element by id/tag/spoken ref, else nearest to the point (≤3 m), else the zone."""
    if element:
        el = get_element(app.conn, element) or get_element(app.conn, f"{pid}:{element}")
        if el is None:
            m = resolve_element(app.conn, pid, element)
            if m.method == "ambiguous":
                raise ServiceError(m.reason or "ambiguous element", 409)
            el = m.record
        if el is None:
            raise ServiceError(f"No element matches '{element}'. Not guessing.", 404)
        return el, None, "element"
    if x is not None and y is not None:
        near = nearest_elements(app.conn, pid, x, y, radius=3.0)
        if near:
            return near[0][1], None, f"nearest element ({near[0][0]} m from the point)"
        z = zone_at(app.conn, pid, x, y)
        return None, z, "zone at point"
    if marker or zone:
        loc = capture_location(app.conn, pid, marker, zone, None, None)
        if loc["zone"] is None and zone:
            m = resolve_zone(app.conn, pid, zone)
            return None, m.record, "zone"
        return None, loc["zone"], "zone"
    raise ServiceError("Give an element (tag or id), a point (x, y) or a zone/marker.")


def _decision_sentence(app: App, d: dict[str, Any]) -> str:
    when = d["observed_at"][:10]
    who = f" ({d['decided_by_role'].replace('_', ' ').lower()})" if d.get("decided_by_role") else ""
    summary = (d.get("summary") or "").rstrip(". ")
    reason = f" Reason given: {d['reason'].rstrip('. ')}." if d.get("reason") else ""
    return f"On {when}{who}: {summary}.{reason}"


def ask_why(project_id: str | None = None, element: str | None = None, x: float | None = None, y: float | None = None,
            zone: str | None = None, marker: str | None = None, question: str | None = None,
            trigger: str = "api", with_answer: bool = True) -> dict[str, Any]:
    """Why is this element (or spot) the way it is? Deterministic trail + an optional model-written answer
    that may only cite the numbered trail sources (checked). with_answer=False returns the trail only (no model)."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    el, z, how = _resolve_target(app, pid, element, x, y, zone, marker)
    if el is None:
        return _zone_why(app, pid, z, how, t0)

    pos = element_position(app.conn, el)
    sources: list[dict[str, Any]] = [el["citation"]]
    decisions = rows(app.conn, "SELECT * FROM decisions WHERE element_id = ? ORDER BY observed_at, id", (el["id"],))
    observations = rows(app.conn, "SELECT * FROM observations WHERE element_id = ? ORDER BY created_at", (el["id"],))
    flags = rows(app.conn, "SELECT * FROM flags WHERE element_id = ? AND status = 'open' ORDER BY id", (el["id"],))
    actions = rows(app.conn, "SELECT * FROM actions WHERE element_id = ? ORDER BY id", (el["id"],))
    from .checks import order_lines_for_element, requirements_for, schedule_context
    reqs = requirements_for(app.conn, el, scope=None)
    orders = order_lines_for_element(app.conn, el)
    tasks = schedule_context(app.conn, el)

    lines: list[str] = []
    drawn_zone = _zone_label(app, el["zone_id"])
    here_zone = _zone_label(app, pos["zone_id"])
    mover = next((d for d in decisions if d["id"] == pos["moved_by"]), None)
    # a move someone said on site but nobody has approved yet: it hasn't moved the element, but it isn't "no move"
    # either. Said plainly, so the why-answer agrees with the open flags and the draft drawing revision.
    pending_moves = [d for d in decisions if d["change_kind"] == "move" and d is not mover
                     and d["status"] in {"needs_review", "conflicts"}] if mover is None else []
    def _evidence(d: dict[str, Any]) -> list[dict[str, Any]]:
        """Every recording span a decision quotes (what was said, incl. the value); its other citations (spec,
        drawing, order) are added once for the element below."""
        return [c for c in d["citations"] if c.get("source_type") == "span"] or d["citations"][:2]

    if mover:
        sources += _evidence(mover)
        lines.append(f"{el['tag']} is in {here_zone}, not where {el['drawing_ref']} shows it ({drawn_zone}), because of decision "
                     f"{mover['id']}. {_decision_sentence(app, mover)}")
    else:
        placed = (f"{el['tag']} ({el['type'].replace('_', ' ')}, {el['model_no']}) is placed in {here_zone} as drawn on "
                  f"{el['drawing_ref']}.")
        if pending_moves:
            pm = pending_moves[-1]
            to = _zone_label(app, pm["target_zone_id"]) if pm.get("target_zone_id") else "a new position in the same room"
            lines.append(f"{placed} A site decision to move it to {to} ({pm['id']}) is waiting for review and not approved; "
                         f"until a person approves it, the drawing ({drawn_zone}) stands.")
        else:
            lines.append(f"{placed} No site decision has moved it.")
    for d in decisions:
        if d is mover:
            continue
        sources += _evidence(d)
        conflict_text = ("conflicts with the spec and is waiting for a person" if d["verdict"] == "conflict"
                         else "contradicts another decision and is waiting for a person")
        state = {"conflicts": conflict_text,
                 "needs_review": "is waiting for review (not approved)", "approved": "was approved", "rejected": "was rejected",
                 "superseded": "was superseded", "recorded": "is recorded"}.get(d["status"], d["status"])
        lines.append(f"{d['id']} {state}. {_decision_sentence(app, d)}")
    for o in observations:
        sources += o["citations"][:2]
        lines.append(f"Observation {o['id']}: {(o['summary'] or '').rstrip('. ')}.")
    for f in flags:
        sources += f["citations"][:2]
    if flags:
        lines.append("Open issues: " + " ".join(f"[{f['severity']}] {f['message']}" for f in flags))
    pending = [a for a in actions if a["status"] == "draft"]
    if pending:
        lines.append("Waiting for approval: " + "; ".join(f"{a['id']} {a['title']}" for a in pending) + ".")
    explanation = " ".join(lines)

    # optional model-written answer: may only cite the numbered sources, and is grounding-checked
    run_id, answer = None, None
    if with_answer and app.llm.available and (decisions or observations):
        run_id = _start_query_run(app, pid, trigger)
        answer = grounded_answer(app, run_id, question or f"Why is {el['tag']} here and like this?", explanation,
                                 _dedupe_sources(sources + [r["clause_citation"] for r in reqs] + [o["citation"] for o in orders]),
                                 WHY_SYSTEM, "ask_why")

    if mover:
        conf, reason = mover["confidence"], mover["needs_human_reason"] if mover["needs_human"] else None
    else:
        conf, reason = 0.95, None
    serious = [f for f in flags if f["severity"] in {"critical", "warning"}]
    needs = bool(serious) or (mover is not None and mover["needs_human"]) or bool(pending_moves)
    if pending_moves and not serious:
        reason = reason or "pending_decision"
    if serious:
        reason = "open_conflict" if any(f["severity"] == "critical" for f in flags) else (reason or "open_issue")
    result = {"element": {"id": el["id"], "tag": el["tag"], "type": el["type"], "model_no": el["model_no"],
                          "drawing_ref": el["drawing_ref"]},
              "resolved_by": how, "position": {"current": {"x": pos["x"], "y": pos["y"], "zone": here_zone},
                                              "drawn": {"x": el["x"], "y": el["y"], "zone": drawn_zone},
                                              "moved_by": pos["moved_by"]},
              "explanation": explanation, "explanation_lines": lines,
              "answer": answer["text"] if answer else None,
              "answer_check": {k: answer[k] for k in ("status", "notes", "check")} if answer else None,
              "timeline": [{"id": d["id"], "at": d["observed_at"], "status": d["status"], "summary": d["summary"],
                            "confidence": d["confidence"]} for d in decisions],
              "requirements": [{"clause": r["locator"], "rule": f"{r['attribute']} {OP_SYMBOL.get(r['op'], r['op'])} {r['value']} {r['unit'] or ''}".strip(),
                                "scope": r["scope"]} for r in reqs],
              "orders": [{"po": o["po_number"], "line": o["line_no"], "model_no": o["model_no"], "promised": o["promised_date"]}
                         for o in orders],
              "schedule": [{"task": t["code"], "name": t["name"], "start": t["start"]} for t in tasks],
              "open_flags": flags, "actions": actions,
              "raises": rows(app.conn, "SELECT id, kind, to_role, status, subject, picked_up_by, external_ref FROM raises "
                                       "WHERE element_id = ? ORDER BY id", (el["id"],))}
    sources += [r["clause_citation"] for r in reqs] + [o["citation"] for o in orders]
    return envelope(app, result, confidence=conf, needs_human=needs, reason=reason, sources=sources, t0=t0,
                    run_ids=[run_id] if run_id else None)


def _dedupe_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same order and identity rule as the envelope, so [n] in an answer is source n of the response."""
    seen, out = set(), []
    for s in sources:
        if not s:
            continue
        k = (s.get("source_type"), s.get("ref_id"), s.get("quote"))
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


def _zone_why(app: App, pid: str, z: dict[str, Any] | None, how: str, t0: float) -> dict[str, Any]:
    if z is None:
        return envelope(app, {"explanation": "That point is outside every room on the plan.", "resolved_by": how},
                        confidence=0.0, needs_human=True, reason="unplaced", sources=[], t0=t0)
    decisions = rows(app.conn, "SELECT * FROM decisions WHERE subject_zone_id = ? ORDER BY observed_at", (z["id"],))
    flags = rows(app.conn, "SELECT * FROM flags WHERE subject_zone_id = ? AND status = 'open'", (z["id"],))
    expl = f"{z['name']} {z['code']}: {len(decisions)} decision(s), {len(flags)} open issue(s). " + " ".join(
        _decision_sentence(app, d) for d in decisions)
    sources = [z["citation"]] + [c for d in decisions for c in d["citations"][:2]]
    return envelope(app, {"zone": {"id": z["id"], "code": z["code"], "name": z["name"]}, "resolved_by": how, "explanation": expl,
                          "decisions": decisions, "open_flags": flags},
                    confidence=0.9 if decisions else 0.5, needs_human=bool(flags), reason="open_issue" if flags else None,
                    sources=sources, t0=t0)


def _start_query_run(app: App, pid: str, trigger: str, purpose: str = "ask_why") -> str:
    with app.lock, tx(app.conn):
        run_id = next_id(app.conn, "RUN")
        app.conn.execute("INSERT INTO runs(id, project_id, trigger, status, started_at, finished_at) VALUES (?,?,?, 'done', ?, ?)",
                         (run_id, pid, f"{trigger}:{purpose}", now_iso(), now_iso()))
    return run_id


def _source_text(s: dict[str, Any]) -> str:
    """What a numbered source says, as the grounding check sees it: its citation key and its words."""
    return f"{s.get('locator') or ''}: {s.get('quote') or ''}".strip(": ")


def grounded_answer(app: App, run_id: str | None, question: str, facts: str, sources: list[dict[str, Any]],
                    system: str, purpose: str) -> dict[str, Any]:
    """A model-written answer that may only cite the numbered sources, then checked: citations valid, every
    number and site code present in what it cites, and no LettuceDetect hallucination span. Returns
    {text, status: verified | flagged | unverified | unavailable, notes, check}. Unverified → text is None and
    the caller shows its deterministic, code-built explanation instead."""
    from .rag.grounding.policy import decide, finalize
    from .rag.grounding.types import Source
    from .schemas import WhyAnswer
    numbered = "\n".join(f"[{i}] ({s.get('source_type')}) {_source_text(s)}" for i, s in enumerate(sources, start=1))
    user = f"Question: {question}\n\nFacts compiled by the system:\n{facts}\n\nSources:\n{numbered}"
    tok_r, tok_n = current_run.set(run_id), current_node.set(purpose)
    try:
        a = app.llm.structured(WhyAnswer, system=system, user=user, purpose=purpose, model_role="answer")
    except LLMUnavailable as exc:
        return {"text": None, "status": "unavailable", "notes": [str(exc)], "check": None}
    finally:
        current_run.reset(tok_r)
        current_node.reset(tok_n)
    if a.insufficient or not a.answer.strip():
        return {"text": None, "status": "unverified", "notes": ["the model said the sources don't answer this"], "check": None,
                "insufficient": True}
    srcs = [Source(str(i), _source_text(s), 1.0) for i, s in enumerate(sources, start=1)]
    ver = app.grounding_checker().check(question, a.answer, srcs)
    out = finalize(a.answer, ver, decide(ver))
    return {"text": out.text, "status": out.status, "notes": out.notes, "check": ver.summary()}


def _units_at(app: App, pid: str, z: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Units planned for room z but last recorded elsewhere, and units last recorded in z that are planned for another
    room (from where_is: deliveries, photos, install checks, moves). One rule for check_spot and room_brief."""
    from .inventory import where_is
    label = f"{z['name']} {z['code']}"
    places = list(where_is(app.conn, pid).values())
    waiting = [w for w in places if w["move_to"] and w["planned_zone"] == label]
    stored = [w for w in places if w["state"] != "installed" and w["zone_id"] == z["id"] and w["planned_zone"] != label]
    return waiting, stored


def _spot_element_ids(app: App, pid: str, z: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Elements at room z now, elements drawn in z but moved away, and the ids whose flags belong to the room (the same
    set room_brief reads, so the two never disagree about what is open)."""
    here, moved_away = [], []
    for e in rows(app.conn, "SELECT * FROM elements WHERE project_id = ? ORDER BY tag", (pid,)):
        pos = element_position(app.conn, e)
        if pos["zone_id"] == z["id"]:
            here.append({"id": e["id"], "tag": e["tag"], "type": e["type"], "model_no": e["model_no"], "moved_by": pos["moved_by"],
                         "x": pos["x"], "y": pos["y"], "drawn_zone_id": e["zone_id"], "citation": e["citation"]})
        elif e["zone_id"] == z["id"] and pos["moved_by"]:
            moved_away.append({"id": e["id"], "tag": e["tag"], "now_in": _zone_label(app, pos["zone_id"]), "moved_by": pos["moved_by"]})
    return here, moved_away, [e["id"] for e in here] + [m["id"] for m in moved_away]


def check_spot(project_id: str | None = None, x: float | None = None, y: float | None = None, zone: str | None = None,
               marker: str | None = None, element: str | None = None) -> dict[str, Any]:
    """Everything that's off at a spot: mismatches, open flags, pending approvals, and elements that are
    drawn here but were moved (or moved here)."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    # Edge cases (docs/DECISIONS.md, B11): nothing given or half a point -> request error; an unknown QR marker or
    # room -> 404, never "no room here"; a point outside every room -> unplaced at confidence 0 with the point said
    # back (a map tap off the plan is a real answer, not an error); otherwise the verdict plus a one-line message.
    if (x is None) != (y is None):
        raise ServiceError("Give both x and y for a point (metres on the site plan), or a zone, marker or element.")
    if not (element or x is not None or zone or marker):
        raise ServiceError("Give an element (tag or id), a point (x, y), a room (zone) or a QR marker.")
    if marker and not element and x is None and not one(
            app.conn, "SELECT 1 FROM codes WHERE project_id = ? AND code_norm = ? AND kind = 'marker'", (pid, norm_code(marker))):
        raise ServiceError(f"No QR marker '{marker}' on this project. Not guessing which room was meant.", 404)
    el, z, how = _resolve_target(app, pid, element, x, y, zone, marker)
    if el is not None:
        z = one(app.conn, "SELECT * FROM zones WHERE id = ?", (element_position(app.conn, el)["zone_id"],))
    if z is None and zone and x is None and not element:
        m = resolve_zone(app.conn, pid, zone)
        raise ServiceError(m.reason or f"No room matches '{zone}'. Not guessing.", 409 if m.method == "ambiguous" else 404)
    if z is None:
        where = (f"The point ({x:g}, {y:g}) is outside every room on the plan" if x is not None
                 else f"{el['tag'] if el else 'That spot'} has no room on the plan")
        msg = f"{where}, so nothing can be checked there. A person should say where this is."
        return envelope(app, {"mismatches": [], "verdict": None, "message": msg, "note": msg}, confidence=0.0,
                        needs_human=True, reason="unplaced", sources=[], t0=t0)
    here_full, moved_full, el_ids = _spot_element_ids(app, pid, z)
    here = [{k: e[k] for k in ("tag", "type", "model_no", "moved_by", "x", "y")} for e in here_full]
    moved_away = [{k: m[k] for k in ("tag", "now_in", "moved_by")} for m in moved_full]
    # flags on what is here now and on what was drawn here and moved away (room_brief's set)
    marks = ",".join("?" * len(el_ids)) or "''"
    flags = rows(app.conn, f"SELECT * FROM flags WHERE project_id = ? AND status = 'open' AND (subject_zone_id = ? OR element_id IN "
                           f"({marks}))", (pid, z["id"], *el_ids))
    if el is not None:
        flags = [f for f in flags if f["element_id"] in (el["id"], None)]
    # where the units physically are (last record, never assumed): planned here but elsewhere, or here for another room
    waiting, stored = _units_at(app, pid, z)
    unit = None
    if el is not None:
        from .inventory import where_is
        unit = where_is(app.conn, pid).get(norm_code(el["tag"]))
    flags.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["id"]))
    mismatches = [f for f in flags if f["code"] in MISMATCH_CODES]
    ids = [f["id"] for f in flags]
    actions = rows(app.conn, f"SELECT * FROM actions WHERE status = 'draft' AND flag_id IN ({','.join('?' * len(ids))})", ids) if ids else []
    sources = [z["citation"]] + [c for f in flags for c in f["citations"][:2]]
    result = {"zone": {"id": z["id"], "code": z["code"], "name": z["name"]}, "element": el and el["tag"], "resolved_by": how,
              "elements_here": here, "drawn_here_but_moved": moved_away, "mismatches": mismatches,
              "other_open_flags": [f for f in flags if f["code"] not in MISMATCH_CODES], "pending_actions": actions,
              "verdict": spot_verdict(flags), "waiting_elsewhere": waiting, "stored_here": stored, "unit_where": unit}
    room = f"{z['name']} ({z['code']})" + (f", {el['tag']}" if el is not None else "")
    if flags:
        # an unread capture is a to-do, not the most serious thing in the room (same rule as room_brief)
        top = next((f for f in flags if f["code"] not in (*CAPTURE_FLAGS, *PLAN_FLAGS)), flags[0])
        result["message"] = (f"{result['verdict']}: {len(flags)} open issue(s) at {room}"
                             + (f", {len(mismatches)} of them mismatches" if mismatches else "")
                             + f". Most serious: {top['code']} ({top['id']}): {top['message']}")
    else:
        result["message"] = f"ok: nothing open at {room}; {len(here)} element(s) planned here."
    # the unit itself, as where_is / room_brief / check_inventory say it: planned here is not the same as here
    if unit is not None and unit["zone_id"] != z["id"]:
        result["message"] += f" {el['tag']} is planned here but not here yet: {unit['sentence']}"
        if unit.get("citation"):
            sources.append(unit["citation"])
    elif el is None:
        if stored:
            result["message"] += (" Last recorded here, not seen installed yet: "
                                  + "; ".join(f"{w['tag']} (goes to {w['planned_zone']}, {w['source'].split(',')[0]})" for w in stored) + ".")
        if waiting:
            result["message"] += (" Planned here, last recorded elsewhere: "
                                  + "; ".join(f"{w['tag']} (in {w['zone']}, {w['source'].split(',')[0]})" for w in waiting) + ".")
        sources += [w["citation"] for w in (*stored, *waiting) if w.get("citation")]
    return envelope(app, result, confidence=min([f["confidence"] for f in mismatches] or [0.95]), needs_human=bool(mismatches),
                    reason="mismatch" if mismatches else None, sources=sources, t0=t0)


def list_open_flags(project_id: str | None = None, zone: str | None = None, severity: str | None = None) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    sql, params = "SELECT * FROM flags WHERE project_id = ? AND status = 'open'", [pid]
    if zone:
        z = capture_location(app.conn, pid, zone if zone.upper().startswith("QR") else None,
                             None if zone.upper().startswith("QR") else zone, None, None)["zone"] or resolve_zone(app.conn, pid, zone).record
        if z is None:
            raise ServiceError(f"No room matches '{zone}'", 404)
        sql += " AND (subject_zone_id = ? OR element_id IN (SELECT id FROM elements WHERE zone_id = ?))"
        params += [z["id"], z["id"]]
    if severity:
        sql += " AND severity = ?"
        params.append(severity)
    flags = sorted(rows(app.conn, sql, params), key=lambda f: (SEVERITY_ORDER[f["severity"]], f["id"]))
    return envelope(app, {"flags": flags, "count": len(flags)}, confidence=1.0, needs_human=any(f["severity"] == "critical" for f in flags),
                    reason="critical_open" if any(f["severity"] == "critical" for f in flags) else None,
                    sources=[c for f in flags for c in f["citations"][:1]], t0=t0)


def spot_history(project_id: str | None = None, element: str | None = None, zone: str | None = None) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    el, z, _ = _resolve_target(app, pid, element, None, None, zone, None)
    if el is not None:
        decs = rows(app.conn, "SELECT * FROM decisions WHERE element_id = ? ORDER BY observed_at, id", (el["id"],))
        obs = rows(app.conn, "SELECT * FROM observations WHERE element_id = ? ORDER BY created_at", (el["id"],))
    else:
        decs = rows(app.conn, "SELECT * FROM decisions WHERE subject_zone_id = ? ORDER BY observed_at, id", (z["id"],))
        obs = rows(app.conn, "SELECT * FROM observations WHERE subject_zone_id = ? ORDER BY created_at", (z["id"],))
    events = [{"type": "decision", "id": d["id"], "at": d["observed_at"], "status": d["status"], "summary": d["summary"],
               "confidence": d["confidence"], "sources": d["citations"]} for d in decs]
    events += [{"type": "observation", "id": o["id"], "at": o["created_at"], "status": "needs_review" if o["needs_human"] else "recorded",
                "summary": o["summary"], "confidence": o["confidence"], "sources": o["citations"]} for o in obs]
    events.sort(key=lambda e: e["at"])
    return envelope(app, {"subject": el["tag"] if el else z["name"], "events": events}, confidence=1.0, needs_human=False,
                    reason=None, sources=[s for e in events for s in e["sources"][:1]], t0=t0)


# ------------------------------------------------------------------ what is behind this wall

def _zone_ref(app: App, pid: str, zone: str | None, marker: str | None = None) -> dict[str, Any]:
    """A room from a QR marker, a code, a name or an alias. Never guessed: ambiguous or unknown is an error."""
    ref = marker or zone
    if not ref:
        raise ServiceError("Give a room (code like '304', name, or QR marker like 'QR-L3-304').")
    if marker or ref.upper().startswith("QR"):
        z = capture_location(app.conn, pid, ref, None, None, None)["zone"]
        if z is not None:
            return z
    m = resolve_zone(app.conn, pid, ref)
    if m.record is None:
        raise ServiceError(m.reason or f"No room matches '{ref}'. Not guessing.", 409 if m.method == "ambiguous" else 404)
    return m.record


def hidden_services(project_id: str | None = None, zone: str | None = None, marker: str | None = None) -> dict[str, Any]:
    """What went into the walls before they were closed: pipes and conduits with their paths, and the close-ups."""
    from .walls import list_hidden
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    z = _zone_ref(app, pid, zone, marker) if (zone or marker) else None
    res = list_hidden(app.conn, pid, z)
    if z is not None:
        res["zone"] = {"id": z["id"], "code": z["code"], "name": z["name"],
                       "documented": z["id"] in res["documented_zones"]}
    sources = [c for svc in res["services"] for c in svc["citations"][:1]] + [c for r in res["records"] for c in r["citations"][:1]]
    undocumented = z is not None and z["id"] not in res["documented_zones"]
    return envelope(app, res, confidence=0.3 if undocumented else 0.9, needs_human=undocumented,
                    reason="no_wall_record" if undocumented else None, sources=sources, t0=t0)


def drill_check(project_id: str | None = None, x: float | None = None, y: float | None = None, z: float | None = None,
                flag: bool = False) -> dict[str, Any]:
    """Before drilling, fixing or cutting into a wall at plan point (x, y), height z above the floor."""
    from .walls import drill_check as check, flag_drill_risk
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    if x is None or y is None:
        raise ServiceError("Give the drilling spot as x, y in plan metres (and z, the height above the floor).")
    plan = one(app.conn, "SELECT width_m, height_m FROM plans WHERE project_id = ?", (pid,))
    if not (0 <= x <= plan["width_m"] and 0 <= y <= plan["height_m"]) or (z is not None and not 0 <= z <= 10):
        raise ServiceError("That spot is off the plan.")
    res = check(app.conn, pid, float(x), float(y), None if z is None else float(z))
    conf, reason, sources = res.pop("_confidence"), res.pop("_reason"), res.pop("_sources")
    res["flag_id"] = res["raise_id"] = None
    if flag and res["verdict"] in {"stop", "check"}:
        res["_confidence"], res["_sources"] = conf, sources
        with app.lock, tx(app.conn):
            res["flag_id"] = flag_drill_risk(app.conn, pid, res)
            res["raise_id"] = R.create(app.conn, pid, "flag", res["flag_id"]) if res["flag_id"] else None
        res.pop("_confidence"), res.pop("_sources")
        kick_webhooks(app)
    return envelope(app, res, confidence=conf, needs_human=res["verdict"] != "clear", reason=reason, sources=sources, t0=t0)


def record_wall_contents(project_id: str | None = None, zone: str | None = None, marker: str | None = None,
                         services: list[dict[str, Any]] | None = None, recorded_by_role: str | None = None,
                         closed_on: str | None = None, method: str | None = None, note: str | None = None,
                         photo_capture_id: str | None = None, client_record_id: str | None = None) -> dict[str, Any]:
    """Record what went into a room's walls before they were closed (an empty list means: recorded, nothing in them)."""
    from .walls import WallError, record_wall
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    z = _zone_ref(app, pid, zone, marker)
    cap = None
    if photo_capture_id:
        cap = one(app.conn, "SELECT id, kind FROM captures WHERE project_id = ? AND (id = ? OR client_capture_id = ?)",
                  (pid, photo_capture_id, photo_capture_id))
        if cap is None or cap["kind"] != "photo":
            raise ServiceError(f"No photo capture '{photo_capture_id}' in this project. Upload the pre-close photo first.", 404)
    try:
        with app.lock, tx(app.conn):
            rid, dup = record_wall(app.conn, pid, z, services or [], recorded_by_role=recorded_by_role or "",
                                   closed_on=closed_on, method=method, note=note, capture=cap, client_record_id=client_record_id)
    except (WallError, ValueError, TypeError) as exc:
        raise ServiceError(str(exc), 422) from exc
    from .walls import list_hidden
    res = list_hidden(app.conn, pid, z)
    mine = [svc for svc in res["services"] if svc["record"] and svc["record"]["id"] == rid]
    rec = next(r for r in res["records"] if r["id"] == rid)
    return envelope(app, {"record": rec, "services": mine, "duplicate": dup}, confidence=1.0, needs_human=False, reason=None,
                    sources=rec["citations"] + [c for svc in mine for c in svc["citations"][:1]], t0=t0)


# ------------------------------------------------------------------ unit moved after delivery

def record_unit_move(project_id: str | None = None, element: str | None = None, zone: str | None = None,
                     marker: str | None = None, moved_by_role: str | None = None, moved_at: str | None = None,
                     photo_capture_id: str | None = None, note: str | None = None, client_move_id: str | None = None,
                     uploaded_via: str = "api") -> dict[str, Any]:
    """Record that a delivered unit was taken to another room (the laydown to its room, by forklift or hoist), so
    where_is follows it. By role, never by name. A unit already seen installed is refused: moving an installed unit
    is a decision for a person, not a logistics note."""
    from .inventory import move_said, move_to_sentence, where_is
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    role = _role_label(moved_by_role, "moved_by_role", required=True)
    if not element:
        raise ServiceError("Not recorded: give the unit that was moved (its element tag, like GEN-1).")
    el, _, _ = _resolve_target(app, pid, element, None, None, None, None)
    z = _zone_ref(app, pid, zone, marker)
    try:
        when = parse_time(moved_at) if moved_at else project_now(app.conn, pid)
    except ServiceError:
        raise ServiceError(f"moved_at must be an ISO 8601 time like 2027-02-10T09:30, got {moved_at!r}") from None
    cap = None
    if photo_capture_id:
        cap = one(app.conn, "SELECT id, kind, title, captured_at FROM captures WHERE project_id = ? AND (id = ? OR client_capture_id = ?)",
                  (pid, photo_capture_id, photo_capture_id))
        if cap is None or cap["kind"] != "photo":
            raise ServiceError(f"No photo capture '{photo_capture_id}' in this project. Upload the photo first.", 404)
    tag, zl = norm_code(el["tag"]), f"{z['name']} {z['code']}"
    with app.lock, tx(app.conn):
        hit = one(app.conn, "SELECT * FROM unit_moves WHERE project_id = ? AND client_move_id = ?",
                  (pid, client_move_id)) if client_move_id else None
        dup = hit is not None
        if not dup:
            before = where_is(app.conn, pid).get(tag)
            if before and before["state"] == "installed":
                raise ServiceError(f"Not recorded: {el['tag']} was seen installed in {before['zone']} on {before['at']} "
                                   f"({before['source']}). A move only follows delivered units that are not installed yet. "
                                   "Moving an installed unit changes the drawing, so say it as a site observation "
                                   "(log_site_observation) and a person approves it.", 409)
            today = project_now(app.conn, pid)[:10]
            if when[:10] > today:
                raise ServiceError(f"Not recorded: the move is dated {when[:10]}, after today on the project's calendar "
                                   f"({today}). A move is recorded once it has happened; check moved_at.", 409)
            if before and when[:10] < before["at"]:
                raise ServiceError(f"Not recorded: the move is dated {when[:10]}, before {el['tag']}'s newest record "
                                   f"({before['at']}: {before['source']}, in {before['zone']}). A move can only follow "
                                   "the newest record; check moved_at.", 409)
            if before is None:
                # nothing delivered, photographed or seen for it: if its order says none has arrived, there is no unit
                # on site to move (the same received count check_inventory gives)
                lines = [s for s in delivery_status(app.conn, pid)
                         if s["order_line"]["tag"] and norm_code(s["order_line"]["tag"]) == tag]
                if lines and all(s["received"] <= 1e-9 for s in lines):
                    said = "; ".join(f"nothing received on {s['order_line']['po_number']} line {s['order_line']['line_no']} "
                                     f"({s['received']:g} of {s['ordered']:g})" for s in lines)
                    raise ServiceError(f"Not recorded: {el['tag']} has {said}, so there is no unit on site to move. "
                                       "Record the delivery first (or check the tag).", 409)
            mid = next_id(app.conn, "MOV")
            cite = {"source_type": "unit_move", "ref_id": mid, "doc": "Site Memory",
                    "locator": f"{mid}: {el['tag']} moved to {zl} on {when[:10]} by {role.replace('_', ' ').lower()}",
                    "quote": note or f"{el['tag']} moved to {zl}"}
            app.conn.execute("INSERT INTO unit_moves(id, project_id, element_id, from_zone_id, from_note, to_zone_id, moved_at, "
                             "moved_by_role, capture_id, note, client_move_id, uploaded_via, citation, created_at) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (mid, pid, el["id"], (before or {}).get("zone_id"),
                              f"{before['at']}: {before['source']}" if before else None, z["id"], when, role,
                              (cap or {}).get("id"), note, client_move_id, uploaded_via, dumps(cite), now_iso()))
            hit = one(app.conn, "SELECT * FROM unit_moves WHERE id = ?", (mid,))
    w = where_is(app.conn, pid).get(tag)
    move = {"id": hit["id"], "element": el["tag"], "from": _zone_label(app, hit["from_zone_id"]) if hit["from_zone_id"] else None,
            "from_record": hit["from_note"], "to": _zone_label(app, hit["to_zone_id"]), "moved_at": hit["moved_at"],
            "moved_by_role": hit["moved_by_role"], "photo_capture_id": hit["capture_id"], "note": hit["note"],
            "citation": hit["citation"]}
    current = bool(w) and w["source"].startswith(f"move {hit['id']} ")
    msg = ("Already recorded with this client_move_id. " if dup else "") + move_said(move)
    if current:
        msg += " Not seen installed yet." + move_to_sentence(w["move_to"])
    elif w:
        msg += f" A newer record still decides where it last was: {w['sentence']}"
    sources = [hit["citation"], el["citation"]]
    if hit["capture_id"]:
        c = one(app.conn, "SELECT id, title, captured_at FROM captures WHERE id = ?", (hit["capture_id"],))
        if c:
            sources.append({"source_type": "photo", "ref_id": c["id"], "doc": "Site Memory",
                            "locator": f"{c['id']} ({c['title'] or 'photo'}, {(c['captured_at'] or '')[:10]})",
                            "quote": c["title"] or "photo"})
    return envelope(app, {"move": move, "where": w, "duplicate": dup, "current": current, "message": msg},
                    confidence=1.0, needs_human=False, reason=None, sources=sources, t0=t0)


# ------------------------------------------------------------------ room brief (the QR on each door)

def spot_verdict(flags: list[dict[str, Any]]) -> str:
    """stop / check / ok for a room or spot. A planning issue (a late delivery, a schedule that disagrees with the
    drawing) is a reason to check, never to stop at the door."""
    worst = min((SEVERITY_ORDER[f["severity"]] for f in flags if f["code"] not in PLAN_FLAGS), default=None)
    return "ok" if not flags else ("stop" if worst == 0 else "check")


def room_brief(project_id: str | None = None, zone: str | None = None, marker: str | None = None,
               limit: int = 5) -> dict[str, Any]:
    """Everything a person arriving at a room's door should know, in one answer: what's in it, open flags,
    pending approvals, what changed recently, notes left there, upcoming work and what is behind the walls.
    The summary is written by code from the records (no model), so it works offline and can't invent anything."""
    from . import installs as I
    from .walls import list_hidden
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    z = _zone_ref(app, pid, zone, marker)
    limit = max(1, min(int(limit), 20))
    here, moved_in, moved_away = [], [], []
    for e in rows(app.conn, "SELECT * FROM elements WHERE project_id = ? ORDER BY tag", (pid,)):
        pos = element_position(app.conn, e)
        if pos["zone_id"] == z["id"]:
            here.append({"id": e["id"], "tag": e["tag"], "type": e["type"], "model_no": e["model_no"], "moved_by": pos["moved_by"],
                         "citation": e["citation"]})
            if pos["moved_by"]:
                moved_in.append({"tag": e["tag"], "from": _zone_label(app, e["zone_id"]), "moved_by": pos["moved_by"]})
        elif e["zone_id"] == z["id"] and pos["moved_by"]:
            moved_away.append({"tag": e["tag"], "now_in": _zone_label(app, pos["zone_id"]), "moved_by": pos["moved_by"]})
    el_ids = [e["id"] for e in here] + [f"{pid}:{m['tag']}" for m in moved_away]
    marks = ",".join("?" * len(el_ids)) or "''"
    flags = rows(app.conn, f"SELECT * FROM flags WHERE project_id = ? AND status = 'open' AND (subject_zone_id = ? OR element_id IN ({marks}))",
                 [pid, z["id"], *el_ids])
    flags.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["id"]))
    fids = [f["id"] for f in flags]
    acts = rows(app.conn, f"SELECT a.* FROM actions a LEFT JOIN decisions d ON d.id = a.decision_id WHERE a.project_id = ? AND "
                          f"a.status = 'draft' AND (a.flag_id IN ({','.join('?' * len(fids)) or "''"}) OR a.element_id IN ({marks}) "
                          f"OR d.subject_zone_id = ? OR d.target_zone_id = ?) ORDER BY a.id", [pid, *fids, *el_ids, z["id"], z["id"]])
    decs = rows(app.conn, f"SELECT d.*, c.captured_at FROM decisions d JOIN captures c ON c.id = d.capture_id WHERE d.project_id = ? AND "
                          f"(d.subject_zone_id = ? OR d.target_zone_id = ? OR d.element_id IN ({marks}))", [pid, z["id"], z["id"], *el_ids])
    obs = rows(app.conn, f"SELECT o.*, c.captured_at FROM observations o JOIN captures c ON c.id = o.capture_id WHERE o.project_id = ? AND "
                         f"(o.subject_zone_id = ? OR o.element_id IN ({marks}))", [pid, z["id"], *el_ids])
    changes = [{"type": "decision", "id": d["id"], "at": d["observed_at"], "status": d["status"], "summary": d["summary"],
                "citation": (d["citations"] or [None])[0]} for d in decs]
    changes += [{"type": "observation", "id": o["id"], "at": o["captured_at"], "status": "needs_review" if o["needs_human"] else "recorded",
                 "summary": o["summary"], "citation": (o["citations"] or [None])[0]} for o in obs]
    changes.sort(key=lambda c: c["at"] or "", reverse=True)
    notes = []
    for c in rows(app.conn, "SELECT id, kind, title, text, captured_at, client_capture_id FROM captures WHERE project_id = ? AND "
                            "captured_zone_id = ? AND kind = 'text' AND text IS NOT NULL ORDER BY captured_at DESC LIMIT ?",
                  (pid, z["id"], limit)):
        did = [d["summary"] for d in rows(app.conn, "SELECT summary FROM decisions WHERE capture_id = ?", (c["id"],))]
        did += [o["summary"] for o in rows(app.conn, "SELECT summary FROM observations WHERE capture_id = ?", (c["id"],))]
        notes.append({"capture_id": c["id"], "key": c["client_capture_id"], "at": c["captured_at"], "text": c["text"],
                      "amber_did": [x for x in did if x]})
    tasks = rows(app.conn, "SELECT code, name, start, finish, tags, citation FROM schedule_tasks WHERE project_id = ? AND zone_id = ? "
                           "ORDER BY start", (pid, z["id"]))
    walls = list_hidden(app.conn, pid, z)
    documented = z["id"] in walls["documented_zones"]
    installed = I.element_statuses(app.conn, pid)[0]
    verdict = spot_verdict(flags)

    # the summary: plain sentences built from the rows above
    label = f"{z['name']} {z['code']}"
    lines = []
    lines.append(f"{label}: " + (f"{len(here)} item{'s' * (len(here) != 1)} planned here ({', '.join(e['tag'] for e in here)})."
                                 if here else "no equipment planned here."))
    for m_ in moved_in:
        lines.append(f"{m_['tag']} was moved here from {m_['from']} ({m_['moved_by']}).")
    for m_ in moved_away:
        lines.append(f"{m_['tag']} is drawn here but was moved to {m_['now_in']} ({m_['moved_by']}). Don't install it from the old drawing.")
    # site issues first; a capture nobody could read is said apart, never as the room's most serious problem
    site = [f for f in flags if f["code"] not in (*CAPTURE_FLAGS, *PLAN_FLAGS)]
    unread = [f for f in flags if f["code"] in CAPTURE_FLAGS]
    planning = [f for f in flags if f["code"] in PLAN_FLAGS]
    crit = [f for f in site if f["severity"] == "critical"]
    if site:
        lines.append(f"{len(site)} open flag{'s' * (len(site) != 1)}" + (f", {len(crit)} critical" if crit else "") +
                     f". Most serious: {site[0]['message']}")
    else:
        lines.append("No open site issues." if planning else "No open flags.")
    for f in planning[:3]:  # said apart: they don't make the room unsafe, but the work here depends on them
        lines.append(f"{'Delivery' if f['code'] == 'LATE_DELIVERY' else 'Schedule'}: {f['message']}")
    if unread:
        lines.append(f"{len(unread)} capture{'s' * (len(unread) != 1)} from here not read yet; a person should look "
                     f"({', '.join(f['subject_id'] for f in unread)}).")
    if acts:
        lines.append(f"{len(acts)} change{'s' * (len(acts) != 1)} waiting for approval: " + "; ".join(a["title"] for a in acts[:3]) + ".")
    if changes:
        c0 = changes[0]
        lines.append(f"Latest change ({(c0['at'] or '')[:10]}): {c0['summary']}")
    seen = [(e["tag"], s) for e in here if (s := installed.get(e["id"])) and s["status"] == "installed"]
    if seen:
        lines.append("Seen installed: " + ", ".join(f"{tag} ({(s['captured_at'] or '')[:10]}, {s['check_id']})" for tag, s in seen) + ".")
    # where the units are: waiting elsewhere for this room, or stored here for another (last record, never assumed)
    waiting, stored = _units_at(app, pid, z)
    def _w(w: dict[str, Any], to: bool) -> str:
        m = w["move_to"]
        return (f"{w['tag']} ({w['zone'] if not to else 'to ' + w['planned_zone']}, {w['at']}, {w['source'].split(',')[0]}"
                + (f"; {m['task']} {'started' if m['overdue'] else 'starts'} {m['by']}" if m and m["task"] else "") + ")")
    if waiting:
        lines.append("Not seen here yet, last recorded elsewhere: " + "; ".join(_w(w, False) for w in waiting) + ".")
    if stored:
        lines.append("Last recorded here, not seen installed yet: " + "; ".join(_w(w, True) for w in stored) + ".")
    svc = walls["services"]
    if svc:
        crit_svc = [s_ for s_ in svc if s_["criticality"] == "critical"]
        lines.append(f"Behind the walls: {len(svc)} recorded service{'s' * (len(svc) != 1)} (" +
                     ", ".join(sorted({s_['kind_label'] for s_ in svc})) + ")" +
                     (f", {len(crit_svc)} live or pressurised" if crit_svc else "") + ". Run a drill check before fixing anything to the walls.")
    elif documented:
        lines.append("Behind the walls: recorded before close-up, nothing found in them. Still scan before drilling.")
    else:
        lines.append("Behind the walls: no record of what went in before they were closed. Scan before drilling.")
    today = project_now(app.conn, pid)[:10]
    upcoming = [t for t in tasks if (t["finish"] or "9999") >= today]
    if upcoming:
        t_ = upcoming[0]
        lines.append(f"Next work here: {t_['code']} {t_['name']} ({t_['start']} to {t_['finish']}).")
    if project_today(app.conn, pid):  # say the clock out loud, so nobody mistakes the sample calendar for today
        lines.append(f"Dates follow the project's own calendar; today on it is {today}.")

    result = {"zone": {"id": z["id"], "code": z["code"], "name": z["name"], "kind": z["kind"], "marker_id": z["marker_id"]},
              "verdict": verdict, "summary": lines, "summary_by": "code (from the records below; no model)",
              "elements_here": [{k: e[k] for k in ("tag", "type", "model_no", "moved_by")} for e in here],
              "moved_in": moved_in, "drawn_here_but_moved": moved_away, "waiting_elsewhere": waiting, "stored_here": stored,
              "open_flags": [{k: f[k] for k in ("id", "code", "severity", "message", "suggested_action", "citations")} for f in flags],
              "pending_actions": [{k: a[k] for k in ("id", "type", "title", "status")} for a in acts],
              "recent_changes": changes[:limit], "notes": notes,
              "schedule": [{k: t[k] for k in ("code", "name", "start", "finish", "tags")} for t in tasks],
              "behind_walls": {"documented": documented, "services": svc, "records": walls["records"]}}
    sources = ([z["citation"]] + [e["citation"] for e in here] + [c for f in flags for c in f["citations"][:1]]
               + [c["citation"] for c in changes[:limit] if c["citation"]] + [t["citation"] for t in tasks]
               + [c for s_ in svc for c in s_["citations"][:1]])
    return envelope(app, result, confidence=0.95, needs_human=bool(crit), reason="critical_open" if crit else None,
                    sources=sources, t0=t0)


# ------------------------------------------------------------------ install checks ("Seen installed ✓" / ghost markers)

MAX_INSTALL_PHOTOS = 3
VIDEO_EXT = {".mp4", ".mov", ".webm", ".3gp", ".mkv", ".m4v", ".avi"}


def _role_label(role: str | None, what: str, required: bool = False) -> str | None:
    if not role:
        if required:
            raise ServiceError(f"{what} is required: a role label like SITE_ENGINEER (no personal names)")
        return None
    if not R.ROLE_RE.fullmatch(role):
        raise ServiceError(f"{what} must be a role label like SITE_ENGINEER (no personal names)")
    return role


def _is_video(filename: str | None, mime: str | None) -> bool:
    return (mime or "").startswith("video/") or Path(filename or "").suffix.lower() in VIDEO_EXT


def video_frames(data: bytes, filename: str | None, n: int = 3) -> list[bytes]:
    """A short pan → n still frames (at 20 %, 50 % and 80 % of the clip), read like any photo. Uses the bundled ffmpeg."""
    import subprocess
    import tempfile

    from .pipeline import _ffmpeg
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"pan{Path(filename or '').suffix.lower() or '.mp4'}"
        src.write_bytes(data)
        try:
            import imageio_ffmpeg
            _, secs = imageio_ffmpeg.count_frames_and_secs(str(src))
        except Exception as exc:  # unreadable or not a video
            raise ServiceError(f"Couldn't read that video ({type(exc).__name__}). Send 1-3 photos instead.", 422) from exc
        frames = []
        for i, frac in enumerate((0.2, 0.5, 0.8)[:n]):
            out = Path(tmp) / f"frame{i}.jpg"
            subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{max(0.0, secs * frac):.2f}", "-i", str(src),
                            "-frames:v", "1", "-q:v", "2", str(out)], capture_output=True, timeout=60)
            if out.is_file() and out.stat().st_size:
                frames.append(out.read_bytes())
    if not frames:
        raise ServiceError("Couldn't take any frames from that video. Send 1-3 photos instead.", 422)
    return frames


def _install_envelope(app: App, view: dict[str, Any], t0: float, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    fs = view["findings"]
    needs = not fs or any(f["needs_human"] for f in fs)
    reason = next((f["needs_human_reason"] for f in fs if f["needs_human"]), None) or (None if fs else "nothing_read")
    runs = [c["run_id"] for c in (one(app.conn, "SELECT run_id FROM captures WHERE id = ?", (cid,)) for cid in view["capture_ids"])
            if c and c["run_id"]]
    return envelope(app, {**view, **(extra or {})}, confidence=min([f["confidence"] for f in fs] or [0.0]), needs_human=needs,
                    reason=reason, sources=[c for f in fs for c in f["citations"]], t0=t0, run_ids=runs)


def log_install_check(project_id: str | None = None, zone: str | None = None, marker: str | None = None,
                      photos: list[tuple[bytes, str | None, str | None]] | None = None, element: str | None = None,
                      x: float | None = None, y: float | None = None, reported_by_role: str | None = None,
                      device_id: str | None = None, captured_at: str | None = None, client_check_id: str | None = None,
                      note: str | None = None, uploaded_via: str = "api") -> dict[str, Any]:
    """A worker finished a job: 1-3 photos (or one short pan) of what they installed, in the room they picked.
    Each photo goes through the normal photo pipeline; code then decides what is seen installed (installs.py),
    opens a flag for a wrong unit or a unit in the wrong room, and raises it. Safe to retry with the same
    client_check_id: photos already read aren't paid for twice, and a photo that failed is read again."""
    from . import installs as I
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    role = _role_label(reported_by_role, "reported_by_role")
    items: list[tuple[bytes, str | None, str | None]] = []
    for data, name, mime in photos or []:
        if not data:
            continue
        if _is_video(name, mime):
            items += [(f, f"{Path(name or 'pan').stem}-frame{i + 1}.jpg", "image/jpeg") for i, f in enumerate(video_frames(data, name))]
        else:
            items.append((data, name, mime))
    if not items:
        raise ServiceError("Send 1-3 photos of the installed equipment (or one short pan of it).")
    if len(items) > MAX_INSTALL_PHOTOS:
        raise ServiceError(f"Send at most {MAX_INSTALL_PHOTOS} photos per install check (one unit, close enough to read it).")
    if zone or marker:
        z = _zone_ref(app, pid, zone, marker)
    elif x is not None and y is not None:
        z = zone_at(app.conn, pid, x, y)
    else:
        z = None
    if z is None:
        raise ServiceError("Pick the room the equipment is in (room code, name or QR marker).")
    if x is not None and y is not None:
        at = zone_at(app.conn, pid, x, y)
        if at is None or at["id"] != z["id"]:
            raise ServiceError(f"The tap ({x:g}, {y:g}) isn't inside {z['name']} {z['code']}. Tap inside the room, or leave the tap out.")
    el = None
    if element:
        el, _, _ = _resolve_target(app, pid, element, None, None, None, None)
    sha = hashlib.sha256(b"".join(hashlib.sha256(d).digest() for d, _, _ in items) + z["id"].encode()).hexdigest()
    client_check_id = (client_check_id or f"auto-{sha[:16]}").strip()
    with app.lock, tx(app.conn):
        check = one(app.conn, "SELECT * FROM install_checks WHERE project_id = ? AND client_check_id = ?", (pid, client_check_id))
        duplicate = check is not None
        if check is None:
            ck = next_id(app.conn, "ICK")
            app.conn.execute("INSERT INTO install_checks(id, project_id, client_check_id, zone_id, element_id, x, y, reported_by_role, "
                             "device_id, captured_at, note, capture_ids, uploaded_via, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?, '[]', ?,?)",
                             (ck, pid, client_check_id, z["id"], el["id"] if el else None, x, y, role, device_id,
                              _when(app, pid, captured_at, uploaded_via, None)[0], note, uploaded_via, now_iso()))
            check = one(app.conn, "SELECT * FROM install_checks WHERE id = ?", (ck,))
    ids = list(check["capture_ids"] or [])
    for i, (data, name, mime) in enumerate(items, start=1):
        r = ingest_capture(project_id=pid, kind="photo", client_capture_id=f"{client_check_id}:{i}", media=data, filename=name,
                           mime=mime, device_id=device_id or check["device_id"], captured_at=check["captured_at"],
                           marker_id=marker if marker else None, zone_code=None if marker else z["code"], x=x, y=y,
                           title=f"{check['id']} photo {i}", meta={"install_check": {"check_id": check["id"]}},
                           uploaded_via=uploaded_via)
        cid = r["result"]["capture"]["id"]
        if cid not in ids:
            ids.append(cid)
    with app.lock, tx(app.conn):
        app.conn.execute("UPDATE install_checks SET capture_ids = ? WHERE id = ?", (dumps(ids), check["id"]))
        check = one(app.conn, "SELECT * FROM install_checks WHERE id = ?", (check["id"],))
        view = I.check_view(app.conn, check)
        flag_ids = I.flags_for_check(app.conn, pid, check, view, None)
        raised = R.raise_for_candidate(app.conn, pid, flag_ids, [], None)
    kick_webhooks(app)
    view = I.check_view(app.conn, check)  # again: a flag just opened turns nothing ✓ by mistake
    flags = rows(app.conn, f"SELECT * FROM flags WHERE id IN ({','.join('?' * len(flag_ids))})", flag_ids) if flag_ids else []
    return _install_envelope(app, view, t0, {"duplicate": duplicate, "flags": flags,
                                             "raises": [R.view(app.conn, R.get(app.conn, r)) for r in raised]})


def install_status(project_id: str | None = None, zone: str | None = None, marker: str | None = None,
                   element: str | None = None) -> dict[str, Any]:
    """What has been seen installed, per planned item (latest conclusive install check), and the ghost markers:
    units photographed where the plan doesn't put them. Items no check has photographed aren't listed: unchecked
    is not the same as missing. Reads only."""
    from . import installs as I
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    z = _zone_ref(app, pid, zone, marker) if (zone or marker) else None
    el = _resolve_target(app, pid, element, None, None, None, None)[0] if element else None
    statuses, ghosts, checks = I.element_statuses(app.conn, pid)
    items = []
    for e in rows(app.conn, "SELECT * FROM elements WHERE project_id = ? ORDER BY tag", (pid,)):
        s = statuses.get(e["id"])
        pos = element_position(app.conn, e)
        if s is None or (el and e["id"] != el["id"]) or (z and pos["zone_id"] != z["id"] and s["zone_id"] != z["id"]):
            continue
        items.append({"tag": e["tag"], "element_id": e["id"], "zone": _zone_label(app, pos["zone_id"]), "x": pos["x"], "y": pos["y"],
                      **{k: s[k] for k in ("status", "label", "message", "check_id", "capture_id", "captured_at", "identified_by",
                                           "confidence", "needs_human", "needs_human_reason", "citations")}})
    if z:
        ghosts = [g for g in ghosts if g["zone_id"] == z["id"]]
        checks = [c for c in checks if c["zone"]["id"] == z["id"]]
    if el:
        ghosts = [g for g in ghosts if el["tag"] in g["tags"]]
        checks = [c for c in checks if any(f["element_id"] == el["id"] for f in c["findings"])]
    counts: dict[str, int] = {}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    shown = items + ghosts
    needs = any(it["status"] != "installed" for it in items) or bool(ghosts)
    result = {"zone": {"id": z["id"], "code": z["code"], "name": z["name"]} if z else None, "element": el["tag"] if el else None,
              "elements": items, "ghosts": ghosts, "counts": counts,
              "checks": [{k: c[k] for k in ("id", "zone", "named_element", "captured_at", "reported_by_role", "verdict", "summary",
                                            "not_photographed", "capture_ids")} for c in checks[:20]],
              "note": "Only items an install check photographed are listed; the rest are unchecked, not missing."}
    return envelope(app, result, confidence=min([s["confidence"] for s in shown] or [1.0]), needs_human=needs,
                    reason=("mismatch" if ghosts or any(it["status"] in {"wrong_item", "wrong_room", "against_decision"} for it in items)
                            else "review" if needs else None),
                    sources=[c for s in shown for c in s["citations"][:2]], t0=t0)


def get_install_check(check_id: str) -> dict[str, Any]:
    from . import installs as I
    app, t0 = get_app(), time.perf_counter()
    check = one(app.conn, "SELECT * FROM install_checks WHERE id = ? OR client_check_id = ?", (check_id, check_id))
    if check is None:
        raise ServiceError(f"Unknown install check {check_id}", 404)
    return _install_envelope(app, I.check_view(app.conn, check), t0)


# ------------------------------------------------------------------ requests for information (RFI)

def _rfi_view(app: App, r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    r["element"] = (one(app.conn, "SELECT tag FROM elements WHERE id = ?", (r["element_id"],)) or {}).get("tag") if r["element_id"] else None
    r["zone"] = _zone_label(app, r["zone_id"])
    r["flag"] = one(app.conn, "SELECT id, code, status, message, suggested_action FROM flags WHERE id = ?", (r["flag_id"],)) \
        if r["flag_id"] else None
    r["raises"] = rows(app.conn, "SELECT id, to_role, to_address, status, kind, closed_reason, picked_up_by, external_ref FROM raises "
                                 "WHERE source_type = 'flag' AND source_id = ? ORDER BY id", (r["flag_id"],)) if r["flag_id"] else []
    r["final_answer"] = r["answer"] or (r["amber_answer"] if r["answered_by"] == "AMBER" else None)
    return r


def _rfi_envelope(app: App, r: dict[str, Any], t0: float, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    v = _rfi_view(app, r)
    from .rfi import rfi_citation
    if v["status"] == "answered" and v["answered_by"] != "AMBER":
        conf, needs, reason = 1.0, False, None
        sources = [{"source_type": "rfi_answer", "ref_id": v["id"], "locator": f"{v['id']} answered by {v['answered_by_role']} "
                    f"on {(v['answered_at'] or '')[:10]}", "quote": v["answer"][:300]}, *v["amber_sources"]]
    elif v["status"] == "answered":
        conf, needs, reason, sources = v["amber_confidence"], False, None, v["amber_sources"]
    else:
        conf, needs, reason = v["amber_confidence"], True, "rfi_open"
        sources = [rfi_citation(v), *v["amber_sources"]]
    return envelope(app, {"rfi": v, **(extra or {})}, confidence=conf, needs_human=needs, reason=reason, sources=sources, t0=t0,
                    run_ids=[v["run_id"]] if v["run_id"] else None)


def raise_rfi(project_id: str | None = None, question: str | None = None, raised_by_role: str | None = None,
              element: str | None = None, zone: str | None = None, marker: str | None = None, needed_by: str | None = None,
              ask_person: bool = False, client_rfi_id: str | None = None, trigger: str = "api") -> dict[str, Any]:
    """A request for information. Amber answers from the project records when it can show where the answer comes
    from (a checked spec rule, or a grounding-checked answer over the records it found). Otherwise, or when
    ask_person is true, it goes to a person: an RFI_OPEN flag raised to the site manager through the outbox, with the
    closest records attached (labelled not an answer). Safe to retry with the same client_rfi_id."""
    from . import rfi as Q
    from .schemas import RFI_SYSTEM
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    question = (question or "").strip()
    if len(question) < 5:
        raise ServiceError("Write the question (what you need to know or decide).")
    if len(question) > 2000:
        raise ServiceError("Keep the question under 2000 characters; attach detail as a note or capture.")
    role = _role_label(raised_by_role, "raised_by_role", required=True)
    needed = parse_time(needed_by)[:10] if needed_by else None
    key = (client_rfi_id or f"auto-{hashlib.sha256(f'{question}|{element}|{zone}|{marker}|{role}'.encode()).hexdigest()[:16]}").strip()
    existing = one(app.conn, "SELECT * FROM rfis WHERE project_id = ? AND client_rfi_id = ?", (pid, key))
    if existing:
        return _rfi_envelope(app, existing, t0, {"duplicate": True})

    el = _resolve_target(app, pid, element, None, None, None, None)[0] if element else None
    z = _zone_ref(app, pid, zone, marker) if (zone or marker) else None
    q = question if not el or el["tag"].upper() in question.upper() else f"{question} ({el['tag']})"
    sr, run_id = _rag_search(app, pid, q, 5, trigger)
    if el is None and len(sr.labels.get("tag")) == 1 and not sr.labels.suggested:
        el = get_element(app.conn, next(iter(sr.labels.get("tag"))))  # the question names exactly one element
    search_conf, _ = _search_confidence(sr)
    trail: dict[str, Any] | None = None
    sources = _dedupe_sources(_search_sources(sr))
    if el is not None:  # the element's decision trail (code-built, no model): what was decided there and why
        why = ask_why(pid, el["id"], trigger=trigger, with_answer=False)
        trail = why["result"]
        sources = _dedupe_sources(why["sources"] + sources)

    answer, status, reason = None, None, None
    code = None if ask_person else (Q.code_answer(sr, question) or Q.delivery_answer(app.conn, pid, sr, question, el)
                                    or Q.why_answer(app.conn, el, question) or Q.where_answer(app.conn, pid, sr, question, el))
    if ask_person:
        status, reason = "asked_for_person", f"{role} asked for a person to answer"
    elif code:
        answer = code
        sources = _dedupe_sources(code["sources"] + sources)
    elif sr.abstained and not any(sr.records[k] for k in ("elements", "order_lines", "deliveries", "schedule_tasks", "rules")) \
            and not trail:
        status, reason = "not_found", "nothing in the project records matches the question"
    elif not app.llm.available:
        status, reason = "unavailable", "no model is set up to read the records it found, so a person answers"
    else:
        facts = []
        if trail:
            facts.append(trail["explanation"])
        facts += [f"{r['clause']}: {r['rule']} (applies because {', '.join(r['applies_because'])})" for r in sr.records["rules"]]
        facts += [f"{h.citation.get('locator') if h.citation else h.ref_id}: {h.text[:400]}" for h in sr.hits]
        run_id = run_id or _start_query_run(app, pid, trigger, "rfi")
        a = grounded_answer(app, run_id, question, "\n".join(facts) or "No compiled facts.", sources, RFI_SYSTEM, "rfi_answer")
        if a["status"] == "unavailable":
            status, reason = "unavailable", "it had no answer it could check against the records, so a person answers"
        elif a.get("insufficient"):
            status, reason = "insufficient", "the records found don't answer it"
        elif a["status"] != "verified" or not a["text"]:
            status, reason = "unverified", "Amber's draft didn't pass the source check, so it isn't shown"
        elif search_conf < Q.ANSWER_THRESHOLD and not trail:
            status, reason = "low_confidence", "the records matched the question only loosely"
        else:
            answer = {"text": a["text"], "by": "model", "status": "verified",
                      "confidence": round(min(0.9, max(search_conf, 0.85 if trail else 0.0)), 3)}
    pos = element_position(app.conn, el) if el else None
    zone_id = (z or {}).get("id") or (pos or {}).get("zone_id")
    sx, sy = (pos["x"], pos["y"]) if pos else (zone_point(z) if z else (None, None))
    now = now_iso()
    with app.lock, tx(app.conn):
        rid = next_id(app.conn, "RFI")
        app.conn.execute(
            "INSERT INTO rfis(id, project_id, client_rfi_id, question, element_id, zone_id, subject_x, subject_y, raised_by_role, "
            "needed_by, status, answered_by, amber_answer, amber_answer_by, amber_status, amber_reason, amber_confidence, amber_sources, "
            "run_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, pid, key, question, el["id"] if el else None, zone_id, sx, sy, role, needed,
             "answered" if answer else "open", "AMBER" if answer else None, answer["text"] if answer else None,
             answer["by"] if answer else None, answer["status"] if answer else status, reason,
             answer["confidence"] if answer else min(search_conf, 0.5), dumps(sources[:12]), run_id, now, now))
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rid,))
        raised = []
        if not answer:
            fid = Q.open_flag(app.conn, pid, r, reason, sources, run_id)
            app.conn.execute("UPDATE rfis SET flag_id = ? WHERE id = ?", (fid, rid))
            raised = [x for x in [R.create(app.conn, pid, "flag", fid, run_id)] if x]
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rid,))
    kick_webhooks(app)
    return _rfi_envelope(app, r, t0, {"duplicate": False, "raised": raised})


def get_rfi(rfi_id: str) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rfi_id,))
    if r is None:
        raise ServiceError(f"Unknown RFI {rfi_id}", 404)
    return _rfi_envelope(app, r, t0)


def list_rfis(project_id: str | None = None, status: str | None = None, since: str | None = None,
              limit: int = 100) -> dict[str, Any]:
    """RFIs, newest first. status: open (waiting for a person) | answered. since = ISO time of the last poll."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    sql, params = "SELECT * FROM rfis WHERE project_id = ?", [pid]
    if status:
        if status not in {"open", "answered"}:
            raise ServiceError("status must be open or answered")
        sql += " AND status = ?"
        params.append(status)
    if since:
        sql += " AND updated_at >= ?"
        params.append(parse_time(since))
    items = [_rfi_view(app, r) for r in rows(app.conn, sql + " ORDER BY created_at DESC, id DESC LIMIT ?",
                                             [*params, max(1, min(int(limit), 500))])]
    counts = {r["status"]: r["n"] for r in rows(app.conn, "SELECT status, COUNT(*) AS n FROM rfis WHERE project_id = ? GROUP BY status", (pid,))}
    opened = [r for r in items if r["status"] == "open"]
    return envelope(app, {"rfis": items, "count": len(items), "counts": counts}, confidence=1.0, needs_human=bool(opened),
                    reason="rfi_open" if opened else None, sources=[], t0=t0)


def answer_rfi(rfi_id: str, answer: str, answered_by_role: str, note: str | None = None) -> dict[str, Any]:
    """A person answers an RFI (from the portal). Resolves its flag, which closes the raise to the outbox. Safe to call
    twice with the same answer; a different answer from another person is refused. Overrides an answer Amber gave."""
    app, t0 = get_app(), time.perf_counter()
    role = _person_role(answered_by_role, "role")
    answer = (answer or "").strip()
    if not answer:
        raise ServiceError("Write the answer.")
    with app.lock, tx(app.conn):
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rfi_id,))
        if r is None:
            raise ServiceError(f"Unknown RFI {rfi_id}", 404)
        if r["status"] == "answered" and r["answered_by"] != "AMBER":
            if r["answer"] == answer and r["answered_by_role"] == role:
                return _rfi_envelope(app, r, t0, {"already_answered": True})
            raise ServiceError(f"{rfi_id} was already answered by {r['answered_by_role']}; not changing it.", 409)
        now = now_iso()
        app.conn.execute("UPDATE rfis SET status = 'answered', answered_by = ?, answer = ?, answered_by_role = ?, answered_at = ?, "
                         "answer_note = ?, updated_at = ? WHERE id = ?", (role, answer, role, now, note, now, rfi_id))
        if r["flag_id"]:
            app.conn.execute("UPDATE flags SET status = 'resolved' WHERE id = ? AND status = 'open'", (r["flag_id"],))
        changed = R.sync_raises(app.conn, r["project_id"])
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rfi_id,))
    kick_webhooks(app)
    return _rfi_envelope(app, r, t0, {"already_answered": False, "raises_changed": changed})


def escalate_rfi(rfi_id: str, by_role: str, note: str | None = None) -> dict[str, Any]:
    """Amber answered, but the asker wants a person to: the RFI reopens and goes to the site manager like any other."""
    from . import rfi as Q
    app, t0 = get_app(), time.perf_counter()
    role = _role_label(by_role, "role", required=True)
    with app.lock, tx(app.conn):
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rfi_id,))
        if r is None:
            raise ServiceError(f"Unknown RFI {rfi_id}", 404)
        if r["status"] == "open":
            return _rfi_envelope(app, r, t0, {"already_open": True})
        if r["answered_by"] != "AMBER":
            raise ServiceError(f"{rfi_id} was answered by {r['answered_by_role']}; raise a new RFI to ask again.", 409)
        why = f"{role} asked for a person to answer" + (f": {note}" if note else "")
        app.conn.execute("UPDATE rfis SET status = 'open', amber_reason = ?, updated_at = ? WHERE id = ?", (why, now_iso(), rfi_id))
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rfi_id,))
        fid = Q.open_flag(app.conn, r["project_id"], r, why, r["amber_sources"], r["run_id"])
        app.conn.execute("UPDATE rfis SET flag_id = ? WHERE id = ?", (fid, rfi_id))
        raised = [x for x in [R.create(app.conn, r["project_id"], "flag", fid, r["run_id"])] if x]
        r = one(app.conn, "SELECT * FROM rfis WHERE id = ?", (rfi_id,))
    kick_webhooks(app)
    return _rfi_envelope(app, r, t0, {"already_open": False, "raised": raised})


# ------------------------------------------------------------------ approvals (people only)

def list_actions(project_id: str | None = None, status: str | None = "draft") -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    acts = rows(app.conn, "SELECT * FROM actions WHERE project_id = ?" + (" AND status = ?" if status else "") + " ORDER BY id",
                [pid, status] if status else [pid])
    return envelope(app, {"actions": acts, "count": len(acts)}, confidence=1.0, needs_human=bool(acts),
                    reason="approval_required" if acts else None, sources=[], t0=t0)


def list_decisions(project_id: str | None = None) -> dict[str, Any]:
    """Read-only list of decisions (used by the Ideal site map to turn approved ones into amendments)."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    decs = rows(app.conn, "SELECT id, element_ref, element_id, change_kind, attribute, from_value, to_value, unit, target_zone_id, "
                          "subject_zone_id, subject_x, subject_y, status, verdict, supersedes_id, summary, decided_by_role, "
                          "observed_at, citations FROM decisions WHERE project_id = ? ORDER BY observed_at, id", (pid,))
    return envelope(app, {"decisions": decs, "count": len(decs)}, confidence=1.0, needs_human=False, reason=None, sources=[], t0=t0)


def decide_action(action_id: str, decision: str, role: str, note: str | None = None) -> dict[str, Any]:
    """Approve or reject a drafted action. Safe to call twice: a second identical call returns the stored
    outcome; a conflicting second call is refused. Only people call this (it is not an MCP tool)."""
    app, t0 = get_app(), time.perf_counter()
    if decision not in {"approve", "reject"}:
        raise ServiceError("decision must be approve or reject")
    role = _person_role(role, "role")
    new_status = "approved" if decision == "approve" else "rejected"
    with app.lock, tx(app.conn):
        act = one(app.conn, "SELECT * FROM actions WHERE id = ?", (action_id,))
        if act is None:
            raise ServiceError(f"Unknown action {action_id}", 404)
        if act["status"] != "draft":
            if act["status"] == new_status:
                return envelope(app, {"action": act, "already_decided": True}, confidence=1.0, needs_human=False, reason=None,
                                sources=act["citations"], t0=t0)
            raise ServiceError(f"{action_id} was already {act['status']}; not changing it.", 409)
        blocked = _contested(app.conn, act) if decision == "approve" else None
        if blocked:
            raise ServiceError(blocked, 409)
        app.conn.execute("UPDATE actions SET status = ?, decided_by_role = ?, decided_at = ?, note = ? WHERE id = ?",
                         (new_status, role, now_iso(), note, action_id))
        _apply_decision(app, act, new_status)
        changed = R.sync_raises(app.conn, act["project_id"])  # held -> queued on approve; closes what this settled
        sync_record_flags(app.conn, act["project_id"])  # an approved order change can make a line late or on time
    kick_webhooks(app)
    act = one(app.conn, "SELECT * FROM actions WHERE id = ?", (action_id,))
    raised = rows(app.conn, f"SELECT id, to_role, status, closed_reason, subject FROM raises WHERE id IN ({','.join('?' * len(changed))})",
                  changed) if changed else []
    return envelope(app, {"action": act, "already_decided": False, "raises_changed": raised}, confidence=1.0, needs_human=False,
                    reason=None, sources=act["citations"], t0=t0)


# Words that name software, not a person. People approve; agents (Amber included) draft and raise. A role is a label,
# not a login, so this stops an agent from approving by mistake or by prompt, not an attacker (see docs/DECISIONS.md).
AGENT_ROLE_WORDS = {"AMBER", "AGENT", "AGENTS", "MCP", "BOT", "SYSTEM", "AI", "LLM", "GPT", "CLAUDE", "ASSISTANT", "AUTO"}


def _person_role(role: str | None, what: str) -> str:
    """A role label that names a person's job. Used where only a person may act: approve, reject, answer an RFI."""
    role = _role_label(role, what, required=True)
    if AGENT_ROLE_WORDS & set(role.split("_")):
        raise ServiceError(f"{what} {role} names an agent or a system. Only a person can do this: agents draft, "
                           "a person decides.", 403)
    return role


def _contested(c: sqlite3.Connection, act: dict[str, Any]) -> str | None:
    """Why approving `act` would commit a decision that's no longer settled, or None. A decision another one
    contradicts waits until a person picks which stands (the resolve_contradiction action is the one way through);
    a superseded or rejected decision can't come back through one of its old actions."""
    did = act["decision_id"]
    if not did or act["type"] in {"resolve_contradiction", "hold_install"}:
        return None
    dec = one(c, "SELECT status FROM decisions WHERE id = ?", (did,))
    if dec and dec["status"] in {"superseded", "rejected"}:
        return f"{did} was {dec['status']}, so {act['id']} can't be approved. Nothing was changed."
    for r in rows(c, "SELECT id, decision_id, payload FROM actions WHERE project_id = ? AND type = 'resolve_contradiction' "
                     "AND status = 'draft'", (act["project_id"],)):
        older = r["payload"].get("older")
        if did not in (older, r["decision_id"]):
            continue
        other = r["decision_id"] if did == older else older
        o = one(c, "SELECT decided_by_role, observed_at FROM decisions WHERE id = ?", (other,)) or {}
        who = ", ".join(x for x in (o.get("decided_by_role"), (o.get("observed_at") or "")[:10]) if x)
        return (f"{other}{f' ({who})' if who else ''} contradicts {did}, and nobody has decided which one stands. "
                f"Settle that first with {r['id']}. {act['id']} was not approved.")
    return None


def _apply_decision(app: App, act: dict[str, Any], status: str) -> None:
    """What approving/rejecting means for the records it touches. Runs inside the caller's transaction."""
    c = app.conn
    if act["type"] == "deviation_request" and act["decision_id"]:
        c.execute("UPDATE decisions SET status = ?, needs_human = 0 WHERE id = ?",
                  ("approved" if status == "approved" else "rejected", act["decision_id"]))
        if status == "rejected":
            c.execute("UPDATE actions SET status = 'approved', decided_by_role = 'SYSTEM', decided_at = ?, note = ? WHERE decision_id = ? "
                      "AND type = 'hold_install' AND status = 'draft'", (now_iso(), f"Hold stays: {act['id']} rejected", act["decision_id"]))
    elif act["type"] == "resolve_contradiction" and act["decision_id"]:
        older = act["payload"].get("older")
        if status == "approved":
            c.execute("UPDATE decisions SET status = 'superseded' WHERE id = ?", (older,))
            c.execute("UPDATE decisions SET status = CASE WHEN verdict = 'conflict' THEN 'conflicts' ELSE 'approved' END, "
                      "needs_human = 0 WHERE id = ?", (act["decision_id"],))
            c.execute("UPDATE decisions SET supersedes_id = ? WHERE id = ?", (older, act["decision_id"]))
            for a in rows(c, "SELECT id FROM actions WHERE decision_id = ? AND status = 'draft'", (older,)):
                c.execute("UPDATE actions SET status = 'rejected', decided_by_role = 'SYSTEM', decided_at = ?, note = ? WHERE id = ?",
                          (now_iso(), f"{older} superseded via {act['id']}", a["id"]))
            for f in rows(c, "SELECT id FROM flags WHERE subject_id = ? AND status = 'open'", (older,)):
                c.execute("UPDATE flags SET status = 'resolved' WHERE id = ?", (f["id"],))
        else:
            c.execute("UPDATE decisions SET status = 'rejected', needs_human = 0 WHERE id = ?", (act["decision_id"],))
    elif act["type"] in {"drawing_revision", "order_change"} and act["decision_id"] and status == "approved":
        c.execute("UPDATE decisions SET status = 'approved', needs_human = 0 WHERE id = ? AND status IN ('recorded', 'needs_review')",
                  (act["decision_id"],))
    # Approving a decision settles its own uncertainty, never a fact in another record: a schedule task that still
    # plans the element elsewhere, or other work planned where it is going, stays open until those records change.
    keep = RECORD_FACT_FLAGS if status == "approved" else ()
    marks = ",".join("?" * len(keep)) or "''"
    if act["flag_id"]:
        c.execute(f"UPDATE flags SET status = 'resolved' WHERE id = ? AND status = 'open' AND code NOT IN ({marks})",
                  (act["flag_id"], *keep))
    if act["decision_id"]:
        # once nothing is pending for a decision, its flags are settled
        if not c.execute("SELECT 1 FROM actions WHERE decision_id = ? AND status = 'draft' AND type != 'hold_install'",
                         (act["decision_id"],)).fetchone():
            c.execute(f"UPDATE flags SET status = 'resolved' WHERE subject_id = ? AND status = 'open' AND code NOT IN ({marks})",
                      (act["decision_id"], *keep))
        if keep:
            _rederive_move_flags(c, act["decision_id"])


# Flags a decision raises about facts in other records (the schedule, other work planned in a room). Approving the
# decision doesn't change those records, so these are checked again against them instead of being closed.
RECORD_FACT_FLAGS = ("MOVE_TARGET_CONFLICT", "SCHEDULE_ZONE_STALE")


def _rederive_move_flags(c: sqlite3.Connection, decision_id: str) -> None:
    """After a move decision is approved: keep its schedule-clash and stale-schedule flags open while the records
    still say so (worded for an approved move), and close the ones the records no longer support."""
    from .checks import move_target_conflicts, schedule_context
    dec = one(c, "SELECT * FROM decisions WHERE id = ?", (decision_id,))
    flags = rows(c, f"SELECT * FROM flags WHERE subject_id = ? AND status = 'open' AND code IN "
                    f"({','.join('?' * len(RECORD_FACT_FLAGS))})", (decision_id, *RECORD_FACT_FLAGS))
    if not flags or dec is None:
        return
    el = get_element(c, dec["element_id"]) if dec["element_id"] else None
    tz = one(c, "SELECT * FROM zones WHERE id = ?", (dec["target_zone_id"],)) if dec["target_zone_id"] else None
    if el is None or tz is None or dec["status"] in {"rejected", "superseded"}:
        for f in flags:
            c.execute("UPDATE flags SET status = 'resolved' WHERE id = ?", (f["id"],))
        return
    where = f"{tz['name']} {tz['code']}"
    labels = {z["id"]: f"{z['name']} {z['code']}" for z in rows(c, "SELECT id, code, name FROM zones WHERE project_id = ?",
                                                                (dec["project_id"],))}
    stale = {t["code"]: t for t in schedule_context(c, el) if t["zone_id"] and t["zone_id"] != tz["id"]}
    found = move_target_conflicts(c, el, tz, exclude_capture=dec["capture_id"], on_date=dec["observed_at"])
    for f in flags:
        msg = None
        if f["code"] == "SCHEDULE_ZONE_STALE":
            t = next((t for code, t in stale.items() if f"Schedule task {code} (" in f["message"]), None)
            if t is not None:
                msg = (f"Schedule task {t['code']} ({t['name']}) still plans {el['tag']} in {labels.get(t['zone_id'])}; "
                       f"the approved move ({decision_id}) puts it in {where}. Update the task.")
        else:
            head = f"Moving {el['tag']} to {where}: "
            hit = next((x for x in found if f["message"] == head + x["message"]), None) or \
                next((x for x in found if x["ref"] and x["ref"] in f["message"]), None)
            if hit is not None:
                msg = head + hit["message"]
        if msg is None:
            c.execute("UPDATE flags SET status = 'resolved' WHERE id = ?", (f["id"],))
        elif msg != f["message"]:
            c.execute("UPDATE flags SET message = ? WHERE id = ?", (msg, f["id"]))


# ------------------------------------------------------------------ runs, cost, search

def run_info(run_id: str) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    run = one(app.conn, "SELECT * FROM runs WHERE id = ?", (run_id,))
    if not run:
        raise ServiceError(f"Unknown run {run_id}", 404)
    steps = rows(app.conn, "SELECT node, status, latency_ms, error FROM run_steps WHERE run_id = ? ORDER BY id", (run_id,))
    calls = rows(app.conn, "SELECT node, model, purpose, input_tokens, output_tokens, audio_seconds, cost_usd, latency_ms, cached "
                           "FROM model_calls WHERE run_id = ? ORDER BY id", (run_id,))
    total = round(sum(c["cost_usd"] for c in calls if not c["cached"]), 6)
    recorded = round(sum(c["cost_usd"] for c in calls if c["cached"]), 6)
    return envelope(app, {"run": run, "steps": steps, "model_calls": calls, "total_cost_usd": total,
                          "recorded_cost_usd": recorded,
                          "total_latency_ms": sum(s["latency_ms"] or 0 for s in steps)},
                    confidence=1.0, needs_human=False, reason=None, sources=[], t0=t0, run_ids=[run_id])


def cost_summary(project_id: str | None = None) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    per_run = rows(app.conn, "SELECT r.id, r.trigger, r.capture_id, c.kind, COALESCE(SUM(m.cost_usd), 0) AS cost_usd, "
                             "COALESCE(SUM(m.input_tokens), 0) AS input_tokens, COALESCE(SUM(m.output_tokens), 0) AS output_tokens, "
                             "COALESCE(SUM(m.audio_seconds), 0) AS audio_seconds, COUNT(m.id) AS calls, "
                             "(SELECT SUM(latency_ms) FROM run_steps s WHERE s.run_id = r.id) AS latency_ms "
                             "FROM runs r LEFT JOIN captures c ON c.id = r.capture_id LEFT JOIN model_calls m ON m.run_id = r.id "
                             "WHERE r.project_id = ? GROUP BY r.id ORDER BY r.id", (pid,))
    by_model = rows(app.conn, "SELECT model, purpose, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens, "
                              "SUM(output_tokens) AS output_tokens, SUM(audio_seconds) AS audio_seconds, SUM(cost_usd) AS cost_usd, "
                              "AVG(latency_ms) AS avg_latency_ms FROM model_calls m JOIN runs r ON r.id = m.run_id "
                              "WHERE r.project_id = ? GROUP BY model, purpose ORDER BY model, purpose", (pid,))
    by_kind: dict[str, dict[str, float]] = {}
    for r in per_run:
        k = r["kind"] or r["trigger"].split(":")[-1]
        agg = by_kind.setdefault(k, {"runs": 0, "cost_usd": 0.0, "latency_ms": 0})
        agg["runs"] += 1
        agg["cost_usd"] += r["cost_usd"]
        agg["latency_ms"] += r["latency_ms"] or 0
    for agg in by_kind.values():
        agg["avg_cost_usd"] = round(agg["cost_usd"] / agg["runs"], 6)
        agg["avg_latency_ms"] = int(agg["latency_ms"] / agg["runs"])
    from .llm import pricing
    calls = one(app.conn, "SELECT COALESCE(SUM(CASE WHEN m.cached = 0 THEN m.cost_usd END), 0) AS spent, "
                          "COALESCE(SUM(CASE WHEN m.cached = 1 THEN m.cost_usd END), 0) AS recorded, "
                          "COALESCE(SUM(m.cached), 0) AS replayed FROM model_calls m JOIN runs r ON r.id = m.run_id "
                          "WHERE r.project_id = ?", (pid,))
    n = calls["replayed"]
    note = (f"{n} of these model calls {'was' if n == 1 else 'were'} served from recorded responses (replay): their cost "
            "is what the recorded live call cost, and nothing was spent on them now." if n else None)
    return envelope(app, {"per_run": per_run, "by_model": by_model, "by_kind": by_kind,
                          "spent_usd": round(calls["spent"], 6), "recorded_usd": round(calls["recorded"], 6),
                          "replay_note": note, "pricing_checked_on": pricing().get("checked_on")},
                    confidence=1.0, needs_human=False, reason=None, sources=[], t0=t0)


def _rag_search(app: App, pid: str, q: str, k: int, trigger: str, kinds: tuple[str, ...] | None = None):
    """Run the label-aware search on its own connection (it may store new embeddings). Embedding calls are
    logged under a query run so their cost shows up like any other run."""
    from .rag.search import PROSE_KINDS, SearchConfig, search as rag_search
    cfg = SearchConfig(k=k, kinds=kinds or PROSE_KINDS, min_dense=app.settings.rag_min_dense,
                       min_dense_with_keywords=app.settings.rag_min_dense_with_keywords, use_dense=app.llm.available)
    from .rag.labels import suggest_labels
    run_id = _start_query_run(app, pid, trigger, "search") if app.llm.available else None
    conn = connect(app.settings.app_db)
    tok_r, tok_n = current_run.set(run_id), current_node.set("search")
    suggest = (lambda text: suggest_labels(conn, app.llm, pid, text)) if app.llm.available else None
    try:
        return rag_search(conn, app.llm, pid, q, cfg, suggest=suggest), run_id
    finally:
        current_run.reset(tok_r)
        current_node.reset(tok_n)
        conn.close()


def _search_sources(sr) -> list[dict[str, Any]]:
    recs = sr.records
    return ([r["citation"] for r in recs["rules"]] + [h.citation for h in sr.hits if h.citation]
            + [e["citation"] for e in recs["elements"]] + [o["citation"] for o in recs["order_lines"]]
            + [d["citation"] for d in recs["deliveries"]] + [t["citation"] for t in recs["schedule_tasks"]])


def _search_confidence(sr) -> tuple[float, str | None]:
    """How much the result can be trusted, from how it was found (not from a model's opinion). Labels a model
    suggested (the question named nothing exactly) cap it at 0.5: the person should confirm what was meant."""
    conf, reason = _search_confidence_raw(sr)
    if sr.labels.suggested and conf > 0.5:
        return 0.5, "low_confidence"
    return conf, reason


def _search_confidence_raw(sr) -> tuple[float, str | None]:
    has_records = any(sr.records[k] for k in ("elements", "order_lines", "deliveries", "schedule_tasks", "rules"))
    if sr.abstained:
        if sr.hits:  # abstained but listing near clauses: a clause number asked for isn't in the spec (rag.search)
            return (0.3 if has_records else 0.0), "not_found"
        return (0.9, None) if has_records else (0.0, "not_found")
    if any(h.score >= 1.0 for h in sr.hits) or (has_records and sr.hits and sr.hits[0].label_score > 0):
        return 0.95, None
    if sr.hits and sr.hits[0].label_score > 0:
        return 0.8, None
    if sr.hits and sr.hits[0].dense is not None:
        return 0.6, "low_confidence"
    return 0.4, "low_confidence"  # keyword-only matches


def search(project_id: str | None, q: str, limit: int = 5, trigger: str = "api") -> dict[str, Any]:
    """Site-label search: exact SQL records for codes (tags, POs, deliveries, tasks) and the rules that apply,
    plus spec clauses and transcript lines found by label, keyword and meaning, each with its reasons."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    if not q or not q.strip():
        raise ServiceError("q is required")
    sr, run_id = _rag_search(app, pid, q, limit, trigger)
    conf, reason = _search_confidence(sr)
    return envelope(app, sr.as_dict(), confidence=conf, needs_human=reason is not None, reason=reason,
                    sources=_search_sources(sr), t0=t0, run_ids=[run_id] if run_id else None)


def lookup_spec(project_id: str | None = None, question: str | None = None, clause: str | None = None,
                element: str | None = None, answer: bool = False, limit: int = 5, trigger: str = "api") -> dict[str, Any]:
    """What does the spec say? Give a question, a clause number ('26 24 13 §2.3.C'), an element tag, or any mix.
    Returns the matching clauses (each with why it was found, its file and lines, and its checked rules), the rules
    that apply to the element or type asked about, and, if `answer`, a short answer checked against those clauses.
    A question whose topic words no clause speaks to is never answered confidently: the clauses come back as the
    closest ones, and when a model is available it reads them to say "answered" or "not in the spec" (not_found)."""
    from .rag.search import unanswered_words
    from .schemas import SPEC_SYSTEM
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    q = " ".join(x.strip() for x in (clause, element, question) if x and x.strip())
    if not q:
        raise ServiceError("give a question, a clause number or an element")
    sr, run_id = _rag_search(app, pid, q, limit, trigger, kinds=("spec",))
    clauses = []
    for h in sr.hits:
        c = one(app.conn, "SELECT * FROM spec_clauses WHERE id = ?", (h.ref_id,))
        reqs = rows(app.conn, "SELECT attribute, op, value, unit, status, quote, problems FROM requirements WHERE clause_id = ?",
                    (h.ref_id,))
        clauses.append({"clause": f"Spec {c['locator']}", "title": c["title"], "text": c["text"], "lead_in": c["lead_in"],
                        "rule_status": c["rule_status"], "rules": reqs, "reasons": h.reasons, "score": round(h.score, 4),
                        "citation": h.citation})
    conf, reason = _search_confidence(sr)
    sources = _dedupe_sources([r["citation"] for r in sr.records["rules"]] + [c["citation"] for c in clauses]
                              + [e["citation"] for e in sr.records["elements"]])
    result: dict[str, Any] = {"query": q, "clauses": clauses, "rules": sr.records["rules"], "elements": sr.records["elements"],
                              "labels": sr.labels.summary(), "channels": sr.channels, "abstained": sr.abstained,
                              "reason": sr.reason, "answer": None, "answer_check": None}
    # Is the question answered, not just matched? (panel review B3: a label hit gave 0.95 to 'UPS battery warranty'.)
    # 1. code: no clause at all, or topic words no clause speaks to -> never confident, and say which words
    asked_rule = any(r["attribute"] in sr.labels.get("attribute") for r in sr.records["rules"])
    texts = [f"{c['title'] or ''} {c['lead_in'] or ''} {c['text']}" for c in clauses]
    gaps = unanswered_words(question, sr.labels, texts) if question else []
    # the question names an equipment type ('ATS-1', 'the UPS'), no rule applies to it, and every clause found is
    # about another type (switchboards): those clauses don't cover it, so the spec has no answer here (judge review)
    asked_types = set(sr.labels.get("type")) if question else set()
    uncovered = bool(asked_types and clauses and not sr.records["rules"] and all(h.other_type for h in sr.hits))
    if question and not clauses and not asked_rule:
        result["answer_found"] = False
        conf, reason = min(conf, 0.3), "not_found"
    elif uncovered:
        result["answer_found"] = False
        result["not_covered"] = sorted(asked_types)
        result["clauses_are"] = ("the closest clauses, about other equipment; no clause or rule covers "
                                 + ", ".join(t.replace("_", " ") for t in sorted(asked_types)))
        conf, reason = min(conf, 0.3), "not_found"
    elif gaps:
        result["unanswered_words"] = gaps
        result["clauses_are"] = "the closest clauses; none was shown to answer the question"
        conf, reason = min(conf, 0.5), "low_confidence"
    # 2. model: asked for an answer, or code found a gap -> read the clauses; only reading can say "not in the spec"
    if (answer or gaps) and clauses and app.llm.available:
        run_id = run_id or _start_query_run(app, pid, trigger, "lookup_spec")
        facts = "\n".join(f"{r['clause']}: {r['rule']} (applies because {', '.join(r['applies_because'])})"
                           for r in sr.records["rules"]) or "No checked rule applies directly."
        a = grounded_answer(app, run_id, question or q, facts, sources, SPEC_SYSTEM, "lookup_spec")
        result["answer"], result["answer_check"] = a["text"], {k: a[k] for k in ("status", "notes", "check")}
        if a.get("insufficient"):
            # search returns the nearest clauses, but none of them answers the question: say so plainly
            result["answer_found"] = False
            conf, reason = min(conf, 0.3), "not_found"
        elif uncovered:
            pass  # code found no clause for that equipment; a fluent answer about other equipment doesn't change it
        elif a["status"] == "verified" and gaps:
            # the clauses answer it in other words ('manufacturer' for 'maker'), and the answer passed the grounding check
            result["answer_found"] = True
            conf, reason = _search_confidence(sr)
            conf = min(conf, 0.85)
        elif a["status"] != "verified" and conf > 0.6:
            conf, reason = 0.6, reason or "low_confidence"
    return envelope(app, result, confidence=conf, needs_human=reason is not None, reason=reason, sources=sources, t0=t0,
                    run_ids=[run_id] if run_id else None)


def _project_dir(app: App, pid: str) -> Path:
    import yaml
    for p in sorted(app.settings.projects_dir.glob("*/project.yaml")):
        if (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("id") == pid:
            return p.parent
    raise ServiceError(f"No project folder for '{pid}'", 404)


def extract_rules(project_id: str | None = None, force: bool = False, dry_run: bool = False) -> dict[str, Any]:
    """LLM-extract the measurable rule of each spec clause into spec_rules.json (code checks every rule), then
    reload the project so the new rules are used. `dry_run` reports without writing."""
    from .rag.rules import extract_project_rules, save_rules
    from .seed import seed_project
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    folder = _project_dir(app, pid)
    if not app.llm.available:
        raise ServiceError("Rule extraction needs a model: set OPENAI_API_KEY (or AMBER_LLM_MODE=replay with recordings)")
    run_id = _start_query_run(app, pid, "cli", "extract_rules")
    conn = connect(app.settings.app_db)
    tok_r, tok_n = current_run.set(run_id), current_node.set("extract_rules")
    try:
        rf, report = extract_project_rules(conn, app.llm, pid, folder, force=force)
    except LLMUnavailable as exc:
        raise ServiceError(f"Rule extraction stopped, nothing was written: {exc}", 503) from exc
    finally:
        current_run.reset(tok_r)
        current_node.reset(tok_n)
        conn.close()
    result: dict[str, Any] = {"extraction": report, "written": None, "seed": None}
    if not dry_run:
        result["written"] = str(save_rules(folder, rf))
        with app.lock:
            result["seed"] = seed_project(app.conn, folder, force=True).get("spec")
    problems = bool(report["rejected"] or report["unclear"])
    return envelope(app, result, confidence=1.0, needs_human=problems, reason="low_confidence" if problems else None,
                    sources=[], t0=t0, run_ids=[run_id])


def parse_time(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    except ValueError as exc:
        raise ServiceError(f"captured_at must be ISO 8601, got {value!r}") from exc


# ------------------------------------------------------------------ raises (outbox for Amber) and inventory

def _raise_error(exc: R.RaiseError) -> ServiceError:
    return ServiceError(str(exc), exc.status)


def list_raises(project_id: str | None = None, status: str | None = None, to_role: str | None = None,
                since: str | None = None, kind: str | None = None, limit: int = 100) -> dict[str, Any]:
    """The outbox. status: held | queued | picked_up | closed | open (= held, queued, picked_up). Amber polls
    status=queued, delivers each raise, then calls acknowledge_raise and close_raise."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    sql, params = "SELECT * FROM raises WHERE project_id = ?", [pid]
    if status == "open":
        sql += " AND status IN ('held', 'queued', 'picked_up')"
    elif status:
        if status not in {"held", "queued", "picked_up", "closed"}:
            raise ServiceError("status must be held, queued, picked_up, closed or open")
        sql += " AND status = ?"
        params.append(status)
    if to_role:
        sql += " AND (to_role = ? OR cc_roles LIKE ?)"
        params += [to_role, '%"' + to_role + '"%']
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    if since:
        sql += " AND updated_at >= ?"
        params.append(parse_time(since))
    items = [R.view(app.conn, r) for r in rows(app.conn, sql + " ORDER BY id DESC LIMIT ?", [*params, max(1, min(int(limit), 500))])]
    counts = {r["status"]: r["n"] for r in rows(app.conn, "SELECT status, COUNT(*) AS n FROM raises WHERE project_id = ? GROUP BY status",
                                                 (pid,))}
    held = [r for r in items if r["status"] == "held"]
    return envelope(app, {"raises": items, "count": len(items), "counts": counts},
                    confidence=min([r["confidence"] for r in items] or [1.0]), needs_human=bool(held),
                    reason="approval_required" if held else None, sources=[c for r in items for c in r["citations"][:1]], t0=t0)


def get_raise(raise_id: str) -> dict[str, Any]:
    app, t0 = get_app(), time.perf_counter()
    try:
        r = R.view(app.conn, R.get(app.conn, raise_id))
    except R.RaiseError as exc:
        raise _raise_error(exc) from exc
    return envelope(app, r, confidence=r["confidence"], needs_human=bool(r["needs_human"]), reason=r["needs_human_reason"],
                    sources=r["citations"], t0=t0, breakdown=r["confidence_breakdown"])


def acknowledge_raise(raise_id: str, picked_up_by: str, external_ref: str | None = None) -> dict[str, Any]:
    """Amber has picked a queued raise up (e.g. its mail agent drafted the mail). Safe to repeat."""
    app, t0 = get_app(), time.perf_counter()
    try:
        with app.lock, tx(app.conn):
            r, already = R.acknowledge(app.conn, raise_id, picked_up_by, external_ref)
    except R.RaiseError as exc:
        raise _raise_error(exc) from exc
    r = R.view(app.conn, r)
    return envelope(app, {"raise": r, "already_acknowledged": already}, confidence=r["confidence"], needs_human=False,
                    reason=None, sources=r["citations"], t0=t0)


def close_raise(raise_id: str, outcome: str, by: str, note: str | None = None) -> dict[str, Any]:
    """Amber reports delivery: delivered closes it, failed puts it back in the queue. The flag or action behind
    it is not touched; only a person settles those in the portal."""
    app, t0 = get_app(), time.perf_counter()
    try:
        with app.lock, tx(app.conn):
            r, already = R.close_by_agent(app.conn, raise_id, outcome, by, note)
    except R.RaiseError as exc:
        raise _raise_error(exc) from exc
    kick_webhooks(app)
    r = R.view(app.conn, r)
    return envelope(app, {"raise": r, "already_closed": already}, confidence=r["confidence"], needs_human=False, reason=None,
                    sources=r["citations"], t0=t0)


def raise_flag(flag_id: str, to_role: str, by_role: str, note: str | None = None, cc_roles: list[str] | None = None) -> dict[str, Any]:
    """A person raises an open flag to a role from the portal (a heads-up; it goes out at once)."""
    app, t0 = get_app(), time.perf_counter()
    f = one(app.conn, "SELECT project_id FROM flags WHERE id = ?", (flag_id,))
    if f is None:
        raise ServiceError(f"Unknown flag {flag_id}", 404)
    try:
        with app.lock, tx(app.conn):
            rid = R.manual(app.conn, f["project_id"], flag_id, to_role, by_role, note, cc_roles)
    except R.RaiseError as exc:
        raise _raise_error(exc) from exc
    kick_webhooks(app)
    r = R.view(app.conn, R.get(app.conn, rid))
    return envelope(app, {"raise": r}, confidence=r["confidence"], needs_human=False, reason=None, sources=r["citations"], t0=t0)


# check_inventory answers "what do we have?". An empty answer is never a confident "none": it says why it's empty
# (unknown code, known code with nothing recorded, item type we don't know, no row at that size), and every answer
# carries a one-line `message`. Each case below is documented in docs/DECISIONS.md (B11).
_ITEM_FILLER = {"a", "an", "the", "of", "for", "and", "with", "x", "no", "nos", "pcs", "pc", "each", "ea", "some", "any",
                "do", "we", "have", "how", "many", "much", "is", "are", "there", "in", "on", "store", "stock"}


def inventory(project_id: str | None = None, item: str | None = None, tag: str | None = None, po: str | None = None,
              qty: float | None = None, unit: str | None = None) -> dict[str, Any]:
    """Inventory ledger: ordered, received, spoken for, free in the site store. Filter by an item ('25 mm conduit'),
    an element tag or a PO. With item + qty it also answers "can we cover this?" the way a site capture would.

    Edge cases, decided so an agent never reads an empty list as "we have none":
      - no filter: the whole ledger.
      - qty without item, qty <= 0, unit without qty: request error (400). Nothing to answer.
      - item that is really a PO or a tag ('PO-1041', 'DB-3C'): looked up as that code; result.read_as says so.
      - unknown tag or PO: not_found, confidence 0, a person checks; did_you_mean lists close codes (a hint only,
        never used to answer).
      - known tag/PO with no ledger rows, or a tag that isn't on that PO: empty at 0.8 with the reason in words.
      - item type we don't know: unclear_item, needs_info, the same with or without qty.
      - known type, no row at all: "none recorded on orders or in the store" (0.9).
      - known type and size said, but no row has that size: empty at 0.9 with the sizes that are recorded.
      - match found but some words weren't checked (a brand, a model series): unchecked_words lists them, 0.6.
    A size in the item ('32 amp') must be on the row: fuzzy wording never matches a 63 A isolator to a 32 A ask."""
    from rapidfuzz import fuzz, process

    from .inventory import check_need, identify_item, item_types, ledger, numbers, strip_count, unclear_reason
    from .normalize import simplify_text
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    if qty is not None and not item:
        raise ServiceError("qty needs an item: say what it is a quantity of (e.g. item='32 amp isolator', qty=2).")
    if qty is not None and qty <= 0:
        raise ServiceError(f"qty must be more than 0 (got {qty:g}).")
    if unit and qty is None:
        raise ServiceError("unit needs a qty: give both (e.g. qty=15, unit='m'), or neither to list what is recorded.")

    def say(r: dict[str, Any]) -> str:
        return f"{r['description']}" + (f" ({r['model_no']})" if r["model_no"] else "")

    tags_known = {norm_code(t[0]): t[0] for t in app.conn.execute(
        "SELECT tag FROM elements WHERE project_id = ? UNION SELECT tag FROM order_lines WHERE project_id = ? AND tag IS NOT NULL",
        (pid, pid))}
    pos_known = {norm_code(t[0]): t[0] for t in app.conn.execute(
        "SELECT DISTINCT po_number FROM order_lines WHERE project_id = ?", (pid,))}
    read_as = None
    if item and not tag and not po:
        if norm_code(item) in pos_known:
            read_as = f"'{item}' is a purchase order, so it was looked up as one."
            po, item = item, None
        elif norm_code(item) in tags_known:
            read_as = f"'{item}' is an element tag, so it was looked up as one."
            tag, item = item, None

    def unknown(kind: str, code: str, known: dict[str, str]) -> dict[str, Any]:
        close = [known[k] for k, score, _ in process.extract(norm_code(code), list(known), scorer=fuzz.ratio, limit=3) if score >= 70]
        msg = f"No {kind} '{code}' on this project's orders or drawings. Not guessing which one was meant."
        if close:
            msg += f" Close: {', '.join(close)} (check before using)."
        return envelope(app, {"items": [], "count": 0, "need": None, "message": msg, "read_as": read_as, "did_you_mean": close},
                        confidence=0.0, needs_human=True, reason="not_found", sources=[], t0=t0)

    if tag and norm_code(tag) not in tags_known:
        return unknown("element tag", tag, tags_known)
    if po and norm_code(po) not in pos_known:
        return unknown("purchase order", po, pos_known)

    all_items = ledger(app.conn, pid)
    items = all_items
    if tag:
        items = [r for r in items if norm_code(tag) in {norm_code(t) for t in r["tags"]}]
    if po:
        items = [r for r in items if any(norm_code(ln["po_number"]) == norm_code(po) for ln in r["lines"])]
    scoped = items
    need, unchecked, itype, message, conf, reason = None, [], None, None, 1.0, None
    if item:
        # a length or count said with the item ('20 m of 25 mm conduit') is how much, not which: only the rest is matched
        q = simplify_text(re.sub(r"\b\d+(?:\.\d+)?\s*(?:m|metres?|meters?|nos?|pcs?|pieces?|ea|each|lengths?|rolls?)\b"
                                 r"(?:\s+of\b)?", " ", simplify_text(strip_count(item))))
        want = numbers(q)
        found = identify_item(q)
        itype = found[0] if found else None

        def text(r: dict[str, Any]) -> str:
            return simplify_text(f"{r['description']} {r['model_no'] or ''}")
        items = [r for r in scoped if fuzz.token_set_ratio(q, text(r)) >= 80 and want <= numbers(text(r))]
        if not items and itype:
            items = [r for r in scoped if r["item_type"] == itype and want <= numbers(text(r))]
        if items:
            # words of the ask that no matched row carries (a brand, a series): said back, never silently dropped
            spec = item_types().get(itype or "", {})
            explained = set(simplify_text(" ".join([spec.get("label", ""), *spec.get("synonyms", [])])).split())
            row_words = set(" ".join(text(r) for r in items).split())
            unchecked = [w for w in q.split() if w not in row_words and w not in explained and w not in _ITEM_FILLER
                         and not re.fullmatch(r"(?:\d+(?:\.\d+)?)?(?:mm2?|amps?|a|m|kva|kw|core|pole|way|gang|sq|metres?|meters?)?", w)
                         and not any(rw.startswith(w) or w.startswith(rw) for rw in row_words if len(rw) >= 3 and len(w) >= 3)]
        if qty is not None:
            need = check_need(app.conn, pid, item, qty, unit)
        if itype is None and not items:
            message = (f"{unclear_reason(item)}, and it matches nothing on the orders or in the store, so nothing "
                       "is checked or ordered. A person should say what it is.")
            conf, reason = 0.7, "needs_info"
        elif not items:
            same = [r for r in scoped if r["item_type"] == itype]
            label = item_types()[itype]["label"]
            where = f" on {po}" if po else (f" for {tag}" if tag else "")
            if same:
                message = (f"No {label} of that size is recorded{where}. Recorded: " + "; ".join(say(r) for r in same[:5]) + ".")
            else:
                message = f"No {label} recorded{where}, on orders or in the store."
            conf = 0.9
        elif unchecked:
            message = (f"{len(items)} row(s) match by item type and size; " + ", ".join(f"'{w}'" for w in unchecked)
                       + " not checked against them (the records don't say).")
            conf = 0.6
    if message is None:
        if not items and (tag or po):
            if tag and po and any(norm_code(tag) in {norm_code(t) for t in r["tags"]} for r in all_items):
                message = f"{tags_known[norm_code(tag)]} is on order, but not on {pos_known[norm_code(po)]}."
            else:
                message = (f"{(tags_known.get(norm_code(tag or '')) or pos_known.get(norm_code(po or '')))} is known, but no "
                           "order line or store row is recorded against it.")
            conf = 0.8
        elif items:
            message = f"{len(items)} item(s): " + "; ".join(f"{say(r)}: {r['status'].replace('_', ' ')}" for r in items[:3]) \
                + ("…" if len(items) > 3 else ".")
        else:
            message = "Nothing is recorded on orders or in the store."
            conf = 0.9
    late = [r for r in items if r["status"] in {"late_for_need", "overdue"}]
    if need and need["status"] in {"unclear_item", "needs_size", "needs_quantity"}:
        reason, conf = "needs_info", min(conf, 0.7)
        message = need.get("message") or message
        if items and need["status"] == "needs_size" and message.startswith("No size or rating was said"):
            # the need still isn't checked without a size (a 500 kVA ask never takes the 2500 kVA unit), but the rows
            # that match the item are said, so 'generator, qty 1' never reads as "we have no generator"
            message = (f"No size or rating was said for the {need['item_label']}, so the need isn't checked and nothing is "
                       f"ordered. Recorded: " + "; ".join(f"{say(r)}: {r['status'].replace('_', ' ')}" for r in items[:3])
                       + ("…" if len(items) > 3 else ".") + " Say the size or rating to check it.")
    elif need:
        message = f"{message} Need: {need['status'].replace('_', ' ')}" + (f", short {need['short']:g} {need['unit']}." if need.get("short") else ".")
    if reason is None and late:
        reason, conf = ("late_for_need" if any(r["status"] == "late_for_need" for r in late) else "overdue"), min(conf, 0.7)
    sources = [c for r in items for c in r["citations"][:2]] + (need or {}).get("citations", [])
    return envelope(app, {"items": items, "count": len(items), "need": need, "message": message, "read_as": read_as,
                          "unchecked_words": unchecked}, confidence=conf, needs_human=reason is not None, reason=reason,
                    sources=sources, t0=t0)


def change_impact(project_id: str | None = None, element: str | None = None, target_zone: str | None = None) -> dict[str, Any]:
    """Dry run of moving an element to a room, before anyone decides: what's already planned there, which
    schedule tasks go stale, which installation rules to re-check. Nothing is saved."""
    from .checks import (coordination_clauses, move_target_conflicts, req_text, requirements_for, schedule_context,
                         spec_label)
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    if not element or not target_zone:
        raise ServiceError("give an element (tag) and a target_zone (room code or name)")
    el, _, _ = _resolve_target(app, pid, element, None, None, None, None)
    m = resolve_zone(app.conn, pid, target_zone)
    if m.record is None:
        raise ServiceError(m.reason or f"No room matches '{target_zone}'. Not guessing.", 409 if m.method == "ambiguous" else 404)
    tz = m.record
    findings = move_target_conflicts(app.conn, el, tz, on_date=project_now(app.conn, pid))
    pos = element_position(app.conn, el)
    stale = [{"task": t["code"], "name": t["name"], "start": t["start"], "citation": t["citation"]}
             for t in schedule_context(app.conn, el) if t["zone_id"] and t["zone_id"] != tz["id"]]
    recheck = [{"clause": spec_label(r["locator"]), "rule": req_text(r), "citation": r["clause_citation"]}
               for r in requirements_for(app.conn, el, scope="installation")]
    coord = coordination_clauses(app.conn, pid) if findings else []
    result = {"element": el["tag"], "from": _zone_label(app, pos["zone_id"]), "to": f"{tz['name']} {tz['code']}",
              "verdict": "conflicts" if findings else "clear",
              "conflicts": [{k: f[k] for k in ("kind", "ref", "message", "citations")} for f in findings],
              "schedule_tasks_to_update": stale, "rules_to_recheck_there": recheck,
              "would_draft": [f"drawing revision of {el['drawing_ref']}"] + [f"update schedule task {t['task']}" for t in stale],
              "saved": False}
    sources = [tz["citation"], el["citation"], *(c for f in findings for c in f["citations"]), *coord,
               *(t["citation"] for t in stale), *(r["citation"] for r in recheck)]
    return envelope(app, result, confidence=0.95 if m.method in {"exact", "normalized", "code"} else 0.85,
                    needs_human=bool(findings), reason="target_conflict" if findings else None, sources=sources, t0=t0)


# ------------------------------------------------------------------ webhook push (optional; polling is the default)

_WEBHOOK_LOCK = threading.Lock()


def deliver_webhooks(app: App | None = None) -> dict[str, int]:
    """POST every queued raise whose webhook is pending to AMBER_RAISE_WEBHOOK_URL, signed with HMAC-SHA256 over the
    body (header X-Amber-Signature: sha256=<hex>) when AMBER_RAISE_WEBHOOK_SECRET is set. Three tries per raise."""
    import hmac
    import json

    import httpx
    app = app or get_app()
    url, secret = app.settings.raise_webhook_url, app.settings.raise_webhook_secret
    sent = failed = 0
    if not url:
        return {"sent": 0, "failed": 0}
    with _WEBHOOK_LOCK:
        conn = connect(app.settings.app_db)
        try:
            for r in rows(conn, "SELECT * FROM raises WHERE status = 'queued' AND webhook_state = 'pending' ORDER BY id"):
                body = json.dumps({"event": "raise.queued", "raise": R.view(conn, r)}, ensure_ascii=False, default=str).encode()
                headers = {"Content-Type": "application/json", "X-Amber-Raise-Id": r["id"]}
                if secret:
                    headers["X-Amber-Signature"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
                try:
                    resp = httpx.post(url, content=body, headers=headers, timeout=5.0)
                    ok, note = resp.is_success, f"HTTP {resp.status_code}"
                except httpx.HTTPError as exc:
                    ok, note = False, f"{type(exc).__name__}: {exc}"
                with tx(conn):
                    attempts = r["webhook_attempts"] + 1
                    state = "sent" if ok else ("failed" if attempts >= 3 else "pending")
                    conn.execute("UPDATE raises SET webhook_state = ?, webhook_attempts = ?, updated_at = ? WHERE id = ?",
                                 (state, attempts, now_iso(), r["id"]))
                    conn.execute("INSERT INTO raise_events(raise_id, at, event, actor, note) VALUES (?,?,?,?,?)",
                                 (r["id"], now_iso(), "webhook_sent" if ok else "webhook_failed", "SYSTEM", note))
                sent += ok
                failed += not ok
        finally:
            conn.close()
    return {"sent": sent, "failed": failed}


def kick_webhooks(app: App) -> None:
    if app.settings.raise_webhook_url:
        threading.Thread(target=deliver_webhooks, args=(app,), name="raise-webhooks", daemon=True).start()


# ------------------------------------------------------------------ notices for workers' phones (notices.py)

def _device(device_id: str | None) -> str:
    if not device_id or not N.DEVICE_RE.fullmatch(device_id):
        raise ServiceError("device_id must be the app's device ID, like EOA-1A2B3C4D (letters, digits, dashes).")
    return device_id


def phone_notices(project_id: str | None, device_id: str, zone: str | None = None, after: int = 0,
                  limit: int = 50) -> dict[str, Any]:
    """What one phone should be told: decisions made, stops in the room it is in, retakes of its photos, messages.
    The room is used for this answer only and is not stored. Safe to poll."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    device_id = _device(device_id)
    z = _zone_ref(app, pid, zone) if zone else None
    with app.lock:
        N.sync_notices(app.conn, pid)
    items = N.for_phone(app.conn, pid, device_id, z["id"] if z else None, max(0, int(after)), max(1, min(int(limit), 100)))
    cursor = max([after, *(n["seq"] for n in items)])
    return envelope(app, {"notices": items, "cursor": cursor, "room": z["code"] if z else None}, confidence=1.0,
                    needs_human=False, reason=None, sources=[], t0=t0)


def project_notices(project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
    """Every notice sent to phones, newest first, with how many phones have tapped "Got it". For the dashboard."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    with app.lock:
        N.sync_notices(app.conn, pid)
    items = N.all_for_project(app.conn, pid, max(1, min(int(limit), 500)))
    return envelope(app, {"notices": items}, confidence=1.0, needs_human=False, reason=None, sources=[], t0=t0)


def message_phones(project_id: str | None, role: str, body: str, zone: str | None = None, title: str | None = None,
                   urgent: bool = False) -> dict[str, Any]:
    """A person on the dashboard writes to the phones in one room (or to all of them). Only a person: an agent's
    role is refused, like approvals."""
    app, t0 = get_app(), time.perf_counter()
    pid = _project(app, project_id)
    role = _person_role(role, "role")
    body = (body or "").strip()
    if not body:
        raise ServiceError("Write the message for the phones.")
    if len(body) > N.MAX_TEXT:
        raise ServiceError(f"Keep it under {N.MAX_TEXT} characters; it has to fit on a phone's notification.")
    z = _zone_ref(app, pid, zone) if zone else None
    with app.lock:
        nid = N.send_message(app.conn, pid, role, body, z["id"] if z else None, (title or "").strip() or None, urgent)
    n = N.all_for_project(app.conn, pid, 500)
    return envelope(app, {"notice": next(x for x in n if x["id"] == nid)}, confidence=1.0, needs_human=False,
                    reason=None, sources=[], t0=t0)


def notice_seen(notice_id: str, device_id: str) -> dict[str, Any]:
    """A phone tapped "Got it". Safe to repeat."""
    app, t0 = get_app(), time.perf_counter()
    device_id = _device(device_id)
    if not one(app.conn, "SELECT 1 AS x FROM notices WHERE id = ?", (notice_id,)):
        raise ServiceError(f"Unknown notice {notice_id}", 404)
    with app.lock:
        first = N.mark_read(app.conn, notice_id, device_id)
    return envelope(app, {"notice_id": notice_id, "device_id": device_id, "already_seen": not first}, confidence=1.0,
                    needs_human=False, reason=None, sources=[], t0=t0)
