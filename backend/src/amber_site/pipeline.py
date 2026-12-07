"""The capture pipeline as a LangGraph graph.

    intake ─► transcribe ─┐
           ├► segment_text ┴► extract_decisions ─► ground_decisions ─► resolve_decisions ─► check_decisions ─┐
           ├► read_photo ─► extract_photo ─► ground_photo ─► check_photo ──────────────────────────────────────┤
           ├► check_camera ────────────────────────────────────────────────────────────────────────────────────┤
           └► read_scene ─► check_scene (CCTV keyframe vs scene memory and the records) ────────────────────────────┴► score ─► persist

Rules: models only extract; grounding/resolve/check/score are plain Python. Side effects happen only in
transcribe/segment_text/read_photo (spans, reused if they already exist) and persist (one transaction,
dedupe keys), so a run resumed from its checkpoint never writes anything twice. Every node is logged
to run_steps; every model call to model_calls.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from . import checks as C
from . import scene as SC
from .camera_events import OBSTRUCTION_CLASSES
from .confidence import ScoreInput, method_score, score
from .db import dumps, next_id, now_iso, one, rows, tx
from .grounding import appears_in_reading, code_in_text, ground_evidence, ground_value
from .inventory import identify_item, item_in_line, strip_count
from .llm import LLM, LLMUnavailable, current_node, current_run
from .normalize import norm_code, parse_value, parse_values, simplify_text
from .rag.labels import extract_labels, store_labels
from .rag.vectors import text_hash
from .raises import raise_for_candidate, sync_raises
from .record_checks import sync_record_flags
from .resolve import (element_position, get_element, nearest_elements, resolve_element, resolve_material,
                      resolve_target_zone, rooms_named, zone_point)
from .schemas import (EXTRACT_SYSTEM, EXTRACT_SYSTEM_B, PHOTO_EXTRACT_SYSTEM, SECOND_READING_PROMPT, VERBATIM_PROMPT,
                      VERBATIM_SYSTEM, PhotoExtraction, TranscriptExtraction, photo_prompt, transcript_prompt)
from .vocab import attributes, convert, unit_for

log = logging.getLogger("amber_site.pipeline")

VAGUE_WORDS = re.compile(r"\b(that|this|the)\s+(thing|one|stuff|unit|box|item)\b|\b(it|that|this)\b$", re.I)


@dataclass
class Ctx:
    conn: sqlite3.Connection
    llm: LLM
    settings: Any


_CTX: dict[str, Ctx] = {}  # run_id -> context (non-serialisable objects stay out of the checkpoint)


class State(TypedDict, total=False):
    project_id: str
    capture_id: str
    run_id: str
    kind: str
    capture: dict[str, Any]
    captured: dict[str, Any]
    spans: list[dict[str, Any]]
    reading2: list[dict[str, Any]]
    passes: list[dict[str, Any]]
    photo: dict[str, Any]
    scene: dict[str, Any]
    candidates: list[dict[str, Any]]
    result: dict[str, Any]


def _ctx(state: State) -> Ctx:
    return _CTX[state["run_id"]]


def node(name: str):
    """Log each node as a run step (latency, short output summary, error) and tag model calls with it."""
    def wrap(fn):
        def inner(state: State) -> dict[str, Any]:
            ctx = _ctx(state)
            tok_run, tok_node = current_run.set(state["run_id"]), current_node.set(name)
            t0, started = time.perf_counter(), now_iso()
            # set before the try: a BaseException (cancel, timeout, KeyboardInterrupt) must still be logged as
            # itself, not replaced by an UnboundLocalError from the finally block
            out: dict[str, Any] = {}
            status, err = "error", None
            try:
                out = fn(state, ctx) or {}
                status = "ok"
                return out
            except BaseException as exc:
                status, err, out = "error", f"{type(exc).__name__}: {exc}", {}
                raise
            finally:
                summary = {k: (len(v) if isinstance(v, list) else "…") for k, v in (out or {}).items()}
                with tx(ctx.conn):
                    ctx.conn.execute("INSERT INTO run_steps(run_id, node, status, started_at, latency_ms, output, error) "
                                     "VALUES (?,?,?,?,?,?,?)", (state["run_id"], name, status, started,
                                                                int((time.perf_counter() - t0) * 1000), dumps(summary), err))
                current_run.reset(tok_run)
                current_node.reset(tok_node)
        inner.__name__ = name
        return inner
    return wrap


# ------------------------------------------------------------------ helpers

def _fmt_t(ms: int | None) -> str:
    if ms is None:
        return ""
    s = ms // 1000
    return f"{s // 60:02d}:{s % 60:02d}"


def span_citation(span: dict[str, Any], capture: dict[str, Any], quote: str | None = None) -> dict[str, Any]:
    if span["kind"] in {"transcript", "text"} and span.get("t_start_ms") is not None:
        loc = f"{capture.get('title') or capture['id']} {_fmt_t(span['t_start_ms'])}–{_fmt_t(span['t_end_ms'])}"
    elif span["kind"].startswith("ocr"):
        loc = f"{capture.get('title') or capture['id']} photo, line {span['seq']}"
    else:
        loc = f"{capture.get('title') or capture['id']} line {span['seq']}"
    return {"source_type": "span", "ref_id": span["id"], "capture_id": capture["id"], "locator": loc,
            "quote": quote or span["text"], "t_start_ms": span.get("t_start_ms"), "t_end_ms": span.get("t_end_ms"),
            "speaker_role": span.get("speaker_role")}


def _store_spans(ctx: Ctx, capture: dict[str, Any], kind: str, items: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    """Insert spans once. If they exist (resumed run, reprocessing) reuse them, so nothing is paid for twice."""
    existing = rows(ctx.conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = ? ORDER BY seq", (capture["id"], kind))
    if existing:
        return existing
    with tx(ctx.conn):
        for i, it in enumerate(items, start=1):
            sid = next_id(ctx.conn, "SPN")
            ctx.conn.execute("INSERT INTO spans(id, capture_id, kind, seq, text, t_start_ms, t_end_ms, speaker_role, source) "
                             "VALUES (?,?,?,?,?,?,?,?,?)",
                             (sid, capture["id"], kind, i, it["text"], it.get("t_start_ms"), it.get("t_end_ms"),
                              it.get("speaker_role"), source))
            if kind in {"transcript", "text"}:
                cid = f"{capture['project_id']}:{sid}"
                ctx.conn.execute("INSERT OR IGNORE INTO chunks(id, project_id, kind, ref_id, locator, text, text_hash) "
                                 "VALUES (?,?,?,?,?,?,?)",
                                 (cid, capture["project_id"], "transcript", sid, capture.get("title"), it["text"],
                                  text_hash(it["text"])))
                ctx.conn.execute("INSERT INTO chunks_fts(text, chunk_id, project_id) VALUES (?,?,?)",
                                 (it["text"], cid, capture["project_id"]))
                store_labels(ctx.conn, capture["project_id"], cid,
                             extract_labels(ctx.conn, capture["project_id"], it["text"], query=False))
    return rows(ctx.conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = ? ORDER BY seq", (capture["id"], kind))


def _local(spans: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    return [{**s, "span_id": f"{prefix}{s['seq']}"} for s in spans]


def _by_local(spans: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {s["span_id"]: s for s in spans}


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def to_wav16k(src: Path, dst: Path) -> Path:
    """Any phone recording (.amr, .3gp, .m4a, .webm, .ogg) → 16 kHz mono WAV, which every STT model accepts."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
                   check=True, capture_output=True, timeout=120)
    return dst


def _role_for(t0: float, t1: float, timeline: list[dict[str, Any]]) -> str | None:
    """Speaker role from the script timeline (TTS clips are one role each), by largest time overlap."""
    best, role = 0.0, None
    for seg in timeline:
        ov = min(t1, seg["end"]) - max(t0, seg["start"])
        if ov > best:
            best, role = ov, seg["role"]
    return role


