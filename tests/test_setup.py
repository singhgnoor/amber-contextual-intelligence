"""Project setup: `sitemap init` and the /setup page share these functions. Everything runs in tmp_path."""

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sitemap import setup, store
from sitemap.cli_init import main as init_main
from sitemap.models import Amendment, Citation
from sitemap.sources import resolve_citation
from sitemap.store import ProjectStore, list_projects

# A PO register as an ERP exports it: its own header names and column order, day-first dates.
ERP_PO = (
    "PO Number,Line No,Supplier,Make,Model No,Tag No,Quantity,UOM,Delivery Date\n"
    "PO-2001,1,Acme Electrical (synthetic),Voltline (synthetic),VLX-SB-3000,SB-1,1,ea,24/02/2027\n"
    "PO-2001,2,Acme Electrical (synthetic),Voltline (synthetic),VLX-PB-400,DB 2,1,ea,03/03/2027\n"
    "PO-2002,1,Coolair (synthetic),Coolair (synthetic),CA-150,CRAH-9,1,ea,10/03/2027\n"
)
P6_PROGRAMME = (
    "Activity ID,Activity Name,Area,Tags,Start,Finish\n"
    "A-100,Set switchboard,E01,SB-1,01/02/2027,12/02/2027\n"
)
# Two rooms side by side on a 40 x 20 m plan.
TRACE = {
    "width_m": 40, "height_m": 20,
    "calibration": {"points_px": [[0, 0], [400, 0]], "distance_m": 40, "m_per_px": 0.1, "image_px": [400, 200], "page": 1},
    "zones": [
        {"id": "E01", "name": "Electrical Room", "kind": "room", "polygon": [[0, 0], [20, 0], [20, 20], [0, 20]]},
        {"id": "", "name": "Corridor", "kind": "corridor", "polygon": [[20, 0], [40, 0], [40, 20], [20, 20]]},
    ],
    "items": [
        {"tag": "SB-1", "description": "Main switchboard", "category": "switchboard", "x_m": 5, "y_m": 5},
        {"tag": "DB-2", "x_m": 30, "y_m": 10},
        {"tag": "GEN-1", "x_m": 55, "y_m": 5},  # outside every room
    ],
}


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    projects, runtime = tmp_path / "projects", tmp_path / "runtime"
    projects.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(store, "RUNTIME_DIR", runtime)
    return projects, runtime


def new(dirs, **kw):
    projects, runtime = dirs
    return setup.create_project(kw.pop("name", "Riverside Tower L3"), kw.pop("drawing_ref", "A-301 rev C"),
                                kw.pop("project_id", "riverside-l3"), projects_dir=projects, runtime_dir=runtime, **kw)


def open_map(dirs, pid="riverside-l3"):
    projects, runtime = dirs
    return ProjectStore(projects / pid, runtime)


def codes(m, subject=None):
    return {f.code for f in m.flags if subject is None or f.subject == subject}


# ---------------------------------------------------------------- create


def test_create_makes_a_valid_untraced_project(dirs):
    st = new(dirs)
    assert st["id"] == "riverside-l3" and st["editable"] and not st["traced"]
    assert {"id": "riverside-l3", "name": "Riverside Tower L3", "synthetic": False, "editable": True, "traced": False} in list_projects(dirs[0])


def test_samples_are_listed_as_traced_and_not_editable():
    listed = {p["id"]: p for p in list_projects()}
    assert listed["dc-alpha"]["traced"] and not listed["dc-alpha"]["editable"]


def test_create_never_overwrites(dirs):
    new(dirs)
    with pytest.raises(setup.ProjectExists):
        new(dirs)


def test_create_refuses_a_stale_version_history(dirs):
    log = dirs[1] / "riverside-l3" / "events.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text('{"seq": 1}\n', encoding="utf-8")
    with pytest.raises(setup.ProjectExists, match="old version history"):
        new(dirs)


@pytest.mark.parametrize("bad", ["../escape", "a/b", "X", "Has Space"])
def test_create_rejects_unsafe_ids(dirs, bad):
    with pytest.raises(setup.SetupError):
        new(dirs, project_id=bad)


def test_setup_will_not_touch_a_sample_project(dirs, tmp_path):
    import shutil
    shutil.copytree(Path(store.REPO_ROOT) / "projects" / "dc-alpha", dirs[0] / "dc-alpha")
    with pytest.raises(setup.SetupError, match="not created by project setup"):
        setup.save_trace("dc-alpha", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    with pytest.raises(setup.SetupError):
        setup.attach_file("dc-alpha", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])


# ---------------------------------------------------------------- the site's own exports


def test_erp_export_is_kept_verbatim_and_its_headers_are_mapped(dirs):
    new(dirs)
    rep = setup.attach_file("riverside-l3", "po", "PO Register (Nov).csv", ERP_PO.encode(), projects_dir=dirs[0])
    assert rep["missing"] == [] and rep["rows"] == 3
    assert rep["columns"]["PO Number"] == "po_id" and rep["columns"]["Tag No"] == "tag" and rep["columns"]["Delivery Date"] == "promised_date"
    stored = dirs[0] / "riverside-l3" / rep["file"]
    assert stored.read_text(encoding="utf-8") == ERP_PO  # not one byte changed
    assert rep["date_problem_count"] == 3  # day-first dates with the default ISO format: reported, not guessed


