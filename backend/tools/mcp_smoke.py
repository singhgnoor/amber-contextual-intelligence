"""Call the MCP server like Amber would. Usage:
    uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp     # streamable HTTP (server running)
    uv run python tools/mcp_smoke.py stdio                          # spawns `amber-site mcp`
    add --deliver to also play Amber's mail agent: pick up the bid leveler's queued raises and close them
    (this changes the database; use it on a copy or before a re-seed)
"""

from __future__ import annotations

import asyncio
import json
import sys

from mcp import ClientSession


def _data(res) -> dict:
    if getattr(res, "isError", False):
        return {"error": " ".join(getattr(c, "text", "") for c in res.content)}
    return getattr(res, "structured_content", None) or json.loads(res.content[0].text)


async def deliver(session: ClientSession) -> None:
    """What Amber's mail agent does with the outbox: read queued raises for a role, deliver, report back."""
    q = _data(await session.call_tool("list_raises", {"status": "queued", "to_role": "PROCUREMENT_LEAD"}))
    raises = q["result"]["raises"]
    print(f"\n== list_raises(queued, PROCUREMENT_LEAD) -> {len(raises)} raise(s), counts={q['result']['counts']}")
    for r in raises:
        print(f"   {r['id']} [{r['kind']}] to {r['to_address']}: {r['subject']}  ({len(r['citations'])} sources, "
              f"conf {r['confidence']:.2f})")
    if raises:
        rid = raises[0]["id"]
        a = _data(await session.call_tool("acknowledge_raise", {"raise_id": rid, "picked_up_by": "amber-mail-agent",
                                                               "external_ref": "MAIL-0001"}))
        print(f"== acknowledge_raise({rid}) -> {a['result']['raise']['status']}")
        c = _data(await session.call_tool("close_raise", {"raise_id": rid, "outcome": "delivered", "by": "amber-mail-agent"}))
        print(f"== close_raise({rid}) -> {c['result']['raise']['status']} ({c['result']['raise']['closed_reason']}), "
              f"events: {[e['event'] for e in c['result']['raise']['events']]}")
    held = _data(await session.call_tool("list_raises", {"status": "held"}))["result"]["raises"]
    if held:
        refused = _data(await session.call_tool("acknowledge_raise", {"raise_id": held[0]["id"], "picked_up_by": "amber-mail-agent"}))
        print(f"== acknowledge_raise({held[0]['id']}, held) -> {refused.get('error') or refused}")
    inv = _data(await session.call_tool("check_inventory", {"item": "32 amp isolator", "qty": 1}))
    print(f"== check_inventory(32 amp isolator, 1) -> {inv['result']['need']['status']}")
    imp = _data(await session.call_tool("check_change_impact", {"element": "DB-3C", "target_zone": "spine corridor"}))
    print(f"== check_change_impact(DB-3C -> spine corridor) -> {imp['result']['verdict']}: "
          f"{[c['ref'] for c in imp['result']['conflicts']]}")


async def exercise(session: ClientSession) -> None:
    await session.initialize()
    tools = await session.list_tools()
    print("tools:", ", ".join(t.name for t in tools.tools))
    for name, args in [("ask_why", {"element": "DB-3C"}), ("check_spot", {"marker_id": "QR-L3-304"}),
                       ("list_open_flags", {"severity": "critical"}),
                       ("lookup_spec", {"question": "what fault rating does SB-2 need?"}),
                       ("room_brief", {"marker_id": "QR-L3-304"}),
                       ("whats_behind_wall", {"zone": "304"}),
                       ("check_drill", {"x": 18, "y": 33, "z": 1.15}),
                       ("check_drill", {"x": 46, "y": 30, "z": 1.0})]:
        res = await session.call_tool(name, args)
        data = getattr(res, "structured_content", None) or json.loads(res.content[0].text)
        data = data.get("result", data) if "confidence" not in data else data
        print(f"\n== {name}({args}) -> confidence={data.get('confidence')} needs_human={data.get('needs_human')} "
              f"sources={len(data.get('sources') or [])} cost=${data.get('cost_usd')}")
        r = data.get("result") or {}
        if name == "lookup_spec":
            print("  ", [(c["clause"], c["reasons"][:2]) for c in r.get("clauses", [])[:3]], [x["rule"] for x in r.get("rules", [])])
            continue
        if name == "room_brief":
            print("  ", r.get("verdict"), "|", " ".join(r.get("summary", []))[:300])
            continue
        if name == "whats_behind_wall":
            print("  ", [(x["label"], f"{x['height_m'][0]}-{x['height_m'][1]} m") for x in r.get("services", [])])
            continue
        print("  ", (r.get("explanation") or (r.get("verdict") and f"{r['verdict']}: {r.get('message', '')}") or f"{r.get('count')} flags")[:300])
    await install_and_rfi(session)


async def install_and_rfi(session: ClientSession) -> None:
    """A worker's install check (the sample CH-1 nameplate, tapped at CH-1) and two RFIs. Idempotent: fixed client ids."""
    import base64
    from pathlib import Path
    img = Path(__file__).resolve().parents[1] / "projects" / "alpha-l3" / "photos" / "np-ch1-correct.jpg"
    ic = _data(await session.call_tool("log_install_check", {
        "zone": "307", "x": 50.3, "y": 33.2, "reported_by_role": "FOREMAN_MECH", "client_check_id": "smoke-install-ch1",
        "media_base64": [base64.b64encode(img.read_bytes()).decode()]}))
    if "error" in ic and ic.get("result") is None:
        print(f"\n== log_install_check -> {ic['error']}")
    else:
        print(f"\n== log_install_check(307, tap at CH-1) -> {ic['result']['verdict']}: "
              f"{[(f['tag'], f['status']) for f in ic['result']['findings']]}")
    st = _data(await session.call_tool("install_status", {"zone": "307"}))["result"]
    print(f"== install_status(307) -> {[(e['tag'], e['status']) for e in st['elements']]}, ghosts={len(st['ghosts'])}")
    for q in [{"question": "What is the minimum fault rating for SB-2?", "client_rfi_id": "smoke-rfi-sb2"},
              {"question": "Can the riser door open outwards onto the corridor?", "zone": "310", "client_rfi_id": "smoke-rfi-door"}]:
        r = _data(await session.call_tool("raise_rfi", {"raised_by_role": "SITE_ENGINEER", **q}))
        rfi = r["result"]["rfi"]
        print(f"== raise_rfi({q['question']!r}) -> {rfi['status']} by {rfi['answered_by'] or rfi['amber_status']}: "
              f"{(rfi['final_answer'] or rfi['amber_reason'] or '')[:160]} | raised to {[x['to_role'] for x in rfi['raises']]}")
    lst = _data(await session.call_tool("list_rfis", {}))["result"]
    print(f"== list_rfis -> {lst['counts']}")


async def main(target: str, also_deliver: bool = False) -> None:
    async def run(s: ClientSession) -> None:
        await exercise(s)
        if also_deliver:
            await deliver(s)
    if target == "stdio":
        from mcp.client.stdio import StdioServerParameters, stdio_client
        params = StdioServerParameters(command="uv", args=["run", "amber-site", "mcp"])
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await run(s)
    else:
        from mcp.client.streamable_http import streamable_http_client
        async with streamable_http_client(target) as streams:
            r, w = streams[0], streams[1]
            async with ClientSession(r, w) as s:
                await run(s)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # answers carry ≥ and §; a Windows console would refuse them
    args = [a for a in sys.argv[1:] if a != "--deliver"]
    asyncio.run(main(args[0] if args else "http://127.0.0.1:8000/mcp", "--deliver" in sys.argv))
