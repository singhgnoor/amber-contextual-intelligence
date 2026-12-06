"""Raising things to Amber, the inventory ledger, install requests and change impact (guide/integration-plan.md),
plus the two gaps they depend on: the SB-2 reversal link (gap 1) and stale PROCESSING_FAILED flags (gap 2)."""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json

import pytest

from amber_site import services as S
from amber_site.db import one, rows
from amber_site.llm import LLMUnavailable


def _seed(app):
    return S.seed_demo_captures("alpha-l3", include_photos=False)


def _text(app, text, zone, cid):
    return S.ingest_capture(project_id="alpha-l3", kind="text", text=text, zone_code=zone, client_capture_id=cid)


def _raise_for(app, source_id):
    return one(app.conn, "SELECT * FROM raises WHERE source_id = ?", (source_id,))


# ------------------------------------------------------------------ gap 1: a reversal saved as a requirement

def test_reversal_saved_as_requirement_still_contradicts(app):
    def as_requirement(data, variant):
        for d in data["decisions"]:
            if d.get("reverses_previous"):
                d["change_kind"] = "requirement"
        return data
    app.llm.tamper = as_requirement
    _seed(app)
    rev = one(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND change_kind = 'requirement'")
    sub = one(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND change_kind = 'substitute'")
    assert rev and sub
    flag = one(app.conn, "SELECT * FROM flags WHERE code = 'CONTRADICTORY_DECISIONS' AND subject_id = ?", (rev["id"],))
    assert flag is not None and sub["id"] in flag["message"]
    act = one(app.conn, "SELECT * FROM actions WHERE type = 'resolve_contradiction' AND decision_id = ?", (rev["id"],))
    assert act["payload"]["older"] == sub["id"]
    S.decide_action(act["id"], "approve", "CONSULTANT_ELEC")
    assert one(app.conn, "SELECT status FROM decisions WHERE id = ?", (sub["id"],))["status"] == "superseded"


def test_different_attribute_is_not_a_contradiction(app):
    def other_attr(data, variant):
        for d in data["decisions"]:
            if d.get("reverses_previous"):
                d.update(change_kind="requirement", attribute="voltage_V", to_value=None, value_evidence=None)
        return data
    app.llm.tamper = other_attr
    _seed(app)
    rev = one(app.conn, "SELECT id FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND change_kind = 'requirement'")
    assert not rows(app.conn, "SELECT 1 FROM flags WHERE code = 'CONTRADICTORY_DECISIONS' AND subject_id = ?", (rev["id"],))


# ------------------------------------------------------------------ gap 2: a later success closes the failure flag

def test_not_read_flag_closes_after_a_successful_retry(app):
    real = app.llm.structured

    def broken(*a, **k):
        raise LLMUnavailable("model down")
    app.llm.structured = broken
    r1 = _text(app, "Fit two 63 amp isolators by the chiller control panel, agreed.", "307", "retry-1")
    cap = r1["result"]["capture"]
    assert cap["status"] == "not_read" and r1["needs_human_reason"] == "not_read"
    assert "model down" not in cap["error"] and "Nothing was guessed" in cap["error"]  # plain words, not the exception
    f = one(app.conn, "SELECT * FROM flags WHERE code = 'NOT_READ'")
    assert f["status"] == "open" and f["severity"] == "info" and "LLMUnavailable" not in f["message"]
    brief = S.room_brief("alpha-l3", zone="307")["result"]["summary"]
    assert not any("Most serious: Stored" in line for line in brief)
    assert any("not read yet" in line for line in brief)
    step = one(app.conn, "SELECT * FROM run_steps WHERE node = 'extract_decisions' AND status = 'error'")
    assert "LLMUnavailable" in step["error"]  # the real cause is logged, not an UnboundLocalError
    app.llm.structured = real
    r2 = _text(app, "Fit two 63 amp isolators by the chiller control panel, agreed.", "307", "retry-1")
    assert r2["result"]["capture"]["status"] == "processed"
    assert one(app.conn, "SELECT status FROM flags WHERE id = ?", (f["id"],))["status"] == "resolved"


def test_a_real_error_is_a_short_warning_with_the_run_and_the_detail_in_the_log(app):
    def crash(*a, **k):
        raise ValueError("bad shape in node output")
    app.llm.structured = crash
    r = _text(app, "Fit two 63 amp isolators by the chiller control panel, agreed.", "307", "crash-1")
    cap = r["result"]["capture"]
    assert cap["status"] == "failed" and r["needs_human_reason"] == "processing_failed"
    f = one(app.conn, "SELECT * FROM flags WHERE code = 'PROCESSING_FAILED'")
    assert f["severity"] == "warning" and cap["run_id"] in f["message"] and "bad shape" not in f["message"]
    assert "bad shape" in one(app.conn, "SELECT error FROM runs WHERE id = ?", (cap["run_id"],))["error"]


# ------------------------------------------------------------------ move into a spot where something is planned

def test_move_into_corridor_flags_planned_riser_work_and_raises_heads_up(app):
    _seed(app)
    move = one(app.conn, "SELECT * FROM decisions WHERE element_ref = 'DB-3C'")
    assert move["status"] == "needs_review" and move["needs_human"] and move["needs_human_reason"] == "target_conflict"
    f = one(app.conn, "SELECT * FROM flags WHERE code = 'MOVE_TARGET_CONFLICT'")
    assert "A-315" in f["message"] and "A-312" in f["message"] and f["subject_zone_id"] == "alpha-l3:Z303"
    kinds = {c["source_type"] for c in f["citations"]}
    assert {"schedule_task", "span", "spec"} <= kinds  # both sides of the clash + the coordination clause
    r = _raise_for(app, f["id"])
    assert r["status"] == "queued" and r["kind"] == "heads_up" and r["to_role"] == "MEP_COORDINATOR"
    assert set(r["cc_roles"]) == {"SITE_ENGINEER", "PLANNER"} and r["to_address"] == "mep@alpha-l3.example.com"
    assert "doesn't commit anyone" in r["body"] and r["citations"]
    dr = one(app.conn, "SELECT id FROM actions WHERE decision_id = ? AND type = 'drawing_revision'", (move["id"],))
    assert _raise_for(app, dr["id"])["status"] == "held"


def test_change_impact_is_a_dry_run(app):
    before = one(app.conn, "SELECT COUNT(*) AS n FROM decisions")["n"]
    r = S.change_impact("alpha-l3", "DB-3C", "spine corridor")
    assert r["result"]["verdict"] == "conflicts" and r["needs_human"]
    assert any(c["ref"] == "A-315" for c in r["result"]["conflicts"])
    assert r["result"]["schedule_tasks_to_update"][0]["task"] == "A-312" and r["result"]["saved"] is False
    assert one(app.conn, "SELECT COUNT(*) AS n FROM decisions")["n"] == before
    clear = S.change_impact("alpha-l3", "ATS-1", "305")
    assert clear["result"]["verdict"] == "clear" and not clear["needs_human"]


# ------------------------------------------------------------------ inventory on a quantity change

def test_conduit_increase_is_short_on_stock_and_reaches_procurement_after_approval(app):
    _seed(app)
    f = one(app.conn, "SELECT * FROM flags WHERE code = 'INSUFFICIENT_STOCK'")
    assert "site store 8 m free" in f["message"] and "At least 12 m has to be ordered" in f["message"]
    oc = one(app.conn, "SELECT * FROM actions WHERE type = 'order_change'")
    assert oc["payload"]["inventory"]["short"] == 12
    r = _raise_for(app, oc["id"])
    assert r["status"] == "held" and r["to_role"] == "PROCUREMENT_LEAD" and r["needs_human_reason"] == "approval_required"
    with pytest.raises(S.ServiceError) as e:
        S.acknowledge_raise(r["id"], "amber-mail-agent")
    assert e.value.status == 409
    out = S.decide_action(oc["id"], "approve", "SITE_MANAGER")
    assert any(x["id"] == r["id"] and x["status"] == "queued" for x in out["result"]["raises_changed"])
    q = S.list_raises("alpha-l3", "queued", "PROCUREMENT_LEAD")["result"]["raises"]
    mine = next(x for x in q if x["id"] == r["id"])
    assert "120 → 140 m" in mine["subject"] and "Approved in the Amber portal by site manager" in mine["body"]
    assert mine["payload"]["details"]["po_number"] == "PO-1085" and mine["events"][-1]["event"] == "queued"
    a1 = S.acknowledge_raise(r["id"], "amber-mail-agent", "MAIL-77")
    a2 = S.acknowledge_raise(r["id"], "amber-mail-agent")
    assert a1["result"]["raise"]["status"] == "picked_up" and a2["result"]["already_acknowledged"]
    done = S.close_raise(r["id"], "delivered", "amber-mail-agent", "sent to procurement")
    assert done["result"]["raise"]["closed_reason"] == "done_by_amber"
    conduit = S.inventory("alpha-l3", tag=None, po="PO-1085", item="25 mm conduit")["result"]["items"][0]
    assert conduit["ordered"] == 140 and conduit["ordered_original"] == 120 and conduit["free_stock"] == 8


def test_failed_delivery_goes_back_to_the_queue(app):
    _seed(app)
    f = one(app.conn, "SELECT id FROM flags WHERE code = 'MOVE_TARGET_CONFLICT'")
    rid = _raise_for(app, f["id"])["id"]
    S.acknowledge_raise(rid, "amber-mail-agent")
    r = S.close_raise(rid, "failed", "amber-mail-agent", "mailbox full")["result"]["raise"]
    assert r["status"] == "queued" and r["picked_up_by"] is None


# ------------------------------------------------------------------ "we have to install X here"

def test_install_not_in_inventory_drafts_procurement_and_tray_comes_from_stock(app):
    _seed(app)
    iso = one(app.conn, "SELECT * FROM decisions WHERE change_kind = 'install'")
    assert iso["element_id"] is None and iso["subject_zone_id"] == "alpha-l3:Z306" and iso["status"] == "recorded"
    nf = one(app.conn, "SELECT * FROM flags WHERE code = 'NOT_IN_INVENTORY'")
    assert "Isolator 63 A" in nf["message"] and "not assumed" in nf["message"]
    pr = one(app.conn, "SELECT * FROM actions WHERE type = 'procurement_request'")
    p = pr["payload"]
    assert p["qty"] == 1 and p["short"] == 1 and p["unit"] == "ea" and p["item"].lower() == "32 amp isolator"
    assert p["needed_by"]["task"] == "A-321" and p["where"] == "Battery Room 306"
    held = _raise_for(app, pr["id"])
    assert held["status"] == "held" and held["to_role"] == "PROCUREMENT_LEAD" and held["cc_roles"] == ["SITE_MANAGER"]
    heads = _raise_for(app, nf["id"])
    assert heads["status"] == "queued" and heads["kind"] == "heads_up"
    # cable tray: the site store holds 6 m, so 3 m is issued from stock and the order is left alone
    assert one(app.conn, "SELECT 1 FROM flags WHERE code = 'STOCK_AVAILABLE'")
    issue = one(app.conn, "SELECT * FROM actions WHERE type = 'issue_from_stock'")
    assert issue["payload"]["qty"] == 3 and issue["payload"]["from_stock"][0]["stock_item_id"] == "alpha-l3:STK-2"
    assert not rows(app.conn, "SELECT 1 FROM actions WHERE type = 'order_change' AND payload LIKE '%PO-1085%' "
                              "AND payload LIKE '%\"line_no\": 2%'")
    tray = S.inventory("alpha-l3", item="300 mm cable tray")["result"]["items"][0]
    assert tray["reserved"] == 3 and tray["free_stock"] == 3
    # rejecting the request closes both raises; nothing reaches the bid leveler
    S.decide_action(pr["id"], "reject", "SITE_MANAGER", "fan cancelled")
    assert _raise_for(app, pr["id"])["closed_reason"] == "source_rejected"
    assert _raise_for(app, nf["id"])["status"] == "closed"


def test_unclear_item_is_never_ordered(app):
    r = _text(app, "Just put in that AC thing over here.", "306", "ac-thing")
    acts = {a["type"] for a in r["result"]["actions"]}
    assert "procurement_request" not in acts and "clarify" in acts
    assert "UNLINKED" in {f["code"] for f in r["result"]["flags"]} and r["needs_human"]
    # nothing about this item reaches procurement (late deliveries, from the order records, do: test_record_checks)
    assert not rows(app.conn, "SELECT 1 FROM raises WHERE to_role = 'PROCUREMENT_LEAD' AND source_code != 'LATE_DELIVERY'")


def test_install_without_a_rating_asks_instead_of_ordering(app):
    r = _text(app, "We need to install an isolator for the fan, two of them.", "306", "no-rating")
    f = next(f for f in r["result"]["flags"] if f["code"] == "DECISION_NEEDS_INFO")
    assert "rating" in f["message"] and "63 A" in f["message"]
    assert "procurement_request" not in {a["type"] for a in r["result"]["actions"]}
    d = r["result"]["decisions"][0]
    assert d["needs_human"] and d["confidence"] <= 0.5


def test_install_covered_by_the_store(app):
    r = _text(app, "Fit two 63 amp isolators by the chiller control panel, agreed.", "307", "from-store")
    acts = {a["type"]: a for a in r["result"]["actions"]}
    assert "procurement_request" not in acts and acts["issue_from_stock"]["payload"]["qty"] == 2
    assert "STOCK_AVAILABLE" in {f["code"] for f in r["result"]["flags"]}
    need = S.inventory("alpha-l3", item="63 amp isolator", qty=1)["result"]["need"]
    assert need["status"] == "not_in_inventory" or need["free"] == 0  # both spares are now reserved


@pytest.mark.parametrize("said, want", [
    ("one 32 amp isolator", "32 amp isolator"), ("two 63 amp isolators", "63 amp isolators"),
    ("2 x 63 A isolators", "63 A isolators"), ("3 sockets", "sockets"), ("32 amp isolator", "32 amp isolator"),
    ("300 mm cable tray", "300 mm cable tray"), ("4 core cable", "4 core cable"), ("thirty two amp isolator", "32 amp isolator")])
def test_a_count_is_not_part_of_the_size(said, want):
    from amber_site.inventory import strip_count
    assert strip_count(said) == want


def test_need_said_with_a_count_still_matches_the_store(conn):
    from amber_site.inventory import check_need
    assert check_need(conn, "alpha-l3", "two 63 amp isolators", 2, None)["status"] == "in_stock"
    n = check_need(conn, "alpha-l3", "one 32 amp isolator", 1, None)
    assert n["status"] == "not_in_inventory" and n["item_text"] == "32 amp isolator"
    assert check_need(conn, "alpha-l3", "25 mm conduit", 20, "m")["status"] == "insufficient"
    assert check_need(conn, "alpha-l3", "isolator", 1, None)["status"] == "needs_size"
    assert check_need(conn, "alpha-l3", "AC supply", 1, None)["status"] == "unclear_item"


# ------------------------------------------------------------------ decision requests, manual raises, MCP surface

def test_deviation_request_goes_to_engineer_at_once_and_closes_when_decided(app):
    _seed(app)
    dev = one(app.conn, "SELECT * FROM actions WHERE type = 'deviation_request'")
    r = _raise_for(app, dev["id"])
    assert r["status"] == "queued" and r["to_role"] == "ENGINEER_OF_RECORD" and r["needs_human_reason"] == "decision_requested"
    spec_flag = one(app.conn, "SELECT id FROM flags WHERE code = 'DECISION_CONFLICTS_SPEC'")
    assert _raise_for(app, spec_flag["id"]) is None  # the deviation request already tells the engineer
    S.decide_action(dev["id"], "reject", "ENGINEER_OF_RECORD")
    r = _raise_for(app, dev["id"])
    assert r["status"] == "closed" and r["closed_reason"] == "source_resolved"


def test_person_can_raise_any_open_flag(app):
    _seed(app)
    f = one(app.conn, "SELECT id FROM flags WHERE code = 'VAGUE_DECISION'")
    out = S.raise_flag(f["id"], "SITE_MANAGER", "SITE_ENGINEER", "please call the foreman")
    r = out["result"]["raise"]
    assert r["status"] == "queued" and r["raised_by"] == "SITE_ENGINEER" and "please call the foreman" in r["body"]
    with pytest.raises(S.ServiceError):
        S.raise_flag(f["id"], "Ravi Kumar", "SITE_ENGINEER")  # roles only


def test_every_raise_carries_the_trust_envelope(app):
    _seed(app)
    for r in rows(app.conn, "SELECT * FROM raises"):
        assert r["citations"] and 0 <= r["confidence"] <= 1 and r["subject"] and r["body"]
        assert r["to_role"].isupper() and "@" not in r["to_role"]


def test_webhook_posts_signed_queued_raises(app, monkeypatch):
    monkeypatch.setenv("AMBER_RAISE_WEBHOOK_URL", "http://amber.test/hooks")
    app.settings = dataclasses.replace(app.settings, raise_webhook_url="http://amber.test/hooks", raise_webhook_secret="s3cret")
    sent = []

    class Resp:
        status_code, is_success = 200, True

    def fake_post(url, content, headers, timeout):
        sent.append((url, content, headers))
        return Resp()
    import httpx
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(S, "kick_webhooks", lambda app: None)  # deliver synchronously below
    _seed(app)
    out = S.deliver_webhooks(app)
    assert out["sent"] == len(sent) > 0
    url, body, headers = sent[0]
    assert headers["X-Amber-Signature"] == "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert json.loads(body)["event"] == "raise.queued"
    assert S.deliver_webhooks(app)["sent"] == 0  # each raise is pushed once
    assert not rows(app.conn, "SELECT 1 FROM raises WHERE status = 'held' AND webhook_state != 'off'")


def test_mcp_exposes_raise_tools_but_no_approve(app):
    import anyio

    from amber_site.mcp_server import build_mcp

    async def names():
        return {t.name for t in await build_mcp().list_tools()}
    tools = anyio.run(names)
    assert {"list_raises", "acknowledge_raise", "close_raise", "check_inventory", "check_change_impact"} <= tools
    assert not any("approve" in t for t in tools)


def test_item_spec_clauses_stay_in_the_items_own_sections(app):
    """Judge review: the 32 A isolator request cited 23 64 26 'chillers on vibration isolators' (a word match).
    A spec word in another discipline's section is another thing, so the request cites no clause and says so."""
    from amber_site.inventory import clauses_for_item, item_types
    _seed(app)
    assert clauses_for_item(app.conn, "alpha-l3", "isolator") == []
    for itype in item_types():
        sections = tuple(item_types()[itype]["spec_sections"])
        for c in clauses_for_item(app.conn, "alpha-l3", itype, limit=20):
            assert c["clause"].removeprefix("Spec ").startswith(sections), (itype, c["clause"])
    assert any("26 05 19" in c["clause"] for c in clauses_for_item(app.conn, "alpha-l3", "cable"))
    pr = one(app.conn, "SELECT * FROM actions WHERE type = 'procurement_request'")
    assert pr["payload"]["check_against"] == []
    assert not any("23 64 26" in (c.get("locator") or "") for c in pr["citations"])
    body = _raise_for(app, pr["id"])["body"]
    assert "vibration" not in body and "No spec clause names this item" in body
