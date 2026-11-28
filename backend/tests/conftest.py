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
