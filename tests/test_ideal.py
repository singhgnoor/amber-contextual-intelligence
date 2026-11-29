from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sitemap.models import Amendment, Citation
from sitemap.sources import resolve_citation
from sitemap.store import AmendmentRejected, ProjectStore

PROJECTS = Path(__file__).resolve().parents[1] / "projects"


@pytest.fixture
def alpha(tmp_path):
    return ProjectStore(PROJECTS / "dc-alpha", tmp_path)


@pytest.fixture
def house(tmp_path):
    return ProjectStore(PROJECTS / "house-g1", tmp_path)


def codes(m, subject=None):
    return {f.code for f in m.flags if subject is None or f.subject == subject}


def decision(text="Foreman: 50 kA panel delayed, agreed to take the 35 kA one from stock."):
    return [Citation(source_type="message", doc="site_memory/whatsapp_export.txt", locator="msg 2027-01-28T10:14", excerpt=text)]


def sb2_amendment(id="A-001"):
    return Amendment(
        id=id, kind="set_requirement", tag="SB-2",
        params={"attribute": "rated_kA", "op": "gte", "value": 35, "unit": "kA"},
        reason="Accept 35 kA stock panel for SB-2 after vendor delay", approved_by="ENG-01",
        approved_at=datetime(2027, 1, 29, 9, 0, tzinfo=UTC), decision=decision(),
    )


# ---------------------------------------------------------------- flag, don't guess


def test_unknown_zone_is_unplaced_not_on_map(alpha):
    m = alpha.ideal()
    assert "GEN-1" not in {i.tag for i in m.items}
    assert "GEN-1" in {u.ref for u in m.unplaced}
    assert "UNKNOWN_ZONE" in codes(m, "GEN-1")


def test_po_line_for_unknown_tag_is_unplaced(alpha):
    m = alpha.ideal()
    assert "PO-1070 line 4" in {u.ref for u in m.unplaced}
    assert all(i.tag != "CRAH-B2" for i in m.items)


def test_normalised_tag_match_lowers_confidence(alpha):
    m = alpha.ideal()
    pdu = next(i for i in m.items if i.tag == "PDU-B1")
    assert pdu.po and pdu.po.po_id == "PO-1080"
    assert pdu.po.match_confidence < 1 and pdu.confidence < 1
    assert "TAG_NORMALISED" in codes(m, "PDU-B1")


def test_cross_record_checks(alpha):
    m = alpha.ideal()
    assert "PO_SPEC_CONFLICT" in codes(m, "UPS-2")  # 500 kVA ordered, spec needs 750
    assert "LATE_DELIVERY" in codes(m, "SB-2")  # promised after A-310 start
    assert "NOT_ORDERED" in codes(m, "BAT-1")
    assert "POSITION_OUTSIDE_ZONE" in codes(m, "CRAH-B1")
    assert "SPEC_REF_UNRESOLVED" in codes(m, "CRAH-C9")
    assert "SCHEDULE_ZONE_MISMATCH" in codes(m, "PDU-B1")
    assert "PO_SPEC_CONFLICT" not in codes(m, "UPS-1")


# ---------------------------------------------------------------- provenance


@pytest.mark.parametrize("store", ["alpha", "house"])
def test_every_baseline_citation_resolves(store, request):
    s = request.getfixturevalue(store)
    m = s.ideal()
    cites = [c for z in m.zones for c in z.citations]
    for it in m.items:
        cites += it.citations + [c for r in it.requirements for c in r.citations]
        cites += it.po.citations if it.po else []
        cites += [c for a in it.activities for c in a.citations]
    cites += [c for f in m.flags for c in f.citations] + [c for u in m.unplaced for c in u.citations]
    assert cites
    bad = [c for c in cites if resolve_citation(s.root, c) is None]
    assert not bad, bad


def test_tampered_citation_does_not_resolve(alpha):
    good = alpha.ideal().items[0].citations[0]
    assert resolve_citation(alpha.root, good)
    assert resolve_citation(alpha.root, good.model_copy(update={"excerpt": "something else"})) is None
    assert resolve_citation(alpha.root, good.model_copy(update={"locator": "row 999"})) is None


