"""The full Site Foresight pipeline: site → links (schedule, rules, validated suggestions) → gate → forecast → reports.

`analyse()` is what `site-foresight run` and the API call. The gate is always recomputed from the current site state
and people's confirmations (cheap, no model). The forecast (rollouts) is the expensive part and is saved with the time it
was made, so the door brief can show it next to the live gate and say how old it is.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .extraction import (
    FixtureProvider,
    LinkProvider,
    doc_sha,
    extract_links,
    provider_from_env,
)
from .gate import gate_room
from .graph import Graph, build_graph
from .site import Site, human_dir, load_site

log = logging.getLogger("amber_site.foresight.engine")
# the demo site in this checkout; AMBER_FORESIGHT_SITE points the API and CLI at another site folder
DEFAULT_SITE = Path(os.environ.get("AMBER_FORESIGHT_SITE") or Path(__file__).resolve().parents[3] / "demo" / "site_foresight")


def out_dir(site: Site) -> Path:
    return human_dir(site.slug)


def schedule_sha(site: Site) -> str:
    return doc_sha((site.root / "schedule.csv").read_text(encoding="utf-8"))


class NoSuchRoom(ValueError):
    """The Site Foresight site has no such room (not an error in the data)."""


def _saved_suggestions(site: Site) -> list[dict[str, Any]] | None:
    """The link suggestions saved by the last `run`, if they were made from these exact documents."""
    path = out_dir(site) / "extraction.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    docs = {k: doc_sha(v) for k, v in site.docs.items()}
    if data.get("doc_sha256") != docs or data.get("schedule_sha256") != schedule_sha(site):
        return None  # documents or schedule changed since: extract again (offline fixtures) instead of trusting old links
    return data["accepted"]


def links(site: Site, provider: LinkProvider | None = None, fresh: bool = False) -> tuple[Graph, dict[str, Any]]:
    """The graph with model suggestions. Reuses the last run's validated suggestions unless `fresh` (a web request never
    triggers a live model call: without a saved run it falls back to the offline fixtures)."""
    base = build_graph(site)
    saved = None if fresh else _saved_suggestions(site)
    if saved is not None:
        return build_graph(site, saved), {"provider": "saved", "accepted": saved, "rejected": [], "calls": 0, "failed": 0}
    prov = provider or (provider_from_env(site) if fresh else FixtureProvider(site.root / "llm_fixtures"))
    ex = extract_links(site, prov, base.edges)
    return build_graph(site, ex.accepted), ex.as_dict()


def analyse(site_root: str | Path = DEFAULT_SITE, provider: LinkProvider | None = None, forecast: bool = True,
            n: int | None = None, rooms: list[str] | None = None, fresh_links: bool = True) -> dict[str, Any]:
    from .planner import N_ROLLOUTS, plan
    from .report import room_report
    site = load_site(site_root)
    graph, extraction = links(site, provider, fresh=fresh_links)
    model = None
    if forecast:
        from .model import get_model
        model = get_model()
    reports = {}
    for room in rooms or site.rooms():
        if room not in site.rooms():
            raise NoSuchRoom(f"no room {room!r} in {site.name} (rooms: {', '.join(site.rooms())})")
        gate = gate_room(graph, room)
        forecasts = []
        if model is not None:
            for g in gate["gates"]:
                # a HOLD that is only a cure or test wait has nothing unfinished under it: nothing to forecast
                if g["status"] == "HOLD" and not g["done"] and g["unverified_under"]:
                    forecasts.append(plan(model, graph, g["task"], n=n or N_ROLLOUTS))
        reports[room] = room_report(site, graph, gate, forecasts)
    meta = None
    if model is not None:
        meta = {"trained_seed": model.meta.get("seed"), "versions": model.meta.get("versions"),
                "test_metrics": model.meta.get("metrics", {}).get("test")}
    return {"site": site.name, "slug": site.slug, "as_of": site.as_of.isoformat(),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rooms": reports, "extraction": extraction, "problems": graph.problems, "model": meta,
            "edges": [e.as_dict() for e in graph.edges], "corroborated": graph.corroborated,
            "_site": site}


def save(result: dict[str, Any], folder: Path | None = None) -> Path:
    """report.json, extraction.json, and one Markdown and one HTML door brief per room."""
    from .report import door_page, room_markdown
    site: Site = result["_site"]
    folder = folder or out_dir(site)
    (folder / "rooms").mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in result.items() if not k.startswith("_")}
    (folder / "report.json").write_text(json.dumps(clean, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    ex = dict(result["extraction"])
    ex["doc_sha256"] = {k: doc_sha(v) for k, v in site.docs.items()}
    ex["schedule_sha256"] = schedule_sha(site)
    if ex.get("provider") != "saved":
        (folder / "extraction.json").write_text(json.dumps(ex, indent=1, ensure_ascii=False), encoding="utf-8")
    for room, rep in result["rooms"].items():
        (folder / "rooms" / f"{room}.md").write_text(room_markdown(rep), encoding="utf-8")
        (folder / "rooms" / f"{room}.html").write_text(door_page(rep, result["generated_at"]), encoding="utf-8")
    return folder


def saved_report(site: Site) -> dict[str, Any] | None:
    path = out_dir(site) / "report.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def site_project(site_root: str | Path = DEFAULT_SITE) -> str | None:
    """The Amber project this Foresight site belongs to (site.yaml `project`), or None for a stand-alone site. Its card
    is added to Amber's room briefs only for that project, so a room number two sites share never mixes them up."""
    import yaml
    p = Path(site_root) / "site.yaml"
    try:
        return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("project") if p.is_file() else None
    except Exception:  # noqa: BLE001 - a broken site.yaml is reported by load_site where it matters
        return None


def live_room(site_root: str | Path, room: str) -> dict[str, Any]:
    """The room as of now: the gate recomputed from the current state; the forecast from the last run, kept only for
    covering tasks that are still on HOLD (a forecast for work verified since would be stale)."""
    from .report import room_report
    site = load_site(site_root)
    if room not in site.rooms():
        raise NoSuchRoom(f"no room {room!r} in {site.name}")
    graph, _ = links(site)
    gate = gate_room(graph, room)
    saved = saved_report(site)
    held = {g["task"] for g in gate["gates"] if g["status"] == "HOLD"}
    forecasts = [f for f in ((saved or {}).get("rooms", {}).get(room, {}).get("forecasts") or []) if f["task"] in held]
    rep = room_report(site, graph, gate, forecasts)
    rep["forecast_made_at"] = (saved or {}).get("generated_at")
    return rep
