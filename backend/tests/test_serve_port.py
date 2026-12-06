"""serve refuses a port another server already answers on (panel review N8).

Before: on Windows, an old server on 0.0.0.0:8000 didn't stop a new one binding 127.0.0.1:8000, so both "ran" and the
browser kept reaching the old one. Now serve checks by connecting first and stops with a plain message."""

from __future__ import annotations

import socket

import pytest

from amber_site import cli


@pytest.mark.parametrize("bind", ["0.0.0.0", "127.0.0.1"])
def test_serve_stops_when_the_port_answers(monkeypatch, capsys, bind):
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: pytest.fail("must not start a second server"))
    with socket.socket() as busy:
        busy.bind((bind, 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.raises(SystemExit) as e:
            cli.main(["serve", "--port", str(port), "--no-map"])
    assert f"Port {port} is already in use" in str(e.value.code) and f"--port {port + 10}" in str(e.value.code)


def test_serve_starts_on_a_free_port(monkeypatch):
    import uvicorn
    started = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, log_level: started.update(host=host, port=port))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # free once closed
    cli.main(["serve", "--port", str(port), "--no-map"])
    assert started == {"host": "127.0.0.1", "port": port}
