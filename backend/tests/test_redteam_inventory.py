"""Red team: check_inventory matched on the bare digits of a size, ignoring the unit and the kind of item, so a
63 kW / kVA / mm isolator was 'in stock' as the 63 A one, PVC or flexible conduit as the steel EMT-25, a cable ladder as
cable tray, all at 1.0; and a 30 cm / 0.3 m tray was 'not in inventory' though 300 mm tray is in the store."""

import pytest

from amber_site.inventory import check_need, numbers


def test_numbers_carry_units():
    assert numbers("cable tray 30 cm") == numbers("Cable tray 300 mm") == {"300mm", "300"}
    assert numbers("0.3 m") == {"300mm", "300"}
    assert not numbers("63 kW isolator") <= numbers("Isolator 63 A 3-pole lockable")
    assert numbers("63 amp isolator") <= numbers("Isolator 63 A 3-pole lockable")
    assert numbers("isolator 63") <= numbers("Isolator 63 A 3-pole lockable")
    assert numbers("thirty two amp") == {"32a", "32"}


@pytest.mark.parametrize("item", ["63 kW isolator", "63 kVA isolator", "63 mm isolator"])
def test_unit_mismatch_is_not_a_match(app, item):
    from amber_site import services as S
    r = S.inventory("alpha-l3", item=item, qty=1)
    need = r["result"]["need"]
    assert need["status"] == "needs_size" and need["matches"] == []
    assert any("63 A" in o["description"] for o in need["options"])  # offered, not assumed
    assert r["needs_human"] and r["confidence"] <= 0.7 and r["result"]["items"] == []


@pytest.mark.parametrize("item,qty,have", [("PVC conduit 25 mm", 1, "EMT conduit 25 mm"),
                                           ("25 mm flexible conduit", 1, "EMT conduit 25 mm"),
                                           ("300 mm cable ladder", 1, "Cable tray 300 mm")])
def test_other_kind_is_only_similar(app, item, qty, have):
    from amber_site import services as S
    r = S.inventory("alpha-l3", item=item, qty=qty, unit="m")
    need = r["result"]["need"]
    assert need["status"] == "needs_size" and need["matches"] == [] and need.get("from_stock") is None
    assert [o["description"] for o in need["near"]] == [have]
    assert "not assumed to fit" in need["message"]
    assert r["needs_human"] and r["confidence"] <= 0.7


@pytest.mark.parametrize("item", ["cable tray 30 cm wide", "cable tray 0.3 m", "0.3 m cable tray"])
def test_sizes_compared_after_unit_conversion(app, item):
    from amber_site import services as S
    need = S.inventory("alpha-l3", item=item, qty=3, unit="m")["result"]["need"]
    assert need["status"] == "in_stock"
    assert [o["description"] for o in need["matches"]] == ["Cable tray 300 mm"]


def test_existing_answers_kept(conn):
    assert check_need(conn, "alpha-l3", "two 63 amp isolators", 2, None)["status"] == "in_stock"
    n = check_need(conn, "alpha-l3", "one 32 amp isolator", 1, None)
    assert n["status"] == "not_in_inventory" and [o["description"] for o in n["near"]] == ["Isolator 63 A 3-pole lockable"]
    assert check_need(conn, "alpha-l3", "25 mm conduit", 20, "m")["status"] == "insufficient"
    assert check_need(conn, "alpha-l3", "EMT conduit 25 mm", 5, "m")["status"] == "in_stock"
    assert check_need(conn, "alpha-l3", "20 m of 25 mm conduit", 20, "m")["status"] == "insufficient"
    assert check_need(conn, "alpha-l3", "300 mm cable tray", 3, "m")["status"] == "in_stock"
    assert check_need(conn, "alpha-l3", "isolator", 1, None)["status"] == "needs_size"
