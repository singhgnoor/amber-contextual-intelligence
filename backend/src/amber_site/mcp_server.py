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
import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import anyio

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import services as S

INSTRUCTIONS = """Site decision memory for a construction project (Amber, Track 02).
Use ask_why to learn why an element is where/what it is (with recording timestamps, drawings, spec clauses).
Use check_spot before work at a location: it returns mismatches and pending approvals.
Use list_open_flags for what needs attention. Use lookup_spec for what the specification requires (clause
numbers, checked rules). Every answer has sources[], confidence and needs_human:
when needs_human is true, hand the item to a person instead of acting on it.
Raises are what this memory wants a person to hear about (procurement requests for the bid leveler, deviation
requests for the engineer, heads-ups on conflicts). Poll list_raises(status="queued"), deliver each one through
your own channel (mail, bid leveler, Client Connect) to its to_role / to_address, then call acknowledge_raise and,
once delivered, close_raise. Never deliver a held or closed raise. Use check_inventory before ordering and
check_change_impact before moving equipment: both are read-only."""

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


def _call(fn, *args, **kwargs) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except S.ServiceError as exc:
        return {"result": None, "error": str(exc), "confidence": 0.0, "needs_human": True,
                "needs_human_reason": "request_error", "sources": []}


async def _in_thread(fn, *args, **kwargs) -> dict[str, Any]:
    return await anyio.to_thread.run_sync(lambda: _call(fn, *args, **kwargs))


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
        u = urlparse(media_url)
        if u.scheme not in {"https", "http"}:
            raise S.ServiceError("media_url must be http(s)")
        with httpx.stream("GET", media_url, timeout=30, follow_redirects=True) as r:
            r.raise_for_status()
            data = b""
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_MEDIA:
                    raise S.ServiceError("Media is larger than 25 MB")
        return data, Path(u.path).name or None
    if media_base64:
        data = base64.b64decode(media_base64)
        if len(data) > MAX_MEDIA:
            raise S.ServiceError("Media is larger than 25 MB")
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
        verdict is ok / check / stop."""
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
        don't fill the gap."""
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
        (then ask a person; don't order)."""
        return await _in_thread(S.inventory, project_id, item, tag, po, qty, unit)

    @mcp.tool(annotations=READ_ONLY)
    async def check_change_impact(element: str, target_zone: str, project_id: str | None = None) -> dict[str, Any]:
        """Dry run before moving equipment: what is already planned in the target room (overlapping schedule
        tasks, other moves into it, equipment in a corridor, clearance it can't give), which schedule tasks
        would go stale and which installation rules to re-check there. Saves nothing."""
        return await _in_thread(S.change_impact, project_id, element, target_zone)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def log_site_observation(text: str | None = None, kind: Literal["text", "audio", "photo"] | None = None,
                                   media_url: str | None = None, file_path: str | None = None, media_base64: str | None = None,
                                   marker_id: str | None = None, zone: str | None = None, x: float | None = None,
                                   y: float | None = None, captured_at: str | None = None, client_capture_id: str | None = None,
                                   title: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Record a site observation: typed text, a voice recording or a photo (nameplate, delivery note).
        Give where it was captured (marker_id from the room QR, a room code, or x/y). Media: media_url
        (preferred), file_path (local stdio server only) or media_base64. Safe to retry with the same
        client_capture_id. Returns the decisions/observations, flags and drafted actions."""
        def run():
            data, name = _load_media(file_path, media_url, media_base64)
            k = kind or ("text" if data is None else ("photo" if (name or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".heic"))
                                                     else "audio"))
            return S.ingest_capture(project_id=project_id, kind=k, client_capture_id=client_capture_id, text=text, media=data,
                                    filename=name, device_id="MCP-CLIENT", captured_at=S.parse_time(captured_at),
                                    marker_id=marker_id, zone_code=zone, x=x, y=y, title=title, uploaded_via="mcp")
        return await _in_thread(run)

    return mcp


def run_stdio() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    os.environ.setdefault("AMBER_MCP_STDIO", "1")
    S.get_app()  # open the database and seed before the first request
    build_mcp().run("stdio")
