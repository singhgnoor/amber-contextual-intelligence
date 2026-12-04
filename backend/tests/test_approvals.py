"""Only a person approves, and never a decision another decision has reversed (panel review B2). Before this, an
'AMBER_AGENT' could approve the 35 kA deviation the consultant had already reversed: the critical spec flag closed and
the Ideal map moved to the spec-breaking board."""

from __future__ import annotations

import pytest

from amber_site import services as S
from amber_site.db import one


def _demo(app):
    S.seed_demo_captures("alpha-l3")
    dev = one(app.conn, "SELECT * FROM actions WHERE type = 'deviation_request'")
    fix = one(app.conn, "SELECT * FROM actions WHERE type = 'resolve_contradiction'")
    return dev, fix


@pytest.mark.parametrize("role", ["AMBER", "AMBER_AGENT", "PROCUREMENT_AGENT", "MCP_CLIENT", "SYSTEM", "SITE_BOT", "AI"])
def test_agents_cannot_approve_reject_or_answer(app, role):
    dev, _ = _demo(app)
    for decision in ("approve", "reject"):
        with pytest.raises(S.ServiceError) as e:
            S.decide_action(dev["id"], decision, role)
        assert e.value.status == 403 and "Only a person" in str(e.value)
    assert one(app.conn, "SELECT status FROM actions WHERE id = ?", (dev["id"],))["status"] == "draft"


def test_reversed_decision_cannot_be_approved_until_a_person_settles_it(app):
    dev, fix = _demo(app)
    flag_open = "SELECT COUNT(*) AS n FROM flags WHERE code = 'DECISION_CONFLICTS_SPEC' AND status = 'open'"
    before = one(app.conn, flag_open)["n"]
    with pytest.raises(S.ServiceError) as e:
        S.decide_action(dev["id"], "approve", "ENGINEER_OF_RECORD")
    assert e.value.status == 409 and fix["id"] in str(e.value) and fix["decision_id"] in str(e.value)
    assert one(app.conn, "SELECT status FROM actions WHERE id = ?", (dev["id"],))["status"] == "draft"
    assert one(app.conn, "SELECT status FROM decisions WHERE id = ?", (dev["decision_id"],))["status"] != "approved"
    assert one(app.conn, flag_open)["n"] == before  # the critical flag stays open


def test_rejecting_a_contested_deviation_is_still_allowed(app):
    dev, _ = _demo(app)
    assert S.decide_action(dev["id"], "reject", "ENGINEER_OF_RECORD")["result"]["action"]["status"] == "rejected"


def test_superseded_decision_cannot_come_back(app):
    dev, fix = _demo(app)
    S.decide_action(fix["id"], "approve", "CONSULTANT_ELEC")  # the consultant's 50 kA stands
    with pytest.raises(S.ServiceError) as e:  # the old deviation was closed with it; it can't be reopened
        S.decide_action(dev["id"], "approve", "ENGINEER_OF_RECORD")
    assert e.value.status == 409

