"""Start a new project from what a site manager already has. Used by `uv run sitemap init` and by the
browser setup page (/setup), so both paths do exactly the same thing.

What the site manager brings, all of it already on hand:
- the plan drawing (PDF or image), traced in the browser: set the scale, outline rooms, drop tags;
- the PO register exported from Amber/ERP (CSV), as it is;
- optionally the programme (CSV), an equipment list (CSV) and spec clauses (JSON).

Nothing here retypes or reformats their files. Exports are copied verbatim and stay the cited source.
Their column headers are mapped to the names the compiler reads through `columns` in project.json,
using a fixed table of common header names (exact matches after ignoring case and punctuation, no fuzzy
guessing). Anything we can't map is reported, so the person fixes one line instead of a spreadsheet.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from . import store
from .compiler import point_in_polygon
from .sources import normalise_tag

ZONE_KINDS = ("room", "corridor", "laydown", "exterior", "other")
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")

# Header names seen in common ERP, P6 / MS Project and drawing-schedule exports. Keys are compared after
# lowercasing and dropping everything that isn't a letter or digit ("PO No." -> "pono").
ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "po": {
        "po_id": ("poid", "po", "pono", "ponumber", "ponum", "purchaseorder", "purchaseorderno", "purchaseordernumber", "orderno", "ordernumber", "orderid"),
        "line": ("line", "lineno", "linenumber", "linenum", "poline", "polineno", "itemno", "lineitem", "sno", "slno"),
        "tag": ("tag", "tagno", "tagnumber", "equipmenttag", "equipmentno", "itemtag", "assettag", "assetno", "equipmentid"),
        "vendor": ("vendor", "vendorname", "supplier", "suppliername", "contractor"),
        "manufacturer": ("manufacturer", "make", "oem", "brand"),
        "model": ("model", "modelno", "modelnumber", "partno", "partnumber", "catalogno", "catalognumber"),
        "qty": ("qty", "quantity", "orderqty", "orderedqty"),
        "unit": ("unit", "uom", "units", "unitofmeasure"),
        "promised_date": ("promiseddate", "deliverydate", "expecteddelivery", "expecteddeliverydate", "promiseddelivery", "committeddate", "eta", "duedate", "needdate"),
        "attributes": ("attributes", "specs", "ratings"),
    },
    "schedule": {
        "activity_id": ("activityid", "activity", "taskid", "id", "wbsid", "activitycode"),
        "name": ("name", "activityname", "taskname", "description", "activitydescription", "task"),
        "zone_id": ("zoneid", "zone", "area", "location", "room"),
        "tags": ("tags", "tag", "equipment", "equipmenttags"),
        "start": ("start", "startdate", "plannedstart", "earlystart", "baselinestart"),
        "finish": ("finish", "end", "finishdate", "enddate", "plannedfinish", "earlyfinish", "baselinefinish"),
    },
    "equipment": {
        "tag": ("tag", "tagno", "tagnumber", "equipmenttag", "equipmentno", "itemtag", "assettag", "assetno", "equipmentid"),
        "description": ("description", "desc", "name", "equipmentname", "itemdescription"),
        "category": ("category", "type", "equipmenttype", "system", "class"),
        "height_m": ("heightm", "height", "heightinm", "heightmetres", "heightmeters"),
    },
}
REQUIRED_COLUMNS = {"po": ("po_id", "line", "tag"), "schedule": ("activity_id", "name", "start", "finish"), "equipment": ("tag",)}
DATE_COLUMNS = {"po": ("promised_date",), "schedule": ("start", "finish")}

# Date layouts a person can pick from. Declared, never detected: 03/04/2027 is March or April.
DATE_FORMATS = {
    "iso": None,  # 2027-02-24
    "dd/mm/yyyy": "%d/%m/%Y",
    "mm/dd/yyyy": "%m/%d/%Y",
    "dd-mm-yyyy": "%d-%m-%Y",
    "dd-mon-yy": "%d-%b-%y",  # Primavera P6: 24-Feb-27
    "dd-mon-yyyy": "%d-%b-%Y",
}

# File kinds a project accepts. `compiled` kinds feed the compiler; `equipment` only suggests tags to place.
FILE_KINDS = {
    "drawing": "the plan drawing as received (PDF or image), kept for provenance",
    "underlay": "the drawing page rendered as an image, shown under the trace",
    "po": "PO register export (CSV)",
    "schedule": "programme export (CSV)",
    "equipment": "equipment / tag list (CSV)",
    "spec": "spec clauses (JSON)",
}
EXTENSIONS = {
    "drawing": {".pdf", ".png", ".jpg", ".jpeg"},
    "underlay": {".png", ".jpg", ".jpeg"},
    "po": {".csv"}, "schedule": {".csv"}, "equipment": {".csv"}, "spec": {".json"},
}
TRACED_ZONES = "zones.json"
TRACED_ITEMS = "equipment_schedule.csv"
TRACED_FIELDS = ["tag", "description", "category", "zone_id", "x_m", "y_m", "drawing_ref",
                 "width_m", "depth_m", "height_m", "rotation_deg"]  # sizes are blank unless the drawing or a list gives them
EMPTY_PO_HEADER = "po_id,line,tag,vendor,manufacturer,model,qty,unit,promised_date,attributes\n"


class SetupError(ValueError):
    """A request the setup can't carry out. The message says what to do instead."""


