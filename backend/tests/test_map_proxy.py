"""/map/ forwards to the site map process. Event streams (the map's automatic build) pass through as they come."""

import httpx
from fastapi.testclient import TestClient


def _fake_map(monkeypatch, handler):
    from amber_site import api as api_mod

    real = httpx.AsyncClient
    monkeypatch.setattr(api_mod.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return api_mod.app


def test_map_proxy_streams_events_and_forwards_uploads(app, monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/build"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  stream=httpx.ByteStream(b'data: {"type": "zone"}\n\ndata: {"type": "done"}\n\n'))
        seen["method"], seen["body"], seen["query"] = request.method, request.content, request.url.query
        return httpx.Response(200, json={"kind": "drawing"})

    api = _fake_map(monkeypatch, handler)
    c = TestClient(api)  # no lifespan: the MCP session manager may start only once per process
    with c.stream("GET", "/map/api/autobuild/projects/x/build?pace=0") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    assert body.count("data: ") == 2 and '"done"' in body
    r = c.put("/map/api/autobuild/projects/x/files?filename=plan.pdf", content=b"%PDF-1.4 test")
    assert r.json() == {"kind": "drawing"}
    assert seen == {"method": "PUT", "body": b"%PDF-1.4 test", "query": b"filename=plan.pdf"}


def test_map_proxy_says_when_the_map_is_down(app, monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refused")

    api = _fake_map(monkeypatch, handler)
    c = TestClient(api)
    r = c.get("/map/")
    assert r.status_code == 502 and "Ideal map is not running" in r.text
