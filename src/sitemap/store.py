"""Append-only event log per project. Ideal map version N = baseline compiled from
the source records + the first N-1 approved amendments. Nothing is ever rewritten,
so every past version stays reproducible (the time slider and diff rely on this)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from .compiler import build_ideal
from .review import review_flags  # the automatic build's notes on what it read uncertainly
from .models import Amendment, Event, Flag, IdealMap, VersionInfo
from .sources import ProjectSources, load_project

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECTS_DIR = Path(os.environ.get("SITEMAP_PROJECTS", REPO_ROOT / "projects"))
RUNTIME_DIR = Path(os.environ.get("SITEMAP_RUNTIME", REPO_ROOT / "runtime"))


class AmendmentRejected(ValueError):
    pass


class ProjectStore:
    def __init__(self, project_root: Path, runtime_root: Path):
        self.root = Path(project_root)
        self.src: ProjectSources = load_project(self.root)
        self.log = Path(runtime_root) / self.src.meta["id"] / "events.jsonl"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        if not self.events():
            self._append("baseline", {"source_hashes": self.src.hashes})

    # -- log

    def events(self) -> list[Event]:
        if not self.log.exists():
            return []
        return [Event.model_validate_json(ln) for ln in self.log.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def _append(self, kind: str, payload: dict) -> Event:
        ev = Event(seq=len(self.events()) + 1, at=datetime.now(UTC), kind=kind, payload=payload)
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write(ev.model_dump_json() + "\n")
        return ev

    # -- reads

    def amendments(self) -> list[Amendment]:
        return [Amendment.model_validate(e.payload["amendment"]) for e in self.events() if e.kind == "amendment_approved"]

    def versions(self) -> list[VersionInfo]:
        out = []
        for i, e in enumerate(self.events(), start=1):
            if e.kind == "baseline":
                summary = "Baseline compiled from drawings, spec, POs and schedule"
            else:
                am = e.payload["amendment"]
                summary = f"{am['id']}: {am['kind']} on {am['tag']} ({am['reason']})"
            out.append(VersionInfo(version=i, at=e.at, kind=e.kind, summary=summary))
        return out

    def ideal(self, version: int | None = None) -> IdealMap:
        events = self.events()
        latest = len(events)
        version = latest if version is None else version
        if not 1 <= version <= latest:
            raise KeyError(f"Version {version} does not exist (1..{latest}).")
        amendments = self.amendments()[: version - 1]
        return build_ideal(self.src, amendments, version, events[version - 1].at, self._source_flags(events[0]))

    def _source_flags(self, baseline: Event) -> list[Flag]:
        recorded = baseline.payload.get("source_hashes", {})
        changed = sorted(n for n in set(recorded) | set(self.src.hashes) if recorded.get(n) != self.src.hashes.get(n))
        if not changed:
            return review_flags(self.root)
        return [*review_flags(self.root), Flag(code="SOURCES_CHANGED", severity="warning", subject=self.src.meta["id"],
                     message=f"Source files changed since the baseline was recorded: {', '.join(changed)}. Past versions now reflect the new files.",
                     citations=[self.src.project_citation])]

    # -- writes

    def approve(self, amendment: Amendment) -> IdealMap:
        existing = self.amendments()
        if any(a.id == amendment.id for a in existing):
            raise AmendmentRejected(f"Amendment {amendment.id} was already approved; not applying it twice.")
        try:  # dry run: never log an amendment that cannot apply
            build_ideal(self.src, [*existing, amendment], 0, amendment.approved_at, strict=True)
        except ValueError as exc:
            raise AmendmentRejected(str(exc)) from exc
        self._append("amendment_approved", {"amendment": amendment.model_dump(mode="json")})
        return self.ideal()


def list_projects(projects_dir: Path | None = None) -> list[dict]:
    out = []
    for p in sorted(Path(projects_dir or PROJECTS_DIR).glob("*/project.json")):
        meta = json.loads(p.read_text(encoding="utf-8"))
        setup = meta.get("setup") or {}
        out.append({"id": meta["id"], "name": meta["name"], "synthetic": meta.get("synthetic", False),
                    "editable": bool(setup), "traced": bool(setup.get("traced", True))})
    return out


def open_project(project_id: str, projects_dir: Path | None = None, runtime_dir: Path | None = None) -> ProjectStore:
    for p in Path(projects_dir or PROJECTS_DIR).glob("*/project.json"):
        if json.loads(p.read_text(encoding="utf-8"))["id"] == project_id:
            return ProjectStore(p.parent, runtime_dir or RUNTIME_DIR)
    raise KeyError(f"Unknown project {project_id}")
