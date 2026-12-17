"""Load a site for Site Foresight: the schedule, today's state of each task, free-text documents, and what people have
confirmed or verified since.

A site folder holds:
- `site.yaml`: name and the as-of date ("today" for the forecast).
- `schedule.csv`: Amber's schedule format (code,name,zone,tags,start,finish). Optional extra columns are read when
  present: `predecessors` (codes separated by ; as P6 / MS Project exports give them) and `trade`.
- `site_state.csv` (optional): per task, progress, material status and ETA, crew level, and who verified it (a role,
  never a person). A task with no row is "state unknown": 0% progress, not verified.
- `docs/` (optional): site notes, method statements, RFIs as text. Only the link extractor reads these.

What people do afterwards (confirm a suggested link, verify a task) is written to the var dir, never into the site
folder, so the committed demo data stays as it is and `--reset` gives the clean demo back.
"""

from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import rules as R

MATERIAL = {"on_site", "ordered", "not_ordered"}
CREW = {"reduced": -1, "normal": 0, "boosted": 1}
ROLE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,40}$")
# words people type in a "verified by" cell that mean "not verified": never accepted as a role
NOT_A_ROLE = {"NONE", "NO", "NA", "N_A", "NIL", "NULL", "PENDING", "TBD", "TBC", "FALSE", "UNVERIFIED", "NOT_VERIFIED",
              "NOBODY", "UNKNOWN", "WAITING", "OPEN"}


@dataclass
class Task:
    code: str
    name: str
    zone: str
    start: date
    finish: date
    trade: str | None
    trade_how: str
    predecessors: list[str] = field(default_factory=list)
    progress: float = 0.0             # 0..1
    material: str = "on_site"         # on_site | ordered | not_ordered
    material_eta: date | None = None
    crew: str = "normal"
    verified_by_role: str | None = None
    verified_on: date | None = None
    recent_rate: float | None = None  # progress over the last 3 days / planned progress for 3 days (1.0 = on plan)
    state_known: bool = False

    @property
    def verified(self) -> bool:
        return bool(self.verified_by_role)

    @property
    def duration(self) -> int:
        return max(1, (self.finish - self.start).days + 1)

    @property
    def done(self) -> bool:
        return self.verified or self.progress >= 1.0 - 1e-9

    def label(self) -> str:
        return f"{self.name} ({self.code})"


@dataclass
class Site:
    name: str
    slug: str
    root: Path
    as_of: date
    tasks: dict[str, Task]
    docs: dict[str, str]
    human: dict[str, Any]
    human_path: Path

    def rooms(self) -> list[str]:
        return sorted({t.zone for t in self.tasks.values() if t.zone})

    def room_tasks(self, room: str) -> list[Task]:
        return sorted((t for t in self.tasks.values() if t.zone == room), key=lambda t: (t.start, t.code))


def _date(value: str | None, what: str) -> date | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{what}: {value!r} is not a date (YYYY-MM-DD)") from exc


def _float(value: str | None, what: str, lo: float, hi: float) -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        v = float(value)
    except ValueError as exc:
        raise ValueError(f"{what}: {value!r} is not a number") from exc
    if not lo <= v <= hi:
        raise ValueError(f"{what}: {v:g} is outside {lo:g}..{hi:g}")
    return v


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "site"


def human_dir(slug: str) -> Path:
    from ..config import get_settings
    return get_settings().var_dir / "foresight" / slug