# ------------------------------------------------------------------ nodes: intake + speech

@node("intake")
def intake(state: State, ctx: Ctx):
    cap = one(ctx.conn, "SELECT * FROM captures WHERE id = ?", (state["capture_id"],))
    zone = one(ctx.conn, "SELECT id, code, name FROM zones WHERE id = ?", (cap["captured_zone_id"],)) if cap["captured_zone_id"] else None
    captured = {"zone_id": cap["captured_zone_id"], "zone": zone, "x": cap["captured_x"], "y": cap["captured_y"],
                "source": cap["captured_loc_source"] or "none", "marker": cap["captured_marker"]}
    return {"capture": cap, "kind": cap["kind"], "captured": captured, "project_id": cap["project_id"]}


def route(state: State) -> str:
    return {"audio": "transcribe", "photo": "read_photo", "camera": "check_camera", "scene": "read_scene"}.get(
        state["kind"], "segment_text")


@node("read_scene")
def read_scene(state: State, ctx: Ctx):
    """One structured vision reading of a CCTV keyframe. Stored on the capture, so a resumed run doesn't pay twice."""
    cap = state["capture"]
    stored = (cap.get("meta") or {}).get("scene_reading")
    if stored:
        return {"scene": stored}
    reading = ctx.llm.vision_structured(SC.SceneReading, Path(cap["media_path"]), system=SC.SCENE_SYSTEM,
                                        prompt=SC.SCENE_PROMPT, purpose="scene_reading").model_dump(mode="json")
    with tx(ctx.conn):
        ctx.conn.execute("UPDATE captures SET meta = ? WHERE id = ?", (dumps({**(cap.get("meta") or {}), "scene_reading": reading}),
                                                                        cap["id"]))
    return {"scene": reading}


@node("check_scene")
def check_scene(state: State, ctx: Ctx):
    cap, loc, reading = state["capture"], state["captured"], state["scene"]
    meta = cap.get("meta") or {}
    frame = meta.get("frame") or {}
    camera_id = cap["device_id"] or "CAMERA"
    zone = loc.get("zone")
    cam = SC.load_cameras(ctx.settings.projects_dir, cap["project_id"]).get(camera_id) or \
        SC.CameraSpec(camera_id=camera_id, zone=zone["code"] if zone else "")
    zname = f"{zone['name']} {zone['code']}" if zone else "an unplaced camera"
    at = f" (clip {frame['stream_t']:.1f} s)" if isinstance(frame.get("stream_t"), (int, float)) else ""
    cite = {"source_type": "camera", "ref_id": cap["id"], "capture_id": cap["id"],
            "locator": f"{camera_id} keyframe {cap['captured_at']}{at}",
            "quote": SC.summarize(reading, camera_id, zname)[:300]}
    if not reading.get("readable", True):
        out = C.Outcome(verdict="unreadable", reasons=["illegible"], citations=[cite],
                        notes=["Keyframe unreadable: scene memory left as it was; nothing is assumed clear."])
        memory, elements, agreement = {"seen": [], "appeared": [], "not_seen": []}, [], None
    else:
        with tx(ctx.conn):
            memory = SC.update_memory(ctx.conn, cap["project_id"], camera_id, loc.get("zone_id"), cap["id"], cap["captured_at"],
                                      reading)
        out, elements, agreement = SC.check_scene(ctx.conn, cap["project_id"], cam, zone, reading, memory, cap["captured_at"],
                                                  cite, ctx.settings.camera_obstruction_zones)
        if memory["appeared"]:
            out.notes.append("New in view: " + ", ".join(r["label"] for r in memory["seen"] if r["item_key"] in memory["appeared"]))
        if memory["not_seen"]:
            out.notes.append("No longer in view (not seen in this keyframe, not confirmed gone): "
                             + ", ".join(r["label"] for r in memory["not_seen"]))
    fields = {"people_count": {"value": reading.get("people_count", 0), "parsed": None, "agreed": None,
                               "agreement_method": "single_reading", "citation": cite}}
    for r in memory["seen"]:
        fields[r["item_key"]] = {"value": r["label"], "parsed": None, "agreed": r["sightings"] >= 2,
                                 "agreement_method": f"seen in {r['sightings']} keyframe(s) since {r['first_seen']}",
                                 "citation": cite}
    el = elements[0] if len(elements) == 1 else None
    # a camera sees a room, not a point: its warnings sit at the middle of the room it covers
    zrow = one(ctx.conn, "SELECT * FROM zones WHERE id = ?", (loc["zone_id"],)) if loc.get("zone_id") else None
    zx, zy = zone_point(zrow) if zrow else (None, None)
    subject = {"zone_id": loc.get("zone_id"), "x": zx, "y": zy, "source": "camera_zone"}
    return {"candidates": [{"type": "observation", "idx": 0, "kind": "scene", "summary": SC.summarize(reading, camera_id, zname),
                            "capture_id": cap["id"], "fields": fields, "lines": [], "element": el,
                            "subject": subject, "scene_agreement": agreement, "tag_match": 1.0 if elements else None,
                            "readable": reading.get("readable", True), "evidence_citations": [cite],
                            "outcome": out.__dict__}]}


@node("check_camera")
def check_camera(state: State, ctx: Ctx):
    cap, loc = state["capture"], state["captured"]
    event = cap["meta"]["camera"]
    kind, label = event["kind"], event.get("label")
    if kind == "people":
        summary = f"People in view: {event['count']} (anonymous count)"
    elif kind == "stationary":
        summary = f"{label.capitalize()} stationary for {event['stationary_seconds']:g} seconds"
    else:
        summary = f"{label.capitalize()} {'seen moving' if event.get('moving') else 'seen'}"
    citation = {"source_type": "camera", "ref_id": cap["id"], "capture_id": cap["id"],
                "locator": f"{event['camera_id']} at {event['observed_at']}",
                "quote": f"{summary}. Zone {event['zone_code']}. {event['samples']} supporting samples."}
    out = C.Outcome(verdict="seen")
    if (kind == "stationary" and label in OBSTRUCTION_CLASSES
            and event["zone_code"] in ctx.settings.camera_obstruction_zones and event["confidence"] >= 0.60):
        out.verdict = "possible_obstruction"
        out.reasons.append("needs_info")
        out.flag("CAMERA_POSSIBLE_OBSTRUCTION", "warning",
                 f"{summary} in monitored zone {event['zone_code']}.",
                 [citation], "Check the zone before taking action.")
    keys = ("zone_code", "label", "count", "box", "moving", "stationary_seconds", "samples")
    fields = {key: {"value": event[key], "parsed": None, "agreed": True, "agreement_method": "camera_samples",
                    "citation": citation} for key in keys if key in event}
    return {"candidates": [{"type": "observation", "idx": 0, "kind": "camera", "summary": summary,
                            "capture_id": cap["id"], "fields": fields, "lines": [],
                            "subject": {"zone_id": loc["zone_id"], "source": "camera_zone"},
                            "detector_score": event["confidence"], "evidence_citations": [citation],
                            "outcome": out.__dict__}]}


