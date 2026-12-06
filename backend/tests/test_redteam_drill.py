"""Red team: check_drill said `clear` (0.8, no person) for walls nobody recorded, because a record of ANY wall of a
room made every wall of that room "documented". WR-301 records only the west wall of Data Hall A, and the Service
Corridor (309) has no record, so the 301/309 partition and 301's north wall are `unknown`: scan it."""

import pytest

from amber_site.walls import record_sides


@pytest.mark.parametrize("x,y,z", [(15, 22, 1.0), (2, 22, 0.2), (15, 0, 1.0)])
def test_unrecorded_wall_of_a_partly_recorded_room_is_unknown(app, x, y, z):
    from amber_site import services as S
    r = S.drill_check("alpha-l3", x=x, y=y, z=z)
    assert r["result"]["verdict"] == "unknown"
    assert r["needs_human"] and r["needs_human_reason"] == "no_wall_record" and r["confidence"] <= 0.3
    assert r["result"]["documented"] is False
    assert all(not w["documented"] for w in r["result"]["on_wall_of"])
    assert r["result"]["records"] == []  # WR-301 is not cited for a wall it doesn't cover
    assert not any(s["doc"] == "wall_records.csv" for s in r["sources"])


def test_unknown_message_says_which_wall_the_record_covers(app):
    from amber_site import services as S
    msg = S.drill_check("alpha-l3", x=15, y=22, z=1.0)["result"]["message"]
    assert "WR-301" in msg and "west wall only" in msg


def test_the_recorded_wall_still_answers(app):
    from amber_site import services as S
    # 301's west wall is what WR-301 recorded: the condensate drain at floor level, nothing at 1 m
    assert S.drill_check("alpha-l3", x=0, y=10, z=0.2)["result"]["verdict"] == "stop"
    clear = S.drill_check("alpha-l3", x=0, y=10, z=1.0)
    assert clear["result"]["verdict"] == "clear" and not clear["needs_human"]
    assert any(s["doc"] == "wall_records.csv" for s in clear["sources"])


def test_existing_verdicts_kept(app):
    from amber_site import services as S
    stop = S.drill_check("alpha-l3", x=18, y=33, z=1.15)["result"]
    assert stop["verdict"] == "stop" and stop["nearby"][0]["clearance_mm"] == 37
    assert S.drill_check("alpha-l3", x=18, y=33)["result"]["verdict"] == "check"  # no height
    assert S.drill_check("alpha-l3", x=18, y=33, z=2.5)["result"]["verdict"] == "clear"
    assert S.drill_check("alpha-l3", x=46, y=30, z=1.0)["result"]["verdict"] == "unknown"  # no record for 306/307
    # a partition counts as recorded when the room on either side recorded it: 301 east = 303 west (WR-303, all walls)
    assert S.drill_check("alpha-l3", x=30, y=10, z=1.0)["result"]["verdict"] == "clear"
    # WR-305 says where services are ("only the south wall carries services"), not that only one wall was recorded
    assert S.drill_check("alpha-l3", x=25, y=26, z=1.0)["result"]["verdict"] == "clear"


def test_record_scope_read_from_the_note():
    assert record_sides("West wall of Data Hall A recorded before the CRAH units were set (task A-340).") == {"west"}
    assert record_sides("North and east walls recorded before boarding.") == {"north", "east"}
    assert record_sides("UPS Room walls recorded before boarding. Only the south wall carries services.") is None
    assert record_sides("All four walls of the Electrical Room photographed and measured") is None
    assert record_sides(None) is None


def test_a_site_record_limited_to_one_wall(app):
    from amber_site import services as S
    svc = [{"kind": "electrical_conduit", "path": [[36, 40, 0.5], [44, 40, 0.5]], "diameter_mm": 25}]
    S.record_wall_contents("alpha-l3", zone="306", services=svc, recorded_by_role="ELECTRICAL_FOREMAN",
                           note="South wall recorded before boarding.", client_record_id="rt-drill-1")
    assert S.drill_check("alpha-l3", x=40, y=40, z=0.5)["result"]["verdict"] == "stop"
    assert S.drill_check("alpha-l3", x=40, y=40, z=1.5)["result"]["verdict"] == "clear"
    assert S.drill_check("alpha-l3", x=34, y=33, z=1.0)["result"]["verdict"] == "unknown"  # west wall: not recorded