# ---------------------------------------------------------------- versioning


def test_amendment_creates_new_version_and_keeps_old(alpha):
    v1 = alpha.ideal()
    v2 = alpha.approve(sb2_amendment())
    assert (v1.version, v2.version) == (1, 2)

    req_v2 = next(r for r in next(i for i in v2.items if i.tag == "SB-2").requirements if r.attribute == "rated_kA")
    assert req_v2.value == 35 and req_v2.citations[0].source_type == "message"
    assert req_v2.supersedes and req_v2.supersedes[0].locator == "id 26 24 13 §2.3.C"

    again = alpha.ideal(1)
    req_v1 = next(r for r in next(i for i in again.items if i.tag == "SB-2").requirements if r.attribute == "rated_kA")
    assert req_v1.value == 50
    assert again.model_dump(exclude={"as_of"}) == v1.model_dump(exclude={"as_of"})
    assert [v.version for v in alpha.versions()] == [1, 2]


def test_same_amendment_is_never_applied_twice(alpha):
    alpha.approve(sb2_amendment())
    with pytest.raises(AmendmentRejected):
        alpha.approve(sb2_amendment())
    assert len(alpha.versions()) == 2


def test_invalid_amendment_is_not_logged(alpha):
    bad = Amendment(id="A-404", kind="move_item", tag="SB-2", params={"zone_id": "Z-NOPE", "position": [1, 1]},
                    reason="x", approved_by="ENG-01", approved_at=datetime.now(UTC), decision=decision())
    with pytest.raises(AmendmentRejected):
        alpha.approve(bad)
    assert len(alpha.versions()) == 1


def test_move_amendment_relocates_item(alpha):
    am = Amendment(id="A-002", kind="move_item", tag="UPS-2", params={"zone_id": "Z-UPS-L3", "position": [22.0, 37.0]},
                   reason="Shift UPS-2 for cable tray clearance", approved_by="ENG-01",
                   approved_at=datetime.now(UTC), decision=decision("Agreed on site walk: move UPS-2 back 4 m."))
    m = alpha.approve(am)
    assert next(i for i in m.items if i.tag == "UPS-2").position == (22.0, 37.0)


# ---------------------------------------------------------------- no built-in answers


def test_differently_shaped_project_compiles(house):
    m = house.ideal()
    assert {i.tag for i in m.items} == {"DB-1", "GEY-1", "CHM-1", "PMP-1"}
    assert "SOL-1" in {u.ref for u in m.unplaced}  # zone on another floor
    assert "PO_SPEC_CONFLICT" in codes(m, "GEY-1")  # 15 L ordered, BOQ needs 25 L
    assert "NO_SCHEDULE" in codes(m)
    assert "ORD-07 line 2" in {u.ref for u in m.unplaced}


# ---------------------------------------------------------------- API


def test_geometry_defaults_are_assumed_and_cited(alpha):
    item = next(i for i in alpha.ideal().items if i.tag == "UPS-2")
    assert item.footprint_m == (1.8, 1.0)
    assert item.height_m == 1.9 and item.rotation_deg == 0
    assert item.geometry_assumed
    cite = next(c for c in item.citations if c.source_type == "geometry_defaults")
    assert "Synthetic display placeholder" in resolve_citation(alpha.root, cite)


def test_source_geometry_takes_precedence(tmp_path):
    from shutil import copytree

    root = copytree(PROJECTS / "house-g1", tmp_path / "house")
    schedule = root / "fixtures.csv"
    header, *rows = schedule.read_text(encoding="utf-8").splitlines()
    schedule.write_text(
        "\n".join([
            header + ",width_m,depth_m,height_m,rotation_deg",
            rows[0] + ",0.3,0.15,0.6,90",
            rows[1] + ",,,0.8,",
            *rows[2:],
        ]),
        encoding="utf-8",
    )
    items = {i.tag: i for i in ProjectStore(root, tmp_path).ideal().items}
    board, heater = items["DB-1"], items["GEY-1"]
    assert (board.footprint_m, board.height_m, board.rotation_deg) == ((0.3, 0.15), 0.6, 90)
    assert not board.geometry_assumed
    assert len(board.citations) == 1
    assert (heater.footprint_m, heater.height_m) == ((0.5, 0.4), 0.8)
    assert heater.geometry_assumed


