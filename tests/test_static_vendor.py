"""The map's browser libraries are served from static/vendor, never a CDN (panel review B9): a site network that
blocks CDNs, or no internet at all, must not blank the 3D map or the PDF tracing page."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "sitemap" / "static"
VENDOR = STATIC / "vendor"


def test_pages_load_nothing_from_another_host():
    for f in STATIC.glob("*.*"):
        if f.suffix in {".html", ".js", ".css"}:
            text = f.read_text(encoding="utf-8")
            assert not re.search(r"""(?:src|href|import|from|url)\s*[=(]?\s*["']https?://""", text), f.name
            assert not re.search(r"cdnjs|jsdelivr|unpkg", text), f.name


def test_vendored_files_match_their_recorded_checksums():
    table = (VENDOR / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([^`]+)` \|.*\| `([0-9a-f]{64})` \|$", table, re.M)
    assert {name for name, _ in rows} == {"three.module.min.js", "three.core.min.js", "OrbitControls.js",
                                          "pdf.min.mjs", "pdf.worker.min.mjs"}
    for name, sha in rows:
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == sha, name
