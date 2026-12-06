"""A room named as a landmark is not where a move goes (the room-matching limit found with C17).

Before: the destination phrase was matched to room names as a whole, so '300 mm left of the riser' became a move into
the Riser, 'two metres north, by the gate' a move into the Loading Bay. Now a room named only after a landmark word
(next to, by, near, towards; 'of' after a direction) is a landmark: a nudge inside the element's own room, or, beside
another room, a position a person places on the plan. A place named first still wins."""

from __future__ import annotations

import pytest

from amber_site.resolve import resolve_target_zone
from tests.fakes import decision, ev
from tests.test_handoff import _text


@pytest.mark.parametrize("said,method,room,landmark", [
    ("300 mm left of the riser", "relative", None, "Riser"),
    ("two metres north, by the gate", "relative", None, "Loading Bay"),
    ("one metre towards the riser door", "relative", None, "Riser"),
    ("half a metre left of the hoist", "relative", None, "Hoist Landing"),
    ("one metre north of the CRAH", "relative", None, None),
    ("the spine corridor, on the wall next to the riser door", "alias", "Spine Corridor", None),  # the DB-3C walk
    ("the spine corridor north of the riser", "alias", "Spine Corridor", None),
    ("the loading bay near the gate", "alias", "Loading Bay", None),
    ("the back of the plant room", "alias", "Mechanical Plant", None),    # 'of' without a direction: inside it
    ("into the riser", "alias", "Riser", None),
    ("room 303", "exact", "Spine Corridor", None),
])
def test_landmark_or_destination(app, said, method, room, landmark):
    m = resolve_target_zone(app.conn, "alpha-l3", said)
    assert m.method == method and (m.record or {}).get("name") == room
    assert [z["name"] for z in m.candidates if method == "relative"] == ([landmark] if landmark else [])


def _move(app, text, tag, target, cid, zone):
    d = _text(app, text, zone, cid, decision(
        summary=f"Move {tag}.", element_ref=tag, element_evidence=ev("S1", tag), change_kind="move", attribute="location",
        target_zone_ref=target, target_evidence=ev("S1", target)))["result"]
    return d["decisions"][0], {f["code"]: f for f in d["flags"]}


def test_beside_another_room_goes_to_a_person_not_into_that_room(app):
    dec, flags = _move(app, "Move DB-3C 300 mm left of the riser.", "DB-3C", "300 mm left of the riser", "lm-1", "304")
    assert dec["target_zone_id"] is None and dec["needs_human"]
    assert "a position by Riser 310, not a move into it" in flags["UNPLACED"]["message"]
    assert "MOVE_TARGET_CONFLICT" not in flags


def test_beside_its_own_room_is_a_nudge_inside_it(app):
    dec, flags = _move(app, "Shift CH-1 one metre towards the plant room door.", "CH-1",
                       "one metre towards the plant room door", "lm-2", "307")
    assert dec["target_zone_id"] is None
    assert "MOVE_POSITION_APPROX" in flags and "UNPLACED" not in flags


def test_a_place_named_first_is_still_the_destination(app):
    dec, _ = _move(app, "Move DB-3C to the spine corridor, on the wall next to the riser door.", "DB-3C",
                   "the spine corridor, on the wall next to the riser door", "lm-3", "304")
    assert dec["target_zone_id"] == "alpha-l3:Z303"