@node("transcribe")
def transcribe(state: State, ctx: Ctx):
    cap = state["capture"]
    existing = rows(ctx.conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = 'transcript' ORDER BY seq", (cap["id"],))
    if existing:
        return {"spans": existing}
    wav = to_wav16k(Path(cap["media_path"]), ctx.settings.media_dir / "wav" / f"{cap['id']}.wav")
    tr = ctx.llm.transcribe(wav)
    timeline = (cap.get("meta") or {}).get("timeline", [])
    items = [{"text": s.text, "t_start_ms": int(s.start * 1000), "t_end_ms": int(s.end * 1000),
              "speaker_role": _role_for(s.start, s.end, timeline) if timeline else None} for s in tr.segments if s.text]
    return {"spans": _store_spans(ctx, cap, "transcript", items, ctx.settings.model_transcribe)}


@node("segment_text")
def segment_text(state: State, ctx: Ctx):
    cap = state["capture"]
    script = (cap.get("meta") or {}).get("segments")
    if script:  # scripted seed capture: segments carry roles and script times
        items = [{"text": s["text"], "t_start_ms": s.get("t_start_ms"), "t_end_ms": s.get("t_end_ms"),
                  "speaker_role": s.get("role")} for s in script]
    else:
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", cap.get("text") or "") if p.strip()]
        items = [{"text": p} for p in parts]
    return {"spans": _store_spans(ctx, cap, "text", items, "typed" if not script else "script")}


@node("extract_decisions")
def extract_decisions(state: State, ctx: Ctx):
    cap, captured = state["capture"], state["captured"]
    segs = _local(state["spans"], "S")
    if not segs:
        return {"passes": []}
    where = captured["zone"]["name"] + " " + captured["zone"]["code"] if captured.get("zone") else "unknown"
    context = (f"Recording: {cap.get('title') or 'site capture'}; recorded at {cap['captured_at']}; "
               f"recorder was in: {where}.")
    prompt = transcript_prompt(segs, context)
    a = ctx.llm.structured(TranscriptExtraction, system=EXTRACT_SYSTEM, user=prompt, purpose="extract_decisions", variant="a")
    passes = [a.model_dump()]
    if getattr(ctx.settings, "agreement_passes", 2) >= 2:
        try:
            b = ctx.llm.structured(TranscriptExtraction, system=EXTRACT_SYSTEM_B, user=prompt, purpose="extract_decisions_check",
                                   variant="b")
            passes.append(b.model_dump())
        except LLMUnavailable as exc:  # the check pass is optional; without it agreement is unknown, not 1.0
            log.warning("second extraction pass unavailable: %s", exc)
    return {"passes": passes}


def _key(d: dict[str, Any]) -> tuple[str, str]:
    return (norm_code(d.get("element_ref") or d.get("material_ref") or ""), d.get("change_kind") or "")


def _agreement(a: dict[str, Any], others: list[dict[str, Any]], unit: str | None) -> float | None:
    if not others:
        return None
    partner = next((b for b in others if _key(b) == _key(a)), None)
    if partner is None:
        return 0.0
    checks = [(norm_code(a.get("element_ref") or a.get("material_ref") or ""),
               norm_code(partner.get("element_ref") or partner.get("material_ref") or "")),
              (a.get("change_kind"), partner.get("change_kind")),
              (a.get("attribute"), partner.get("attribute"))]
    va = parse_value(a.get("to_value") or "", unit, allow_unitless=True)
    vb = parse_value(partner.get("to_value") or "", unit, allow_unitless=True)
    checks.append((va.value if va else None, vb.value if vb else None))
    checks.append((simplify_text(a.get("target_zone_ref") or ""), simplify_text(partner.get("target_zone_ref") or "")))
    return sum(1 for x, y in checks if x == y) / len(checks)


@node("ground_decisions")
def ground_decisions(state: State, ctx: Ctx):
    cap = state["capture"]
    spans = _by_local(_local(state["spans"], "S"))
    passes = state.get("passes") or []
    if not passes:
        return {"candidates": []}
    main, others = passes[0]["decisions"], [d for p in passes[1:] for d in p["decisions"]]
    cands = []
    for i, d in enumerate(main):
        attr = d.get("attribute")
        unit = unit_for(attr) if attr and attributes().get(attr, {}).get("kind") == "number" else None
        filled, grounded, cleared, cites = 0, 0, [], []

        def check(field: str, ev_field: str) -> bool:
            nonlocal filled, grounded
            if not d.get(field):
                return False
            filled += 1
            g = ground_evidence(d.get(ev_field), spans)
            if g.ok and field in {"element_ref", "material_ref"} and re.search(r"\d", d[field]) \
                    and not code_in_text(d[field], spans[g.span_id]["text"]):
                cleared.append({"field": field, "value": d.get(field), "why": "code not in the recording"})
                return False
            if g.ok:
                grounded += 1
                cites.append(span_citation(spans[g.span_id], cap, g.quote))
                return True
            cleared.append({"field": field, "value": d.get(field), "why": g.reason})
            return False

        element_ok = check("element_ref", "element_evidence")
        material_ok = check("material_ref", "material_evidence")
        # 'one metre north' / 'a bit to the left': a direction is a move within the room, not a place on the plan
        if d.get("target_zone_ref") and _DIRECTION_ONLY.match(d["target_zone_ref"]):
            d = {**d, "target_zone_ref": None, "target_evidence": None}
        target_ok = check("target_zone_ref", "target_evidence")
        reason_ok = check("reason", "reason_evidence")
        role_ok = check("decided_by_role", "role_evidence")
        to_parsed, value_span = None, None
        # a move's destination is target_zone_ref; a to_value with no number in it ('the spine corridor, by the riser
        # door') is the model restating the target, not a value, so it is neither checked nor counted against the move
        move_text = d["change_kind"] == "move" and d.get("to_value") and parse_value(d["to_value"], None) is None
        if d.get("to_value") and not move_text:
            filled += 1
            unit_hint = unit or (unit_for(attr) if attr else None)
            g, pv = ground_value(d["to_value"], d.get("value_evidence"), spans, unit_hint)
            if g.ok and pv is not None:
                grounded += 1
                to_parsed = {"value": pv.value, "unit": pv.unit, "raw": pv.raw}
                value_span = spans[g.span_id]
                cites.append(span_citation(value_span, cap, g.quote))
            else:
                cleared.append({"field": "to_value", "value": d["to_value"], "why": g.reason})
        # a product change with a verified value but no attribute: the unit heard in the recording names the
        # attribute when exactly one attribute uses it ('1600 kilowatt' -> cooling_kW). Otherwise it stays null.
        if not attr and d["change_kind"] in {"substitute", "requirement"} and to_parsed and to_parsed["unit"]:
            by_unit = [k for k, a in attributes().items() if a.get("kind") == "number" and a.get("unit") == to_parsed["unit"]]
            if len(by_unit) == 1:
                attr = by_unit[0]
                unit = unit_for(attr)
        # a quote's speaker label backs the role even if the model only named the role
        if not role_ok and cites:
            first = next((c for c in cites if c.get("speaker_role")), None)
            if first and d.get("decided_by_role") and norm_code(first["speaker_role"]) == norm_code(d["decided_by_role"]):
                role_ok = True
        # an install whose item the model left out ('2 socket outlets lagane padenge, 16 amp wale'): code reads it from
        # the line that holds the verified quantity, from the closed item list only. Two item types there -> still unclear.
        material, material_from = (d.get("material_ref"), "model") if material_ok else (None, None)
        if d["change_kind"] == "install" and not material and not element_ok and value_span is not None:
            material = item_in_line(value_span["text"])
            material_from = "quoted_line" if material else None
        uniq = {c["ref_id"] + (c["quote"] or ""): c for c in cites}
        cands.append({
            "type": "decision", "idx": i, "capture_id": cap["id"], "project_id": cap["project_id"],
            "observed_at": cap["captured_at"],
            "summary": d["summary"], "change_kind": d["change_kind"], "attribute": attr,
            "element_ref": d.get("element_ref") if element_ok else None,
            "element_ref_raw": d.get("element_ref"),
            "material_ref": material, "material_from": material_from,
            "target_zone_ref": d.get("target_zone_ref") if target_ok else None,
            "target_zone_ref_raw": d.get("target_zone_ref") if target_ok else None,
            "from_value": d.get("from_value"), "to_value": d.get("to_value") if to_parsed else None, "to_parsed": to_parsed,
            "is_delta": d.get("is_delta", False), "reason": d.get("reason") if reason_ok else None,
            "decided_by_role": d.get("decided_by_role") if role_ok else None,
            "refers_to_here": d.get("refers_to_here", False), "is_final": d.get("is_final", True),
            "reverses_previous": d.get("reverses_previous", False),
            "evidence_citations": list(uniq.values()), "cleared": cleared,
            "grounding": (grounded / filled) if filled else 0.0,
            "agreement": _agreement(d, others, unit or (unit_for(attr) if attr else None)),
        })
    return {"candidates": cands}


@node("resolve_decisions")
def resolve_decisions(state: State, ctx: Ctx):
    conn, captured, pid = ctx.conn, state["captured"], state["project_id"]
    out = []
    for c in state.get("candidates", []):
        em = resolve_element(conn, pid, c["element_ref"]) if c["element_ref"] else None
        c["element"] = em.record if em else None
        c["element_match_method"] = em.method if em else "none"
        c["element_match_score"] = em.score if em else 0.0
        c["element_candidates"] = em.candidates if em else []
        raw = c.get("element_ref_raw") or ""
        c["vague"] = bool(raw and not em.ok and (VAGUE_WORDS.search(raw) or len(raw.split()) <= 2 and not re.search(r"\d", raw))) \
            if em else not c.get("material_ref")
        # an install names a new item, not an order line: it is matched against the whole inventory in checks
        found = identify_item(strip_count(c["material_ref"])) if c["change_kind"] == "install" and c.get("material_ref") else None
        c["item_type"] = found[0] if found else None
        if c["element"] is None and c.get("material_ref") and c["change_kind"] != "install":
            mm = resolve_material(conn, pid, c["material_ref"])
            c["order_line"] = mm.record
            c["order_match_method"], c["order_match_score"] = mm.method, mm.score
            if mm.method == "ambiguous":
                c["element_match_method"], c["element_candidates"] = "ambiguous", []
        else:
            c["order_line"] = None
        tz = resolve_target_zone(conn, pid, c["target_zone_ref"]) if c.get("target_zone_ref") else None
        c["target_zone"] = tz.record if tz else None
        c["target_match_method"] = tz.method if tz else None
        c["target_landmarks"] = tz.candidates if tz and tz.method == "relative" else []

        # subject location: what the decision is about (element > named room > where recorded)
        subj = {"zone_id": None, "x": None, "y": None, "source": "none"}
        if c["change_kind"] == "move" and c["target_zone"]:
            z = c["target_zone"]
            if captured.get("zone_id") == z["id"] and captured.get("x") is not None:
                subj = {"zone_id": z["id"], "x": captured["x"], "y": captured["y"], "source": "zone_ref"}
            else:
                x, y = zone_point(z)
                subj = {"zone_id": z["id"], "x": round(x, 2), "y": round(y, 2), "source": "zone_ref"}
        elif c["element"]:
            pos = element_position(conn, c["element"])
            subj = {"zone_id": pos["zone_id"], "x": pos["x"], "y": pos["y"], "source": "element_ref"}
        elif captured.get("zone_id") and (c["refers_to_here"] or not c.get("element_ref_raw") or c.get("material_ref") or c["vague"]):
            subj = {"zone_id": captured["zone_id"], "x": captured.get("x"), "y": captured.get("y"), "source": "capture"}
            if subj["x"] is None:
                z = one(conn, "SELECT polygon FROM zones WHERE id = ?", (captured["zone_id"],))
                subj["x"], subj["y"] = (round(v, 2) for v in zone_point(z))
        # the room picked in the app vs the room said: 'In Hall B, we have to install 2 socket outlets', sent with
        # Mechanical Plant still picked (voice eval V09). When the decision's own lines name exactly one other room,
        # the decision goes where it was said, and a person is asked to check (LOCATION_MISMATCH).
        c["room_said"] = None
        if subj["source"] == "capture" and not c["refers_to_here"]:
            ids = {s["ref_id"] for s in c.get("evidence_citations") or [] if s.get("source_type") == "span"}
            lines = " ".join(r["text"] for r in rows(conn, f"SELECT text FROM spans WHERE id IN ({','.join('?' * len(ids))})",
                                                     list(ids))) if ids else ""
            said = rooms_named(conn, pid, lines)
            if len(said) == 1 and said[0]["id"] != captured.get("zone_id"):
                x, y = zone_point(said[0])
                c["room_said"] = {"said_zone": said[0]["id"], "captured_zone": captured["zone_id"]}
                subj = {"zone_id": said[0]["id"], "x": round(x, 2), "y": round(y, 2), "source": "zone_ref"}
        c["subject"] = subj

        # LOCATION_MISMATCH when speech points at *here* and the named element is elsewhere, or names another room
        c["location_mismatch"] = None
        if c["refers_to_here"] and c["element"] and captured.get("zone_id"):
            pos = element_position(conn, c["element"])
            if pos["zone_id"] and pos["zone_id"] != captured["zone_id"]:
                c["location_mismatch"] = {"element_zone": pos["zone_id"], "captured_zone": captured["zone_id"]}
        c["nearby_hint"] = None
        if c["element"] is None and captured.get("x") is not None:
            near = nearest_elements(conn, pid, captured["x"], captured["y"], radius=4.0)
            if near:
                c["nearby_hint"] = {"tag": near[0][1]["tag"], "distance_m": near[0][0]}
        out.append(c)
    return {"candidates": out}


def _value_from_quoted_line(conn: sqlite3.Connection, c: dict[str, Any]) -> dict[str, Any] | None:
    """The model sometimes records 'SB1 stays at 50KA, confirmed' as an `other` decision with no value (voice eval
    V10, 1 run in 2). Code reads the value from the line the decision quotes, only if that line holds exactly one
    value with a unit, and only for a change with no target and no item. It is used for one thing: deciding whether
    the decision just confirms what is drawn, so it can only remove a decision, never add or change one."""
    if c["change_kind"] not in {"substitute", "requirement", "other"} or c.get("target_zone_ref") or c.get("material_ref"):
        return None
    ids = {s["ref_id"] for s in c.get("evidence_citations") or [] if s.get("source_type") == "span"}
    texts = [r["text"] for r in rows(conn, f"SELECT text FROM spans WHERE id IN ({','.join('?' * len(ids))})", list(ids))] if ids else []
    vals = {(v.value, v.unit): v for t in texts for v in parse_values(t) if v.unit}
    if len(vals) != 1:
        return None
    v = next(iter(vals.values()))
    return {"value": v.value, "unit": v.unit, "raw": v.raw}


def _confirms_current(conn: sqlite3.Connection, c: dict[str, Any]) -> bool:
    """'SB-1 stays at 50 kA': the value said is what the element is already drawn as, nobody is reversing anything,
    and no open decision changes that attribute. That's a confirmation, not a decision (eval C25). A reversal like
    'keep SB-2 at 50 kA' after a 35 kA substitution is NOT one: the open substitution keeps it a decision (gap 1)."""
    el, val = c.get("element"), c.get("to_parsed") or _value_from_quoted_line(conn, c)
    if (not el or not val or not val.get("unit") or c.get("reverses_previous") or not c.get("is_final", True)
            or c["change_kind"] not in {"substitute", "requirement", "other"}):
        return False
    design = el.get("design") or {}
    attrs = [c["attribute"]] if c.get("attribute") else [k for k in design if unit_for(k) == val["unit"]]
    if len(attrs) != 1 or attrs[0] not in design:
        return False
    attr = attrs[0]
    said = convert(val["value"], val["unit"], unit_for(attr))
    try:
        drawn = float(design[attr])
    except (TypeError, ValueError):
        return False
    if said is None or abs(said - drawn) > 1e-9:
        return False
    return one(conn, "SELECT 1 FROM decisions WHERE element_id = ? AND attribute = ? AND status NOT IN ('rejected', 'superseded')",
               (el["id"], attr)) is None


@node("check_decisions")
def check_decisions(state: State, ctx: Ctx):
    out = []
    for c in state.get("candidates", []):
        if _confirms_current(ctx.conn, c):
            log.info("not recorded as a decision: '%s' confirms %s as drawn", c["summary"], c["element"]["tag"])
            continue
        o = C.check_decision(ctx.conn, c)
        if c.get("location_mismatch"):
            z_el = one(ctx.conn, "SELECT name, code FROM zones WHERE id = ?", (c["location_mismatch"]["element_zone"],))
            z_cap = one(ctx.conn, "SELECT name, code FROM zones WHERE id = ?", (c["location_mismatch"]["captured_zone"],))
            o.flag("LOCATION_MISMATCH", "warning",
                   f"Speaker says '{c['element']['tag']}' is here ({z_cap['name']} {z_cap['code']}), but it's drawn in "
                   f"{z_el['name']} {z_el['code']}.", c["evidence_citations"], "Check which one is right before acting.",
                   c["element"]["id"])
        if c.get("room_said"):
            z_said = one(ctx.conn, "SELECT name, code FROM zones WHERE id = ?", (c["room_said"]["said_zone"],))
            z_cap = one(ctx.conn, "SELECT name, code FROM zones WHERE id = ?", (c["room_said"]["captured_zone"],))
            o.flag("LOCATION_MISMATCH", "warning",
                   f"The speaker names {z_said['name']} {z_said['code']}, but this was sent from {z_cap['name']} "
                   f"{z_cap['code']}. It is placed in {z_said['name']} {z_said['code']}, as said.",
                   c["evidence_citations"], "Check the room before acting on it.", None)
        c["outcome"] = o.__dict__
        out.append(c)
    return {"candidates": out}


# ------------------------------------------------------------------ nodes: photos

def _reading_lines(text: str) -> list[dict[str, Any]]:
    if not text or text.strip().upper() == "NO_TEXT":
        return []
    return [{"text": ln.strip()} for ln in text.splitlines() if ln.strip()]


@node("read_photo")
def read_photo(state: State, ctx: Ctx):
    cap = state["capture"]
    first = rows(ctx.conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = 'ocr_verbatim' ORDER BY seq", (cap["id"],))
    if not first:
        txt = ctx.llm.vision_text(Path(cap["media_path"]), system=VERBATIM_SYSTEM, prompt=VERBATIM_PROMPT,
                                  purpose="photo_verbatim", variant="a")
        first = _store_spans(ctx, cap, "ocr_verbatim", _reading_lines(txt), ctx.settings.model_vision)
    second = rows(ctx.conn, "SELECT * FROM spans WHERE capture_id = ? AND kind = 'ocr_second' ORDER BY seq", (cap["id"],))
    if not second:
        try:
            txt2 = ctx.llm.vision_text(Path(cap["media_path"]), system=VERBATIM_SYSTEM, prompt=SECOND_READING_PROMPT,
                                       purpose="photo_second_reading", variant="b")
            second = _store_spans(ctx, cap, "ocr_second", _reading_lines(txt2), ctx.settings.model_vision)
        except LLMUnavailable as exc:
            log.warning("second photo reading unavailable: %s", exc)
            second = []
    return {"spans": first, "reading2": second}


@node("extract_photo")
def extract_photo(state: State, ctx: Ctx):
    lines = _local(state["spans"], "L")
    if not lines:
        return {"photo": {"doc_kind": "unreadable", "fields": [], "lines": [], "illegible": ["all text"]}}
    px = ctx.llm.structured(PhotoExtraction, system=PHOTO_EXTRACT_SYSTEM, user=photo_prompt(lines), purpose="extract_photo")
    return {"photo": px.model_dump()}


DELIVER_TO = re.compile(r"\b(?:deliver(?:ed)?|ship)\s+to\s*[:\-]\s*(.+)", re.I)


def _value_in_quote(value: str, quote: str) -> bool:
    return norm_code(value) in norm_code(quote) if value and quote else False


@node("ground_photo")
def ground_photo(state: State, ctx: Ctx):
    cap, px = state["capture"], state.get("photo") or {}
    lines = _by_local(_local(state["spans"], "L"))
    second = state.get("reading2") or []
    filled = grounded = 0
    cites: list[dict[str, Any]] = []
    fields: dict[str, dict[str, Any]] = {}
    illegible = list(px.get("illegible") or [])

    def g(value: str | None, ev: dict | None) -> dict | None:
        nonlocal filled, grounded
        if not value:
            return None
        filled += 1
        r = ground_evidence(ev, lines)
        # the value must be printed in the reading line itself, character for character after cleanup
        if r.ok and _value_in_quote(value, lines[r.span_id]["text"]):
            grounded += 1
            c = span_citation(lines[r.span_id], cap, r.quote)
            cites.append(c)
            return c
        return None

    for f in px.get("fields", []):
        c = g(f["value"], f.get("evidence"))
        if c is None:
            illegible.append(f"{f['attribute']} (not traceable to the reading)")
            continue
        agreed, how = appears_in_reading(f["value"], second) if second else (False, "no second reading")
        unit = unit_for(f["attribute"])
        parsed = parse_value(f["value"], unit, allow_unitless=False) if unit else None
        fields[f["attribute"]] = {"value": f["value"], "agreed": agreed, "agreement_method": how, "citation": c,
                                  "parsed": {"value": parsed.value, "unit": parsed.unit} if parsed else None}
    out_lines = []
    for ln in px.get("lines", []):
        c = g(ln.get("model_no") or ln.get("description"), ln.get("evidence"))
        if c is None:
            continue
        qty = parse_value(ln.get("qty") or "", None) if ln.get("qty") else None
        qty_agreed = bool(qty) and any(re.search(rf"(?<![\d.]){re.escape(f'{qty.value:g}')}(?![\d.])", s["text"]) for s in second) \
            if second else False
        out_lines.append({**ln, "citations": [c], "qty_parsed": {"value": qty.value, "unit": qty.unit} if qty else None,
                          "qty_agreed": qty_agreed})
    po = px.get("po_number") if g(px.get("po_number"), px.get("po_evidence")) else None
    dn = px.get("delivery_note_no") if g(px.get("delivery_note_no"), px.get("dn_evidence")) else None
    tag = px.get("element_tag") if g(px.get("element_tag"), px.get("tag_evidence")) else None
    tag_el = resolve_element(ctx.conn, cap["project_id"], tag).record if tag else None
    # a delivery note's own "Deliver to:" line, read by code, and only if the second reading has it too
    deliver_to = None
    for sp in lines.values():
        m = DELIVER_TO.search(sp["text"])
        if m and second and appears_in_reading(m.group(1).strip(), second)[0]:
            deliver_to = {"text": m.group(1).strip(), "citation": span_citation(sp, cap, sp["text"])}
            break
    critical = [f for a, f in fields.items() if a in C.CRITICAL_PHOTO_ATTRS] + [{"agreed": ln["qty_agreed"]} for ln in out_lines]
    cand = {"type": "observation", "idx": 0, "capture_id": cap["id"], "project_id": cap["project_id"],
            "kind": px.get("doc_kind", "other"), "fields": fields, "lines": out_lines, "po_number": po,
            "delivery_note_no": dn, "tag_element": tag_el, "illegible": illegible, "captured": state["captured"],
            "deliver_to": deliver_to,
            "evidence_citations": list({c["ref_id"]: c for c in cites}.values()),
            "grounding": (grounded / filled) if filled else 0.0,
            "agreement": (sum(1 for f in critical if f["agreed"]) / len(critical)) if critical and second else (0.0 if critical else None),
            "manufacturer": px.get("manufacturer")}
    return {"candidates": [cand]}


@node("check_photo")
def check_photo(state: State, ctx: Ctx):
    out = []
    for c in state.get("candidates", []):
        if c["kind"] == "nameplate" or (c["kind"] == "label" and c["fields"]):
            o = C.check_nameplate(ctx.conn, c)
        elif c["kind"] == "delivery_note":
            o = C.check_delivery_note(ctx.conn, c)
        else:
            o = C.Outcome(verdict="needs_info")
            o.flag("ILLEGIBLE", "warning", "No usable text could be read from this photo. Nothing is assumed.",
                   c["evidence_citations"], "Retake the photo: closer, steady, less glare.")
            o.action("retake_photo", "Retake the photo", {"unclear": "all text"}, c["evidence_citations"], "retake_photo")
            o.reasons.append("illegible")
        linked = next((lk for lk in o.links if lk["to_type"] == "element"), None)
        el = get_element(ctx.conn, linked["to_id"]) if linked else c.get("tag_element")
        cap = c["captured"]
        if el:
            pos = element_position(ctx.conn, el)
            c["subject"] = {"zone_id": pos["zone_id"], "x": pos["x"], "y": pos["y"], "source": "element_ref"}
        else:
            c["subject"] = {"zone_id": cap.get("zone_id"), "x": cap.get("x"), "y": cap.get("y"),
                            "source": "capture" if cap.get("zone_id") else "none"}
        c["element"] = el
        c["link_method"] = linked["method"] if linked else ("tag" if c.get("tag_element") else "none")
        c["outcome"] = o.__dict__
        out.append(c)
    return {"candidates": out}


# ------------------------------------------------------------------ scoring + persistence

REQUIRED = {"move": ["element_or_material", "target_zone"], "substitute": ["element_or_material", "attribute", "to_value"],
            "install": ["item", "to_value"],
            "requirement": ["element_or_material", "attribute", "to_value"], "quantity": ["element_or_material", "to_value"],
            "other": ["element_or_material"]}
# Flags about a capture itself rather than the site: the room brief and counts keep them apart from site issues.
CAPTURE_FLAGS = ("NOT_READ", "PROCESSING_FAILED")


def _not_read_reason(exc: BaseException) -> str | None:
    """Plain words for 'no model could read this', or None for a real error. LLMUnavailable covers a missing key,
    AMBER_LLM_MODE=off, a replay miss and a model service that didn't answer (llm.py wraps those)."""
    while exc is not None and not isinstance(exc, LLMUnavailable):
        exc = exc.__cause__ or exc.__context__
    if exc is None:
        return None
    text = str(exc)
    if "replay mode" in text:
        return "this server runs on recorded model answers (replay mode) and has none for this input"
    if "not set" in text or "turned off" in text:
        return "no model is set up on this server"
    return "the model service didn't answer (key, quota or network)"


LOC_SCORE = {"element_ref": 1.0, "zone_ref": 0.85, "qr": 1.0, "tap": 0.8, "picker": 0.7, "capture": 0.6, "none": 0.0}


_DIRECTION_ONLY = re.compile(r"^\s*(?:the\s+|to\s+the\s+|towards?\s+the\s+)?(?:north|south|east|west|left|right|front|back|"
                             r"forwards?|backwards?)(?:\s*(?:wards?|side))?\s*$", re.I)


@node("score")
def score_node(state: State, ctx: Ctx):
    thr = ctx.settings.confirm_threshold
    out = []
    for c in state.get("candidates", []):
        o = c["outcome"]
        gates: list[tuple[str, float, str]] = []
        if c["type"] == "decision":
            have = {"element_or_material": bool(c.get("element") or c.get("order_line")),
                    "target_zone": bool(c.get("target_zone")), "attribute": bool(c.get("attribute")),
                    "to_value": c.get("to_parsed") is not None,
                    "item": bool(c.get("item_type") or c.get("element"))}
            req = REQUIRED.get(c["change_kind"], ["element_or_material"])
            if c["change_kind"] == "move" and not c.get("target_zone_ref_raw"):
                req = ["element_or_material"]  # relative move within the room
            completeness = sum(have[r] for r in req) / len(req)
            inv = c.get("inventory") or {}
            id_match = method_score(c["element_match_method"]) if c.get("element") else (
                c.get("order_match_score", 0.0) if c.get("order_line") else (0.4 if c["element_match_method"] == "ambiguous" else 0.0))
            if c["change_kind"] == "install" and not c.get("element"):
                # a named item type from the closed vocabulary; 0.95 when it also matched an inventory line exactly
                id_match = 0.95 if inv.get("matches") else (0.8 if c.get("item_type") else 0.0)
            comps = {"id_match": id_match, "grounding": c["grounding"], "completeness": completeness,
                     "agreement": c.get("agreement"), "location": LOC_SCORE.get(c["subject"]["source"], 0.0)}
            if any(x["field"] in {"element_ref", "to_value", "material_ref"} for x in c["cleared"]):
                gates.append(("key_field_not_in_recording", 0.5, "needs_info"))
            if c["element_match_method"] == "ambiguous":
                gates.append(("ambiguous_reference", 0.45, "ambiguous"))
            if c["change_kind"] == "install" and inv.get("status") in {"unclear_item", "needs_size", "needs_quantity"}:
                gates.append(("install_item_unclear", 0.5, "needs_info"))
            if c.get("vague") and not c.get("element") and not c.get("order_line"):
                gates.append(("vague_instruction", 0.3, "needs_info"))
            if not c.get("is_final", True):
                gates.append(("not_a_final_decision", 0.6, "low_confidence"))
        elif c["kind"] == "camera":
            comps = {"detector": c["detector_score"]}
        elif c["kind"] == "scene":
            # temporal agreement: the share of what this keyframe shows that an earlier keyframe showed too
            comps = {"agreement": c["scene_agreement"], "location": LOC_SCORE["zone_ref"], "id_match": c["tag_match"]}
            if not c["readable"]:
                gates.append(("unreadable_keyframe", 0.3, "illegible"))
        else:
            comps = {"id_match": method_score(c.get("link_method")), "grounding": c["grounding"],
                     "completeness": 1.0 if (c["fields"].get("model_no") or c["lines"]) else 0.3,
                     "agreement": c.get("agreement"), "location": LOC_SCORE.get(c["captured"].get("source") or "none", 0.0)}
            if "illegible" in o["reasons"]:
                gates.append(("unreadable_critical_field", 0.5, "illegible"))
        # the site disagrees with the records (wrong unit, spec conflict, 'here' but drawn elsewhere, short
        # delivery): a confident reading of a mismatch is still a mismatch, so a person always sees it
        if any(f["code"] in C.MISMATCH_CODES for f in o["flags"]) and "mismatch" not in o["reasons"]:
            o["reasons"].append("mismatch")
        s = score(ScoreInput(comps, gates, o["approval_required"], list(o["reasons"])), thr)
        c["score"] = s.__dict__
        if c["type"] == "decision":
            if o["verdict"] == "conflict" or "contradiction" in o["reasons"]:
                status = "conflicts"
            elif s.status_hint == "confident" and not o["reasons"]:
                status = "recorded"
            else:
                status = "needs_review"
            c["status"] = status
        out.append(c)
    return {"candidates": out}


def _insert_flag(conn: sqlite3.Connection, pid: str, f: dict[str, Any], cand: dict[str, Any], subject_type: str,
                 subject_id: str, run_id: str, sc: dict[str, Any], fallback: list[dict[str, Any]]) -> str | None:
    key = f.get("dedupe_key") or f"{f['code']}:{cand['capture_id']}:{cand['idx']}:{f.get('element_id') or ''}:{f['message'][:60]}"
    if conn.execute("SELECT 1 FROM flags WHERE dedupe_key = ?", (key,)).fetchone():
        return None
    fid = next_id(conn, "FLG")
    subj = cand.get("subject") or {}
    el = get_element(conn, f["element_id"]) if f.get("element_id") else None
    x, y, z = subj.get("x"), subj.get("y"), subj.get("zone_id")
    if el is not None and f["code"] in {"WRONG_ITEM_AT_LOCATION", "DECISION_CONFLICTS_SPEC", "OBSERVED_SPEC_CONFLICT",
                                         "CONTRADICTORY_DECISIONS", "SCHEDULE_ZONE_STALE"}:
        pos = element_position(conn, el)
        x, y, z = pos["x"], pos["y"], pos["zone_id"]
    conn.execute("INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, element_id, message, "
                 "suggested_action, subject_zone_id, subject_x, subject_y, confidence, needs_human, needs_human_reason, citations, "
                 "run_id, created_at, dedupe_key) VALUES (?,?,?,?, 'open', ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (fid, pid, f["code"], f["severity"], subject_type, subject_id, f.get("element_id"), f["message"],
                  f.get("suggested_action"), z, x, y, sc["confidence"], 1, sc["reason"] or "review",
                  dumps([c for c in f["citations"] if c] or fallback), run_id, now_iso(), key))
    return fid


@node("persist")
def persist(state: State, ctx: Ctx):
    conn, pid, run_id = ctx.conn, state["project_id"], state["run_id"]
    cap = state["capture"]
    made = {"decisions": [], "observations": [], "flags": [], "actions": []}
    with tx(conn):
        for c in state.get("candidates", []):
            o, sc = c["outcome"], c["score"]
            subj = c.get("subject") or {}
            el = c.get("element")
            cites = [x for x in (c.get("evidence_citations", []) + o["citations"]) if x]
            cites = list({(x.get("source_type"), x.get("ref_id"), x.get("quote")): x for x in cites}.values())
            if not cites:
                cites = [{"source_type": "capture", "ref_id": cap["id"], "locator": cap.get("title") or cap["id"],
                          "quote": (cap.get("text") or cap.get("title") or "capture")[:200]}]
            if c["type"] == "decision":
                key = f"{cap['id']}:{c['idx']}"
                row = conn.execute("SELECT id FROM decisions WHERE dedupe_key = ?", (key,)).fetchone()
                if row:
                    made["decisions"].append(row[0])
                    continue
                did = next_id(conn, "DEC")
                to_value = (f"{c['to_parsed']['value']:g} {c['to_parsed']['unit'] or ''}".strip() if c.get("to_parsed") else None)
                conn.execute(
                    "INSERT INTO decisions(id, project_id, capture_id, element_id, element_ref, change_kind, attribute, from_value, "
                    "to_value, unit, target_zone_id, reason, decided_by_role, observed_at, status, verdict, summary, "
                    "subject_zone_id, subject_x, subject_y, subject_loc_source, confidence, confidence_breakdown, needs_human, "
                    "needs_human_reason, citations, run_id, created_at, dedupe_key) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (did, pid, cap["id"], el["id"] if el else None, c.get("element_ref_raw") or c.get("material_ref"),
                     c["change_kind"], c.get("attribute"), c.get("from_value"), to_value,
                     c["to_parsed"]["unit"] if c.get("to_parsed") else None,
                     c["target_zone"]["id"] if c.get("target_zone") else None, c.get("reason"), c.get("decided_by_role"),
                     cap["captured_at"], c["status"], o["verdict"], c["summary"], subj.get("zone_id"), subj.get("x"),
                     subj.get("y"), subj.get("source"), sc["confidence"],
                     dumps({**sc["breakdown"], "cleared_fields": c["cleared"], "material_from": c.get("material_from"), "notes": o["notes"],
                            "comparisons": o.get("comparisons", [])}),
                     int(sc["needs_human"]), sc["reason"], dumps(cites), run_id, now_iso(), key))
                made["decisions"].append(did)
                subject_type, subject_id = "decision", did
                if c.get("order_line"):
                    o["links"].append({"to_type": "order_line", "to_id": c["order_line"]["id"], "relation": "changes",
                                       "method": c.get("order_match_method"), "score": c.get("order_match_score")})
            else:
                key = f"{cap['id']}:obs:{c['idx']}"
                row = conn.execute("SELECT id FROM observations WHERE dedupe_key = ?", (key,)).fetchone()
                if row:
                    made["observations"].append(row[0])
                    continue
                oid = next_id(conn, "OBS")
                claims = [{"attribute": a, "value": f["value"], "parsed": f["parsed"], "agreed": f["agreed"],
                           "agreement_method": f["agreement_method"], "citation": f["citation"]} for a, f in c["fields"].items()]
                for ln in c["lines"]:
                    claims.append({"attribute": "delivery_line", "value": ln.get("model_no") or ln.get("description"),
                                   "qty": ln.get("qty_parsed"), "agreed": ln.get("qty_agreed"),
                                   "order_lines": [al["order_line"]["id"] for al in ln.get("allocations", [])],
                                   "citation": ln["citations"][0]})
                summary = c.get("summary") or {"nameplate": f"Nameplate {c['fields'].get('model_no', {}).get('value', '(model unreadable)')}",
                           "delivery_note": f"Delivery note {c.get('delivery_note_no') or ''} for {c.get('po_number') or 'unknown PO'}"
                           }.get(c["kind"], f"{c['kind']} photo")
                conn.execute(
                    "INSERT INTO observations(id, project_id, capture_id, kind, element_id, claims, summary, subject_zone_id, "
                    "subject_x, subject_y, subject_loc_source, confidence, confidence_breakdown, needs_human, needs_human_reason, "
                    "citations, run_id, created_at, dedupe_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, pid, cap["id"], c["kind"], el["id"] if el else None, dumps(claims), summary, subj.get("zone_id"),
                     subj.get("x"), subj.get("y"), subj.get("source"), sc["confidence"],
                     dumps({**sc["breakdown"], "verdict": o["verdict"], "notes": o["notes"], "comparisons": o.get("comparisons", [])}), int(sc["needs_human"]),
                     sc["reason"], dumps(cites), run_id, now_iso(), key))
                made["observations"].append(oid)
                subject_type, subject_id = "observation", oid
                for ln in c["lines"]:
                    for al in ln.get("allocations", []):
                        ol = al["order_line"]
                        where = c.get("delivery_location") or {}
                        conn.execute("INSERT OR IGNORE INTO delivery_lines(id, project_id, note_no, po_number, line_no, model_no, "
                                     "description, qty_received, unit, received_at, capture_id, citation, zone_id, located_by) "
                                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                     (f"{pid}:{cap['id']}/{ol['po_number']}/{ol['line_no']}", pid, c.get("delivery_note_no") or cap["id"],
                                      ol["po_number"], ol["line_no"], ln.get("model_no"), ln.get("description"),
                                      al["qty"], ol["unit"], cap["captured_at"], cap["id"], dumps(ln["citations"][0]),
                                      where.get("zone_id"), where.get("located_by")))
            flag_ids, action_ids = [], []
            for f in o["flags"]:
                fid = _insert_flag(conn, pid, f, c, subject_type, subject_id, run_id, sc, cites)
                if fid:
                    flag_ids.append(fid)
                    made["flags"].append(fid)
            for a in o["actions"]:
                idem = f"{subject_id}:{a['key']}"
                if conn.execute("SELECT 1 FROM actions WHERE idem_key = ?", (idem,)).fetchone():
                    continue
                aid = next_id(conn, "ACT")
                conn.execute("INSERT INTO actions(id, project_id, idem_key, type, title, decision_id, flag_id, element_id, payload, "
                             "status, citations, run_id, created_at) VALUES (?,?,?,?,?,?,?,?,?, 'draft', ?,?,?)",
                             (aid, pid, idem, a["type"], a["title"], subject_id if subject_type == "decision" else None,
                              flag_ids[0] if flag_ids else None, el["id"] if el else None, dumps(a["payload"]),
                              dumps([x for x in a["citations"] if x]), run_id, now_iso()))
                made["actions"].append(aid)
                action_ids.append(aid)
            # what a person outside the site should hear about goes to the outbox in the same transaction
            made.setdefault("raises", []).extend(raise_for_candidate(conn, pid, flag_ids, action_ids, run_id))
            for lk in o["links"]:
                conn.execute("INSERT OR IGNORE INTO links(project_id, from_type, from_id, to_type, to_id, relation, method, score) "
                             "VALUES (?,?,?,?,?,?,?,?)", (pid, subject_type, subject_id, lk["to_type"], lk["to_id"], lk["relation"],
                                                          lk.get("method"), lk.get("score")))
            conn.execute("INSERT OR IGNORE INTO links(project_id, from_type, from_id, to_type, to_id, relation, method, score) "
                         "VALUES (?,?,?,?,?,?,?,?)", (pid, subject_type, subject_id, "capture", cap["id"], "evidenced_by", "exact", 1.0))
        conn.execute("UPDATE captures SET status = 'processed', error = NULL WHERE id = ?", (cap["id"],))
        sync_record_flags(conn, pid)  # a delivery read from this capture can make an order line late or on time; syncs raises too
    return {"result": made}