def test_items_without_geometry_still_compile(tmp_path):
    root = tmp_path / "legacy"
    _write_dirty_project(root)
    ideal = ProjectStore(root, tmp_path / "rt").ideal()
    assert ideal.plan.floor_height_m is None and ideal.plan.elevation_m is None
    assert ideal.items
    for item in ideal.items:
        assert item.footprint_m is item.height_m is item.rotation_deg is None
        assert not item.geometry_assumed


@pytest.mark.parametrize(
    ("project", "wall_height", "tag"),
    [("dc-alpha", 4.5, "UPS-2"), ("house-g1", 2.8, "GEY-1")],
)
def test_api_returns_project_geometry(project, wall_height, tag, tmp_path, monkeypatch):
    import sitemap.store as store_mod
    from sitemap.api import app

    monkeypatch.setattr(store_mod, "RUNTIME_DIR", tmp_path)
    client = TestClient(app)
    response = client.get(f"/api/projects/{project}/ideal?version=1")
    assert response.status_code == 200
    data = response.json()
    assert data["plan"]["floor_height_m"] == wall_height
    assert data["plan"]["elevation_m"] == 0
    item = next(i for i in data["items"] if i["tag"] == tag)
    assert len(item["footprint_m"]) == 2
    assert item["height_m"] > 0 and item["rotation_deg"] == 0
    assert item["geometry_assumed"] is True
    for cite in [
        data["plan"]["geometry_citation"],
        next(c for c in item["citations"] if c["source_type"] == "geometry_defaults"),
    ]:
        assert client.post(f"/api/projects/{project}/citations/resolve", json=cite).json()["resolved"]


def test_api_round_trip(tmp_path, monkeypatch):
    import sitemap.store as store_mod

    monkeypatch.setattr(store_mod, "RUNTIME_DIR", tmp_path)
    from sitemap.api import app

    c = TestClient(app)
    assert {p["id"] for p in c.get("/api/projects").json()} >= {"dc-alpha", "house-g1"}
    assert c.get("/api/projects/dc-alpha/ideal").json()["version"] == 1
    r = c.post("/api/projects/dc-alpha/ideal/amendments", json=sb2_amendment().model_dump(mode="json"))
    assert r.status_code == 201 and r.json()["version"] == 2
    assert c.post("/api/projects/dc-alpha/ideal/amendments", json=sb2_amendment().model_dump(mode="json")).status_code == 409
    assert c.get("/api/projects/dc-alpha/ideal?version=1").json()["version"] == 1
    assert c.get("/api/projects/dc-alpha/ideal?version=9").status_code == 404
    assert c.get("/").status_code == 200


# ---------------------------------------------------------------- dirty input never breaks the map


