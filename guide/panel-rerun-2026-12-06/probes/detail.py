import asyncio, json, sys
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
def d(res):
    return getattr(res, "structured_content", None) or json.loads(res.content[0].text)
async def main():
    async with streamable_http_client("http://127.0.0.1:8020/mcp") as st:
        async with ClientSession(st[0], st[1]) as s:
            await s.initialize()
            for name, args in json.loads(sys.argv[1]):
                r = d(await s.call_tool(name, args))
                print("=====", name, args)
                print(json.dumps(r.get("result"), ensure_ascii=False)[:int(sys.argv[2]) if len(sys.argv)>2 else 1500])
                print("conf", r.get("confidence"), r.get("needs_human"), r.get("needs_human_reason"), "sources", len(r.get("sources") or []))
asyncio.run(main())
