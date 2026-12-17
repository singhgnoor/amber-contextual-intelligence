"""Shared helpers for the Site Foresight tests: a private copy of the demo site that a test may edit."""

from __future__ import annotations

import shutil
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1] / "demo" / "site_foresight"


def demo_copy(tmp_path: Path) -> Path:
    dst = tmp_path / "site"
    shutil.copytree(DEMO, dst)
    return dst


def edit_csv(path: Path, drop_codes: tuple[str, ...] = (), replace: dict[str, str] | None = None) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    out = [ln for ln in lines if not any(ln.startswith(c + ",") for c in drop_codes)]
    text = "\n".join(out) + "\n"
    for old, new in (replace or {}).items():
        assert old in text, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
