"""Photo path: verbatim reading → extraction that must quote it → second reading must agree → checks."""

from amber_site import services as S
from amber_site.db import one, rows
from tests.fakes import ev


def px(doc_kind, fields=(), lines=(), po=None, dn=None, illegible=()):
    return {"doc_kind": doc_kind, "manufacturer": None, "manufacturer_evidence": None, "element_tag": None, "tag_evidence": None,
            "fields": list(fields), "po_number": po[0] if po else None, "po_evidence": ev(*po[1]) if po else None,
            "delivery_note_no": dn[0] if dn else None, "dn_evidence": ev(*dn[1]) if dn else None, "lines": list(lines),
            "illegible": list(illegible)}


NAMEPLATE_WRONG = ("BREEZELINE (synthetic)\nMODEL BL-CR120\nCOOLING 120 kW\nSERIAL 7781-A",
                   "BREEZELINE (synthetic)\nMODEL BL-CR120\nCOOLING 120 kW\nSERIAL 7781-A")
NAMEPLATE_CHILLER = ("COOLSTREAM (synthetic)\nMODEL CS-AC1500\n1500 kW", "COOLSTREAM (synthetic)\nMODEL CS-AC1500\n1500 kW")
NAMEPLATE_BLURRY = ("BREEZELINE\nMODEL BL-CR160\nCOOLING 160 kW", "BREEZELINE\nMODEL BL-CR1?0\nCOOLING 1?0 kW")
DN = ("GRIDWAY ELECTRICALS (synthetic)\nDELIVERY NOTE DN-7734\nPO: PO-1080\nGW-PDU300 PDU 300 kVA QTY 2",
      "GRIDWAY ELECTRICALS (synthetic)\nDELIVERY NOTE DN-7734\nPO PO-1080\nGW-PDU300 PDU 300 kVA QTY 2")


def _setup(app, key, readings, extraction):
    app.llm.photo_readings[key] = readings
    app.llm.photo_extractions[readings[0].splitlines()[1]] = extraction


def test_wrong_model_at_tapped_element(app):
    _setup(app, "IMG-CRAH", NAMEPLATE_WRONG, px("nameplate", fields=[
        {"attribute": "model_no", "value": "BL-CR120", "evidence": ev("L2", "MODEL BL-CR120")},
        {"attribute": "cooling_kW", "value": "120 kW", "evidence": ev("L3", "COOLING 120 kW")}]))
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-CRAH", filename="np.jpg", zone_code="301", x=2.4, y=4.3)
    codes = {f["code"] for f in r["result"]["flags"]}
    assert {"WRONG_ITEM_AT_LOCATION", "OBSERVED_SPEC_CONFLICT"} <= codes
    wrong = next(f for f in r["result"]["flags"] if f["code"] == "WRONG_ITEM_AT_LOCATION")
    assert "CRAH-A1" in wrong["message"] and "BL-CR160" in wrong["message"]
    assert any(c["source_type"] == "span" and "BL-CR120" in c["quote"] for c in wrong["citations"])
    assert any(a["type"] == "hold_install" for a in r["result"]["actions"])


def test_unit_for_another_room_is_named(app):
    _setup(app, "IMG-CH", NAMEPLATE_CHILLER, px("nameplate", fields=[
        {"attribute": "model_no", "value": "CS-AC1500", "evidence": ev("L2", "MODEL CS-AC1500")}]))
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-CH", filename="np.jpg", marker_id="QR-L3-302")
    wrong = next(f for f in r["result"]["flags"] if f["code"] == "WRONG_ITEM_AT_LOCATION")
    assert "CH-1" in wrong["message"] and "CH-2" in wrong["message"] and "Mechanical Plant 307" in wrong["message"]


def test_disagreeing_readings_ask_for_retake_and_assert_nothing(app):
    _setup(app, "IMG-BLUR", NAMEPLATE_BLURRY, px("nameplate", fields=[
        {"attribute": "model_no", "value": "BL-CR160", "evidence": ev("L2", "MODEL BL-CR160")}]))
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-BLUR", filename="np.jpg", zone_code="301", x=2.2, y=4.1)
    codes = {f["code"] for f in r["result"]["flags"]}
    assert "ILLEGIBLE" in codes and "WRONG_ITEM_AT_LOCATION" not in codes
    assert any(a["type"] == "retake_photo" for a in r["result"]["actions"])
    obs = r["result"]["observations"][0]
    assert obs["needs_human"] and obs["needs_human_reason"] == "illegible" and obs["confidence"] <= 0.5


def test_value_not_in_reading_is_dropped(app):
    _setup(app, "IMG-HALLU", NAMEPLATE_WRONG, px("nameplate", fields=[
        {"attribute": "model_no", "value": "BL-CR160", "evidence": ev("L2", "MODEL BL-CR160")}]))  # not what the photo says
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-HALLU", filename="np.jpg", zone_code="301", x=2.4, y=4.3)
    obs = r["result"]["observations"][0]
    assert not any(c["attribute"] == "model_no" for c in obs["claims"])
    assert obs["needs_human"]


def test_short_delivery_across_same_model_lines(app):
    _setup(app, "IMG-DN", DN, px("delivery_note", po=("PO-1080", ("L3", "PO: PO-1080")), dn=("DN-7734", ("L2", "DELIVERY NOTE DN-7734")),
                                 lines=[{"description": "PDU 300 kVA", "model_no": "GW-PDU300", "qty": "2", "po_line_ref": None,
                                         "evidence": ev("L4", "GW-PDU300 PDU 300 kVA QTY 2")}]))
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-DN", filename="dn.jpg", marker_id="QR-L3-308")
    short = next(f for f in r["result"]["flags"] if f["code"] == "SHORT_DELIVERY")
    assert "2 ea delivered, 3 outstanding. 1 short" in short["message"]
    assert not any(f["code"] == "OVER_DELIVERY" for f in r["result"]["flags"])
    got = rows(app.conn, "SELECT line_no, qty_received FROM delivery_lines WHERE capture_id IS NOT NULL ORDER BY line_no")
    assert got == [{"line_no": 1, "qty_received": 1.0}, {"line_no": 2, "qty_received": 1.0}]
    assert any(a["type"] == "vendor_notice" for a in r["result"]["actions"])


def test_note_item_number_isnt_a_po_line_when_lines_share_the_model(app):
    """Live run, Nov 30: the model copied the note's own 'Item 1' into po_line_ref. PO-1080 has three PDU lines with
    the same model, so that number can't pick one; the delivery is allocated across them and comes out short."""
    _setup(app, "IMG-DN", DN, px("delivery_note", po=("PO-1080", ("L3", "PO: PO-1080")), dn=("DN-7734", ("L2", "DELIVERY NOTE DN-7734")),
                                 lines=[{"description": "PDU 300 kVA", "model_no": "GW-PDU300", "qty": "2", "po_line_ref": "1",
                                         "evidence": ev("L4", "GW-PDU300 PDU 300 kVA QTY 2")}]))
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-DN", filename="dn.jpg", marker_id="QR-L3-308")
    codes = {f["code"] for f in r["result"]["flags"]}
    assert "SHORT_DELIVERY" in codes and "OVER_DELIVERY" not in codes


def test_unreadable_photo(app):
    r = S.ingest_capture(project_id="alpha-l3", kind="photo", media=b"IMG-NOTHING", filename="x.jpg", zone_code="301")
    assert r["needs_human"] and any(f["code"] == "ILLEGIBLE" for f in r["result"]["flags"])