def test_missing_required_column_is_reported(dirs):
    new(dirs)
    rep = setup.attach_file("riverside-l3", "po", "po.csv", b"Order,Supplier\nPO-1,Acme\n", projects_dir=dirs[0])
    assert set(rep["missing"]) == {"po_id", "line", "tag"}


def test_declared_date_format_reads_day_first_dates(dirs):
    new(dirs, date_format="dd/mm/yyyy")
    rep = setup.attach_file("riverside-l3", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])
    assert rep["date_problem_count"] == 0
    setup.attach_file("riverside-l3", "schedule", "programme.csv", P6_PROGRAMME.encode(), projects_dir=dirs[0])
    setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    m = open_map(dirs).ideal()
    sb1 = next(i for i in m.items if i.tag == "SB-1")
    assert sb1.po.promised_date == date(2027, 2, 24)
    assert sb1.need_by == date(2027, 2, 1)
    assert "LATE_DELIVERY" in codes(m, "SB-1")  # promised 24 Feb, needed 1 Feb


def test_changing_the_date_format_rechecks_stored_files(dirs):
    new(dirs)
    setup.attach_file("riverside-l3", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])
    assert setup.status("riverside-l3", dirs[0])["checks"]["po"]["date_problem_count"] == 3
    setup.set_date_format("riverside-l3", "dd/mm/yyyy", projects_dir=dirs[0])
    assert setup.status("riverside-l3", dirs[0])["checks"]["po"]["date_problem_count"] == 0


def test_candidate_tags_come_from_the_files_the_site_has(dirs):
    new(dirs)
    setup.attach_file("riverside-l3", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])
    setup.attach_file("riverside-l3", "equipment", "tags.csv", b"Tag,Description,Type\nBAT-1,Battery string,battery\nSB-1,Main board,switchboard\n", projects_dir=dirs[0])
    cands = {c["tag"]: c for c in setup.status("riverside-l3", dirs[0])["candidates"]}
    assert set(cands) == {"SB-1", "DB 2", "CRAH-9", "BAT-1"}
    assert cands["SB-1"]["category"] == "switchboard" and "PO register" in cands["SB-1"]["sources"]


def test_removing_the_po_register_restores_an_empty_one(dirs):
    new(dirs)
    setup.attach_file("riverside-l3", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])
    setup.delete_upload("riverside-l3", "po", projects_dir=dirs[0])
    st = setup.status("riverside-l3", dirs[0])
    assert "po" not in st["uploads"]
    setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    assert all(i.po is None for i in open_map(dirs).ideal().items)


def test_wrong_file_types_are_refused(dirs):
    new(dirs)
    with pytest.raises(setup.SetupError, match="must be one of"):
        setup.attach_file("riverside-l3", "po", "po.xlsx", b"PK...", projects_dir=dirs[0])
    with pytest.raises(setup.SetupError, match="UTF-8"):
        setup.attach_file("riverside-l3", "po", "po.csv", "Tag\nCaf\xe9\n".encode("cp1252"), projects_dir=dirs[0])


# ---------------------------------------------------------------- the trace


def test_undeclared_date_format_flags_rows_instead_of_guessing(dirs):
    new(dirs)  # ISO by default; the export is day-first
    setup.attach_file("riverside-l3", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])
    setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    m = open_map(dirs).ideal()
    assert "BAD_RECORD" in codes(m)


def test_trace_compiles_into_the_ideal_map_with_citations(dirs):
    new(dirs, date_format="dd/mm/yyyy")
    setup.attach_file("riverside-l3", "po", "po.csv", ERP_PO.encode(), projects_dir=dirs[0])
    result = setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    assert result == {"zones": 2, "items": 3, "outside_rooms": ["GEN-1"]}

    m = open_map(dirs).ideal()
    assert m.plan.width_m == 40 and m.plan.drawing_ref == "A-301 rev C"
    assert {z.id for z in m.zones} == {"E01", "Z02"}  # unnamed room gets a stable id
    assert next(z for z in m.zones if z.id == "E01").marker_id == "QR-RIVERSIDE-L3-E01"
    items = {i.tag: i for i in m.items}
    assert items["SB-1"].zone_id == "E01" and items["DB-2"].zone_id == "Z02"
    # Pin outside every room: flagged, never snapped to the nearest room
    assert "GEN-1" not in items and "UNKNOWN_ZONE" in codes(m, "GEN-1")
    # PO export header mapping works end to end, and the citation resolves to the site's own file
    assert items["SB-1"].po.po_id == "PO-2001"
    assert "TAG_NORMALISED" in codes(m, "DB-2")  # PO writes 'DB 2'
    assert "PO_LINE_UNPLACED" in codes(m)  # CRAH-9 was ordered but never placed
    assert resolve_citation(dirs[0] / "riverside-l3", items["SB-1"].po.citations[0]) is not None
    assert resolve_citation(dirs[0] / "riverside-l3", items["SB-1"].citations[0]) is not None
    assert not codes(m, "riverside-l3") & {"SOURCES_CHANGED"}


