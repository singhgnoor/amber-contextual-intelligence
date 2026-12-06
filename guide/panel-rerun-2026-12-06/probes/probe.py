"""Dec 6 judge-style re-check of every panel item on main. Usage: probe.py <base-url>   (replay mode, fresh seed)

Writes to the demo database (one note, RFIs, approvals attempts, one install check). Re-seed afterwards.
"""
import asyncio, collections, concurrent.futures as cf, json, sys, urllib.error, urllib.request
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE = sys.argv[1].rstrip("/")
P = f"{BASE}/api/projects/alpha-l3"


def http(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def short(env, *extra):
    out = {k: env.get(k) for k in ("confidence", "needs_human", "needs_human_reason", "cost_usd")}
    for k in extra:
        out[k] = env.get(k)
    return out


def msg(env):
    r = env.get("result") or {}
    if isinstance(r, dict):
        for k in ("message", "summary", "answer", "verdict", "status"):
            if r.get(k):
                return str(r[k])[:220].replace("\n", " ")
    return str(r)[:220]


def d(res):
    if getattr(res, "isError", False):
        return {"error": " ".join(getattr(c, "text", "") for c in res.content)}
    return getattr(res, "structured_content", None) or json.loads(res.content[0].text)


def b1():
    urls = [f"{P}/{x}" for x in ("flags", "map", "actions")] * 67
    def get(u):
        try:
            return urllib.request.urlopen(u, timeout=60).status
        except urllib.error.HTTPError as e:
            return e.code
        except Exception as e:
            return type(e).__name__
    tot = collections.Counter()
    for _ in range(3):
        with cf.ThreadPoolExecutor(8) as ex:
            tot.update(ex.map(get, urls))
    print("B1/N1 3x201 parallel reads:", dict(tot))


def rest_checks():
    print("health:", http("GET", f"{BASE}/api/health")[1])
    # B2: agent approval, and a person approving the reversed 35 kA deviation
    s, r = http("POST", f"{BASE}/api/actions/ACT-0003/approve", {"role": "AMBER_AGENT"})
    print("B2 agent approve ACT-0003:", s, msg(r))
    s, r = http("POST", f"{BASE}/api/actions/ACT-0003/approve", {"role": "PROJECT_MANAGER"})
    print("B2 person approve reversed ACT-0003:", s, msg(r))
    s, r = http("GET", f"{P}/flags")
    fl = (r.get("result") or {}).get("flags", r.get("result") if isinstance(r.get("result"), list) else [])
    codes = collections.Counter(f.get("code") for f in fl)
    sev = collections.Counter(f.get("severity") for f in fl)
    print("flags after B2 attempts:", len(fl), dict(sev), dict(codes))
    # B11: REST marker_id vs marker
    for q in ("marker=QR-L3-304", "marker_id=QR-L3-304"):
        s, r = http("GET", f"{P}/spot?{q}")
        print(f"B11 spot?{q}:", s, short(r), "|", msg(r))
    # B12: map flags vs backend flags
    s, r = http("GET", f"{P}/map")
    print("B12 /map keys:", list((r.get("result") or r).keys())[:12])


async def mcp_checks():
    async with streamable_http_client(f"{BASE}/mcp") as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            print("MCP tools:", len(tools), tools)

            async def call(name, args):
                return d(await s.call_tool(name, args))

            for q in ["What is the warranty period for the UPS batteries?", "What refrigerant must the chillers use?",
                      "How many spare breakers must each distribution board have?", "What concrete grade for the slab?",
                      "What is the minimum clearance in front of a switchboard?", "What fault rating does SB-2 need?",
                      "What fault rating does ATS-1 need?"]:
                r = await call("lookup_spec", {"question": q})
                res = r.get("result") or {}
                print("B3 lookup_spec |", q, "->", short(r), "| found:", res.get("answer_found"), "| abst:", res.get("abstained"))

            r = await call("ask_why", {"element": "DB-3C"})
            print("PR9 ask_why DB-3C ->", short(r), "|", msg(r))
            r = await call("ask_why", {"element": "SB-2"})
            print("ask_why SB-2 ->", short(r), "|", msg(r))

            for args in [{"item": "PO-1080"}, {"po": "PO-1080"}, {"tag": "SB-2"}, {"item": "generator"},
                         {"item": "generator", "qty": 1}, {"item": "Siemens 3VA breaker"}, {"item": "flux capacitor"},
                         {"tag": "GEN-1"}]:
                r = await call("check_inventory", args)
                print("B11/G1-3 check_inventory", args, "->", short(r), "|", msg(r))

            r = await call("check_spot", {"marker_id": "QR-L3-304"})
            print("B11 check_spot message:", short(r), "|", repr((r.get("result") or {}).get("message"))[:200])

            r = await call("list_open_flags", {})
            fl = (r.get("result") or {}).get("flags", [])
            print("G1 list_open_flags:", len(fl), dict(collections.Counter(f.get("code") for f in fl)))
            late = [f for f in fl if f.get("code") == "LATE_DELIVERY"]
            for f in late[:6]:
                print("   LATE:", f.get("severity"), f.get("element") or f.get("tag"), "|", str(f.get("message"))[:150])

            for q, el in [("Is the SB-2 delivery late?", "SB-2"), ("When does SB-2 arrive?", "SB-2"),
                          ("Why was DB-3C moved?", "DB-3C"), ("Where is the generator stored?", "GEN-1"),
                          ("Can we use 35 kA for SB-2?", "SB-2"), ("Who approved moving DB-3C and when?", "DB-3C")]:
                r = await call("raise_rfi", {"question": q, "raised_by_role": "SITE_MANAGER", "element": el})
                res = r.get("result") or {}
                rfi = res.get("rfi", res)
                print("RFI", repr(q), "->", rfi.get("status"), "| by:", rfi.get("answered_by"), "| to:",
                      rfi.get("raised_to_role") or rfi.get("to_role"), "|", short(r), "|",
                      str(rfi.get("answer") or res.get("message") or "")[:160].replace("\n", " "))

            for room in ("QR-L3-307", "QR-L3-308", "QR-L3-304"):
                r = await call("room_brief", {"marker_id": room})
                print("room_brief", room, "->", short(r), "|", msg(r))

            r = await call("check_drill", {"x": 18, "y": 33, "z": 1.15})
            print("check_drill 18,33,1.15 ->", short(r), "|", msg(r))


asyncio.run(mcp_checks())
rest_checks()
b1()
