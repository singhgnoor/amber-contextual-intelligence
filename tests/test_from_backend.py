"""The site map's alpha-l3 is generated from the backend's sample project, so both apps show the same rooms, tags,
models and spec clauses. If this fails, the backend sample changed: run `uv run sitemap-import` and commit."""

from __future__ import annotations

from pathlib import Path

from sitemap import from_backend

COMMITTED = Path(__file__).resolve().parents[1] / "projects" / "alpha-l3"


def test_committed_alpha_l3_matches_the_backend_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(from_backend, "OUT", tmp_path)
    from_backend.build()
    generated = sorted(p.name for p in tmp_path.iterdir())
    assert generated, "the importer wrote nothing"
    stale = [name for name in generated
             if (tmp_path / name).read_text(encoding="utf-8").replace("\r\n", "\n")
             != (COMMITTED / name).read_text(encoding="utf-8").replace("\r\n", "\n")]
    assert not stale, f"projects/alpha-l3 is out of date ({', '.join(stale)}): run `uv run sitemap-import`"
