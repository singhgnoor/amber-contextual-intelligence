"""Call the MCP server like Amber would. Usage:
    uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp     # streamable HTTP (server running)
    uv run python tools/mcp_smoke.py stdio                          # spawns `amber-site mcp`
"""

from __future__ import annotations

import asyncio
import json
import sys

from mcp import ClientSession


async def exercise(session: ClientSession) -> None:
    await session.initialize()
    tools = await session.list_tools()
    print("tools:", ", ".join(t.name for t in tools.tools))
    for name, args in [("ask_why", {"element": "DB-3C"}), ("check_spot", {"marker_id": "QR-L3-304"}),
                       ("list_open_flags", {"severity": "critical"}),
                       ("lookup_spec", {"question": "what fault rating does SB-2 need?"})]:
        res = await session.call_tool(name, args)
        data = getattr(res, "structured_content", None) or json.loads(res.content[0].text)
        data = data.get("result", data) if "confidence" not in data else data
        print(f"\n== {name}({args}) -> confidence={data.get('confidence')} needs_human={data.get('needs_human')} "
              f"sources={len(data.get('sources') or [])} cost=${data.get('cost_usd')}")
        r = data.get("result") or {}
        if name == "lookup_spec":
            print("  ", [(c["clause"], c["reasons"][:2]) for c in r.get("clauses", [])[:3]], [x["rule"] for x in r.get("rules", [])])
            continue
        print("  ", (r.get("explanation") or r.get("verdict") or f"{r.get('count')} flags")[:300])


async def main(target: str) -> None:
    if target == "stdio":
        from mcp.client.stdio import StdioServerParameters, stdio_client
        params = StdioServerParameters(command="uv", args=["run", "amber-site", "mcp"])
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await exercise(s)
    else:
        from mcp.client.streamable_http import streamable_http_client
        async with streamable_http_client(target) as streams:
            r, w = streams[0], streams[1]
            async with ClientSession(r, w) as s:
                await exercise(s)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/mcp"))
