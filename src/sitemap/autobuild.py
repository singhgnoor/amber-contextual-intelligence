"""Automatic build: the site manager drops in the final drawing and documents, and the Ideal map builds itself.

    files in -> sort them (docsort) -> read the drawing (drawing / vision) -> scale, rooms, equipment (interpret)
             -> spec clauses (docsort) -> the same save_trace() and compiler the manual tracer uses -> Ideal map v1

`run()` yields one event per step, so the page can show the map growing room by room (the `/build` page streams
them). Every event carries `say`, a sentence for the story log. The build stops with a `question` event instead
of guessing: a scale the title block and dimension line disagree on, dates that read two ways, a scan nobody
can read. Everything uncertain that doesn't stop the build becomes a flag on the map, citing where on the
drawing it was read (`autobuild.json` in the project folder keeps the full record).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import docsort, setup, store, vision
from .drawing import DrawingError, is_pdf, read_vector_pdf, render_png
from .interpret import Review, interpret
from .sources import normalise_tag

from .review import REPORT, review_flags  # noqa: F401  (re-exported: store.py reads the flags)
SPEC_OUT = "spec_clauses_read.json"


class BuildError(ValueError):
    pass


# ---------------------------------------------------------------- project and files


def create(name: str = "", projects_dir: Path | None = None, runtime_dir: Path | None = None) -> dict[str, Any]:
    """A new, empty project. Its name, drawing number and level are read from the drawing during the build
    unless the person typed a name."""
    typed = name.strip()
    name = typed or f"New site {datetime.now():%d %b %Y %H%M}"
    base = setup.slugify(name) or "site"
    projects = Path(projects_dir or store.PROJECTS_DIR)
    pid, n = base, 2
    while (projects / pid).exists() or any(p["id"] == pid for p in store.list_projects(projects)):
        pid, n = f"{base[:44]}-{n}", n + 1
    out = setup.create_project(name, "read from the drawing", pid, projects_dir=projects_dir, runtime_dir=runtime_dir)
    root = setup._find(pid, projects_dir)
    meta = setup._meta(root)
    meta["setup"]["auto_build"] = {"name_typed": bool(typed)}
    meta["note"] = ("Built automatically from the site's own drawing and documents (autobuild). Rooms and equipment were read "
                    "from the drawing; anything uncertain is flagged on the map. The exports are copied unchanged.")
    setup._write_meta(root, meta)
    return out


def add_file(project_id: str, filename: str, data: bytes, projects_dir: Path | None = None) -> dict[str, Any]:
    """Sort one dropped file and attach it as what it is."""
    if not data:
        raise setup.SetupError(f"{filename} is empty.")
    if len(data) > setup.MAX_UPLOAD_BYTES:
        raise setup.SetupError(f"{filename} is larger than {setup.MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    kind, why = docsort.classify(filename, data)
    if kind is None:
        raise setup.SetupError(f"{filename}: {why}. It was not added.")
    root = setup._find(project_id, projects_dir)
    if kind == "drawing":
        meta = setup._meta(root)
        if meta.get("setup", {}).get("uploads", {}).get("drawing"):
            raise setup.SetupError(f"{filename} also looks like a drawing, and this project already has one "
                                   f"({meta['setup']['source_names']['drawing']}). The build reads one plan per level; start another project for another level.")
    if kind == "spec_pdf":
        meta = setup._editable(root)
        out = setup._safe_name("spec", Path(filename).stem + ".json").removesuffix(".json") + ".pdf"
        out = out.replace("spec_", "specdoc_", 1)
        (root / out).write_bytes(data)
        docs = meta["setup"].setdefault("spec_pdfs", {})
        docs[out] = filename
        setup._write_meta(root, meta)
        report = {"kind": kind, "file": out, "source_name": filename}
    else:
        report = setup.attach_file(project_id, kind, filename, data, projects_dir)
    out = {**report, "kind": kind, "why": why, "project_id": project_id}
    if kind == "drawing":
        out |= _name_from_drawing(project_id, data, projects_dir)
    return out


def _name_from_drawing(project_id: str, data: bytes, projects_dir: Path | None) -> dict[str, Any]:
    """When nobody typed a name, the project takes the one printed in the title block, and its id follows,
    as long as nothing has been built yet (no version history, nothing traced)."""
    root = setup._find(project_id, projects_dir)
    meta = setup._meta(root)
    if meta["setup"].get("auto_build", {}).get("name_typed") or meta["setup"].get("traced") or not is_pdf(data):
        return {}
    try:
        sheet = read_vector_pdf(data)
    except DrawingError:
        return {}
    from .interpret import read_title

    title = read_title(sheet) if sheet else {}
    name = title.get("project_name")
    if not name:
        return {}
    meta["name"] = name
    setup._write_meta(root, meta)
    new_id = setup.slugify(name)
    projects = Path(projects_dir or store.PROJECTS_DIR)
    runtime_log = Path(store.RUNTIME_DIR) / project_id
    if not new_id or new_id == project_id or (projects / new_id).exists() or runtime_log.exists() \
            or any(p["id"] == new_id for p in store.list_projects(projects)):
        return {"name": name}
    meta["id"] = new_id
    setup._write_meta(root, meta)
    root.rename(projects / new_id)
    return {"name": name, "project_id": new_id}


def files(project_id: str, projects_dir: Path | None = None) -> list[dict[str, str]]:
    meta = setup._meta(setup._find(project_id, projects_dir))
    st = meta.get("setup") or {}
    out = [{"kind": k, "file": v, "source_name": st.get("source_names", {}).get(k, v)} for k, v in st.get("uploads", {}).items() if k != "underlay"]
    out += [{"kind": "spec_pdf", "file": f, "source_name": n} for f, n in st.get("spec_pdfs", {}).items()]
    return out


# ---------------------------------------------------------------- helpers


def _known_tags(root: Path, meta: dict[str, Any]) -> dict[str, dict[str, Any]]:
    known = {normalise_tag(c["tag"]): dict(c) for c in setup.candidate_tags(root, meta)}
    up = meta.get("setup", {}).get("uploads", {}).get("equipment")
    if up and (root / up).is_file():
        cols = meta.get("columns", {}).get("equipment_list", {})
        for r in setup._csv_rows(root / up, cols):
            k = normalise_tag(r.get("tag", ""))
            if k in known and r.get("height_m"):
                try:
                    known[k]["height_m"] = float(r["height_m"])
                except ValueError:
                    pass
    return known


def _tables(root: Path, meta: dict[str, Any]) -> list[tuple[str, bytes, str]]:
    ups = meta.get("setup", {}).get("uploads", {})
    return [(k, (root / ups[k]).read_bytes(), ups[k]) for k in ("po", "schedule") if ups.get(k) and (root / ups[k]).is_file()]


def _crop_png(png: bytes, size: tuple[int, int], sheet_width: float, crop: tuple[float, float, float, float]) -> bytes:
    import io

    from PIL import Image

    k = size[0] / sheet_width
    img = Image.open(io.BytesIO(png))
    img = img.crop(tuple(round(v * k) for v in crop))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- the build


def run(project_id: str, *, pace: float = 0.0, date_format: str | None = None, scale: str | None = None,
        reader: vision.Reader | None = None, projects_dir: Path | None = None, runtime_dir: Path | None = None) -> Iterator[dict[str, Any]]:
    def ev(type_: str, say: str = "", **data: Any) -> dict[str, Any]:
        return {"type": type_, "say": say, **data}

    def wait() -> None:
        if pace:
            time.sleep(pace)

    try:
        root = setup._find(project_id, projects_dir)
        meta = setup._editable(root)
    except (KeyError, setup.SetupError) as exc:
        yield ev("error", str(exc))
        return
    ups = meta["setup"].get("uploads", {})
    listed = files(project_id, projects_dir)
    yield ev("files", f"Received {len(listed)} file{'s' if len(listed) != 1 else ''}: "
             + ", ".join(f"{f['source_name']} ({f['kind'].replace('_', ' ')})" for f in listed), files=listed)
    wait()
    if not ups.get("drawing"):
        yield ev("question", "There's no plan drawing yet. Add the final plan as a PDF (or a scan as PNG/JPG).", code="NO_DRAWING", options=[])
        return

    # --- dates, before anything reads them
    tables = _tables(root, meta)
    if date_format:
        setup.set_date_format(project_id, date_format, projects_dir)
        yield ev("dates", f"Dates read as {date_format}, as chosen.", format=date_format, reason="chosen by a person")
    elif tables:
        guess = docsort.infer_date_format(tables)
        if guess["format"] is None:
            yield ev("question", f"The dates can be read more than one way: {guess['reason']}. Which layout do your exports use?",
                     code="DATE_FORMAT_AMBIGUOUS", options=guess["ambiguous"])
            return
        setup.set_date_format(project_id, guess["format"], projects_dir)
        yield ev("dates", f"Dates read as {guess['format']}: {guess['reason']}.", format=guess["format"], reason=guess["reason"])
    meta = setup._meta(root)
    wait()

    # --- the drawing
    data = (root / ups["drawing"]).read_bytes()
    try:
        png, size = render_png(data)
    except DrawingError as exc:
        yield ev("error", str(exc))
        return
    setup.attach_file(project_id, "underlay", "underlay.png", png, projects_dir)
    underlay = f"api/projects/{project_id}/files/underlay?v={int(time.time())}"
    sheet = read_vector_pdf(data) if is_pdf(data) else None
    if sheet is not None:
        yield ev("drawing", f"Opened {meta['setup']['source_names']['drawing']}: a CAD drawing. {sheet.note}, exactly as drawn.",
                 source="vector", underlay=underlay, image_px=list(size))
    else:
        yield ev("drawing", f"Opened {meta['setup']['source_names']['drawing']}: a scanned drawing. Asking the vision model to "
                 "transcribe its words and lines…", source="vision", underlay=underlay, image_px=list(size), model=vision.model_name())
        try:
            sheet = vision.read_scan(png, size, reader=reader, source=data)
        except vision.VisionUnavailable as exc:
            yield ev("question", f"The scan couldn't be read: {exc} You can trace it by hand instead.", code="SCAN_UNREADABLE", options=["trace"])
            return
        yield ev("drawing", f"The model transcribed it: {sheet.note}. From here on, plain code decides what is a room and where things go.",
                 source="vision", underlay=underlay, image_px=list(size))
    wait()

    known = _known_tags(root, meta)
    prop = interpret(sheet, known, scale)
    if prop.crop_units:  # the underlay shows the same frame as the map
        png = _crop_png(png, size, sheet.width, prop.crop_units)
        setup.attach_file(project_id, "underlay", "underlay.png", png, projects_dir)
    t = prop.title
    yield ev("title", "Title block: " + (", ".join(filter(None, [t.get("drawing_ref"), t.get("level") and f"level {t['level']}",
             t.get("scale_ratios") and "scale " + ", ".join(f"1:{r}" for r in t["scale_ratios"]),
             t.get("floor_height_m") and f"clear height {t['floor_height_m']:g} m"])) or "nothing readable"), title=t)
    wait()
    if prop.question:
        yield ev("question", prop.question["message"], code=prop.question["code"], options=prop.question["options"], scale=prop.scale)
        return
    sc = prop.scale
    dims = " and ".join(d["text"] for d in sc["dimensions"])
    if "agreement" in sc and "title_ratio" not in sc:
        how = f"Scale from the {sc['method']} within {max(sc['agreement'], 0.0001):.2%}"
    elif "agreement" in sc:
        how = f"Scale {sc['title_ratio']} from the title block, checked against the {dims} dimension line{'s' if len(sc['dimensions']) > 1 else ''}: they agree within {max(sc['agreement'], 0.0001):.2%}"
    else:
        how = f"Scale from the {sc['method']} (nothing to check it against)"
    yield ev("scale", f"{how}. The plan is {prop.width_m:.1f} × {prop.height_m:.1f} m.",
             scale=sc, width_m=round(prop.width_m, 3), height_m=round(prop.height_m, 3))
    wait()
    yield ev("plan", "", width_m=round(prop.width_m, 3), height_m=round(prop.height_m, 3), floor_height_m=t.get("floor_height_m"),
             project_id=project_id, level=t.get("level") or meta.get("level"))

    for z in prop.zones:
        wait()
        yield ev("zone", f"Room {z['id']} {z['name']}: {z['area_m2']:g} m², outline read from the {z['evidence']['read_from']}.", zone=z)
    for it in prop.items:
        wait()
        known_from = known.get(normalise_tag(it["tag"]), {}).get("sources")
        yield ev("item", f"{it['tag']} placed on its symbol ({it['width_m']:g} × {it['depth_m']:g} m)"
                 + (f"; also on the {known_from}." if known_from else "; it's on no list yet."), item=it)

    # --- spec PDFs
    spec_clauses: list[dict[str, Any]] = []
    spec_reviews: list[Review] = []
    categories = {c.get("category", "") for c in known.values()} | {i.get("category", "") for i in prop.items}
    for fname, original in meta["setup"].get("spec_pdfs", {}).items():
        wait()
        got = docsort.read_spec_pdf((root / fname).read_bytes(), original, known, categories - {""})
        spec_clauses += got["clauses"]
        for u in got["unread"]:
            spec_reviews.append(Review("AUTO_SPEC_UNREAD", "info", u["clause"], f"Spec clause {u['clause']} wasn't turned into a "
                                       f"requirement: {u['why']}. Read it yourself: “{u['text'][:160]}”", f"{original}"))
        reqs = sum(len(c["requirements"]) for c in got["clauses"])
        yield ev("spec", f"Read {original}: {len(got['clauses'])} clause{'s' if len(got['clauses']) != 1 else ''} with "
                 f"{reqs} requirement{'s' if reqs != 1 else ''}" + (f"; {len(got['unread'])} left for a person" if got["unread"] else "") + ".",
                 clauses=[{"id": c["id"], "requirements": c["requirements"], "applies_to": c["applies_to"]} for c in got["clauses"]])

    # --- save through the same path as the manual tracer
    meta = setup._meta(root)
    if t.get("drawing_ref"):
        meta["drawing_ref"] = t["drawing_ref"]
    if t.get("level"):
        meta["level"] = t["level"]
    if t.get("project_name") and not meta["setup"].get("auto_build", {}).get("name_typed"):
        meta["name"] = t["project_name"]
    if meta["drawing_ref"] == "read from the drawing":
        meta["drawing_ref"] = f"{meta['setup']['source_names']['drawing']} (no drawing number printed)"
        prop.review.append(Review("AUTO_NO_DRAWING_REF", "info", "drawing", "No drawing number and revision were found in the title block."))
    if spec_clauses:
        uploaded = meta["files"].get("spec")
        merged = list(spec_clauses)
        if uploaded and uploaded != SPEC_OUT and (root / uploaded).is_file():
            merged = json.loads((root / uploaded).read_text(encoding="utf-8-sig")) + merged
        (root / SPEC_OUT).write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        meta["files"]["spec"] = SPEC_OUT
    setup._write_meta(root, meta)

    reviews = [*prop.review, *spec_reviews]
    trace = {
        "width_m": prop.width_m, "height_m": prop.height_m,
        "calibration": {"method": sc.get("method"), "m_per_unit": prop.m_per_unit, "units": prop.units, "page": sheet.page,
                        "image_px": list(size)},
        "zones": [{k: z[k] for k in ("id", "name", "kind", "polygon", "evidence")} for z in prop.zones],
        "items": [{k: v for k, v in it.items() if k != "evidence"} for it in prop.items],
        "floor_height_m": t.get("floor_height_m"),
        "floor_height_source": f"Floor height as printed on the drawing: '{t['floor_height_text']}'." if t.get("floor_height_m") else None,
        "auto": {"built_at": datetime.now(UTC).isoformat(timespec="seconds"), "source": prop.source, "report": REPORT},
    }
    try:
        saved = setup.save_trace(project_id, trace, projects_dir, runtime_dir)
    except setup.SetupError as exc:
        yield ev("error", str(exc))
        return
    (root / REPORT).write_text(json.dumps({
        "built_at": trace["auto"]["built_at"], "drawing_file": meta["setup"]["uploads"]["drawing"],
        "source": prop.source, "title": t, "scale": sc, "review": [r.as_dict() for r in reviews],
        "zones": [{"id": z["id"], **z["evidence"]} for z in prop.zones],
        "items": [{"tag": i["tag"], **i["evidence"]} for i in prop.items],
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    wait()
    yield ev("saved", f"Saved as the baseline: {saved['zones']} rooms and {saved['items']} items. Now checking every record against every other…")

    # --- compile: the same checks as every map
    try:
        st = store.open_project(project_id, projects_dir, runtime_dir)
        m = st.ideal()
    except Exception as exc:  # a broken source file must not crash the stream
        yield ev("error", f"The map didn't compile: {exc}")
        return
    rank = {"critical": 0, "warning": 1, "info": 2}
    for f in sorted(m.flags, key=lambda f: (rank[f.severity], f.subject)):
        if f.severity == "info" or f.code == "AUTO_READ_FROM_SCAN":
            continue
        wait()
        yield ev("flag", f"{f.severity.capitalize()}: {f.subject} — {f.message}", flag=f.model_dump(mode="json"))
    scan_flags = [f for f in m.flags if f.code == "AUTO_READ_FROM_SCAN"]
    if scan_flags:  # one line for the story; the map keeps one flag per room and item
        wait()
        yield ev("scan_check", f"Warning: {len(scan_flags)} rooms and items were read from the scan; each is flagged on the map "
                 "for a person to check against the drawing.", flags=[f.model_dump(mode="json") for f in scan_flags])
    counts = {s: sum(1 for f in m.flags if f.severity == s) for s in ("critical", "warning", "info")}
    yield ev("map", "", map=m.model_dump(mode="json"))
    yield ev("done", f"Ideal map v{m.version} is ready: {len(m.zones)} rooms, {len(m.items)} items, "
             f"{counts['critical']} critical and {counts['warning']} warnings to look at.", project_id=project_id, counts=counts)


def run_all(project_id: str, **kw: Any) -> list[dict[str, Any]]:
    return list(run(project_id, **kw))

