"""Late deliveries reach Amber (panel review G1) and the map and the backend raise the same record flags (B12).

Before: SB-2's board was promised 23 days after the task that needs it. check_inventory knew (`late_for_need: true`),
the Ideal map showed a critical LATE_DELIVERY, but list_open_flags, room_brief, check_spot and the outbox said nothing,
and the RFI "Is the SB-2 delivery late?" was sent to a person even with a model available."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from amber_site import services as S
from amber_site.db import dumps, one, rows, tx
from amber_site.record_checks import lateness, sync_record_flags

REPO = Path(__file__).resolve().parents[2]


def open_flags(app, code: str) -> dict[str, dict]:
    return {f["element_id"].split(":")[1]: f for f in rows(app.conn, "SELECT * FROM flags WHERE code = ? AND status = 'open'", (code,))}


def set_clock(app, day: str) -> None:
    meta = one(app.conn, "SELECT meta FROM projects WHERE id = 'alpha-l3'")["meta"]  # rows decode JSON columns
    with app.lock, tx(app.conn):
        app.conn.execute("UPDATE projects SET meta = ? WHERE id = 'alpha-l3'", (dumps({**meta, "demo_today": day}),))
        sync_record_flags(app.conn, "alpha-l3")


@pytest.mark.parametrize("promised,need,outstanding,today,expect", [
    ("2027-02-24", "2027-02-01", 1, "2027-01-10", ("critical", 23, 0)),   # SB-2: 23 days late for its task
    ("2027-02-15", "2027-02-01", 1, "2027-01-10", ("warning", 14, 0)),    # 14 days is still a warning (the map's rule)
    ("2027-02-16", "2027-02-01", 1, "2027-01-10", ("critical", 15, 0)),
    ("2027-02-01", "2027-02-15", 1, "2027-02-03", ("warning", 0, 2)),     # overdue, the work hasn't started yet
    ("2027-02-01", "2027-02-15", 1, "2027-02-16", ("critical", 0, 15)),   # overdue and the work has started
    ("2027-02-01", None, 1, "2027-02-03", ("warning", 0, 2)),             # overdue, no task names it
])
def test_one_lateness_rule(promised, need, outstanding, today, expect):
    late = lateness(promised, need, outstanding, today)
    assert (late["severity"], late["days_late_for_need"], late["days_overdue"]) == expect


@pytest.mark.parametrize("args", [("2027-02-24", "2027-02-01", 0, "2027-01-10"),   # all received
                                  (None, "2027-02-01", 1, "2027-01-10"),           # no promised date: nothing to compare
                                  ("2027-01-20", "2027-02-01", 1, "2027-01-10")])  # on time
def test_not_late(args):
    assert lateness(*args) is None


def test_sb2_late_delivery_reaches_amber_with_sources(app):
    late = open_flags(app, "LATE_DELIVERY")
    assert set(late) == {"SB-2", "UPS-1", "UPS-2", "PDU-A1", "PDU-A2", "PDU-B1"}  # no delivery notes read yet
    sb2 = late["SB-2"]
    assert sb2["severity"] == "critical" and sb2["subject_zone_id"] == "alpha-l3:Z304"
    assert "promised 2027-02-24, 23 day(s) after A-310" in sb2["message"]
    assert {c["ref_id"] for c in sb2["citations"]} >= {"alpha-l3:PO-1042/1", "alpha-l3:A-310"}
    listed = S.list_open_flags("alpha-l3")["result"]["flags"]
    assert any(f["code"] == "LATE_DELIVERY" and f["element_id"] == "alpha-l3:SB-2" for f in listed)
    r = one(app.conn, "SELECT * FROM raises WHERE source_id = ?", (sb2["id"],))
    assert r["to_role"] == "PROCUREMENT_LEAD" and r["status"] == "queued" and "PLANNER" in r["cc_roles"]


def test_overdue_never_makes_up_an_arrival_date(app):
    ups = open_flags(app, "LATE_DELIVERY")["UPS-1"]
    assert ups["severity"] == "warning" and "2 day(s) overdue" in ups["message"]
    assert "No new delivery date is on record." in ups["message"]
    assert "firm delivery date" in ups["suggested_action"]


def test_check_inventory_and_the_flag_use_the_same_rule(app):
    sb2 = S.inventory("alpha-l3", tag="SB-2")
    line = sb2["result"]["items"][0]["lines"][0]
    assert line["late_for_need"] and line["late"]["days_late_for_need"] == 23 and sb2["needs_human_reason"] == "late_for_need"
    ups = S.inventory("alpha-l3", tag="UPS-1")
    assert ups["result"]["items"][0]["status"] == "overdue" and ups["needs_human_reason"] == "overdue"


def test_a_delivery_resolves_the_flag_and_its_raise_and_losing_it_reopens(app):
    fid = open_flags(app, "LATE_DELIVERY")["UPS-1"]["id"]
    with app.lock, tx(app.conn):
        app.conn.execute("INSERT INTO delivery_lines(id, project_id, note_no, po_number, line_no, qty_received, unit, received_at, "
                         "citation) VALUES ('t1', 'alpha-l3', 'DN-T1', 'PO-1050', 1, 1, 'ea', '2027-02-03', '{}')")
        sync_record_flags(app.conn, "alpha-l3")
    assert one(app.conn, "SELECT status FROM flags WHERE id = ?", (fid,))["status"] == "resolved"
    assert one(app.conn, "SELECT status FROM raises WHERE source_id = ?", (fid,))["status"] == "closed"
    with app.lock, tx(app.conn):
        app.conn.execute("DELETE FROM delivery_lines WHERE id = 't1'")
        sync_record_flags(app.conn, "alpha-l3")
    assert one(app.conn, "SELECT status FROM flags WHERE id = ?", (fid,))["status"] == "open"


def _deliver_and_lose(app, n: int) -> None:
    for i in range(n):
        with app.lock, tx(app.conn):
            app.conn.execute("INSERT INTO delivery_lines(id, project_id, note_no, po_number, line_no, qty_received, unit, "
                             "received_at, citation) VALUES ('t1', 'alpha-l3', 'DN-T1', 'PO-1050', 1, 1, 'ea', '2027-02-03', '{}')")
            sync_record_flags(app.conn, "alpha-l3")
        with app.lock, tx(app.conn):
            app.conn.execute("DELETE FROM delivery_lines WHERE id = 't1'")
            sync_record_flags(app.conn, "alpha-l3")


def test_a_reopened_flag_is_raised_again_and_says_it_came_back(app):
    """Before: raises.create skipped a flag that already had a raise, so a flag that resolved and came back stayed open
    on the dashboard with no raise: Amber never heard about it again."""
    fid = open_flags(app, "LATE_DELIVERY")["UPS-1"]["id"]
    first = one(app.conn, "SELECT * FROM raises WHERE source_id = ?", (fid,))
    _deliver_and_lose(app, 1)
    raised = rows(app.conn, "SELECT * FROM raises WHERE source_id = ? ORDER BY id", (fid,))
    assert [r["status"] for r in raised] == ["closed", "queued"] and raised[0]["id"] == first["id"]
    again = raised[1]
    assert again["to_role"] == "PROCUREMENT_LEAD" and again["payload"]["reopened"] == {"count": 1, "earlier_raise": first["id"]}
    assert again["body"].startswith(f"Open again: {fid} was resolved and has come back (raised before as {first['id']}, "
                                    "closed 20")
    assert "source_resolved)." in again["body"].splitlines()[0]
    _deliver_and_lose(app, 1)  # a second time is a third episode, raised once more
    assert [r["status"] for r in rows(app.conn, "SELECT status FROM raises WHERE source_id = ? ORDER BY id", (fid,))] == \
        ["closed", "closed", "queued"]
    assert one(app.conn, "SELECT reopen_count FROM flags WHERE id = ?", (fid,))["reopen_count"] == 2


def test_a_reopened_flag_never_gets_two_open_raises(app):
    """If the flag comes back while its raise is still open (nothing closed it in between), no second raise is made."""
    from amber_site import raises as R
    fid = open_flags(app, "LATE_DELIVERY")["UPS-1"]["id"]
    with app.lock, tx(app.conn):
        app.conn.execute("UPDATE flags SET reopen_count = 1 WHERE id = ?", (fid,))
        assert R.create(app.conn, "alpha-l3", "flag", fid) is None
    assert len(rows(app.conn, "SELECT id FROM raises WHERE source_id = ?", (fid,))) == 1


def test_a_steady_flag_is_raised_once(app):
    fid = open_flags(app, "LATE_DELIVERY")["UPS-1"]["id"]
    for _ in range(3):
        with app.lock, tx(app.conn):
            sync_record_flags(app.conn, "alpha-l3")
    assert len(rows(app.conn, "SELECT id FROM raises WHERE source_id = ?", (fid,))) == 1


def test_overdue_turns_critical_once_the_work_starts(app):
    set_clock(app, "2027-02-16")  # A-320 Set UPS modules started on Feb 15
    assert open_flags(app, "LATE_DELIVERY")["UPS-1"]["severity"] == "critical"


def test_a_late_delivery_makes_a_room_check_never_stop(app):
    set_clock(app, "2027-02-16")  # UPS-1/2 overdue after their work started: critical, in an otherwise quiet room
    brief = S.room_brief("alpha-l3", zone="305")["result"]
    assert brief["verdict"] == "check"
    assert "No open site issues." in brief["summary"]
    assert any(line.startswith("Delivery: UPS-1") for line in brief["summary"])
    assert S.check_spot("alpha-l3", zone="305")["result"]["verdict"] == "check"


def test_schedule_and_drawing_disagree_on_pdu_b1_only(app):
    assert set(open_flags(app, "SCHEDULE_ZONE_MISMATCH")) == {"PDU-B1"}
    f = open_flags(app, "SCHEDULE_ZONE_MISMATCH")["PDU-B1"]
    assert "A-350" in f["message"] and "Data Hall A 301" in f["message"] and "Data Hall B 302" in f["message"]


def test_every_flag_the_map_raises_reaches_amber(app, tmp_path):
    """B12: the Ideal map compiler and the backend apply the same rules, so nothing shows on the map that Amber can't
    see over MCP. (The backend also knows deliveries, which the map doesn't, so it may raise more.)"""
    sys.path.insert(0, str(REPO / "src"))
    try:
        from sitemap.store import open_project
        # a fresh runtime dir: never read or write the map state of a local `sitemap` run
        ideal = open_project("alpha-l3", projects_dir=REPO / "projects", runtime_dir=tmp_path).ideal()
    finally:
        sys.path.remove(str(REPO / "src"))
    backend = {(f["code"], f["element_id"].split(":")[1]): f["severity"]
               for f in rows(app.conn, "SELECT * FROM flags WHERE status = 'open' AND element_id IS NOT NULL")}
    on_map = {(f.code, f.subject): f.severity for f in ideal.flags}
    assert on_map, "the map should raise SB-2's late delivery and PDU-B1's schedule mismatch"
    assert on_map.items() <= backend.items()


# ------------------------------------------------------------------ RFIs answered from the order records

def ask(question: str, **kw):
    return S.raise_rfi("alpha-l3", question=question, raised_by_role="SITE_MANAGER", **kw)["result"]["rfi"]


def test_is_sb2_late_is_answered_from_the_order_line(app):
    r = ask("Is the SB-2 delivery late?")
    assert r["status"] == "answered" and r["amber_answer_by"] == "code"
    assert "promised 2027-02-24, 23 day(s) after A-310" in r["amber_answer"]
    assert {"alpha-l3:PO-1042/1", "alpha-l3:A-310"} <= {s["ref_id"] for s in r["amber_sources"]}


def test_when_do_the_ups_modules_arrive_says_overdue_without_a_date(app):
    r = ask("When do the UPS modules arrive?")
    assert r["status"] == "answered" and r["amber_answer_by"] == "code"
    assert "UPS-1" in r["amber_answer"] and "UPS-2" in r["amber_answer"] and "No new delivery date" in r["amber_answer"]


def test_received_counts_come_from_the_delivery_notes(app):
    with app.lock, tx(app.conn):  # what reading DN-7734 records: 2 of the 3 PDUs, on lines 1 and 2
        for line in (1, 2):
            app.conn.execute("INSERT INTO delivery_lines(id, project_id, note_no, po_number, line_no, qty_received, unit, "
                             "received_at, citation) VALUES (?, 'alpha-l3', 'DN-7734', 'PO-1080', ?, 1, 'ea', '2027-01-27', ?)",
                             (f"dn-{line}", line, dumps({"source_type": "photo", "ref_id": f"DN-7734/{line}"})))
        sync_record_flags(app.conn, "alpha-l3")
    r = ask("How many PDUs have we received on PO-1080?")
    assert r["status"] == "answered"
    assert "PDU-A1 (PO-1080 line 1" in r["amber_answer"] and "all 1 ea received (DN-7734" in r["amber_answer"]
    assert "PDU-B1" in r["amber_answer"] and "overdue" in r["amber_answer"]


@pytest.mark.parametrize("q", ["Why is the SB-2 delivery late?", "Who agreed the delivery date for SB-2?"])
def test_why_and_who_still_go_to_a_person(app, q):
    assert ask(q)["amber_answer_by"] != "code"