def test_retrace_before_any_approval_rerecords_the_baseline(dirs):
    new(dirs)
    setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    open_map(dirs).ideal()  # opening records the baseline
    moved = {**TRACE, "items": [{**TRACE["items"][0], "x_m": 6}]}
    setup.save_trace("riverside-l3", moved, projects_dir=dirs[0], runtime_dir=dirs[1])
    m = open_map(dirs).ideal()
    assert "SOURCES_CHANGED" not in codes(m)
    assert m.version == 1 and m.items[0].position == (6, 5)


def test_retrace_is_refused_once_a_change_is_approved(dirs):
    new(dirs)
    setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])
    open_map(dirs).approve(Amendment(
        id="A-1", kind="move_item", tag="SB-1", params={"zone_id": "Z02", "position": [25, 5]},
        reason="Moved on site", approved_by="PM", approved_at=datetime(2027, 1, 5, tzinfo=UTC),
        decision=[Citation(source_type="message", doc="whatsapp.txt", locator="msg 1", excerpt="move SB-1")],
    ))
    with pytest.raises(setup.SetupError, match="approved changes"):
        setup.save_trace("riverside-l3", TRACE, projects_dir=dirs[0], runtime_dir=dirs[1])


def test_same_tag_twice_is_refused_after_normalising(dirs):
    new(dirs)
    twice = {**TRACE, "items": [TRACE["items"][0], {"tag": "sb 1", "x_m": 6, "y_m": 6}]}
    with pytest.raises(setup.SetupError, match="placed twice"):
        setup.save_trace("riverside-l3", twice, projects_dir=dirs[0], runtime_dir=dirs[1])


@pytest.mark.parametrize("patch, msg", [
    ({"width_m": None}, "Set the scale"),
    ({"zones": [{"name": "Hall", "kind": "atrium", "polygon": [[0, 0], [1, 0], [1, 1]]}]}, "kind must be"),
    ({"zones": [{"name": "Hall", "polygon": [[0, 0], [1, 0]]}]}, "at least 3"),
])
def test_bad_traces_are_refused_with_a_reason(dirs, patch, msg):
    new(dirs)
    with pytest.raises(setup.SetupError, match=msg):
        setup.save_trace("riverside-l3", {**TRACE, **patch}, projects_dir=dirs[0], runtime_dir=dirs[1])


# ---------------------------------------------------------------- CLI and HTTP


def test_cli_init_creates_and_attaches(dirs, tmp_path, capsys):
    po = tmp_path / "po_register.csv"
    po.write_text(ERP_PO, encoding="utf-8")
    drawing = tmp_path / "A-301.png"
    drawing.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    code = init_main(["site-b", "--name", "Site B", "--drawing-ref", "A-100 rev 1", "--po", str(po),
                      "--drawing", str(drawing), "--date-format", "dd/mm/yyyy"])
    out = capsys.readouterr().out
    assert code == 0
    assert "column 'PO Number' read as po_id" in out and "/setup?project=site-b" in out
    st = setup.status("site-b", dirs[0])
    assert st["uploads"]["drawing"] == "drawing.png" and st["checks"]["po"]["date_problem_count"] == 0
    assert init_main(["site-b", "--name", "Site B", "--drawing-ref", "A-100 rev 1"]) == 1  # never overwrites


def test_http_setup_flow(dirs):
    from sitemap.api import app

    c = TestClient(app)
    r = c.post("/api/setup/projects", json={"name": "Site C", "drawing_ref": "A-1 rev A"})
    assert r.status_code == 201 and r.json()["id"] == "site-c"
    assert c.post("/api/setup/projects", json={"name": "Site C", "drawing_ref": "A-1 rev A"}).status_code == 409
    assert c.put("/api/setup/projects/site-c/files/po?filename=po.csv", content=ERP_PO.encode()).status_code == 200
    assert c.put("/api/setup/projects/site-c/files/underlay?filename=underlay.png", content=b"\x89PNG\r\n\x1a\nfake").status_code == 200
    assert c.get("/api/projects/site-c/files/underlay").content.startswith(b"\x89PNG")
    assert c.get("/api/projects/site-c/files/po").status_code == 404  # only the drawing images are served
    bad = c.post("/api/setup/projects/site-c/trace", json={**TRACE, "zones": [{"name": "", "polygon": []}]})
    assert bad.status_code == 422 and "no name" in bad.json()["detail"]
    assert c.post("/api/setup/projects/site-c/trace", json=TRACE).status_code == 200
    m = c.get("/api/projects/site-c/ideal").json()
    assert {i["tag"] for i in m["items"]} == {"SB-1", "DB-2"}
    assert c.get("/setup").status_code == 200
