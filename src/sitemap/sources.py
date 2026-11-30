"""Load a project folder into records that each carry a Citation, and resolve
citations back to the source file. Nothing here knows about any specific project:
file names come from project.json and CSV columns are read by name."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Citation, SourceType

REQUIRED_FILES = ("zones", "equipment_schedule", "po")
OPTIONAL_FILES = ("spec", "schedule")
GEOMETRY_FILE = "geometry_defaults.json"


@dataclass
class Record:
    data: dict[str, Any]
    citation: Citation


@dataclass
class ProjectSources:
    root: Path
    meta: dict[str, Any]
    zones: list[Record] = field(default_factory=list)
    equipment: list[Record] = field(default_factory=list)
    spec: list[Record] = field(default_factory=list)
    po: list[Record] = field(default_factory=list)
    schedule: list[Record] = field(default_factory=list)
    geometry_defaults: list[Record] = field(default_factory=list)
    geometry_error: str | None = None
    missing_optional: list[str] = field(default_factory=list)
    hashes: dict[str, str] = field(default_factory=dict)

    @property
    def project_citation(self) -> Citation:
        return Citation(
            source_type="zones",
            doc="project.json",
            locator="id " + self.meta["id"],
            excerpt=self.meta["id"],
        )


def normalise_tag(tag: str) -> str:
    """'PDU A1', 'pdu-a1' and 'PDU-A1' all become 'PDUA1'."""
    return re.sub(r"[^A-Z0-9]", "", tag.upper())


def parse_value(raw: str) -> Any:
    raw = raw.strip()
    try:
        num = float(raw)
    except ValueError:
        return raw
    return int(num) if num.is_integer() else num


def parse_attributes(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for part in (raw or "").split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            out[key.strip()] = parse_value(value)
    return out


def _read_csv(path: Path, source_type: SourceType, columns: dict[str, str] | None = None) -> list[Record]:
    """`columns` maps a header in the file to the name the compiler reads (e.g. 'PO Number' -> 'po_id'),
    so a site's own export stays the cited file, unchanged. It comes from project.json `columns`."""
    columns = columns or {}
    lines = path.read_text(encoding="utf-8-sig").splitlines()  # utf-8-sig: Excel CSVs start with a BOM
    rows = list(csv.DictReader(lines))
    data_lines = [ln for ln in lines[1:] if ln.strip()]
    records = []
    for n, row in enumerate(rows, start=1):
        excerpt = data_lines[n - 1] if len(data_lines) == len(rows) else ",".join(row.values())
        records.append(
            Record(
                data={columns.get(k.strip(), k.strip()): (v or "").strip() for k, v in row.items() if isinstance(k, str) and k.strip()},
                citation=Citation(source_type=source_type, doc=path.name, locator=f"row {n}", excerpt=excerpt),
            )
        )
    return records


def _read_json_list(path: Path, source_type: SourceType, excerpt_key: str) -> list[Record]:
    items = json.loads(path.read_text(encoding="utf-8-sig"))
    records = []
    for n, item in enumerate(items, start=1):
        has_id = isinstance(item, dict) and item.get("id")
        excerpt = item.get(excerpt_key) if isinstance(item, dict) else None
        records.append(
            Record(
                data=item if isinstance(item, dict) else {},
                citation=Citation(
                    source_type=source_type,
                    doc=path.name,
                    locator=f"id {item['id']}" if has_id else f"index {n}",
                    excerpt=str(excerpt) if excerpt else json.dumps(item, ensure_ascii=False),
                ),
            )
        )
    return records


def load_project(root: Path) -> ProjectSources:
    root = Path(root)
    meta = json.loads((root / "project.json").read_text(encoding="utf-8-sig"))
    files: dict[str, str] = meta.get("files", {})
    columns: dict[str, dict[str, str]] = meta.get("columns", {})
    missing = [k for k in REQUIRED_FILES if k not in files or not (root / files[k]).exists()]
    if missing:
        raise FileNotFoundError(f"{root.name}: required source files missing: {', '.join(missing)}")

    src = ProjectSources(root=root, meta=meta)
    for key, name in sorted(files.items()):
        path = root / name
        if path.exists():
            src.hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()

    src.zones = _read_json_list(root / files["zones"], "zones", "name")
    src.equipment = _read_csv(root / files["equipment_schedule"], "equipment_schedule", columns.get("equipment_schedule"))
    src.po = _read_csv(root / files["po"], "po", columns.get("po"))
    geometry_path = root / GEOMETRY_FILE
    if geometry_path.is_file():
        src.hashes[GEOMETRY_FILE] = hashlib.sha256(geometry_path.read_bytes()).hexdigest()
        try:
            src.geometry_defaults = _read_json_list(geometry_path, "geometry_defaults", "geometry")
        except (ValueError, TypeError) as exc:
            src.geometry_error = f"Could not read {GEOMETRY_FILE}: {exc}"
    for key in OPTIONAL_FILES:
        name = files.get(key)
        if not name or not (root / name).exists():
            src.missing_optional.append(key)
            continue
        if key == "spec":
            src.spec = _read_json_list(root / name, "spec", "text")
        else:
            src.schedule = _read_csv(root / name, "schedule", columns.get("schedule"))
    return src


def resolve_citation(root: Path, citation: Citation) -> str | None:
    """Return the source text a citation points at, or None if it does not resolve
    (missing file, bad locator, or excerpt not found at that location)."""
    if citation.source_type == "decision" and citation.doc == "Site Memory":
        # Evidence for an approved site decision, copied from Site Memory into the amendment log.
        return f"Site Memory {citation.locator}: “{citation.excerpt}”"
    base = Path(root).resolve()
    path = (base / citation.doc).resolve()
    if not path.is_relative_to(base) or not path.is_file():  # never read outside the project
        return None
    kind, _, ref = citation.locator.partition(" ")
    if path.suffix == ".csv" and kind == "row":
        lines = [ln for ln in path.read_text(encoding="utf-8-sig").splitlines()[1:] if ln.strip()]
        try:
            line = lines[int(ref) - 1]
        except (ValueError, IndexError):
            return None
        return line if citation.excerpt in line else None
    if path.suffix == ".json" and kind == "id":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        records = data if isinstance(data, list) else [data]
        for rec in records:
            if isinstance(rec, dict) and str(rec.get("id")) == ref:  # ids may repeat in dirty files
                if (hit := _match_json(rec, citation.excerpt)) is not None:
                    return hit
        return None
    if path.suffix == ".json" and kind == "index":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        try:
            return _match_json(data[int(ref) - 1], citation.excerpt)
        except (ValueError, IndexError, TypeError):
            return None
    return None


def _match_json(rec: Any, excerpt: str) -> str | None:
    """Match the excerpt against the record's own values (not its JSON encoding,
    which would escape quotes such as inch marks)."""
    def values(v: Any):
        if isinstance(v, dict):
            for x in v.values():
                yield from values(x)
        elif isinstance(v, list):
            for x in v:
                yield from values(x)
        else:
            yield str(v)

    text = json.dumps(rec, ensure_ascii=False)
    if excerpt == text or any(excerpt in v for v in values(rec)):
        return text
    return None