class ProjectExists(SetupError):
    pass


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def slugify(text: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")[:48]


def _projects_dir(projects_dir: Path | None) -> Path:
    return Path(projects_dir or store.PROJECTS_DIR)


def _runtime_dir(runtime_dir: Path | None) -> Path:
    return Path(runtime_dir or store.RUNTIME_DIR)


def _find(project_id: str, projects_dir: Path | None) -> Path:
    for p in _projects_dir(projects_dir).glob("*/project.json"):
        if json.loads(p.read_text(encoding="utf-8-sig")).get("id") == project_id:
            return p.parent
    raise KeyError(f"Unknown project {project_id}")


def _meta(root: Path) -> dict[str, Any]:
    return json.loads((root / "project.json").read_text(encoding="utf-8-sig"))


def _write_meta(root: Path, meta: dict[str, Any]) -> None:
    (root / "project.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _editable(root: Path) -> dict[str, Any]:
    meta = _meta(root)
    if not meta.get("setup"):
        raise SetupError(f"{meta['id']} was not created by project setup, so setup won't change its files. "
                         "Sample and imported projects are edited at their source.")
    return meta


# ---------------------------------------------------------------- create


def create_project(name: str, drawing_ref: str, project_id: str | None = None, level: str = "L1",
                   date_format: str = "iso", projects_dir: Path | None = None, runtime_dir: Path | None = None) -> dict[str, Any]:
    """Create an empty, valid project folder. Files are attached next, then the drawing is traced."""
    name, drawing_ref = name.strip(), drawing_ref.strip()
    if not name:
        raise SetupError("Give the project a name, e.g. 'Riverside Tower, Level 3'.")
    if not drawing_ref:
        raise SetupError("Give the drawing number and revision as printed on the title block, e.g. 'A-301 rev C'.")
    project_id = (project_id or slugify(name)).strip()
    if not ID_RE.match(project_id):
        raise SetupError(f"Project id '{project_id}' must be 2-48 characters of a-z, 0-9 and '-', starting with a letter or digit.")
    if date_format not in DATE_FORMATS:
        raise SetupError(f"Unknown date format '{date_format}'. Use one of: {', '.join(DATE_FORMATS)}.")

    projects = _projects_dir(projects_dir)
    root = projects / project_id
    try:
        _find(project_id, projects)
        raise ProjectExists(f"Project {project_id} already exists. Pick another id; setup never overwrites a project.")
    except KeyError:
        pass
    if root.exists():
        raise ProjectExists(f"Folder {root.name} already exists. Pick another id; setup never overwrites a folder.")
    log = _runtime_dir(runtime_dir) / project_id / "events.jsonl"
    if log.exists():
        raise ProjectExists(f"An old version history for '{project_id}' is still at {log}. Delete it or pick another id.")

    root.mkdir(parents=True)
    (root / TRACED_ZONES).write_text("[]\n", encoding="utf-8")
    (root / TRACED_ITEMS).write_text(",".join(TRACED_FIELDS) + "\n", encoding="utf-8")
    (root / "po_lines.csv").write_text(EMPTY_PO_HEADER, encoding="utf-8")
    meta: dict[str, Any] = {
        "id": project_id,
        "name": name,
        "synthetic": False,
        "note": "Created with project setup. Rooms and equipment positions are traced from the drawing; "
                "the PO register and programme are the site's own exports, copied unchanged.",
        "drawing_ref": drawing_ref,
        "level": level.strip() or "L1",
        "files": {"zones": TRACED_ZONES, "equipment_schedule": TRACED_ITEMS, "po": "po_lines.csv"},
        "columns": {},
        "setup": {"created_by": "sitemap setup", "created": date.today().isoformat(), "traced": False},
    }
    if DATE_FORMATS[date_format]:
        meta["date_format"] = DATE_FORMATS[date_format]
    _write_meta(root, meta)
    return status(project_id, projects)


# ---------------------------------------------------------------- attach files


def _safe_name(kind: str, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in EXTENSIONS[kind]:
        raise SetupError(f"The {FILE_KINDS[kind]} must be one of {', '.join(sorted(EXTENSIONS[kind]))}; got '{filename}'.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(filename).stem).strip("_")[:60] or kind
    reserved = {TRACED_ZONES, TRACED_ITEMS, "project.json", "geometry_defaults.json"}
    out = f"{kind}_{stem}{ext}" if kind not in ("drawing", "underlay") else f"{kind}{ext}"
    return out if out not in reserved else f"{kind}_upload{ext}"


def map_columns(kind: str, headers: list[str]) -> tuple[dict[str, str], list[str]]:
    """Return ({header in file: compiler name}, [required compiler names still missing])."""
    aliases = ALIASES[kind]
    mapping: dict[str, str] = {}
    for h in headers:
        k = _key(h)
        for canonical, names in aliases.items():
            if k in names and canonical not in mapping.values():  # the first matching column wins
                mapping[h] = canonical
                break
    found = set(mapping.values())
    missing = [c for c in REQUIRED_COLUMNS[kind] if c not in found]
    return {h: c for h, c in mapping.items() if h != c}, missing


def _read_table(data: bytes, filename: str) -> tuple[list[str], list[dict[str, str]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SetupError(f"{filename} isn't UTF-8 text. In Excel use Save As > 'CSV UTF-8 (Comma delimited)'.") from None
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or []) if h and h.strip()]
    if not headers:
        raise SetupError(f"{filename} has no header row.")
    return headers, list(reader)


def _date_problems(kind: str, rows: list[dict[str, str]], mapping: dict[str, str], headers: list[str], fmt: str | None) -> list[str]:
    from .compiler import _date

    back = {c: h for h, c in mapping.items()} | {h: h for h in headers if h not in mapping}
    bad: list[str] = []
    for col in DATE_COLUMNS.get(kind, ()):
        header = back.get(col)
        if not header:
            continue
        for n, row in enumerate(rows, start=1):
            raw = (row.get(header) or "").strip()
            if not raw:
                continue
            try:
                _date(raw, fmt)
            except ValueError:
                bad.append(f"row {n} {header} '{raw}'")
    return bad


def check_table(kind: str, data: bytes, filename: str, date_format: str | None) -> dict[str, Any]:
    """Row count, header mapping, required columns still missing, and dates the declared format can't read."""
    headers, rows = _read_table(data, filename)
    mapping, missing = map_columns(kind, headers)
    out: dict[str, Any] = {"rows": len(rows), "columns": mapping, "missing": missing}
    if kind in DATE_COLUMNS:
        bad = _date_problems(kind, rows, mapping, headers, date_format)
        out |= {"date_problems": bad[:5], "date_problem_count": len(bad)}
    return out


def attach_file(project_id: str, kind: str, filename: str, data: bytes, projects_dir: Path | None = None) -> dict[str, Any]:
    """Copy one of the site's own files into the project, unchanged, and wire it into project.json."""
    if kind not in FILE_KINDS:
        raise SetupError(f"Unknown file kind '{kind}'. Use one of: {', '.join(FILE_KINDS)}.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise SetupError(f"{filename} is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if not data:
        raise SetupError(f"{filename} is empty.")
    root = _find(project_id, projects_dir)
    meta = _editable(root)
    out = _safe_name(kind, filename)
    report: dict[str, Any] = {"kind": kind, "file": out, "source_name": filename}

    if kind in ("po", "schedule", "equipment"):
        report |= check_table(kind, data, filename, meta.get("date_format"))
    elif kind == "spec":
        try:
            items = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise SetupError(f"{filename} isn't valid JSON: {exc}") from None
        if not isinstance(items, list):
            raise SetupError(f"{filename} must be a JSON list of clauses (see projects/dc-alpha/spec_clauses.json).")
        report["clauses"] = len(items)

    # Replace an earlier upload of the same kind (a corrected export), never anything else.
    previous = meta.get("setup", {}).get("uploads", {}).get(kind)
    if previous and previous != out and (root / previous).is_file():
        (root / previous).unlink()
    (root / out).write_bytes(data)

    meta["setup"].setdefault("uploads", {})[kind] = out
    meta["setup"].setdefault("source_names", {})[kind] = filename
    if kind in ("po", "schedule", "spec"):
        if kind == "po" and meta["files"].get("po") == "po_lines.csv" and (root / "po_lines.csv").is_file():
            (root / "po_lines.csv").unlink()  # the empty placeholder made at create time
        meta["files"][kind] = out
    if kind in ("po", "schedule", "equipment"):
        key = "equipment_list" if kind == "equipment" else kind
        if report["columns"]:
            meta.setdefault("columns", {})[key] = report["columns"]
        else:
            meta.setdefault("columns", {}).pop(key, None)
    _write_meta(root, meta)
    return report


def set_date_format(project_id: str, date_format: str, projects_dir: Path | None = None) -> None:
    if date_format not in DATE_FORMATS:
        raise SetupError(f"Unknown date format '{date_format}'. Use one of: {', '.join(DATE_FORMATS)}.")
    root = _find(project_id, projects_dir)
    meta = _editable(root)
    if DATE_FORMATS[date_format]:
        meta["date_format"] = DATE_FORMATS[date_format]
    else:
        meta.pop("date_format", None)
    _write_meta(root, meta)


# ---------------------------------------------------------------- read back for the setup page


def _csv_rows(path: Path, columns: dict[str, str]) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))
    return [{columns.get(k.strip(), k.strip()): (v or "").strip() for k, v in r.items() if isinstance(k, str)} for r in reader]


def candidate_tags(root: Path, meta: dict[str, Any]) -> list[dict[str, str]]:
    """Tags the site already knows about, to place on the plan. When lists spell a tag differently ('SB 2' on
    the PO, 'SB-2' on the programme), the pin takes the spelling from the equipment list, then the programme,
    then the PO, and the compiler flags the PO line TAG_NORMALISED."""
    cols = meta.get("columns", {})
    out: dict[str, dict[str, str]] = {}

    def add(tag: str, source: str, description: str = "", category: str = "") -> None:
        tag = tag.strip()
        if not tag:
            return
        rec = out.setdefault(normalise_tag(tag), {"tag": tag, "description": "", "category": "", "sources": ""})
        rec["description"] = rec["description"] or description
        rec["category"] = rec["category"] or category
        if source not in rec["sources"].split(", "):
            rec["sources"] = ", ".join(filter(None, [rec["sources"], source]))

    uploads = meta.get("setup", {}).get("uploads", {})
    if "equipment" in uploads:
        for r in _csv_rows(root / uploads["equipment"], cols.get("equipment_list", {})):
            add(r.get("tag", ""), "equipment list", r.get("description", ""), r.get("category", ""))
    if "schedule" in meta["files"]:
        for r in _csv_rows(root / meta["files"]["schedule"], cols.get("schedule", {})):
            for t in (r.get("tags") or "").split(";"):
                add(t, "programme")
    if "po" in meta["files"]:
        for r in _csv_rows(root / meta["files"]["po"], cols.get("po", {})):
            add(r.get("tag", ""), "PO register", r.get("model", ""))
    return list(out.values())


def status(project_id: str, projects_dir: Path | None = None) -> dict[str, Any]:
    root = _find(project_id, projects_dir)
    meta = _meta(root)
    zones = json.loads((root / meta["files"]["zones"]).read_text(encoding="utf-8-sig"))
    items = _csv_rows(root / meta["files"]["equipment_schedule"], meta.get("columns", {}).get("equipment_schedule", {}))
    setup = meta.get("setup") or {}
    checks: dict[str, Any] = {}
    for kind, name in setup.get("uploads", {}).items():
        if kind in ("po", "schedule", "equipment") and (root / name).is_file():
            try:
                checks[kind] = check_table(kind, (root / name).read_bytes(), name, meta.get("date_format"))
            except SetupError as exc:
                checks[kind] = {"error": str(exc)}
    return {
        "id": meta["id"],
        "name": meta["name"],
        "drawing_ref": meta.get("drawing_ref") or meta.get("plan", {}).get("drawing_ref", ""),
        "level": meta.get("level") or meta.get("plan", {}).get("level", ""),
        "editable": bool(setup),
        "traced": bool(setup.get("traced", True)),
        "date_format": next((k for k, v in DATE_FORMATS.items() if v == meta.get("date_format")), "custom"),
        "uploads": setup.get("uploads", {}),
        "source_names": setup.get("source_names", {}),
        "checks": checks,
        "trace": setup.get("trace"),
        "plan": meta.get("plan"),
        "zones": zones,
        "items": items,
        "candidates": candidate_tags(root, meta) if setup else [],
    }


def upload_path(project_id: str, kind: str, projects_dir: Path | None = None) -> Path | None:
    """The stored drawing ('drawing') or its rendered page ('underlay'), if there is one."""
    root = _find(project_id, projects_dir)
    name = (_meta(root).get("setup") or {}).get("uploads", {}).get(kind)
    return root / name if name and (root / name).is_file() else None


# ---------------------------------------------------------------- save the trace


def save_trace(project_id: str, trace: dict[str, Any], projects_dir: Path | None = None, runtime_dir: Path | None = None) -> dict[str, Any]:
    """Write the traced rooms and pins as the project's zones and equipment schedule.

    `trace` (all lengths in metres, plan frame origin top-left, y down):
      width_m, height_m           the drawing page at the calibrated scale
      calibration                 {"points_px": [[x,y],[x,y]], "distance_m": d, "m_per_px": s, "image_px": [w,h], "page": n}
      zones                       [{"id"?, "name", "kind", "polygon": [[x,y], ...], "evidence"?}]
      items                       [{"tag", "description"?, "category"?, "x_m", "y_m",
                                    "width_m"?, "depth_m"?, "height_m"?, "rotation_deg"?}]
      floor_height_m              optional wall height for the 3D view, only when a document states it
      auto                        optional: written by the automatic build (autobuild.py), kept in project.json
    `evidence` (automatic build only) says where on the drawing a room was read; it is kept in zones.json.
    Each pin gets the zone it falls inside. A pin outside every room keeps a blank zone, which the map
    reports as UNKNOWN_ZONE: flagged, never snapped to the nearest room.
    """
    root = _find(project_id, projects_dir)
    meta = _editable(root)
    log = _runtime_dir(runtime_dir) / project_id / "events.jsonl"
    if log.exists():
        kinds = [json.loads(ln).get("kind") for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if any(k != "baseline" for k in kinds):
            raise SetupError("This map already has approved changes (version 2 or later). Re-tracing would rewrite the "
                             "baseline under them. Record further changes as amendments instead.")

    try:
        width, height = float(trace["width_m"]), float(trace["height_m"])
    except (KeyError, TypeError, ValueError):
        raise SetupError("Set the scale first: the plan needs a width and height in metres.") from None
    if not (0 < width < 10_000 and 0 < height < 10_000):
        raise SetupError(f"A {width:.1f} x {height:.1f} m plan doesn't look right. Check the scale distance.")

    zones_out: list[dict[str, Any]] = []
    seen_zone_ids: set[str] = set()
    for n, z in enumerate(trace.get("zones") or [], start=1):
        name = str(z.get("name") or "").strip()
        if not name:
            raise SetupError(f"Room {n} has no name.")
        kind = z.get("kind") or "room"
        if kind not in ZONE_KINDS:
            raise SetupError(f"Room {name}: kind must be one of {', '.join(ZONE_KINDS)}.")
        poly = [[round(float(x), 3), round(float(y), 3)] for x, y in z.get("polygon") or []]
        if len(poly) < 3:
            raise SetupError(f"Room {name} needs at least 3 corners.")
        zid = str(z.get("id") or "").strip() or f"Z{n:02d}"
        zid = re.sub(r"[^A-Za-z0-9_-]", "-", zid)
        if zid in seen_zone_ids:
            raise SetupError(f"Two rooms share the id {zid}.")
        seen_zone_ids.add(zid)
        zones_out.append({
            "id": zid, "name": name, "kind": kind,
            "marker_id": f"QR-{project_id}-{zid}".upper(),
            "drawing_ref": meta["drawing_ref"],
            "polygon": poly,
            **({"evidence": z["evidence"]} if z.get("evidence") else {}),
        })

    items_out: list[dict[str, Any]] = []
    seen_tags: dict[str, str] = {}
    for it in trace.get("items") or []:
        tag = str(it.get("tag") or "").strip()
        if not tag:
            raise SetupError("A pin has no tag.")
        if normalise_tag(tag) in seen_tags:
            raise SetupError(f"{tag} is placed twice (same tag as {seen_tags[normalise_tag(tag)]}). Remove one pin.")
        seen_tags[normalise_tag(tag)] = tag
        x, y = round(float(it["x_m"]), 3), round(float(it["y_m"]), 3)
        zone = next((z["id"] for z in zones_out if point_in_polygon((x, y), [tuple(p) for p in z["polygon"]])), "")
        sizes = {}
        for field in ("width_m", "depth_m", "height_m", "rotation_deg"):
            value = it.get(field)
            if value in (None, ""):
                sizes[field] = ""
                continue
            try:
                sizes[field] = round(float(value), 3)
            except (TypeError, ValueError):
                raise SetupError(f"{tag}: {field} must be a number, got '{value}'.") from None
        items_out.append({
            "tag": tag, "description": str(it.get("description") or "").strip(),
            "category": str(it.get("category") or "").strip(),
            "zone_id": zone, "x_m": x, "y_m": y, "drawing_ref": meta["drawing_ref"], **sizes,
        })

    (root / TRACED_ZONES).write_text(json.dumps(zones_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TRACED_FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(items_out)
    (root / TRACED_ITEMS).write_text(buf.getvalue(), encoding="utf-8")

    meta["plan"] = {"level": meta.get("level", "L1"), "width_m": round(width, 3), "height_m": round(height, 3),
                    "drawing_ref": meta["drawing_ref"]}
    if trace.get("floor_height_m") not in (None, ""):
        floor = float(trace["floor_height_m"])
        if not 1.5 <= floor <= 30:
            raise SetupError(f"A {floor} m floor height doesn't look right.")
        meta["plan"]["floor_height_m"] = round(floor, 3)
        meta["geometry_note"] = str(trace.get("floor_height_source") or "Floor height as stated on the drawing.")
    else:
        meta.pop("geometry_note", None)
    meta["setup"]["traced"] = True
    meta["setup"]["trace"] = {k: trace[k] for k in ("calibration",) if k in trace}
    if trace.get("auto"):
        meta["setup"]["auto"] = trace["auto"]
    else:
        meta["setup"].pop("auto", None)
    _write_meta(root, meta)

    # The traced files are the baseline. If the map was opened before (only a baseline recorded), record it
    # again from the new files, so a fresh project doesn't show SOURCES_CHANGED against its own empty start.
    if log.exists():
        log.unlink()
    return {"zones": len(zones_out), "items": len(items_out),
            "outside_rooms": [i["tag"] for i in items_out if not i["zone_id"]]}


def delete_upload(project_id: str, kind: str, projects_dir: Path | None = None) -> None:
    """Undo an attach (wrong file picked). Restores the empty PO placeholder if the PO register is removed."""
    root = _find(project_id, projects_dir)
    meta = _editable(root)
    name = meta["setup"].get("uploads", {}).pop(kind, None)
    meta["setup"].get("source_names", {}).pop(kind, None)
    if name and (root / name).is_file():
        (root / name).unlink()
    if kind in ("po", "schedule", "spec"):
        meta["files"].pop(kind, None)
        meta.get("columns", {}).pop(kind, None)
        if kind == "po":
            (root / "po_lines.csv").write_text(EMPTY_PO_HEADER, encoding="utf-8")
            meta["files"]["po"] = "po_lines.csv"
    if kind == "equipment":
        meta.get("columns", {}).pop("equipment_list", None)
    _write_meta(root, meta)