def load_site(root: str | Path, as_of: date | None = None) -> Site:
    """Read a site folder. Bad data raises ValueError with the file and row, never a half-loaded site."""
    root = Path(root).expanduser().resolve()
    if not (root / "schedule.csv").is_file():
        raise ValueError(f"{root}: no schedule.csv (a Site Foresight site folder needs one)")
    meta = yaml.safe_load((root / "site.yaml").read_text(encoding="utf-8")) if (root / "site.yaml").is_file() else {}
    meta = meta or {}
    name = str(meta.get("name") or root.name)
    today = as_of or _date(str(meta.get("as_of") or ""), "site.yaml as_of") or date.today()

    tasks: dict[str, Task] = {}
    for i, row in enumerate(_rows(root / "schedule.csv"), start=2):
        where = f"schedule.csv line {i}"
        code = row.get("code", "")
        if not code:
            raise ValueError(f"{where}: empty code")
        if code in tasks:
            raise ValueError(f"{where}: duplicate task code {code}")
        start, finish = _date(row.get("start"), f"{where} start"), _date(row.get("finish"), f"{where} finish")
        if not start or not finish:
            raise ValueError(f"{where}: {code} needs a start and a finish date")
        if finish < start:
            raise ValueError(f"{where}: {code} finishes before it starts")
        trade, how = R.classify(row.get("name", ""), row.get("trade") or None)
        preds = [p.strip() for p in re.split(r"[;,]", row.get("predecessors") or "") if p.strip()]
        tasks[code] = Task(code=code, name=row.get("name", ""), zone=row.get("zone", ""), start=start, finish=finish,
                           trade=trade, trade_how=how, predecessors=preds)
    if not tasks:
        raise ValueError(f"{root / 'schedule.csv'}: no tasks (only a header, or empty), so there is nothing to gate")
    for t in tasks.values():
        missing = [p for p in t.predecessors if p not in tasks]
        if missing:
            raise ValueError(f"schedule.csv: {t.code} lists predecessors that are not in the schedule: {missing}")

    state = root / "site_state.csv"
    if state.is_file():
        for i, row in enumerate(_rows(state), start=2):
            where = f"site_state.csv line {i}"
            t = tasks.get(row.get("code", ""))
            if t is None:
                raise ValueError(f"{where}: task {row.get('code')!r} is not in schedule.csv")
            pct = _float(row.get("progress_pct"), f"{where} progress_pct", 0, 100)
            t.progress = (pct or 0.0) / 100.0
            mat = (row.get("material") or "on_site").lower()
            if mat not in MATERIAL:
                raise ValueError(f"{where}: material must be one of {sorted(MATERIAL)}, not {mat!r}")
            t.material = mat
            t.material_eta = _date(row.get("material_eta"), f"{where} material_eta")
            if mat == "ordered" and t.material_eta is None:
                raise ValueError(f"{where}: {t.code} material is ordered but has no material_eta")
            crew = (row.get("crew") or "normal").lower()
            if crew not in CREW:
                raise ValueError(f"{where}: crew must be one of {sorted(CREW)}, not {crew!r}")
            t.crew = crew
            role = (row.get("verified_by_role") or "").strip().upper().replace(" ", "_").replace("/", "_") or None
            if role and (not ROLE_RE.match(role) or role in NOT_A_ROLE):
                raise ValueError(f"{where}: verified_by_role must be the role that verified it, like SITE_ENGINEER, or "
                                 f"empty; not {row.get('verified_by_role')!r}")
            if role and role not in R.trade_rules()["inspectors"]:
                raise ValueError(f"{where}: {role} is not an inspecting role (trade_rules.yaml `inspectors`); a trade "
                                 "can't sign off its own work")
            if role and (pct is None or pct < 100):
                raise ValueError(f"{where}: {t.code} is marked verified by {role} but progress_pct is "
                                 f"{'empty' if pct is None else format(pct, 'g')}; verified work is 100% done. Fix one of them.")
            t.verified_by_role = role
            t.verified_on = _date(row.get("verified_on"), f"{where} verified_on")
            if t.verified_on and t.verified_on > today:
                raise ValueError(f"{where}: {t.code} verified_on {t.verified_on.isoformat()} is after the site's date "
                                 f"{today.isoformat()} (site.yaml as_of, or today): a check can't be in the future")
            rr = _float(row.get("recent_progress_pct"), f"{where} recent_progress_pct", 0, 100)
            t.recent_rate = None if rr is None else (rr / 100.0) / (3.0 / t.duration)
            t.state_known = True

    docs = {}
    if (root / "docs").is_dir():
        for p in sorted((root / "docs").iterdir()):
            if p.suffix.lower() in {".txt", ".md"}:
                docs[p.name] = p.read_text(encoding="utf-8")

    slug = slugify(name)
    hpath = human_dir(slug) / "human.json"
    human = json.loads(hpath.read_text(encoding="utf-8")) if hpath.is_file() else {}
    human.setdefault("confirmed_links", [])
    human.setdefault("verifications", [])
    for v in human["verifications"]:  # a verification recorded since overrides the committed state file
        if v["task"] in tasks:
            t = tasks[v["task"]]
            t.verified_by_role, t.verified_on = v["by_role"], _date(v["at"][:10], "human.json verification")
            t.progress = 1.0
    return Site(name=name, slug=slug, root=root, as_of=today, tasks=tasks, docs=docs, human=human, human_path=hpath)


def _save_human(site: Site) -> None:
    site.human_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = site.human_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(site.human, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, site.human_path)


def _check_role(role: str) -> str:
    role = (role or "").strip().upper()
    if not ROLE_RE.match(role) or role in NOT_A_ROLE:
        raise ValueError(f"role must be a role such as SITE_ENGINEER or SITE_MANAGER (roles, never names), not {role!r}")
    return role


def _now() -> str:
    """Local time with its UTC offset: the date part is the date on site. (A UTC date put a check made between
    midnight and 05:30 in India on the day before, so a cure wait would end a day early.)"""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def record_verification(site: Site, task_code: str, by_role: str, method: str = "inspection") -> dict[str, Any]:
    """A person has seen the work finished (the "detect" step of predict → gate → detect → stop). Recorded with the
    role and time, never a name. Verified work counts as done."""
    if task_code not in site.tasks:
        raise ValueError(f"no task {task_code!r} in {site.name}")
    role = _check_role(by_role)
    if role not in R.trade_rules()["inspectors"]:
        raise ValueError(f"{role} is not an inspecting role ({', '.join(sorted(R.trade_rules()['inspectors']))}); "
                         "a trade can't sign off its own work. Add the role to trade_rules.yaml `inspectors` if it inspects.")
    entry = {"task": task_code, "by_role": role, "at": _now(), "method": method}
    site.human["verifications"] = [v for v in site.human["verifications"] if v["task"] != task_code] + [entry]
    _save_human(site)
    return entry


def record_link_confirmation(site: Site, edge_id: str, by_role: str, quote: str | None = None,
                             source_doc: str | None = None) -> dict[str, Any]:
    """A person confirms a suggested link. The quote and its document are kept with it, so the confirmation still
    counts if a later extraction no longer proposes the link (graph.build_graph)."""
    entry = {"edge_id": edge_id, "by_role": _check_role(by_role), "at": _now(), "quote": quote, "source_doc": source_doc}
    site.human["confirmed_links"] = [c for c in site.human["confirmed_links"] if c["edge_id"] != edge_id] + [entry]
    _save_human(site)
    return entry
