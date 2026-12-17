"""Automatic build: drop in the drawing and documents, get the Ideal map. Everything runs in tmp_path, offline.

The synthetic sample set is samples/auto-build (make_samples.py). Small drawings for the edge cases are written
here with the same tiny PDF writer.
"""

import importlib.util
import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sitemap import autobuild, docsort, setup, store, vision
from sitemap.drawing import read_vector_pdf, render_png
from sitemap.interpret import interpret

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples" / "auto-build"
spec = importlib.util.spec_from_file_location("make_samples", SAMPLES / "make_samples.py")
make_samples = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_samples)
PDF, MM = make_samples.PDF, make_samples.MM
M200 = 5 * MM  # points per metre at 1:200


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    projects, runtime = tmp_path / "projects", tmp_path / "runtime"
    projects.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(store, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(vision, "REPLAY_DIR", tmp_path / "replay")
    monkeypatch.delenv("AMBER_LLM_MODE", raising=False)
    monkeypatch.delenv("AMBER_RECORD", raising=False)
    return projects, runtime


def build(files: dict[str, bytes], name: str = "", **kw):
    pid = autobuild.create(name)["id"]
    reports = []
    for fname, data in files.items():
        r = autobuild.add_file(pid, fname, data)
        pid = r.get("project_id", pid)
        reports.append(r)
    events = autobuild.run_all(pid, **kw)
    return pid, reports, events


def by_type(events, t):
    return [e for e in events if e["type"] == t]


def sample(*names):
    return {n: (SAMPLES / n).read_bytes() for n in names}


ALL = ("A-301_L3_plan.pdf", "26-24-13_spec.pdf", "po_register.csv", "programme.csv", "equipment_list.csv")


# ---------------------------------------------------------------- the whole sample set


def test_sample_set_builds_the_ideal_map(dirs):
    pid, reports, events = build(sample(*ALL))
    assert [r["kind"] for r in reports] == ["drawing", "spec_pdf", "po", "schedule", "equipment"]
    assert pid == "project-alpha-data-hall-level-3"  # named from the title block
    assert events[-1]["type"] == "done", events[-1]
    m = by_type(events, "map")[0]["map"]

    assert m["project_name"] == "Project Alpha, Data Hall Level 3"
    assert m["plan"]["drawing_ref"] == "A-301 rev C" and m["plan"]["level"] == "L3"
    assert (m["plan"]["width_m"], m["plan"]["height_m"], m["plan"]["floor_height_m"]) == (72, 40, 4.5)
    zones = {z["id"]: z for z in m["zones"]}
    assert sorted(zones) == [str(n) for n in range(301, 312)]
    assert sorted(map(tuple, zones["304"]["polygon"])) == [(0, 26), (0, 40), (18, 26), (18, 40)]
    assert zones["304"]["name"] == "Electrical Room" and zones["303"]["name"] == "Spine Corridor"
    assert zones["303"]["kind"] == "corridor" and zones["308"]["kind"] == "laydown"
    items = {i["tag"]: i for i in m["items"]}
    assert len(items) == 17
    sb1 = items["SB-1"]
    assert sb1["position"] == [4.0, 30.0] and sb1["zone_id"] == "304"
    assert sb1["footprint_m"] == [2.4, 0.9] and sb1["height_m"] == 2.1 and sb1["category"] == "switchboard"
    assert items["DB-3C"]["position"] == [15.5, 38.5]

    codes = {(f["code"], f["subject"]) for f in m["flags"]}
    assert ("LATE_DELIVERY", "CH-2") in codes
    assert ("PO_SPEC_CONFLICT", "UPS-2") in codes
    assert ("NOT_ORDERED", "PDU-B1") in codes
    assert ("AUTO_TAG_NOT_DRAWN", "PDU-B2") in codes
    assert any(c == "TAG_NORMALISED" for c, _ in codes)
    assert ("AUTO_SPEC_UNREAD", "26 24 13 §3.1.A") in codes  # the cable-tray clause names no equipment
    assert not any(c.startswith("AUTO_ROOM") or c in ("AUTO_TAG_NO_SYMBOL", "AUTO_TAG_AMBIGUOUS", "BAD_RECORD") for c, _ in codes)

    # the spec PDF became requirements, cited to the clause
    reqs = {(r["clause"], r["attribute"], r["op"], r["value"]) for r in items["UPS-2"]["requirements"]}
    assert ("26 24 13 §2.4.B", "kVA", "gte", 750) in reqs
    assert ("26 24 13 §2.3.A", "rated_kA", "gte", 50) in {(r["clause"], r["attribute"], r["op"], r["value"]) for r in sb1["requirements"]}

    # the story: dates proved from the files, scale checked both ways, rooms then items then flags
    assert by_type(events, "dates")[0]["format"] == "dd/mm/yyyy"
    sc = by_type(events, "scale")[0]["scale"]
    assert sc["title_ratio"] == "1:200" and sc["agreement"] < 0.001 and len(sc["dimensions"]) == 2
    order = [e["type"] for e in events if e["type"] in ("zone", "item", "flag")]
    assert order == sorted(order, key=["zone", "item", "flag"].index)

    root = dirs[0] / pid
    report = json.loads((root / "autobuild.json").read_text(encoding="utf-8"))
    assert report["source"] == "vector" and len(report["zones"]) == 11
    meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
    assert meta["date_format"] == "%d/%m/%Y" and meta["setup"]["traced"] and meta["files"]["spec"] == autobuild.SPEC_OUT
    assert (root / "po_po_register.csv").read_bytes() == (SAMPLES / "po_register.csv").read_bytes()  # kept verbatim


def test_old_sample_drawing_and_rebuild(dirs):
    files = {"A-301.pdf": (ROOT / "samples/new-project/A-301.pdf").read_bytes(),
             "po_register.csv": (ROOT / "samples/new-project/po_register.csv").read_bytes()}
    pid, _, events = build(files, name="Riverside L3")
    assert pid == "riverside-l3" and events[-1]["type"] == "done"
    m = by_type(events, "map")[0]["map"]
    assert len(m["zones"]) == 6 and {i["tag"] for i in m["items"]} == {"SB-1", "SB-2", "UPS-1", "CH-1"}
    assert ("AUTO_ROOM_UNNAMED", "303") in {(f["code"], f["subject"]) for f in m["flags"]}
    # building again replaces the baseline (nothing approved yet)
    again = autobuild.run_all(pid)
    assert again[-1]["type"] == "done" and by_type(again, "map")[0]["map"]["version"] == 1


def test_rebuild_refused_after_an_approved_change(dirs):
    from datetime import UTC, datetime

    from sitemap.models import Amendment, Citation

    pid, _, _ = build(sample(*ALL))
    st = store.open_project(pid)
    st.approve(Amendment(id="A-1", kind="move_item", tag="SB-1", params={"x": 5, "y": 30}, reason="test", approved_by="ENG-01",
                         approved_at=datetime.now(UTC), decision=[Citation(source_type="decision", doc="Site Memory", locator="x", excerpt="moved")]))
    events = autobuild.run_all(pid)
    assert events[-1]["type"] == "error" and "amendments" in events[-1]["say"]


# ---------------------------------------------------------------- stop and ask, never guess


def plan(path_rooms, title="SCALE 1:200", dims=True, items=(), extra_text=()):
    """A small A3 sheet at 1:200: rooms (x0, y0, x1, y1 m, label), item symbols (tag, x, y, w, d)."""
    pdf = PDF(420 * MM, 297 * MM)
    o = 20 * MM
    for x0, y0, x1, y1, label in path_rooms:
        pdf.rect(o + x0 * M200, o + y0 * M200, (x1 - x0) * M200, (y1 - y0) * M200)
        if label:
            pdf.text(o + (x0 + 1) * M200, o + (y0 + 2) * M200, 7, label)
    for tag, x, y, w, d in items:
        pdf.rect(o + (x - w / 2) * M200, o + (y - d / 2) * M200, w * M200, d * M200)
        if tag:
            pdf.text(o + (x - w / 2) * M200, o + (y - d / 2) * M200 - 2, 5.5, tag)
    if dims:
        y = o + 44 * M200
        pdf.line(o, y, o + 40 * M200, y)
        pdf.line(o, y - 4, o, y + 4)
        pdf.line(o + 40 * M200, y - 4, o + 40 * M200, y + 4)
        pdf.text(o + 20 * M200 - 12, y - 3, 7, "40 000")
    for k, s in enumerate([title, *extra_text]):
        pdf.text(o, 280 * MM - k * 12, 8, s)
    path = Path(__import__("tempfile").mkdtemp()) / "plan.pdf"
    pdf.save(path)
    return path.read_bytes()


ROOMS = [(0, 0, 20, 20, "101 OFFICE"), (20, 0, 40, 20, "102 STORE")]


def test_scale_mismatch_stops_and_asks(dirs):
    pid, _, events = build({"plan.pdf": plan(ROOMS, title="SCALE 1:100")})
    q = events[-1]
    assert q["type"] == "question" and q["code"] == "SCALE_MISMATCH" and set(q["options"]) == {"title", "dimension", "trace"}
    assert not json.loads((dirs[0] / pid / "project.json").read_text())["setup"]["traced"]
    done = autobuild.run_all(pid, scale="dimension")
    assert done[-1]["type"] == "done"
    assert by_type(done, "map")[0]["map"]["plan"]["width_m"] == 40


def test_no_scale_hands_over_to_the_tracer(dirs):
    _, _, events = build({"plan.pdf": plan(ROOMS, title="GENERAL ARRANGEMENT", dims=False)})
    assert events[-1]["type"] == "question" and events[-1]["code"] == "NO_SCALE" and events[-1]["options"] == ["trace"]


def test_one_scale_source_is_used_and_flagged(dirs):
    _, _, events = build({"plan.pdf": plan(ROOMS, dims=False)})
    assert events[-1]["type"] == "done"
    flags = by_type(events, "map")[0]["map"]["flags"]
    assert any(f["code"] == "AUTO_SCALE_UNCHECKED" for f in flags)


def test_rooms_without_outline_or_sharing_one_are_flagged_not_made(dirs):
    rooms = [(0, 0, 20, 20, "101 OFFICE"), (20, 0, 40, 20, "102 STORE")]
    data = plan(rooms, extra_text=["103 PLANT ROOM"])  # a numbered label floating outside any outline
    pdf_with_two = plan([(0, 0, 20, 20, "101 OFFICE"), (20, 0, 40, 20, "102 STORE"), (0, 20, 40, 30, None)],
                        extra_text=[])
    _, _, events = build({"plan.pdf": data})
    flags = {(f["code"], f["subject"]) for f in by_type(events, "map")[0]["map"]["flags"]}
    assert ("AUTO_ROOM_NO_OUTLINE", "103") in flags
    assert {z["id"] for z in by_type(events, "map")[0]["map"]["zones"]} == {"101", "102"}

    sheet = read_vector_pdf(pdf_with_two)
    # put two labels in the bottom room by hand
    from sitemap.drawing import Word
    o = 20 * MM
    sheet.phrases += [Word("104 LAB", o + 2 * M200, o + 24 * M200, o + 8 * M200, o + 25 * M200),
                      Word("105 LAB", o + 22 * M200, o + 24 * M200, o + 28 * M200, o + 25 * M200)]
    prop = interpret(sheet)
    assert {z["id"] for z in prop.zones} == {"101", "102"}
    assert any(r.code == "AUTO_ROOM_AMBIGUOUS" for r in prop.review)


def test_tags_without_symbol_or_between_two_are_flagged_not_placed(dirs):
    items = [("SB-1", 5, 10, 2.4, 0.9), (None, 14, 10, 1, 1), (None, 16.2, 10, 1, 1)]
    data = plan(ROOMS, items=items)
    po = "PO Number,Line No,Tag No,Delivery Date\nPO-1,1,SB-1,2027-01-10\nPO-1,2,GEN-9,2027-01-10\nPO-1,3,UPS-4,2027-01-10\n"
    sheet = read_vector_pdf(data)
    from sitemap.drawing import Word
    o = 20 * MM
    sheet.phrases += [Word("GEN-9", o + 30 * M200, o + 5 * M200, o + 32 * M200, o + 5.5 * M200),  # no symbol near
                      Word("UPS-4", o + 14.6 * M200, o + 8.8 * M200, o + 15.6 * M200, o + 9.3 * M200)]  # between two boxes
    known = {"SB1": {"tag": "SB-1"}, "GEN9": {"tag": "GEN-9"}, "UPS4": {"tag": "UPS-4"}}
    prop = interpret(sheet, known)
    assert [i["tag"] for i in prop.items] == ["SB-1"]
    codes = {(r.code, r.subject) for r in prop.review}
    assert ("AUTO_TAG_NO_SYMBOL", "GEN-9") in codes and ("AUTO_TAG_AMBIGUOUS", "UPS-4") in codes
    _, _, events = build({"plan.pdf": data, "po.csv": po.encode()})
    flags = {(f["code"], f["subject"]) for f in by_type(events, "map")[0]["map"]["flags"]}
    assert ("PO_LINE_UNPLACED", "PO-1/2") in flags or any(c == "PO_LINE_UNPLACED" for c, _ in flags)


def test_ambiguous_dates_stop_and_ask(dirs):
    po = "PO Number,Line No,Tag No,Delivery Date\nPO-1,1,SB-1,03/04/2027\nPO-1,2,SB-2,05/06/2027\n"
    pid, _, events = build({"plan.pdf": plan(ROOMS), "po.csv": po.encode()})
    q = events[-1]
    assert q["type"] == "question" and q["code"] == "DATE_FORMAT_AMBIGUOUS"
    assert set(q["options"]) == {"dd/mm/yyyy", "mm/dd/yyyy"}
    assert autobuild.run_all(pid, date_format="mm/dd/yyyy")[-1]["type"] == "done"


def test_infer_date_format():
    t = lambda rows: [("po", ("PO Number,Line No,Tag No,Delivery Date\n" + rows).encode(), "po.csv")]  # noqa: E731
    assert docsort.infer_date_format(t("PO-1,1,A-1,2027-02-24\n"))["format"] == "iso"
    assert docsort.infer_date_format(t("PO-1,1,A-1,24/02/2027\n"))["format"] == "dd/mm/yyyy"
    assert docsort.infer_date_format(t("PO-1,1,A-1,02/24/2027\n"))["format"] == "mm/dd/yyyy"
    assert docsort.infer_date_format(t("PO-1,1,A-1,24-Feb-27\n"))["format"] == "dd-mon-yy"
    assert docsort.infer_date_format(t("PO-1,1,A-1,03/04/2027\n"))["format"] is None


# ---------------------------------------------------------------- scans, read by a vision model


def simulated_reading(pdf_bytes: bytes, size: tuple[int, int], jitter: float = 1.5, seed: int = 7):
    """What a good vision model returns for the scan: the drawing's words and lines in image pixels, each a few
    pixels off and with small gaps at the corners. Built from the vector reading, for the test only; it is not
    a recording of any model."""
    sheet = read_vector_pdf(pdf_bytes)
    k = size[0] / sheet.width
    rnd = random.Random(seed)
    j = lambda v: v * k + rnd.uniform(-jitter, jitter)  # noqa: E731
    words = []
    for p in sheet.phrases:
        x = p.x0
        for w in p.text.split():
            width = (p.x1 - p.x0 - 0.28 * (p.y1 - p.y0) * (len(p.text.split()) - 1)) * len(w) / len(p.text.replace(" ", ""))
            words.append({"text": w, "box": [j(x), j(p.y0), j(x + width), j(p.y1)]})
            x += width + 0.28 * (p.y1 - p.y0)  # a word space is about a quarter of the text height
    lines = []
    for (x0, y0), (x1, y1) in sheet.segments:
        dx, dy = x1 - x0, y1 - y0
        L = max((dx * dx + dy * dy) ** 0.5, 1e-9)
        gap = min(1.5 / k, L / 10)  # stop a little short of the corner, as a model's lines do
        lines.append({"points": [[j(x0 + dx / L * gap), j(y0 + dy / L * gap)], [j(x1 - dx / L * gap), j(y1 - dy / L * gap)]]})
    return {"words": words, "lines": lines}


def test_scan_is_read_by_vision_then_decided_by_code(dirs):
    pdf_bytes = (SAMPLES / "A-301_L3_plan.pdf").read_bytes()
    scan = (SAMPLES / "A-301_L3_scan.jpg").read_bytes()
    _, size = render_png(scan)

    def reader(png, sz):
        assert sz == size
        return simulated_reading(pdf_bytes, sz)

    files = {n: (SAMPLES / n).read_bytes() for n in ("po_register.csv", "programme.csv", "equipment_list.csv")}
    pid = autobuild.create("Scan test")["id"]
    assert autobuild.add_file(pid, "A-301_L3_scan.jpg", scan)["kind"] == "drawing"
    for n, d in files.items():
        autobuild.add_file(pid, n, d)
    events = autobuild.run_all(pid, reader=reader)
    assert events[-1]["type"] == "done", events[-1]
    m = by_type(events, "map")[0]["map"]
    assert by_type(events, "drawing")[0]["source"] == "vision"
    assert len(m["zones"]) == 11 and len(m["items"]) == 17
    z304 = next(z for z in m["zones"] if z["id"] == "304")
    xs, ys = [p[0] for p in z304["polygon"]], [p[1] for p in z304["polygon"]]
    assert abs((max(xs) - min(xs)) - 18) < 0.5 and abs((max(ys) - min(ys)) - 14) < 0.5
    flags = [(f["code"], f["subject"]) for f in m["flags"]]
    assert sum(1 for c, _ in flags if c == "AUTO_READ_FROM_SCAN") == 28  # every room and item is marked for checking
    # a scan has no paper scale; its two dimension lines check each other instead
    assert "2 dimension lines" in by_type(events, "scale")[0]["scale"]["method"]
    assert not any(c == "AUTO_SCALE_UNCHECKED" for c, _ in flags)
    sb1 = next(i for i in m["items"] if i["tag"] == "SB-1")
    assert abs(sb1["position"][0] - 4) < 0.3 and abs(sb1["position"][1] - 30) < 0.3
    assert ("LATE_DELIVERY", "CH-2") in flags


def test_scan_without_a_reading_is_not_guessed(dirs):
    pid = autobuild.create("Scan test")["id"]
    autobuild.add_file(pid, "A-301_L3_scan.jpg", (SAMPLES / "A-301_L3_scan.jpg").read_bytes())
    events = autobuild.run_all(pid)  # replay mode, no recording
    assert events[-1]["type"] == "question" and events[-1]["code"] == "SCAN_UNREADABLE"
    assert not json.loads((dirs[0] / pid / "project.json").read_text())["setup"]["traced"]


def test_vision_replay_round_trip(dirs, monkeypatch, tmp_path):
    png, size = render_png((SAMPLES / "A-301_L3_scan.jpg").read_bytes())
    src = (SAMPLES / "A-301_L3_scan.jpg").read_bytes()
    reading = {"words": [{"text": "101", "box": [1, 2, 3, 4]}], "lines": [{"points": [[0, 0], [5, 5]]}]}
    monkeypatch.setenv("AMBER_LLM_MODE", "openai")
    monkeypatch.setenv("AMBER_RECORD", "1")
    monkeypatch.setattr(vision, "openai_reader", lambda p, s: reading)
    assert vision.read(png, size, source=src) == reading
    monkeypatch.setenv("AMBER_LLM_MODE", "replay")
    monkeypatch.setattr(vision, "openai_reader", lambda p, s: pytest.fail("replay must not call the model"))
    assert vision.read(png, size, source=src) == reading
    monkeypatch.setenv("AMBER_LLM_MODE", "off")
    with pytest.raises(vision.VisionUnavailable):
        vision.read(png, size, source=src)


def test_a_key_alone_never_turns_live_reading_on(dirs, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(vision, "openai_reader", lambda p, s: pytest.fail("no live call without AMBER_LLM_MODE=openai"))
    with pytest.raises(vision.VisionUnavailable):
        vision.read(b"png", (10, 10), source=b"x")


# ---------------------------------------------------------------- sorting files, reading specs


def test_classify_sample_files():
    kinds = {n: docsort.classify(n, (SAMPLES / n).read_bytes())[0] for n in (*ALL, "A-301_L3_scan.jpg")}
    assert kinds == {"A-301_L3_plan.pdf": "drawing", "26-24-13_spec.pdf": "spec_pdf", "po_register.csv": "po",
                     "programme.csv": "schedule", "equipment_list.csv": "equipment", "A-301_L3_scan.jpg": "drawing"}
    assert docsort.classify("notes.csv", b"Who,What\nme,this\n")[0] is None
    assert docsort.classify("x.docx", b"PK..")[0] is None
    assert docsort.classify("spec.json", b'[{"id": "1", "text": "x"}]')[0] == "spec"


def test_unknown_file_is_refused_with_the_reason(dirs):
    pid = autobuild.create("Refuse test")["id"]
    with pytest.raises(setup.SetupError, match="match no PO register"):
        autobuild.add_file(pid, "notes.csv", b"Who,What\nme,this\n")
    autobuild.add_file(pid, "plan.pdf", plan(ROOMS))
    with pytest.raises(setup.SetupError, match="already has one"):
        autobuild.add_file(pid, "plan2.pdf", plan(ROOMS))


def test_spec_reader_reads_fixed_phrasing_only():
    known = {"SB1": {"tag": "SB-1"}}
    got = docsort.read_spec_pdf((SAMPLES / "26-24-13_spec.pdf").read_bytes(), "spec.pdf", known, {"switchboard", "ups", "chiller", "panelboard"})
    clauses = {c["id"]: c for c in got["clauses"]}
    assert set(clauses) == {"26 24 13 §2.3.A", "26 24 13 §2.4.B", "26 24 13 §2.5.C", "26 24 13 §2.6.A", "26 24 13 §3.4.D"}
    assert {(r["attribute"], r["op"], r["value"]) for r in clauses["26 24 13 §2.3.A"]["requirements"]} == {("rated_kA", "gte", 50), ("voltage_V", "eq", 480)}
    assert clauses["26 24 13 §3.4.D"]["requirements"] == [{"attribute": "front_clearance_m", "op": "gte", "value": 1.2, "unit": "m", "scope": "installation"}]
    assert clauses["26 24 13 §3.4.D"]["applies_to"]["categories"] == ["switchboard", "ups"]
    assert [u["clause"] for u in got["unread"]] == ["26 24 13 §3.1.A"]


# ---------------------------------------------------------------- HTTP: the /build page's calls


def test_api_streams_the_build(dirs):
    from sitemap.api import app

    c = TestClient(app)
    pid = c.post("/api/autobuild/projects", json={}).json()["id"]
    for n in ALL:
        r = c.put(f"/api/autobuild/projects/{pid}/files", params={"filename": n}, content=(SAMPLES / n).read_bytes())
        assert r.status_code == 200, r.text
        pid = r.json().get("project_id", pid)
    assert c.put(f"/api/autobuild/projects/{pid}/files", params={"filename": "x.csv"}, content=b"a,b\n1,2\n").status_code == 422
    assert len(c.get(f"/api/autobuild/projects/{pid}/files").json()) == 5
    with c.stream("GET", f"/api/autobuild/projects/{pid}/build", params={"pace": 0}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    events = [json.loads(chunk[6:]) for chunk in body.split("\n\n") if chunk.startswith("data: ")]
    assert events[-1]["type"] == "done" and len(by_type(events, "zone")) == 11
    assert c.get(f"/api/projects/{pid}/ideal").json()["version"] == 1
    assert c.get(f"/api/projects/{pid}/files/underlay").status_code == 200
    assert c.get("/build").status_code == 200
    assert c.get(f"/api/autobuild/projects/{pid}/build", params={"scale": "bogus"}).status_code == 422


def test_recorded_gpt_6_luna_reading_of_the_scan(dirs, monkeypatch):
    """The committed recording of one live gpt-6-luna reading of the sample scan, replayed offline. The model only
    transcribed words and lines; the rooms, positions and refusals below are the code's."""
    monkeypatch.setattr(vision, "REPLAY_DIR", ROOT / "replay" / "sitemap")
    monkeypatch.delenv("SITEMAP_VISION_MODEL", raising=False)
    pid = autobuild.create("Recorded scan")["id"]
    autobuild.add_file(pid, "A-301_L3_scan.jpg", (SAMPLES / "A-301_L3_scan.jpg").read_bytes())
    for n in ("po_register.csv", "programme.csv", "equipment_list.csv"):
        autobuild.add_file(pid, n, (SAMPLES / n).read_bytes())
    events = autobuild.run_all(pid)
    assert events[-1]["type"] == "done", events[-1]
    m = by_type(events, "map")[0]["map"]
    assert sorted(z["id"] for z in m["zones"]) == [str(n) for n in range(301, 312)]
    truth = {t: (x, y) for t, _, x, y, _ in make_samples.ITEMS}
    placed = {i["tag"]: i["position"] for i in m["items"]}
    assert len(placed) == 16 and "CRAH-B1" not in placed  # the model printed its label far from its symbol
    assert max(((x - truth[t][0]) ** 2 + (y - truth[t][1]) ** 2) ** 0.5 for t, (x, y) in placed.items()) < 0.5
    flags = {(f["code"], f["subject"]) for f in m["flags"]}
    assert ("AUTO_TAG_NO_SYMBOL", "CRAH-B1") in flags and ("LATE_DELIVERY", "CH-2") in flags
    assert len(by_type(events, "scan_check")) == 1
