"""check_inventory and check_spot never read an empty or odd request as a confident answer (panel review B11).
Before: an unknown tag, an unknown PO, a misspelt item and 'Siemens 3VA isolator' all came back as
{"items": [], "count": 0} at confidence 1.0, which an agent reads as "we have none"; qty=-2 was checked as a need;
a check_spot with nothing given, or an unknown QR marker, said "No room found at that spot." Each case below is
written up in docs/DECISIONS.md."""

from __future__ import annotations

import pytest

from amber_site import services as S


def inv(**kw):
    return S.inventory("alpha-l3", **kw)


# ------------------------------------------------------------------ check_inventory

@pytest.mark.parametrize("kw", [{"qty": 2}, {"item": "32 amp isolator", "qty": -2}, {"item": "32 amp isolator", "qty": 0},
                                {"item": "25 mm conduit", "unit": "m"}])
def test_requests_that_cannot_be_answered_are_refused(app, kw):
    with pytest.raises(S.ServiceError) as e:
        inv(**kw)
    assert e.value.status == 400


@pytest.mark.parametrize("field,code", [("tag", "DB-9Z"), ("po", "PO-99999")])
def test_unknown_code_is_not_found_never_an_empty_confident_list(app, field, code):
    r = inv(**{field: code})
    assert r["confidence"] == 0.0 and r["needs_human"] and r["needs_human_reason"] == "not_found"
    assert code in r["result"]["message"]


def test_close_code_is_offered_as_a_hint_but_not_used(app):
    r = inv(tag="DB3D")
    assert r["result"]["did_you_mean"] == ["DB-3C"]
    assert r["result"]["items"] == [] and r["needs_human"]


@pytest.mark.parametrize("item,field", [("DB-3C", "tag"), ("PO-1041", "purchase order")])
def test_a_code_in_the_item_field_is_looked_up_as_that_code(app, item, field):
    r = inv(item=item)
    assert r["result"]["count"] == 1
    assert field in r["result"]["read_as"]


def test_tag_not_on_that_po_says_so(app):
    r = inv(tag="DB-3C", po="PO-1080")
    assert r["result"]["count"] == 0 and r["confidence"] == 0.8
    assert "not on PO-1080" in r["result"]["message"]


@pytest.mark.parametrize("qty", [None, 3])
def test_unknown_item_type_asks_a_person_with_or_without_qty(app, qty):
    r = inv(item="flux capacitor", qty=qty)
    assert r["needs_human_reason"] == "needs_info" and r["confidence"] <= 0.7
    assert r["result"]["count"] == 0


def test_a_size_that_is_not_recorded_names_the_sizes_that_are(app):
    r = inv(item="32 amp isolator")
    assert r["result"]["count"] == 0 and r["confidence"] == 0.9
    assert "63 A" in r["result"]["message"]  # never matched to the 63 A isolator on wording alone


def test_words_the_records_cannot_check_are_said_back(app):
    r = inv(item="Siemens 63 amp isolator")
    assert r["result"]["count"] == 1
    assert r["result"]["unchecked_words"] == ["siemens"] and r["confidence"] == 0.6


@pytest.mark.parametrize("item", ["20 m of 25 mm conduit", "25 mm conduit 20 m", "15 m of cable tray"])
def test_a_length_said_with_the_item_is_not_read_as_its_size(app, item):
    r = inv(item=item)
    assert r["result"]["count"] == 1 and r["confidence"] == 1.0


def test_plain_match_and_full_listing_still_work(app):
    r = inv(item="25 mm conduit")
    assert r["result"]["count"] == 1 and r["confidence"] == 1.0 and r["result"]["unchecked_words"] == []
    assert inv()["result"]["count"] > 5


# ------------------------------------------------------------------ check_spot

@pytest.mark.parametrize("kw", [{}, {"x": 10.0}])
def test_spot_with_nothing_or_half_a_point_is_a_request_error(app, kw):
    with pytest.raises(S.ServiceError) as e:
        S.check_spot("alpha-l3", **kw)
    assert e.value.status == 400


@pytest.mark.parametrize("kw", [{"marker": "QR-XX-999"}, {"zone": "Narnia"}])
def test_unknown_marker_or_room_is_404_not_no_room_here(app, kw):
    with pytest.raises(S.ServiceError) as e:
        S.check_spot("alpha-l3", **kw)
    assert e.value.status == 404


def test_point_off_the_plan_says_so(app):
    r = S.check_spot("alpha-l3", x=9999, y=9999)
    assert r["needs_human_reason"] == "unplaced" and r["confidence"] == 0.0
    assert "outside every room" in r["result"]["message"]


def test_every_spot_answer_has_a_message_with_the_verdict(app):
    S.seed_demo_captures("alpha-l3")
    r = S.check_spot("alpha-l3", marker="QR-L3-304")
    assert r["result"]["verdict"] == "stop"
    assert r["result"]["message"].startswith("stop: ") and "Most serious" in r["result"]["message"]