def _write_dirty_project(root: Path) -> None:
    import json

    root.mkdir(parents=True, exist_ok=True)
    (root / "project.json").write_text(json.dumps({
        "id": "dirty", "name": "Dirty", "synthetic": True,
        "plan": {"level": "L1", "width_m": 20, "height_m": 10, "drawing_ref": "X-1"},
        "files": {"zones": "z.json", "equipment_schedule": "eq.csv", "spec": "spec.json", "po": "po.csv", "schedule": "sch.csv"},
    }), encoding="utf-8")
    (root / "z.json").write_text(json.dumps([
        {"id": "Z1", "name": "Pump room", "kind": "room", "polygon": [[0, 0], [10, 0], [10, 10], [0, 10]]},
        {"id": "Z1", "name": "Pump room again", "kind": "room", "polygon": [[0, 0], [1, 0], [1, 1]]},
        {"id": "Z2", "name": "Basement", "kind": "basement", "polygon": [[0, 0], [1, 0], [1, 1]]},
        {"id": "Z3", "name": "Fan room", "kind": "room", "polygon": [[10, 0], [20, 0], [20, 10], [10, 10]]},
    ]), encoding="utf-8")
    # Excel-style BOM on the first header
    (root / "eq.csv").write_text("\ufefftag,category,zone_id,x_m,y_m,description\n"
                                 "A-1,pump,Z1,2,2,Pump\nA-1,pump,Z1,3,3,Duplicate\nB-1,pump,Z1,,,No position\n"
                                 "C-1,fan,Z3,12,2,Fan\nD-1,fan,Z3,14,2,Fan 2\n", encoding="utf-8")
    (root / "spec.json").write_text(json.dumps([
        {"id": "S1", "text": "Valves shall be PN16.", "applies_to": {"categories": ["valve"]}, "requirements": []},
        {"id": "S2", "text": 'Pumps on 2" lines shall deliver 5 l/s.', "applies_to": {"categories": ["pump"]},
         "requirements": [{"attribute": "flow_lps", "op": "gte", "value": 5}]},
        {"id": "S3", "text": "Fans roughly 3 kW.", "applies_to": {"categories": ["fan"]},
         "requirements": [{"attribute": "kW", "op": "approx", "value": 3}]},
    ]), encoding="utf-8")
    (root / "po.csv").write_text("po_id,line,tag,model,qty,unit,promised_date,attributes,vendor,manufacturer\n"
                                 "P1,1,A-1,M1,1,ea,,power=1,V,M\nP1,2,A-1,M1,1,ea,2027-01-01,,V,M\n"
                                 "P2,1,C-1,M2,abc,ea,2027-01-01,,V,M\nP3,1,D-1,M3,1,ea,TBD,,V,M\n", encoding="utf-8")
    (root / "sch.csv").write_text("activity_id,name,zone_id,tags,start,finish\n"
                                  "S-1,Install pumps,Z1,A-1;X-9,2027-01-10,2027-01-12\nS-2,Broken,Z1,C-1,,2027-01-01\n", encoding="utf-8")


def test_dirty_project_compiles_and_flags_everything(tmp_path):
    proj = tmp_path / "proj"
    _write_dirty_project(proj)
    s = ProjectStore(proj, tmp_path / "rt")
    m = s.ideal()
    assert {i.tag for i in m.items} >= {"A-1", "C-1", "D-1"}
    assert codes(m) >= {"DUPLICATE_ZONE", "BAD_RECORD", "DUPLICATE_TAG", "NO_POSITION", "SPEC_NO_TARGET",
                        "SPEC_UNVERIFIABLE", "MULTIPLE_PO_LINES", "PROMISE_DATE_MISSING", "SCHEDULE_REF_UNRESOLVED"}
    bad = {u.citations[0].locator for u in m.unplaced if "Could not read" in u.reason}
    assert {"id Z2", "id S3", "row 3", "row 4", "row 2"} <= bad  # zone kind, spec op, PO qty, PO date, schedule start
    for f in m.flags:
        for c in f.citations:
            assert resolve_citation(proj, c), (f.code, c)


def test_old_versions_survive_source_edits(tmp_path):
    proj = tmp_path / "proj"
    _write_dirty_project(proj)
    s = ProjectStore(proj, tmp_path / "rt")
    s.approve(Amendment(id="A-9", kind="move_item", tag="D-1", params={"zone_id": "Z3", "position": [18, 8]},
                        reason="r", approved_by="ENG-01", approved_at=datetime.now(UTC), decision=decision()))
    eq = proj / "eq.csv"
    eq.write_text(eq.read_text(encoding="utf-8-sig").replace("D-1,fan,Z3,14,2,Fan 2\n", ""), encoding="utf-8")
    s2 = ProjectStore(proj, tmp_path / "rt")
    m = s2.ideal(2)
    assert "SOURCES_CHANGED" in codes(m)
    assert "AMENDMENT_NOT_APPLICABLE" in codes(m, "D-1")


def test_resolver_stays_inside_project(alpha):
    c = Citation(source_type="po", doc="../../pyproject.toml", locator="row 1", excerpt="sitemap")
    assert resolve_citation(alpha.root, c) is None
