from amber_site import services as S
from amber_site.db import one, rows


def _seed(app):
    return S.seed_demo_captures("alpha-l3")


def test_seed_walk_records_move_and_order_change(app):
    out = _seed(app)
    assert [o["status"] for o in out][:5] == ["processed"] * 5
    move = one(app.conn, "SELECT * FROM decisions WHERE element_ref = 'DB-3C'")
    # well evidenced, but the corridor already has riser work planned the same days (A-315): a person decides
    assert move["change_kind"] == "move" and move["status"] == "needs_review"
    assert move["target_zone_id"] == "alpha-l3:Z303" and move["subject_zone_id"] == "alpha-l3:Z303"
    assert move["confidence"] >= 0.85 and move["needs_human"] and move["needs_human_reason"] == "target_conflict"
    assert any(c.get("t_start_ms") is not None and "DB-3C" in c["quote"] for c in move["citations"])
    acts = {a["type"]: a for a in rows(app.conn, "SELECT * FROM actions WHERE decision_id = ?", (move["id"],))}
    assert "drawing_revision" in acts and acts["drawing_revision"]["payload"]["sheet"] == "E-301 rev B"
    assert any("26 05 00" in v for v in acts["drawing_revision"]["payload"]["verify_at_new_location"])
    stale = rows(app.conn, "SELECT * FROM flags WHERE code = 'SCHEDULE_ZONE_STALE'")
    assert stale and "A-312" in stale[0]["message"]

    qty = one(app.conn, "SELECT * FROM decisions WHERE change_kind = 'quantity'")
    oc = one(app.conn, "SELECT * FROM actions WHERE decision_id = ? AND type = 'order_change'", (qty["id"],))
    assert oc["payload"]["from_qty"] == 120 and oc["payload"]["to_qty"] == 140 and oc["payload"]["po_number"] == "PO-1085"


