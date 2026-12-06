"""Amber's morning on the sample site, told through the MCP tools, as a plain transcript for people to read.

    uv run python tools/amber_story.py                      # read-only: what Amber learns and what it may do alone
    uv run python tools/amber_story.py --with-person        # also: a person approves in the portal, Amber delivers,
                                                            # the Ideal map gets a new version (changes the demo DB;
                                                            # re-seed afterwards for a clean demo)

Needs `amber-site serve` running (replay mode is fine: nothing here calls a model). Pass another MCP URL as the
first argument if the server runs elsewhere.
"""

from __future__ import annotations

import asyncio
import json
import sys
import textwrap
import time
import urllib.request
from typing import Any

from mcp import ClientSession

W = 100


def say(who: str, text: str) -> None:
    pad = " " * (len(who) + 2)
    print(textwrap.fill(text, W, initial_indent=f"{who}: ", subsequent_indent=pad))


def step(n: int, title: str) -> None:
    print(f"\n{'-' * W}\n{n}. {title}\n{'-' * W}")


def short(text: str | None, n: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def source(env: dict, prefer: str | None = None) -> str:
    srcs = env.get("sources") or [{}]
    s = next((x for x in srcs if x.get("source_type") == prefer), srcs[0]) if prefer else srcs[0]
    if not s:
        return "no source"
    where = " ".join(x for x in (s.get("doc"), s.get("locator")) if x)
    return f"{where}: \"{short(s.get('quote'), 70)}\"" if s.get("quote") else where


def meta(env: dict, ms: float) -> str:
    conf = env.get("confidence")
    person = "yes, " + (env.get("needs_human_reason") or "").replace("_", " ") if env.get("needs_human") else "no"
    return (f"   [confidence {conf:.2f} · needs a person: {person} · {len(env.get('sources') or [])} sources · "
            f"{ms:.0f} ms · ${env.get('cost_usd') or 0:.4f}]" if conf is not None else "")


async def call(s: ClientSession, tool: str, **args: Any) -> tuple[dict, float]:
    t0 = time.perf_counter()
    res = await s.call_tool(tool, args)
    ms = (time.perf_counter() - t0) * 1000
    if getattr(res, "isError", False):
        return {"error": " ".join(getattr(c, "text", "") for c in res.content)}, ms
    env = getattr(res, "structured_content", None) or json.loads(res.content[0].text)
    print(f"\n> {tool}({', '.join(f'{k}={v!r}' for k, v in args.items())})")
    return env, ms


def rest(base: str, path: str, body: dict | None = None) -> Any:
    req = urllib.request.Request(base + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (local demo server)
        return json.loads(r.read().decode("utf-8"))


async def story(s: ClientSession, base: str, with_person: bool) -> None:
    await s.initialize()
    tools = (await s.list_tools()).tools
    print(f"Connected to Site Memory: {len(tools)} tools. Every answer below is the same envelope: result, confidence, "
          "needs_human, sources.")

    step(1, "What is wrong on site right now?")
    env, ms = await call(s, "list_open_flags", severity="critical")
    flags = env["result"]["flags"]
    say("Site Memory", f"{len(flags)} critical problem(s).")
    for f in flags:
        tag = (f.get("element_id") or "").split(":")[-1] or "site"
        print(f"   - {tag}: {short(f['message'], 110)}")
    print(meta(env, ms))

    step(2, "Why is DB-3C where it is? (the decision trail, with the recording behind it)")
    env, ms = await call(s, "ask_why", element="DB-3C")
    for line in (env["result"].get("explanation_lines") or [env["result"].get("explanation", "")])[:2]:
        say("Site Memory", short(line, 300))
    print(f"   source: {source(env, prefer='span')}")
    print(meta(env, ms))

    step(3, "Can the crew drill here? (no wall gets opened to look)")
    env, ms = await call(s, "check_drill", x=18, y=33, z=1.15)
    r = env["result"]
    say("Site Memory", f"{r['verdict'].upper()}: {short(r.get('message'), 200)}")
    print(f"   source: {source(env)}")
    print(meta(env, ms))
    env, ms = await call(s, "check_drill", x=46, y=30, z=1.0)
    r = env["result"]
    say("Site Memory", f"{r['verdict'].upper()}: {short(r.get('message'), 200)}")
    print(meta(env, ms))

    step(4, "What does the spec require? (and what happens when the spec doesn't say)")
    env, ms = await call(s, "lookup_spec", question="what fault rating does SB-2 need?")
    rules = [x["rule"] for x in env["result"].get("rules", [])]
    say("Site Memory", f"Rule: {'; '.join(rules) or 'none'}")
    print(f"   source: {source(env)}")
    print(meta(env, ms))
    env, ms = await call(s, "lookup_spec", question="what fault rating does ATS-1 need?")
    r = env["result"]
    found = r.get("answer_found")
    say("Site Memory", "Answer found." if found else
        f"No clause covers this ({', '.join(r.get('not_covered') or []) or 'not found'}). Not guessing: a person decides.")
    print(meta(env, ms))

    step(5, "What may Amber send on its own, and what waits for a person? (routing.yaml decides)")
    env, ms = await call(s, "list_raises", status="queued")
    q = env["result"]["raises"]
    say("Site Memory", f"{len(q)} heads-up(s) Amber can deliver now, no approval needed:")
    for x in q[:5]:
        print(f"   - to {x['to_role']}: {short(x['subject'], 90)}")
    env, ms = await call(s, "list_raises", status="held")
    held = env["result"]["raises"]
    say("Site Memory", f"{len(held)} item(s) held: they commit money or change drawings, so a person approves first:")
    for x in held[:5]:
        print(f"   - to {x['to_role']}: {short(x['subject'], 90)}")

    if not with_person:
        print("\n(Run with --with-person to see a person approve one, Amber deliver it, and the map update.)")
        return

    step(6, "A person approves in the portal; Amber delivers; the Ideal map updates")
    acts = rest(base, "/api/projects/alpha-l3/actions?status=draft")["result"]["actions"]
    move = next((a for a in acts if a["type"] == "drawing_revision"), None)
    if not move:
        say("Story", "No drawing revision is waiting (already approved?). Re-seed for a clean run.")
        return
    before = len(rest(base, "/map/api/projects/alpha-l3/ideal/versions"))
    rest(base, f"/api/actions/{move['id']}/approve", {"role": "ENGINEER_OF_RECORD", "note": "Approved in the coordination meeting"})
    say("Person (engineer of record, in the portal)", f"Approves: {move['title']}")
    env, ms = await call(s, "list_raises", status="queued", to_role="MEP_COORDINATOR")
    released = [x for x in env["result"]["raises"] if x.get("source_id") == move["id"]]
    for x in released:
        say("Site Memory", f"Now released to Amber: {x['subject']} -> {x['to_address']}")
        await call(s, "acknowledge_raise", raise_id=x["id"], picked_up_by="amber-mail-agent", external_ref="MAIL-DEMO-1")
        env2, _ = await call(s, "close_raise", raise_id=x["id"], outcome="delivered", by="amber-mail-agent")
        say("Amber", f"Delivered to the MEP coordinator. Raise is {env2['result']['raise']['status']}.")
    for _ in range(10):  # the map mirrors approvals on its next poll
        versions = rest(base, "/map/api/projects/alpha-l3/ideal/versions")
        if len(versions) > before:
            break
        time.sleep(1)
    m = rest(base, "/map/api/projects/alpha-l3/ideal")
    db = next((i for i in m["items"] if i["tag"] == "DB-3C"), {})
    say("Ideal map", f"Now version {m['version']} (was {before}). DB-3C is in room {db.get('zone_id')}, "
        f"citing the approval.")


async def main(target: str, with_person: bool) -> None:
    from mcp.client.streamable_http import streamable_http_client
    base = target.rsplit("/mcp", 1)[0]
    async with streamable_http_client(target) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await story(s, base, with_person)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    asyncio.run(main(args[0] if args else "http://127.0.0.1:8000/mcp", "--with-person" in sys.argv))
