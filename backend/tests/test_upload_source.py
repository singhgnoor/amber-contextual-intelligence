"""Captures from the Eyes of Amber phone app are recorded as uploaded_via "app" (panel review N6).

Before: the app posted to the same REST route as any script, so its uploads were stored as "api"."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from amber_site.db import one


@pytest.mark.parametrize("sent,stored", [("app", "app"), (None, "api"), ("mcp", "api"), ("seed", "api")])
def test_uploaded_via(app, sent, stored):
    from amber_site.api import app as api
    data = {"kind": "text", "text": "Checked the riser door.", "client_capture_id": f"src-{sent}"}
    if sent:
        data["uploaded_via"] = sent  # only "app" is taken as given; a client can't pass itself off as seed or MCP
    assert TestClient(api).post("/api/projects/alpha-l3/captures", data=data).status_code == 200
    row = one(app.conn, "SELECT uploaded_via FROM captures WHERE client_capture_id = ?", (f"src-{sent}",))
    assert row["uploaded_via"] == stored
