"""MCP server: how Amber (or Claude Desktop) calls the site memory.

Tools return the shared envelope: result, confidence, confidence_breakdown, needs_human,
needs_human_reason, sources[], run_id, cost_usd, latency_ms, models[].

There is deliberately no approve tool: agents can draft actions, only people approve them (web dashboard).
Transports: streamable HTTP mounted inside the FastAPI app at /mcp (one process writes the database),
or stdio for Claude Desktop (`amber-site mcp`). Under stdio every log line goes to stderr, because
anything printed to stdout corrupts the protocol.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import logging
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import anyio

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import services as S
from .media_meta import sniff

INSTRUCTIONS = """Site decision memory for a construction project (Amber, Track 02).
Use ask_why to learn why an element is where/what it is (with recording timestamps, drawings, spec clauses).
Use check_spot before work at a location: it returns mismatches and pending approvals.
Use list_open_flags for what needs attention. Use lookup_spec for what the specification requires (clause
numbers, checked rules). Every answer has sources[], confidence and needs_human:
when needs_human is true, hand the item to a person instead of acting on it.
Raises are what this memory wants a person to hear about (procurement requests for the bid leveler, deviation
requests for the engineer, heads-ups on conflicts). Poll list_raises(status="queued"), deliver each one through
your own channel (mail, bid leveler, Client Connect) to its to_role / to_address, then call acknowledge_raise and,
once delivered, close_raise. Never deliver a held or closed raise. A raise whose body starts "Open again" is a flag
that was resolved and came back: thread it with the earlier raise named in payload.reopened.
Use check_inventory before ordering and check_change_impact before moving equipment: both are read-only.
check_inventory's where says where each unit was last recorded (never assumed past the record). When a delivered
unit is taken to another room, record_unit_move stores it (by role, never a name) and says the move out loud, from
where it was to where it went; a unit already seen installed, or a move dated before its newest record, is refused
with the reason in error.
Before anyone drills, fixes or cuts into a wall, call check_drill (verdict stop / check / clear / unknown; unknown means
nobody recorded that wall before it was closed, never that it is empty). whats_behind_wall lists the pipes and conduits
recorded in a room's walls; record_wall_contents stores a close-up before boarding. room_brief is the answer behind the
QR code on each room's door: what's in the room, open flags, pending approvals, recent changes, notes and hidden services.
When a worker finishes a job, log_install_check takes 1-3 photos of the unit (or one short pan) and the room: it returns
"installed" (seen installed: the printed model/tag matches the plan), wrong_item, wrong_room (a ghost marker where it
really is), against_decision (at its drawn spot, but a recorded move puts it elsewhere: warning while the move awaits
review, critical once approved), ambiguous (identical units: give the tap x/y or the element), unreadable or
not_processed. install_status reads what has been seen installed; an item no check photographed is unchecked, never
missing.
get_site_activity is the fixed CCTV cameras' view: per camera, what is in view now (confirmed once a second keyframe
shows it), the latest keyframe readings and open camera flags (a tag in the wrong room or installed against a decision,
an object left in a keep-clear route, work with no task scheduled there, drilling over recorded live services, a
delivery nobody ordered, smoke or water). A thing not in the latest keyframe is not_seen, never gone; a camera with no
keyframes read says nothing about its room.
A failed call still returns the envelope, with error set: needs_human_reason request_error means fix the request
(the message says how); internal_error means nothing was saved, so retry later or hand it to a person.
Photos and recordings lose their GPS/device metadata at intake: say where they were taken with zone, marker_id or x/y.
media_url must be a public http(s) address that serves the file itself.
raise_rfi records a site engineer's request for information: Amber answers it from the records when it can show the
source (answered_by AMBER, with sources); otherwise it is open and raised to the site manager through the outbox (deliver
it like any raise). People answer RFIs in the portal; poll list_rfis(status="answered", since=...) to relay answers back."""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
MAX_MEDIA = 25 * 1024 * 1024


def _security():
    from mcp.server.transport_security import TransportSecuritySettings
    extra = [h.strip() for h in os.environ.get("AMBER_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    if "*" in extra:
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", *extra, *(f"{h}:*" for h in extra)]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*", *(f"https://{h}" for h in extra)]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


log = logging.getLogger(__name__)
MAX_REDIRECTS = 3
TEXTUAL = ("text/", "application/json", "application/xml", "application/xhtml", "application/javascript")


def _error(message: str, reason: str, t0: float) -> dict[str, Any]:
    """The same envelope as every answer, so an agent never has to parse a bare exception."""
    return {"result": None, "error": message, "confidence": 0.0, "confidence_breakdown": None, "needs_human": True,
            "needs_human_reason": reason, "sources": [], "run_id": None, "cost_usd": 0.0,
            "latency_ms": int((time.perf_counter() - t0) * 1000), "models": []}


def _call(fn, *args, **kwargs) -> dict[str, Any]:
    """Run a tool. A bad request comes back as request_error with a message meant for the caller; anything
    unexpected as internal_error (logged with its traceback here, never shown to the caller). Never raises."""
    t0 = time.perf_counter()
    try:
        return fn(*args, **kwargs)
    except S.ServiceError as exc:
        return _error(str(exc), "request_error", t0)
    except Exception as exc:  # noqa: BLE001 - the envelope is the contract, whatever broke
        log.exception("MCP tool %s failed", getattr(fn, "__name__", fn))
        return _error(f"Internal error ({type(exc).__name__}). Nothing was saved by this call; hand it to a person "
                      "or retry later.", "internal_error", t0)


async def _in_thread(fn, *args, **kwargs) -> dict[str, Any]:
    return await anyio.to_thread.run_sync(lambda: _call(fn, *args, **kwargs))


def _public_host(host: str, port: int) -> None:
    """Refuse a media_url that points inside the network (loopback, private, link-local such as cloud metadata at
    169.254.169.254, reserved). Every address the name resolves to must be public. AMBER_MCP_ALLOW_PRIVATE_URLS=1
    turns this off for a closed site network."""
    if os.environ.get("AMBER_MCP_ALLOW_PRIVATE_URLS") == "1":
        return
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise S.ServiceError(f"media_url host {host!r} can't be resolved") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise S.ServiceError("media_url must be a public address (internal and private addresses are refused)")


def _fetch(media_url: str) -> tuple[bytes, str | None]:
    """Download a photo, recording or video: http(s) only, public hosts only (checked again at every redirect),
    25 MB at most, and the bytes must really be an image, audio or video file."""
    import httpx
    url = media_url.strip()
    with httpx.Client(timeout=httpx.Timeout(30, connect=10), follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            u = urlparse(url)
            if u.scheme not in {"https", "http"} or not u.hostname:
                raise S.ServiceError("media_url must be an http(s) URL")
            if u.username or u.password:
                raise S.ServiceError("media_url must not carry a user name or password")
            _public_host(u.hostname, u.port or (443 if u.scheme == "https" else 80))
            with client.stream("GET", url) as r:
                if r.is_redirect:
                    url = str(r.url.join(r.headers.get("location", "")))
                    continue
                if r.status_code >= 400:
                    raise S.ServiceError(f"media_url answered HTTP {r.status_code}")
                ctype = r.headers.get("content-type", "").lower()
                if ctype.startswith(TEXTUAL):
                    raise S.ServiceError(f"media_url returned {ctype.split(';')[0]}, not a photo, recording or video")
                if int(r.headers.get("content-length") or 0) > MAX_MEDIA:
                    raise S.ServiceError("Media is larger than 25 MB")
                data = bytearray()
                for chunk in r.iter_bytes():
                    data += chunk
                    if len(data) > MAX_MEDIA:
                        raise S.ServiceError("Media is larger than 25 MB")
            if sniff(bytes(data)) is None:
                raise S.ServiceError("media_url didn't return a photo, recording or video (unrecognised file type)")
            return bytes(data), Path(urlparse(url).path).name or None
    raise S.ServiceError(f"media_url redirected more than {MAX_REDIRECTS} times")


def _load_media(file_path: str | None, media_url: str | None, media_base64: str | None) -> tuple[bytes | None, str | None]:
    if file_path:
        if os.environ.get("AMBER_MCP_ALLOW_FILE_PATHS", "1" if os.environ.get("AMBER_MCP_STDIO") else "0") != "1":
            raise S.ServiceError("file_path is only accepted by the local stdio server; use media_url instead")
        p = Path(file_path).expanduser()
        if not p.is_file():
            raise S.ServiceError(f"No file at {file_path}")
        if p.stat().st_size > MAX_MEDIA:
            raise S.ServiceError("File is larger than 25 MB")
        return p.read_bytes(), p.name
    if media_url:
        import httpx
        try:
            return _fetch(media_url)
        except httpx.HTTPError as exc:
            raise S.ServiceError(f"Couldn't download media_url ({type(exc).__name__})") from exc
    if media_base64:
        b64 = media_base64.strip()
        if b64.startswith("data:") and "," in b64:  # a data: URL is fine too
            b64 = b64.split(",", 1)[1]
        b64 = "".join(b64.split())
        if len(b64) * 3 // 4 > MAX_MEDIA:
            raise S.ServiceError("Media is larger than 25 MB")
        try:
            data = base64.b64decode(b64 + "=" * (-len(b64) % 4), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise S.ServiceError("media_base64 isn't valid base64") from exc
        if not data:
            raise S.ServiceError("media_base64 is empty")
        return data, None
    return None, None


def build_mcp() -> MCPServer:
    mcp = MCPServer("amber-site", title="Amber site decision memory", instructions=INSTRUCTIONS, version="0.1.0")

    @mcp.tool(annotations=READ_ONLY)
    async def ask_why(element: str | None = None, x: float | None = None, y: float | None = None, zone: str | None = None,
                      marker_id: str | None = None, question: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Why is this element (tag like 'DB-3C', or a point x,y in metres on the plan, or a room) the way it is?
        Returns the decision trail with sources (recording timestamps, drawing rows, spec clauses, order lines)."""
        return await _in_thread(S.ask_why, project_id, element, x, y, zone, marker_id, question, trigger="mcp")

    @mcp.tool(annotations=READ_ONLY)
    async def check_spot(x: float | None = None, y: float | None = None, zone: str | None = None,
                         marker_id: str | None = None, element: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Before working at a spot: mismatches (wrong item, spec conflicts, contradictory decisions, short
        deliveries), other open flags, pending approvals, and elements moved into or out of the room.
        verdict is ok / check / stop; result.message says it in one line. An unknown marker or room is an error,
        a point outside the plan is needs_human_reason=unplaced."""
        return await _in_thread(S.check_spot, project_id, x, y, zone, marker_id, element)

    @mcp.tool(annotations=READ_ONLY)
    async def list_open_flags(zone: str | None = None, severity: Literal["critical", "warning", "info"] | None = None,
                              project_id: str | None = None) -> dict[str, Any]:
        """Open issues, most severe first. Optionally only for one room (code like '304', name, or QR marker)."""
        return await _in_thread(S.list_open_flags, project_id, zone, severity)

    @mcp.tool(annotations=READ_ONLY)
    async def get_spot_history(element: str | None = None, zone: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Timeline of every decision and observation for an element or room, including superseded ones."""
        return await _in_thread(S.spot_history, project_id, element, zone)

    @mcp.tool(annotations=READ_ONLY)
    async def lookup_spec(question: str | None = None, clause: str | None = None, element: str | None = None,
                          answer: bool = False, project_id: str | None = None) -> dict[str, Any]:
        """What does the project specification say? Give a question ('minimum fault rating for switchboards'),
        a clause number ('26 24 13 §2.3.C'), an element tag ('SB-2'), or a mix. Returns matching clauses with
        why each was found (exact clause number, tag, attribute, keyword, meaning), file and lines, the
        checked rules that apply (e.g. 'sccr_kA ≥ 50 kA, because SB-2 is a switchboard'), and, with
        answer=true, a short answer checked against those clauses. abstained=true means nothing matched:
        don't fill the gap. unanswered_words lists what the question asks about that no clause mentions; the
        clauses are then only the closest ones and confidence stays low. answer_found=false with
        needs_human_reason=not_found means the clauses were read and the spec doesn't cover it: ask a person."""
        return await _in_thread(S.lookup_spec, project_id, question, clause, element, answer, trigger="mcp")

    @mcp.tool(annotations=READ_ONLY)
    async def list_pending_actions(project_id: str | None = None) -> dict[str, Any]:
        """Drafted next actions waiting for a person (deviation requests, drawing revisions, order changes,
        holds). Agents can read these but cannot approve them."""
        return await _in_thread(S.list_actions, project_id, "draft")

    @mcp.tool(annotations=READ_ONLY)
    async def list_raises(status: Literal["queued", "held", "picked_up", "closed", "open"] | None = "queued",
                          to_role: str | None = None, since: str | None = None,
                          kind: Literal["heads_up", "request", "notice"] | None = None,
                          project_id: str | None = None) -> dict[str, Any]:
        """The outbox: things site memory raises to a person, by role. Each raise has to_role (e.g.
        PROCUREMENT_LEAD = the bid leveler), to_address (a role mailbox), subject, a code-built body, a
        structured payload (item, qty, unit, needed-by date, spec clauses, PO line...), citations and confidence.
        status queued = ready to deliver; held = waiting for a person's approval (don't deliver); open = held +
        queued + picked_up. since = ISO time of the last poll."""
        return await _in_thread(S.list_raises, project_id, status, to_role, since, kind)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def acknowledge_raise(raise_id: str, picked_up_by: str, external_ref: str | None = None) -> dict[str, Any]:
        """Mark a queued raise as picked up by your agent or channel (picked_up_by, e.g. 'amber-mail-agent'),
        with your own reference (mail id, bid request id). Safe to repeat. Refused for held or closed raises."""
        return await _in_thread(S.acknowledge_raise, raise_id, picked_up_by, external_ref)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def close_raise(raise_id: str, outcome: Literal["delivered", "failed"], by: str,
                          note: str | None = None) -> dict[str, Any]:
        """Report delivery of a raise: delivered closes it; failed puts it back in the queue. This never
        approves or resolves the flag or action behind the raise; people do that in the portal."""
        return await _in_thread(S.close_raise, raise_id, outcome, by, note)

    @mcp.tool(annotations=READ_ONLY)
    async def check_inventory(item: str | None = None, tag: str | None = None, po: str | None = None,
                              qty: float | None = None, unit: str | None = None,
                              project_id: str | None = None) -> dict[str, Any]:
        """What we have: ordered, received, allocated and free in the site store, per item. Filter by item
        ('25 mm conduit'), element tag or PO. Give item + qty (+ unit) to ask whether a need can be covered:
        need.status is in_stock, insufficient, not_in_inventory, or needs_size / needs_quantity / unclear_item
        (then ask a person; don't order). result.message says the answer in one line. An empty list is never "we
        have none" on its own: an unknown tag or PO is needs_human_reason=not_found (did_you_mean is a hint only),
        and unchecked_words lists words of the item (a brand, a series) the records can't confirm. Each order line
        has received_into (which room each delivery went to, and how that is known) and where: the unit's last recorded
        place (received / in_storage / installed), never assumed past the record, and move_to (room, task, date)
        when it still has to go where it is planned."""
        return await _in_thread(S.inventory, project_id, item, tag, po, qty, unit)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def record_unit_move(element: str, moved_by_role: str, zone: str | None = None, marker_id: str | None = None,
                               moved_at: str | None = None, photo_capture_id: str | None = None, note: str | None = None,
                               client_move_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """A delivered unit was taken to another room (e.g. GEN-1 from the Loading Bay 308 laydown to Hoist Landing
        311). Give the element tag, the room it went to (code, name or QR marker_id) and moved_by_role (a role label
        like SITE_ENGINEER, never a name). Optional: moved_at (ISO time, default now), photo_capture_id (upload the photo
        with log_site_observation first), note. result.message says the move out loud: from where the unit was last
        recorded (and the record that put it there) to the room. After this, check_inventory's where and room_brief
        follow it; a later photo or install check still wins. Refused, with the reason in error and nothing saved: a
        unit already seen installed (that move is a decision for a person: use log_site_observation) or a move dated
        before the unit's newest record. Safe to retry with the same client_move_id."""
        return await _in_thread(S.record_unit_move, project_id, element, zone, marker_id, moved_by_role, moved_at,
                                photo_capture_id, note, client_move_id, "mcp")

    @mcp.tool(annotations=READ_ONLY)
    async def check_change_impact(element: str, target_zone: str, project_id: str | None = None) -> dict[str, Any]:
        """Dry run before moving equipment: what is already planned in the target room (overlapping schedule
        tasks, other moves into it, equipment in a corridor, clearance it can't give), which schedule tasks
        would go stale and which installation rules to re-check there. Saves nothing."""
        return await _in_thread(S.change_impact, project_id, element, target_zone)

    @mcp.tool(annotations=READ_ONLY)
    async def room_brief(zone: str | None = None, marker_id: str | None = None, limit: int = 5,
                         project_id: str | None = None) -> dict[str, Any]:
        """The room's door QR: everything to know on arrival. Give a room (code like '304' or name) or the QR
        marker_id ('QR-L3-304'). Returns summary sentences written by code from the records, equipment here
        (and moved in/out), open flags, pending approvals, recent changes, notes left in the room, upcoming
        schedule work and what is recorded behind the walls. verdict is ok / check / stop."""
        return await _in_thread(S.room_brief, project_id, zone, marker_id, max(1, min(int(limit), 50)))

    @mcp.tool(annotations=READ_ONLY)
    async def whats_behind_wall(zone: str | None = None, marker_id: str | None = None,
                                project_id: str | None = None) -> dict[str, Any]:
        """What went into the walls before they were closed: pipes and conduits (kind, size, what they carry,
        path as [x, y, z] in plan metres with z = height above the floor) and the close-up records behind
        them. Give a room, or nothing for the whole level. A room with no close-up record is reported as
        undocumented (needs_human): no record is not the same as an empty wall."""
        return await _in_thread(S.hidden_services, project_id, zone, marker_id)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def check_drill(x: float, y: float, z: float | None = None, flag_if_risky: bool = False,
                          project_id: str | None = None) -> dict[str, Any]:
        """Before drilling, fixing or cutting into a wall at plan point x, y (metres) and height z above the
        floor: distance to every recorded pipe and conduit. verdict: stop (within 150 mm), check (within
        400 mm, or no height given), clear (the wall was recorded and nothing is near), unknown (no record of
        that wall; scan it). flag_if_risky=true also opens a DRILL_STRIKE_RISK flag and raises it to the site
        team (safe to repeat). Without it nothing is saved."""
        return await _in_thread(S.drill_check, project_id, x, y, z, flag_if_risky)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def record_wall_contents(recorded_by_role: str, zone: str | None = None, marker_id: str | None = None,
                                   services: list[dict[str, Any]] | None = None, closed_on: str | None = None,
                                   method: str | None = None, note: str | None = None, photo_capture_id: str | None = None,
                                   client_record_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Record what went into a room's walls before they were boarded. services: list of {kind (water_pipe,
        gas_pipe, sprinkler_pipe, electrical_conduit, drain_pipe, data_conduit, other), path [[x, y, z], ...]
        along the wall line in plan metres, diameter_mm, material, carries, label, note}. An empty list records
        that the walls were checked and hold nothing. recorded_by_role is a role label (no names);
        photo_capture_id links the pre-close photo (upload it with log_site_observation first). A path that
        isn't on a wall of that room is refused, not snapped. Safe to retry with the same client_record_id."""
        return await _in_thread(S.record_wall_contents, project_id, zone, marker_id, services, recorded_by_role, closed_on,
                                method, note, photo_capture_id, client_record_id)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def log_install_check(zone: str | None = None, marker_id: str | None = None, media_urls: list[str] | None = None,
                                file_paths: list[str] | None = None, media_base64: list[str] | None = None,
                                element: str | None = None, x: float | None = None, y: float | None = None,
                                reported_by_role: str | None = None, captured_at: str | None = None,
                                client_check_id: str | None = None, note: str | None = None,
                                project_id: str | None = None) -> dict[str, Any]:
        """A worker finished installing: 1-3 photos of the unit's nameplate or tag (or one short pan video) and the room
        (code, name or QR marker_id). Optional: the planned item they installed (element tag) or where they stood (x, y
        in plan metres), which settles rooms with identical units. Returns one finding per photo: installed (seen
        installed), installed_with_issue, wrong_item, wrong_room or unknown_unit (with a ghost marker where it was
        seen), against_decision (installed where the drawing puts it, but an open move decision puts it in another
        room), ambiguous, unreadable (retake closer) or not_processed (no model: not the same as not installed).
        Wrong units, units in the wrong room and installs against a move open a flag raised to a role. Media: media_urls
        (preferred), file_paths (local stdio server only) or media_base64. Safe to retry with the same client_check_id."""
        def run():
            if len(media_urls or []) + len(file_paths or []) + len(media_base64 or []) > S.MAX_INSTALL_PHOTOS:
                raise S.ServiceError(f"Send at most {S.MAX_INSTALL_PHOTOS} photos per install check (one unit, close enough to read it).")
            photos = []
            for url in media_urls or []:
                data, name = _load_media(None, url, None)
                photos.append((data, name, None))
            for path in file_paths or []:
                data, name = _load_media(path, None, None)
                photos.append((data, name, None))
            for b64 in media_base64 or []:
                data, _ = _load_media(None, None, b64)
                photos.append((data, None, None))
            return S.log_install_check(project_id, zone, marker_id, photos, element, x, y, reported_by_role, "MCP-CLIENT",
                                       S.parse_time(captured_at), client_check_id, note, "mcp")
        return await _in_thread(run)

    @mcp.tool(annotations=READ_ONLY)
    async def install_status(zone: str | None = None, marker_id: str | None = None, element: str | None = None,
                             project_id: str | None = None) -> dict[str, Any]:
        """What has been seen installed, per planned item (status installed / installed_with_issue / wrong_item /
        wrong_room / against_decision / ambiguous / unreadable, with the photo reading cited), and ghost markers: units photographed
        where the plan doesn't put them. Filter by room or element. Items no install check photographed are not
        listed: unchecked is not missing."""
        return await _in_thread(S.install_status, project_id, zone, marker_id, element)

    @mcp.tool(annotations=READ_ONLY)
    async def get_site_activity(zone: str | None = None, camera_id: str | None = None, since: str | None = None,
                                limit: int = 10, project_id: str | None = None) -> dict[str, Any]:
        """What the fixed site cameras see: per camera, the things in view now (objects with placement, printed tags,
        work activities, safety conditions; confirmed=true once two keyframes show it), its open flags, and the latest
        keyframe readings with notes on how each was checked against the schedule, drawings, move decisions, wall
        records and orders. Filter by room or camera; since is an ISO time. People are only ever counted."""
        return await _in_thread(S.site_activity, project_id, zone, camera_id, since, limit)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def raise_rfi(question: str, raised_by_role: str, element: str | None = None, zone: str | None = None,
                        marker_id: str | None = None, needed_by: str | None = None, ask_person: bool = False,
                        client_rfi_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Request for information from site (raised_by_role is a role label like SITE_ENGINEER, never a name).
        Amber answers first from the project records, only with sources: by code (answered_by AMBER, amber_answer_by
        code) from a checked spec rule, the order line and its deliveries ("is it late?"), a unit's last recorded place
        ("where is the generator?"), or the element's decision trail ("why was DB-3C moved?"); or a grounding-checked
        answer over the decision trail, spec clauses and transcripts (amber_answer_by model). If it can't (amber_status not_found / insufficient / unverified / low_confidence /
        unavailable) or ask_person is true, the RFI is open and raised to the site manager through the outbox, with
        the closest records attached as not-an-answer. Safe to retry with the same client_rfi_id."""
        return await _in_thread(S.raise_rfi, project_id, question, raised_by_role, element, zone, marker_id, needed_by,
                                ask_person, client_rfi_id, trigger="mcp")

    @mcp.tool(annotations=READ_ONLY)
    async def list_rfis(status: Literal["open", "answered"] | None = None, since: str | None = None,
                        project_id: str | None = None) -> dict[str, Any]:
        """RFIs, newest first: open = waiting for a person; answered = by Amber (answered_by AMBER) or a person (their
        role). final_answer is the answer to relay. since = ISO time of the last poll."""
        return await _in_thread(S.list_rfis, project_id, status, since)

    @mcp.tool(annotations=READ_ONLY)
    async def get_rfi(rfi_id: str) -> dict[str, Any]:
        """One RFI: the question, Amber's answer or why it couldn't answer, the person's answer, its flag and raises."""
        return await _in_thread(S.get_rfi, rfi_id)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def log_site_observation(text: str | None = None, kind: Literal["text", "audio", "photo"] | None = None,
                                   media_url: str | None = None, file_path: str | None = None, media_base64: str | None = None,
                                   marker_id: str | None = None, zone: str | None = None, x: float | None = None,
                                   y: float | None = None, captured_at: str | None = None, client_capture_id: str | None = None,
                                   title: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Record a site observation: typed text, a voice recording or a photo (nameplate, delivery note).
        Give where it was captured (marker_id from the room QR, a room code, or x/y). Media: media_url
        (preferred), file_path (local stdio server only) or media_base64. Safe to retry with the same
        client_capture_id. Returns the decisions/observations, flags and drafted actions. A photo too blurred,
        dark or glared to read is refused with the reason and how to retake it; nothing is stored."""
        def run():
            data, name = _load_media(file_path, media_url, media_base64)
            k = kind or ("text" if data is None else
                         "photo" if sniff(data) in {"jpeg", "png", "webp", "gif", "heif", "tiff"}
                         or (name or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".heic")) else "audio")
            return S.ingest_capture(project_id=project_id, kind=k, client_capture_id=client_capture_id, text=text, media=data,
                                    filename=name, device_id="MCP-CLIENT", captured_at=S.parse_time(captured_at),
                                    marker_id=marker_id, zone_code=zone, x=x, y=y, title=title, uploaded_via="mcp",
                                    check_quality=True)
        return await _in_thread(run)

    return mcp


def run_stdio() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    os.environ.setdefault("AMBER_MCP_STDIO", "1")
    S.get_app()  # open the database and seed before the first request
    build_mcp().run("stdio")
