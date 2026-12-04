"""Judge-style MCP probes. Usage: probe.py <http-url>|stdio  [--live-extras]"""
import asyncio, json, sys
from mcp import ClientSession

def d(res):
    if getattr(res, "isError", False):
        return {"error": " ".join(getattr(c, "text", "") for c in res.content)}
    return getattr(res, "structured_content", None) or json.loads(res.content[0].text)

def short(env, keys=("confidence", "needs_human", "needs_human_reason")):
    out = {k: env.get(k) for k in keys}
    out["cost"] = env.get("cost_usd")
    return out

QUESTIONS = [
    "What is the warranty period for the UPS batteries?",
    "What refrigerant must the chillers use?",
    "What concrete grade for the slab?",
    "What is the minimum clearance in front of a switchboard?",
    "How many spare breakers must each distribution board have?",
    "What paint colour are the generator enclosures?",
]

async def run(session, live):
    await session.initialize()
    tools = (await session.list_tools()).tools
    print("tools:", len(tools))
    for q in QUESTIONS:
        for ans in ([False, True] if live else [False]):
            r = d(await session.call_tool("lookup_spec", {"question": q, "answer": ans}))
            res = r.get("result") or {}
            print(f"lookup_spec answer={ans} | {q} ->", short(r),
                  "| answer_found:", res.get("answer_found"), "| abstained:", res.get("abstained"),
                  "| text:", (str(res.get("answer") or "")[:140]).replace("\n", " "))
    for args in [{"item": "PO-1080"}, {"po": "PO-1080"}, {"tag": "SB-2"}, {"item": "generator"},
                 {"item": "Siemens 3VA breaker"}]:
        r = d(await session.call_tool("check_inventory", args))
        res = r.get("result") or {}
        print("check_inventory", args, "->", short(r), "| msg:", str(res.get("message") or res.get("summary") or "")[:160])
        if args == {"tag": "SB-2"}:
            print("   orders:", json.dumps([{k: o.get(k) for k in ("po", "promised", "late_for_need", "need_by")}
                                            for o in res.get("orders", res.get("order_lines", []))])[:400])
    r = d(await session.call_tool("check_spot", {"marker_id": "QR-L3-304"}))
    print("check_spot message:", repr((r.get("result") or {}).get("message")))
    r = d(await session.call_tool("list_open_flags", {}))
    flags = (r.get("result") or {}).get("flags", [])
    codes = {}
    for f in flags: codes[f.get("code")] = codes.get(f.get("code"), 0) + 1
    print("open flags:", len(flags), codes)
    r = d(await session.call_tool("raise_rfi", {"question": "Is the SB-2 delivery late?", "raised_by_role": "SITE_MANAGER",
                                                 "element": "SB-2"}))
    res = r.get("result") or {}
    rfi = res.get("rfi", res)
    print("RFI 'Is SB-2 late?' ->", rfi.get("status"), "| answered_by:", rfi.get("answered_by"), "| to:",
          rfi.get("raised_to_role") or rfi.get("to_role"), "|", short(r))

async def main():
    target = sys.argv[1]; live = "--live-extras" in sys.argv
    if target == "stdio":
        from mcp.client.stdio import stdio_client, StdioServerParameters
        import os
        params = StdioServerParameters(command="uv", args=["run", "amber-site", "mcp"], env=dict(os.environ))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s: await run(s, live)
    else:
        from mcp.client.streamable_http import streamable_http_client
        async with streamable_http_client(target) as streams:
            r, w = streams[0], streams[1]
            async with ClientSession(r, w) as s: await run(s, live)

asyncio.run(main())
