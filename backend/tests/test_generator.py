"""The organisers' own example works end to end (panel review G3): "a photo of a delivered generator matched to its
order line, its laydown area and the work that needs it".

Before: the sample site had no generator and items.yaml had no `generator` type, so check_inventory(item="generator")
was "isn't an item type we know" and the example could not be shown at all."""

from __future__ import annotations

import pytest

from amber_site import services as S
from amber_site.checks import storage_note
from amber_site.db import rows
from amber_site.inventory import identify_item, where_is
from amber_site.resolve import get_element


@pytest.mark.parametrize("said", ["generator", "the genset", "DG set", "standby generator", "diesel generators"])
def test_site_words_for_a_generator(said):
    assert identify_item(said)[0] == "generator"


@pytest.mark.parametrize("said", ["generator cable", "cable to the generator", "socket outlet cable"])
def test_two_item_types_named_apart_are_asked_about(said):
    """Before, the longest word won, so 'generator cable' would have been a generator (and 'socket outlet cable' a
    socket). Now the item is unclear and a person says which; nothing is matched or ordered on a guess."""
    assert identify_item(said) is None


@pytest.mark.parametrize("said,expect", [("cable tray", "cable_tray"), ("cable gland", "cable_gland"),
                                         ("hydrogen exhaust fan", "exhaust_fan"), ("Standby diesel generator 2500 kVA", "generator")])
def test_a_longer_name_still_covers_the_words_inside_it(said, expect):
    assert identify_item(said)[0] == expect


def test_check_inventory_finds_the_generator_order_line(app):
    r = S.inventory("alpha-l3", item="genset")
    item = r["result"]["items"][0]
    assert item["item_type"] == "generator" and item["tags"] == ["GEN-1"] and item["status"] == "received"
    line = item["lines"][0]
    assert line["po_number"] == "PO-1090" and line["received_into"][0]["note"] == "DN-7741"
    assert line["where"]["zone"] == "Loading Bay 308" and line["where"]["move_to"]["task"] == "A-370"


def test_a_smaller_generator_is_never_matched_to_this_one(app):
    need = S.inventory("alpha-l3", item="500 kVA generator", qty=1)["result"]["need"]
    assert need["status"] == "not_in_inventory"  # the 2500 kVA unit is not offered for a 500 kVA ask


def test_where_is_the_generator(app):
    gen = where_is(app.conn, "alpha-l3")["GEN1"]
    assert (gen["state"], gen["zone"], gen["planned_zone"]) == ("received", "Loading Bay 308", "Hoist Landing 311")
    assert gen["move_to"] == {"zone": "Hoist Landing 311", "task": "A-370", "task_name": gen["move_to"]["task_name"],
                              "by": "2027-02-15", "overdue": False}


def test_seen_in_storage_names_the_order_line_and_the_work(app):
    note = storage_note(app.conn, [get_element(app.conn, "alpha-l3:GEN-1")])
    assert note.startswith("GEN-1 is PO-1090 line 1; it goes to Hoist Landing 311, where A-370 ")
    assert note.endswith("starts 2027-02-15.")


def test_has_the_generator_arrived_is_answered_from_the_records(app):
    r = S.raise_rfi("alpha-l3", question="Has the generator arrived?", raised_by_role="SITE_MANAGER")["result"]["rfi"]
    assert r["status"] == "answered" and r["amber_answer_by"] == "code"
    for part in ("PO-1090 line 1", "DN-7741", "Loading Bay 308", "A-370"):
        assert part in r["amber_answer"]


def test_the_generator_adds_no_flag(app):
    """Delivered before it was promised and before A-370 needs it, planned in the room A-370 names: nothing to raise."""
    assert not rows(app.conn, "SELECT * FROM flags WHERE status = 'open' AND element_id = 'alpha-l3:GEN-1'")


def test_the_answer_says_two_kinds_were_named(app):
    r = S.inventory("alpha-l3", item="generator cable")
    assert r["needs_human_reason"] == "needs_info" and r["result"]["items"] == []
    assert "names more than one kind of item (generator, cable)" in r["result"]["message"]
