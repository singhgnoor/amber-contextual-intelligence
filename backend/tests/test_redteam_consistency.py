"""Red-team consistency fixes: tools must never contradict each other, and approval settles only what it decides.

1. Approving the DB-3C move (its drawing revision) closed every flag on the decision, including the clash with A-315
   in Spine Corridor 303 and the stale location on A-312, though neither schedule task changed. check_spot and
   room_brief then said "ok" while change_impact still said "conflicts".
2. After a unit move, check_spot didn't follow the unit (room_brief and check_inventory did).
3. A unit with nothing received could be "moved".
4. A move dated in the future was accepted, and then blocked every real move as "dated before the newest record".
"""

from __future__ import annotations

import pytest

from amber_site import services as S
from amber_site.db import one, rows
from amber_site.inventory import where_is


def _approve_db3c_move(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    dec = one(app.conn, "SELECT * FROM decisions WHERE element_ref = 'DB-3C' AND change_kind = 'move'")
    act = one(app.conn, "SELECT * FROM actions WHERE decision_id = ? AND type = 'drawing_revision'", (dec["id"],))
    S.decide_action(act["id"], "approve", "SITE_MANAGER")
    return dec


def _open(app, did, code):
    return rows(app.conn, "SELECT * FROM flags WHERE subject_id = ? AND code = ? AND status = 'open'", (did, code))


# ------------------------------------------------------------------ 1. approving a move keeps record facts open

def test_approving_the_move_keeps_the_schedule_clash_and_stale_task_open(app):
    dec = _approve_db3c_move(app)
    assert one(app.conn, "SELECT status FROM decisions WHERE id = ?", (dec["id"],))["status"] == "approved"
    clash, stale = _open(app, dec["id"], "MOVE_TARGET_CONFLICT"), _open(app, dec["id"], "SCHEDULE_ZONE_STALE")
    assert len(clash) == 1 and "A-315" in clash[0]["message"]
    assert len(stale) == 1 and "A-312" in stale[0]["message"] and "approved move" in stale[0]["message"]
    # the decision's own uncertainty is settled: nothing else on it stays open
    assert {f["code"] for f in rows(app.conn, "SELECT code FROM flags WHERE subject_id = ? AND status = 'open'", (dec["id"],))} \
        == {"MOVE_TARGET_CONFLICT", "SCHEDULE_ZONE_STALE"}


def test_after_approval_the_map_and_the_spot_tools_agree(app):
    dec = _approve_db3c_move(app)
    why = S.ask_why("alpha-l3", element="DB-3C")["result"]["explanation"]
    assert "Spine Corridor 303" in why and dec["id"] in why  # the move is shown
    spot = S.check_spot("alpha-l3", zone="303")["result"]
    brief = S.room_brief("alpha-l3", zone="303")["result"]
    impact = S.change_impact("alpha-l3", "DB-3C", "spine corridor")
    assert impact["result"]["verdict"] == "conflicts"
    assert spot["verdict"] == brief["verdict"] == "check"
    assert not spot["message"].startswith("ok")
    spot_ids = {f["id"] for f in spot["mismatches"] + spot["other_open_flags"]}
    assert spot_ids == {f["id"] for f in brief["open_flags"]}
    assert "MOVE_TARGET_CONFLICT" in {f["code"] for f in brief["open_flags"]}
    on_el = S.check_spot("alpha-l3", element="DB-3C")["result"]
    assert on_el["zone"]["code"] == "303" and on_el["verdict"] == "check"


def test_rejecting_the_move_still_closes_its_flags(app):
    S.seed_demo_captures("alpha-l3", include_photos=False)
    dec = one(app.conn, "SELECT * FROM decisions WHERE element_ref = 'DB-3C' AND change_kind = 'move'")
    act = one(app.conn, "SELECT * FROM actions WHERE decision_id = ? AND type = 'drawing_revision'", (dec["id"],))
    S.decide_action(act["id"], "reject", "SITE_MANAGER")
    assert not rows(app.conn, "SELECT id FROM flags WHERE subject_id = ? AND status = 'open'", (dec["id"],))


# ------------------------------------------------------------------ 2. check_spot follows the unit

def test_check_spot_follows_a_recorded_unit_move(app):
    S.record_unit_move("alpha-l3", element="GEN-1", zone="307", moved_by_role="SITE_ENGINEER")
    brief = S.room_brief("alpha-l3", zone="307")["result"]
    assert "GEN-1" in [w["tag"] for w in brief["stored_here"]]
    spot = S.check_spot("alpha-l3", zone="307")["result"]
    assert "GEN-1" in [w["tag"] for w in spot["stored_here"]] and "GEN-1" in spot["message"]
    for r in (S.check_spot("alpha-l3", element="GEN-1")["result"], S.check_spot("alpha-l3", zone="311")["result"]):
        assert "recorded here" not in r["message"]
    el = S.check_spot("alpha-l3", element="GEN-1")["result"]
    assert el["unit_where"]["zone"] == "Mechanical Plant 307"
    assert "not here yet" in el["message"] and "Mechanical Plant 307" in el["message"]
    assert "GEN-1" in [w["tag"] for w in S.check_spot("alpha-l3", zone="311")["result"]["waiting_elsewhere"]]


# ------------------------------------------------------------------ 3. nothing received, nothing to move

def test_a_unit_with_nothing_received_cannot_be_moved(app):
    assert S.inventory("alpha-l3", tag="SB-2")["result"]["items"][0]["received"] == 0
    with pytest.raises(S.ServiceError) as e:
        S.record_unit_move("alpha-l3", element="SB-2", zone="304", moved_by_role="SITE_ENGINEER")
    assert e.value.status == 409
    assert str(e.value).startswith("Not recorded: SB-2 has nothing received on PO-1042 line 1")
    assert rows(app.conn, "SELECT id FROM unit_moves") == []
    assert "SB2" not in where_is(app.conn, "alpha-l3")


# ------------------------------------------------------------------ 4. no moves from the future

def test_a_move_dated_after_the_project_clock_is_refused_and_real_moves_still_work(app):
    with pytest.raises(S.ServiceError) as e:
        S.record_unit_move("alpha-l3", element="GEN-1", zone="301", moved_by_role="SITE_ENGINEER", moved_at="2031-01-01")
    assert e.value.status == 409
    assert str(e.value).startswith("Not recorded: the move is dated 2031-01-01, after today on the project's calendar (2027-02-03)")
    assert rows(app.conn, "SELECT id FROM unit_moves") == []
    ok = S.record_unit_move("alpha-l3", element="GEN-1", zone="311", moved_by_role="SITE_ENGINEER")
    assert ok["result"]["current"] and ok["result"]["move"]["to"] == "Hoist Landing 311"