# ------------------------------------------------------------------ graph

def build_graph():
    g = StateGraph(State)
    for name, fn in [("intake", intake), ("transcribe", transcribe), ("segment_text", segment_text),
                     ("extract_decisions", extract_decisions), ("ground_decisions", ground_decisions),
                     ("resolve_decisions", resolve_decisions), ("check_decisions", check_decisions),
                     ("read_photo", read_photo), ("extract_photo", extract_photo), ("ground_photo", ground_photo),
                     ("check_photo", check_photo), ("check_camera", check_camera), ("read_scene", read_scene),
                     ("check_scene", check_scene), ("score", score_node), ("persist", persist)]:
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", route, {"transcribe": "transcribe", "segment_text": "segment_text",
                                             "read_photo": "read_photo", "check_camera": "check_camera",
                                             "read_scene": "read_scene"})
    g.add_edge("transcribe", "extract_decisions")
    g.add_edge("segment_text", "extract_decisions")
    for a, b in [("extract_decisions", "ground_decisions"), ("ground_decisions", "resolve_decisions"),
                 ("resolve_decisions", "check_decisions"), ("check_decisions", "score"),
                 ("read_photo", "extract_photo"), ("extract_photo", "ground_photo"), ("ground_photo", "check_photo"),
                 ("check_photo", "score"), ("check_camera", "score"), ("read_scene", "check_scene"), ("check_scene", "score"), ("score", "persist"), ("persist", END)]:
        g.add_edge(a, b)
    return g