def test_sb2_substitution_conflicts_with_spec(app):
    _seed(app)
    sub = one(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND to_value = '35 kA'")
    assert sub["verdict"] == "conflict" and sub["status"] == "conflicts" and sub["needs_human"]
    flag = one(app.conn, "SELECT * FROM flags WHERE code = 'DECISION_CONFLICTS_SPEC'")
    assert "26 24 13 §2.3.C" in flag["message"] and flag["severity"] == "critical"
    assert any(c.get("source_type") == "spec" for c in flag["citations"])
    types = {a["type"] for a in rows(app.conn, "SELECT type FROM actions WHERE decision_id = ?", (sub["id"],))}
    assert {"deviation_request", "hold_install"} <= types
    notes = sub["confidence_breakdown"]["notes"]
    assert any("PO-1042" in n and "A-310" in n for n in notes)  # the delay is corroborated by the records


def test_reversal_raises_contradiction_and_keeps_both(app):
    _seed(app)
    flag = one(app.conn, "SELECT * FROM flags WHERE code = 'CONTRADICTORY_DECISIONS'")
    assert flag is not None
    both = rows(app.conn, "SELECT status FROM decisions WHERE element_id = 'alpha-l3:SB-2'")
    assert len(both) == 2 and all(d["status"] == "conflicts" for d in both)


def test_vague_note_is_flagged_not_guessed(app):
    _seed(app)
    d = one(app.conn, "SELECT * FROM decisions WHERE element_ref = 'that thing'")
    assert d["element_id"] is None and d["needs_human"] and d["confidence"] <= 0.3
    f = one(app.conn, "SELECT * FROM flags WHERE code = 'VAGUE_DECISION'")
    assert "PDU-A1" in f["message"] and "not assumed" in f["message"]
    assert d["subject_zone_id"] == "alpha-l3:Z301"  # pinned where it was said, since nothing was named


def test_misquoted_value_is_cleared_not_stored(app):
    def tamper(data, variant):
        for d in data["decisions"]:
            if d.get("to_value") == "35 kA":
                d["to_value"] = "25 kA"  # model 'hallucinates' a value that isn't in the recording
        return data
    app.llm.tamper = tamper
    _seed(app)
    sub = one(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND observed_at LIKE '2026-12-09%'")
    assert sub["to_value"] is None and sub["needs_human"]
    assert any(c["field"] == "to_value" for c in sub["confidence_breakdown"]["cleared_fields"])
    assert sub["confidence"] <= 0.5


def test_ingest_is_idempotent(app):
    r1 = S.ingest_capture(project_id="alpha-l3", kind="text", client_capture_id="dup-1", text="Shift that thing a bit to the left.",
                          zone_code="301")
    r2 = S.ingest_capture(project_id="alpha-l3", kind="text", client_capture_id="dup-1", text="Shift that thing a bit to the left.",
                          zone_code="301")
    assert r2["result"]["duplicate"] is True
    assert r1["result"]["capture"]["id"] == r2["result"]["capture"]["id"]
    assert one(app.conn, "SELECT COUNT(*) AS n FROM decisions")["n"] == 1


def test_every_derived_row_has_citations_and_trust(app):
    _seed(app)
    for table in ("decisions", "flags"):
        for r in rows(app.conn, f"SELECT * FROM {table}"):
            assert r["citations"], f"{table} {r['id']} has no citations"
            assert 0 <= r["confidence"] <= 1
    for d in rows(app.conn, "SELECT * FROM decisions"):
        assert "components" in d["confidence_breakdown"]


def test_run_log_and_cost(app):
    out = _seed(app)
    cap = one(app.conn, "SELECT run_id FROM captures WHERE id = ?", (out[0]["capture_id"],))
    info = S.run_info(cap["run_id"])["result"]
    nodes = [s["node"] for s in info["steps"]]
    assert nodes[:2] == ["intake", "segment_text"] and nodes[-1] == "persist"
    assert {c["purpose"] for c in info["model_calls"]} == {"extract_decisions", "extract_decisions_check"}
    summary = S.cost_summary("alpha-l3")["result"]
    assert summary["by_kind"]["text"]["runs"] == 5


def test_misquoted_number_in_quote_too_is_caught(app):
    """The model misreports the value AND its quote. Only the real transcript counts."""
    def tamper(data, variant):
        for d in data["decisions"]:
            if d.get("to_value") == "35 kA":
                d["to_value"] = "25 kA"
                d["value_evidence"] = {"span_id": "S3", "quote": "We'll take the 25 kA switchboard"}
        return data
    app.llm.tamper = tamper
    _seed(app)
    sub = one(app.conn, "SELECT * FROM decisions WHERE element_id = 'alpha-l3:SB-2' AND observed_at LIKE '2026-12-09%'")
    assert sub["to_value"] is None
    why = next(c["why"] for c in sub["confidence_breakdown"]["cleared_fields"] if c["field"] == "to_value")
    assert "not in the recording" in why and "35" in why


def test_misquoted_tag_is_not_linked(app):
    def tamper(data, variant):
        for d in data["decisions"]:
            if d.get("element_ref") == "DB-3C":
                d["element_ref"] = "DB-3B"
                d["element_evidence"] = {"span_id": "S4", "quote": "let's move DB-3B out to the spine corridor"}
        return data
    app.llm.tamper = tamper
    _seed(app)
    d = one(app.conn, "SELECT * FROM decisions WHERE change_kind = 'move' AND capture_id = (SELECT id FROM captures WHERE client_capture_id = 'seed-01-walk-electrical-room')")
    assert d["element_id"] is None and d["needs_human"]


def test_why_db3c_names_the_pending_move_and_flags_dont_call_it_done(app):
    """Judge review: ask_why said "No site decision has moved it" while a flag said "it now goes to Spine Corridor"
    and the draft said "DB-3C moved to ...". A move waiting for review is named as pending, everywhere."""
    _seed(app)
    move = one(app.conn, "SELECT * FROM decisions WHERE element_ref = 'DB-3C'")
    assert move["status"] == "needs_review"
    res = S.ask_why("alpha-l3", element="DB-3C", with_answer=False)
    r = res["result"]
    assert r["position"]["moved_by"] is None and r["position"]["current"]["zone"] == "Electrical Room 304"
    first = r["explanation_lines"][0]
    assert "No site decision has moved it" not in first
    assert f"move it to Spine Corridor 303 ({move['id']}) is waiting for review" in first
    assert "drawing (Electrical Room 304) stands" in first
    assert ".." not in r["explanation"]
    assert res["needs_human"]
    stale = one(app.conn, "SELECT * FROM flags WHERE code = 'SCHEDULE_ZONE_STALE'")
    assert "now goes to" not in stale["message"] and "proposed move" in stale["message"]
    rev = one(app.conn, "SELECT * FROM actions WHERE decision_id = ? AND type = 'drawing_revision'", (move["id"],))
    assert "proposed move of DB-3C to Spine Corridor 303" in rev["title"] and " moved to " not in rev["title"]


def test_why_with_no_move_decision_still_says_so(app):
    _seed(app)
    r = S.ask_why("alpha-l3", element="SB-2", with_answer=False)["result"]
    assert "No site decision has moved it" in r["explanation_lines"][0]
    assert ".." not in r["explanation"]
