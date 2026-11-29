from __future__ import annotations

from pathlib import Path

import pytest

from amber_site.db import connect, init_schema
from amber_site.seed import seed_all

BACKEND = Path(__file__).resolve().parents[1]
PROJECTS = BACKEND / "projects"


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "app.db")
    init_schema(c)
    seed_all(c, PROJECTS)
    yield c
    c.close()


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """A full App on a temp var dir with the scripted LLM."""
    monkeypatch.setenv("AMBER_VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setenv("AMBER_LLM_MODE", "off")
    monkeypatch.setenv("AMBER_GROUNDING", "off")  # tests inject a StubDetector where they need one
    from amber_site import services
    from amber_site.config import Settings
    from tests.fakes import ScriptedLLM

    a = services.App(Settings())
    a.llm = ScriptedLLM(sink=a._log_call)
    services.set_app(a)
    yield a
    services.set_app(None)