class Pipeline:
    """Runs captures through the graph. Checkpoints live in their own SQLite file, so a crashed run can
    resume from its last finished node (`resume(run_id)`) without competing with app writes."""

    def __init__(self, ctx_factory, checkpoint_path: Path):
        import sqlite3 as _sq
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self._cp_conn = _sq.connect(str(checkpoint_path), check_same_thread=False)
        self._cp_conn.execute("PRAGMA journal_mode=WAL")
        self._cp_conn.execute("PRAGMA busy_timeout=5000")
        self.saver = SqliteSaver(self._cp_conn)
        self.graph = build_graph().compile(checkpointer=self.saver)
        self.ctx_factory = ctx_factory

    def run(self, capture_id: str, trigger: str = "api") -> dict[str, Any]:
        ctx: Ctx = self.ctx_factory()
        cap = one(ctx.conn, "SELECT project_id FROM captures WHERE id = ?", (capture_id,))
        with tx(ctx.conn):
            run_id = next_id(ctx.conn, "RUN")
            ctx.conn.execute("INSERT INTO runs(id, project_id, capture_id, trigger, status, started_at) VALUES (?,?,?,?, 'running', ?)",
                             (run_id, cap["project_id"], capture_id, trigger, now_iso()))
            ctx.conn.execute("UPDATE captures SET status = 'processing', run_id = ? WHERE id = ?", (run_id, capture_id))
        return self._invoke(ctx, run_id, {"capture_id": capture_id, "run_id": run_id, "project_id": cap["project_id"]})

    def resume(self, run_id: str) -> dict[str, Any]:
        ctx: Ctx = self.ctx_factory()
        return self._invoke(ctx, run_id, None)

    def _invoke(self, ctx: Ctx, run_id: str, inp: dict[str, Any] | None) -> dict[str, Any]:
        _CTX[run_id] = ctx
        config = {"configurable": {"thread_id": run_id}}
        unread = None
        try:
            final = self.graph.invoke(inp, config)
            status, err = "done", None
        except Exception as exc:
            final, status, err = {}, "failed", f"{type(exc).__name__}: {exc}"
            unread = _not_read_reason(exc)
            log.log(logging.WARNING if unread else logging.ERROR, "run %s %s: %s", run_id,
                    "not read" if unread else "failed", err, exc_info=unread is None)
        finally:
            _CTX.pop(run_id, None)
        run = one(ctx.conn, "SELECT capture_id, project_id FROM runs WHERE id = ?", (run_id,))
        keys = [f"{code}:{run['capture_id']}" for code in CAPTURE_FLAGS]
        with tx(ctx.conn):
            # the full exception stays in the run log (runs.error, run_steps); people get plain words below
            ctx.conn.execute("UPDATE runs SET status = ?, finished_at = ?, error = ? WHERE id = ?", (status, now_iso(), err, run_id))
            if status == "done":
                # a later successful run settles the flag an earlier run of the same capture left open
                ctx.conn.execute(f"UPDATE flags SET status = 'resolved' WHERE dedupe_key IN ({','.join('?' * len(keys))}) "
                                 "AND status = 'open'", keys)
                sync_raises(ctx.conn, run["project_id"])
            if status == "failed":
                # Not read: no model could read it (none configured, replay has no recording, the service didn't answer).
                # Nothing is wrong with the capture and nothing was guessed. Failed: a real error, kept for a person.
                code, sev = ("NOT_READ", "info") if unread else ("PROCESSING_FAILED", "warning")
                said = (f"Stored, not read: {unread}. Nothing was guessed from it." if unread else
                        f"Stored, but processing stopped with an error (run {run_id}). Nothing was taken from it.")
                todo = ("Send it again once a model is available, or read it and record what it says."
                        if unread else "Send it again, or review it by hand. The error is in the run log.")
                ctx.conn.execute("UPDATE captures SET status = ?, error = ? WHERE id = ?",
                                 ("not_read" if unread else "failed", said, run["capture_id"]))
                key = f"{code}:{run['capture_id']}"
                if ctx.conn.execute("SELECT 1 FROM flags WHERE dedupe_key = ?", (key,)).fetchone():
                    # seen before (a retry that didn't help): reopen the same flag rather than lose its history
                    ctx.conn.execute("UPDATE flags SET status = 'open', message = ?, run_id = ?, "
                                     "reopen_count = reopen_count + (status != 'open') WHERE dedupe_key = ?",
                                     (said, run_id, key))
                else:
                    fid = next_id(ctx.conn, "FLG")
                    cap = one(ctx.conn, "SELECT * FROM captures WHERE id = ?", (run["capture_id"],))
                    ctx.conn.execute(
                        "INSERT INTO flags(id, project_id, code, severity, status, subject_type, subject_id, message, suggested_action, "
                        "subject_zone_id, subject_x, subject_y, confidence, needs_human, needs_human_reason, citations, run_id, created_at, "
                        "dedupe_key) VALUES (?,?,?,?, 'open', 'capture', ?,?,?,?,?,?, 0, 1, ?, ?,?,?,?)",
                        (fid, run["project_id"], code, sev, run["capture_id"], said, todo, cap["captured_zone_id"],
                         cap["captured_x"], cap["captured_y"], "not_read" if unread else "processing_failed",
                         dumps([{"source_type": "capture", "ref_id": cap["id"], "locator": cap.get("title") or cap["id"],
                                 "quote": cap.get("title") or cap["id"]}]), run_id, now_iso(), key))
        return {"run_id": run_id, "status": status, "error": err, "result": (final or {}).get("result")}
