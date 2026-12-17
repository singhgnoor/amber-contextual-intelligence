"""Site Foresight, the safety core: rules, links, coverage and the HOLD / UNVERIFIED / CLEAR gate.

The property that matters most: missing data or an unconfirmed model suggestion can never produce CLEAR."""

import pytest

from amber_site.foresight import rules as R
from amber_site.foresight.engine import links
from amber_site.foresight.gate import gate_room, gate_task
from amber_site.foresight.graph import build_graph, edge_id, parse_edge_id
from amber_site.foresight.site import (
    load_site,
    record_link_confirmation,
    record_verification,
)
from tests.foresight_helpers import DEMO, demo_copy, edit_csv


@pytest.fixture(autouse=True)
def _var(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_VAR_DIR", str(tmp_path / "var"))
    monkeypatch.delenv("AMBER_FORESIGHT_PROVIDER", raising=False)


def _gates(root):
    site = load_site(root)
    graph, _ = links(site)
    return site, graph, {r: gate_room(graph, r) for r in site.rooms()}


@pytest.mark.parametrize("name,trade,how", [
    ("Electrical conduit rough-in Room 204", "conduit", "name"),
    ("Floor screed Room 204", "screed", "name"),
    ("Floor tiling Room 101", "tiling", "name"),
    ("Cable tray and conduit rough-in L3", "conduit", "name"),
    ("Raised access floor Room 302", None, "unknown"),
    ("Screed and tile the lobby", None, "ambiguous"),  # two trades: refused, never guessed
])
def test_classify(name, trade, how):
    assert R.classify(name) == (trade, how)


def test_reversal_is_a_cost_and_unpriced_pairs_are_not_cheap():
    rv = R.reversal("conduit", "screed")
    assert rv.priced and rv.money > 0 and rv.days > 0 and "impossible" not in rv.method.lower()
    default = R.reversal("conduit", "paint")
    assert not default.priced and default.money >= 100000


def test_demo_statuses():
    _, _, g = _gates(DEMO)
    assert g["101"]["status"] == "CLEAR"
    assert g["204"]["status"] == "HOLD"
    assert g["302"]["status"] == "UNVERIFIED"
    assert g["302"]["coverage"]["text"] == "Dependencies known for 1 of 3 tasks in this room."
    assert g["204"]["coverage"]["complete"]


def test_rule_edges_carry_provenance():
    site = load_site(DEMO)
    graph = build_graph(site)
    e = graph.find("covers(T-204-SCR,T-204-CON)")
    assert e and e.status == "confirmed" and e.provenance == "rule:R-ROUGHIN-SCREED"
    assert graph.covered_by("T-204-TIL") == ["T-204-SCR", "T-204-CON"]  # through the layers


def test_edge_ids_round_trip():
    for kind, a, b in [("covers", "A", "B"), ("depends_on", "A", "B")]:
        assert parse_edge_id(edge_id(kind, a, b)) == (kind, a, b)
    with pytest.raises(ValueError):
        parse_edge_id("covers(A)")


def test_removing_a_dependency_gives_unverified_never_clear(tmp_path):
    """The silent-failure loophole: Room 101's screed task is deleted from the schedule. Tiling then has nothing known
    under it but its waterproofing; it must say UNVERIFIED (tile normally goes on screed), never CLEAR."""
    root = demo_copy(tmp_path)
    edit_csv(root / "schedule.csv", drop_codes=("T-101-SCR",))
    edit_csv(root / "site_state.csv", drop_codes=("T-101-SCR",))
    _, _, g = _gates(root)
    assert g["101"]["status"] == "UNVERIFIED"
    til = next(x for x in g["101"]["gates"] if x["task"] == "T-101-TIL")
    assert til["status"] == "UNVERIFIED" and any("normally goes on" in r for r in til["reasons"])


def test_unrecognised_task_makes_room_unverified_not_clear(tmp_path):
    """An unknown task appears in the clear room (it could be anything, including something under the tiles)."""
    root = demo_copy(tmp_path)
    text = (root / "schedule.csv").read_text(encoding="utf-8") + "T-101-XYZ,Services by others Room 101,101,,2026-12-10,2026-12-12\n"
    (root / "schedule.csv").write_text(text, encoding="utf-8")
    _, _, g = _gates(root)
    assert g["101"]["status"] == "UNVERIFIED"
    assert g["101"]["coverage"]["known"] == 5 and g["101"]["coverage"]["total"] == 6


def test_every_covering_task_without_complete_coverage_is_never_clear(tmp_path):
    """Property check over the demo with each task in turn made unrecognisable: no room with an unknown task is CLEAR."""
    site = load_site(DEMO)
    for code in site.tasks:
        root = demo_copy(tmp_path / code)
        edit_csv(root / "schedule.csv", replace={f"{code},{site.tasks[code].name}": f"{code},Mystery works {code}"})
        _, graph, g = _gates(root)
        room = site.tasks[code].zone
        if not g[room]["coverage"]["complete"]:
            assert g[room]["status"] != "CLEAR", code
            assert all(x["status"] != "CLEAR" for x in g[room]["gates"]), code


def test_reported_100_percent_is_not_verified():
    _, _, g = _gates(DEMO)
    scr = next(x for x in g["202"]["gates"] if x["task"] == "T-202-SCR")
    assert scr["status"] == "HOLD" and scr["unverified_under"] == ["T-202-CON"]


def test_suggested_link_is_never_used_to_clear():
    site, graph, g = _gates(DEMO)
    e = graph.find("covers(T-302-RAF,T-302-DAT)")
    assert e.status == "suggested" and e.provenance == "llm_suggested" and e.quote
    assert graph.covered_by("T-302-RAF") == []  # suggestions don't put anything under a task
    assert gate_task(graph, "T-302-RAF")["status"] == "UNVERIFIED"


def test_suggested_link_on_an_otherwise_clear_task_blocks_clear(tmp_path):
    """Even where everything else is clear, an unconfirmed link on the task keeps it UNVERIFIED."""
    from amber_site.foresight.graph import Graph
    site = load_site(DEMO)
    base = build_graph(site)
    sug = [{"kind": "depends_on", "first": "T-101-CON", "then": "T-101-TIL", "quote": "q", "source_doc": "d"}]
    graph = build_graph(site, sug)
    assert isinstance(graph, Graph) and gate_task(base, "T-101-TIL")["status"] == "CLEAR"
    # depends_on(T-101-CON,T-101-TIL) is already implied? no: conduit→tiling isn't a rule, so it stays suggested
    assert graph.find("depends_on(T-101-CON,T-101-TIL)").status == "suggested"
    assert gate_task(graph, "T-101-TIL")["status"] == "UNVERIFIED"


def test_confirming_the_link_then_verifying_the_work_clears_it():
    """predict → gate → detect → stop: a person confirms the 302 link (UNVERIFIED → HOLD: now we know what's under
    the floor), then verifies the cabling (HOLD → CLEAR)."""
    site = load_site(DEMO)
    record_link_confirmation(site, "covers(T-302-RAF,T-302-DAT)", "SITE_ENGINEER")
    _, graph, g = _gates(DEMO)
    assert graph.find("covers(T-302-RAF,T-302-DAT)").provenance == "human_confirmed"
    raf = next(x for x in g["302"]["gates"] if x["task"] == "T-302-RAF")
    assert raf["status"] == "HOLD"
    record_verification(load_site(DEMO), "T-302-DAT", "SITE_ENGINEER")
    _, _, g = _gates(DEMO)
    assert next(x for x in g["302"]["gates"] if x["task"] == "T-302-RAF")["status"] == "CLEAR"


def test_verification_lifts_the_hold():
    record_verification(load_site(DEMO), "T-202-CON", "SITE_ENGINEER")
    _, _, g = _gates(DEMO)
    assert next(x for x in g["202"]["gates"] if x["task"] == "T-202-SCR")["status"] == "CLEAR"


def test_roles_not_names():
    with pytest.raises(ValueError):
        record_verification(load_site(DEMO), "T-202-CON", "Gurnoor Singh")


def test_a_dependency_loop_is_reported_and_its_tasks_are_unknown(tmp_path):
    root = demo_copy(tmp_path)
    text = (root / "schedule.csv").read_text(encoding="utf-8").replace("code,name,zone,tags,start,finish",
                                                                         "code,name,zone,tags,start,finish,predecessors")
    lines = text.splitlines()
    lines = [ln + (",T-204-TIL" if ln.startswith("T-204-CON,") else ",") if i else ln for i, ln in enumerate(lines)]
    (root / "schedule.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    _, graph, g = _gates(root)
    assert graph.problems and "T-204-CON" in graph.cyclic
    assert g["204"]["status"] != "CLEAR" and not g["204"]["coverage"]["complete"]


@pytest.mark.parametrize("file,old,new,msg", [
    ("site_state.csv", "T-204-CON,60,", "T-204-CON,160,", "outside"),
    ("site_state.csv", "T-204-CON,60,ordered,2026-12-21", "T-204-CON,60,ordered,", "no material_eta"),
    ("site_state.csv", "T-102-CON,85,on_site", "T-999,85,on_site", "not in schedule.csv"),
    ("schedule.csv", "2026-12-24,2026-12-26", "2026-12-24,2026-12-20", "finishes before it starts"),
    ("schedule.csv", "T-204-PNT,", "T-204-TIL,", "duplicate"),
])
def test_bad_site_data_is_refused_with_a_clear_message(tmp_path, file, old, new, msg):
    root = demo_copy(tmp_path)
    edit_csv(root / file, replace={old: new})
    with pytest.raises(ValueError, match=msg):
        load_site(root)


# ------------------------------------------------------------------ panel review (safety): regression tests

def _mini(tmp_path, schedule: str, state: str = "", docs: dict | None = None, fixtures: dict | None = None):
    import hashlib
    import json
    root = tmp_path / "mini"
    (root / "docs").mkdir(parents=True)
    (root / "llm_fixtures").mkdir()
    (root / "site.yaml").write_text("name: mini\nas_of: 2026-12-16\n", encoding="utf-8")
    (root / "schedule.csv").write_text(schedule, encoding="utf-8")
    if state:
        (root / "site_state.csv").write_text(state, encoding="utf-8")
    for name, text in (docs or {}).items():
        (root / "docs" / name).write_text(text, encoding="utf-8")
        if fixtures and name in fixtures:
            (root / "llm_fixtures" / f"{name}.json").write_text(json.dumps({
                "_comment": "HAND-AUTHORED FIXTURE for a test", "provenance": "hand-authored", "source_doc": name,
                "doc_sha256": hashlib.sha256(text.encode()).hexdigest(), "response": fixtures[name]}), encoding="utf-8")
    return root


def test_a_suggested_covers_on_a_schedule_order_link_is_kept_and_not_cleared(tmp_path):
    """The schedule only says A before B; a document says B covers A. That must stay a suggestion a person confirms,
    and the room must not be CLEAR while A is unfinished."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish,predecessors\nA,Data cabling 302,302,,2026-12-10,2026-12-20,\n"
                           "B,Raised floor 302,302,,2026-12-22,2026-12-24,A\n",
                 "code,progress_pct,material,material_eta,crew,verified_by_role,verified_on,recent_progress_pct\nA,40,on_site,,normal,,,\n",
                 {"n.txt": "Room 302: the raised floor covers the data cabling."},
                 {"n.txt": {"links": [{"relation": "covers", "arg1": "B", "arg2": "A",
                                       "quote": "Room 302: the raised floor covers the data cabling."}]}})
    site, graph, g = _gates(root)
    assert graph.find("covers(B,A)").status == "suggested"
    assert g["302"]["status"] != "CLEAR"
    record_link_confirmation(site, "covers(B,A)", "SITE_ENGINEER")
    _, graph, g = _gates(root)
    assert graph.find("covers(B,A)").status == "confirmed" and g["302"]["status"] == "HOLD"


@pytest.mark.parametrize("word", ["NONE", "PENDING", "no", "TBD", "n/a"])
def test_words_meaning_not_verified_are_refused(tmp_path, word):
    root = demo_copy(tmp_path)
    edit_csv(root / "site_state.csv", replace={"T-204-CON,60,ordered,2026-12-21,normal,,,0": f"T-204-CON,60,ordered,2026-12-21,normal,{word},,0"})
    with pytest.raises(ValueError, match="verified_by_role"):
        load_site(root)


def test_verified_but_not_finished_is_refused(tmp_path):
    root = demo_copy(tmp_path)
    edit_csv(root / "site_state.csv", replace={"T-204-CON,60,ordered,2026-12-21,normal,,,0": "T-204-CON,60,ordered,2026-12-21,normal,SITE_ENGINEER,,0"})
    with pytest.raises(ValueError, match="verified work is 100% done"):
        load_site(root)


def test_a_cover_reported_finished_over_unverified_work_keeps_the_room_on_hold(tmp_path):
    root = demo_copy(tmp_path)
    text = (root / "site_state.csv").read_text(encoding="utf-8") + "T-204-SCR,100,on_site,,normal,,,\n"
    (root / "site_state.csv").write_text(text, encoding="utf-8")
    _, _, g = _gates(root)
    assert g["204"]["status"] == "HOLD" and "already started" in g["204"]["headline"]


def test_a_recognised_but_unlinked_task_before_the_cover_blocks_clear(tmp_path):
    """Chilled water pipework (hvac) has no rule to screed: we can't tell whether it is under it."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "P,Chilled water pipework 1,1,,2026-12-01,2026-12-20\nS,Floor screed 1,1,,2026-12-22,2026-12-23\n",
                 "code,progress_pct,material,material_eta,crew,verified_by_role,verified_on,recent_progress_pct\n"
                 "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nP,10,on_site,,normal,,,\n")
    _, _, g = _gates(root)
    s = next(x for x in g["1"]["gates"] if x["task"] == "S")
    assert s["status"] == "UNVERIFIED" and any("Not linked" in r for r in s["reasons"])


def test_saved_links_for_tasks_no_longer_in_the_schedule_are_dropped(tmp_path):
    from amber_site.foresight.engine import analyse, live_room, save
    root = demo_copy(tmp_path)
    save(analyse(root, forecast=False))
    record_link_confirmation(load_site(root), "covers(T-302-RAF,T-302-DAT)", "SITE_ENGINEER")
    edit_csv(root / "schedule.csv", replace={"T-302-DAT,": "T-302-DCB,"})
    edit_csv(root / "site_state.csv", replace={"T-302-DAT,": "T-302-DCB,"})
    rep = live_room(root, "302")  # no KeyError
    assert rep["status"] != "CLEAR"


@pytest.mark.parametrize("content", ["[1, 2]", "not json", '{"doc_sha256": "x", "response": 5}'])
def test_malformed_fixture_is_rejected_not_a_crash(tmp_path, content):
    from amber_site.foresight.extraction import FixtureProvider, extract_links
    root = demo_copy(tmp_path)
    (root / "llm_fixtures" / "site_note_2026-12-15.txt.json").write_text(content, encoding="utf-8")
    site = load_site(root)
    res = extract_links(site, FixtureProvider(root / "llm_fixtures"), build_graph(site).edges)
    assert any(r["source_doc"] == "site_note_2026-12-15.txt" for r in res.rejected)


# ------------------------------------------------------------------ construction review (docs/site-foresight/REVIEW.md)

STATE_HEAD = "code,progress_pct,material,material_eta,crew,verified_by_role,verified_on,recent_progress_pct\n"


def test_a_trade_cannot_sign_off_its_own_work(tmp_path):
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "S,Floor screed 1,1,,2026-12-22,2026-12-23\n",
                 STATE_HEAD + "C,100,on_site,,normal,ELECTRICIAN,2026-12-06,\n")
    with pytest.raises(ValueError, match="not an inspecting role"):
        load_site(root)
    with pytest.raises(ValueError, match="not an inspecting role"):
        record_verification(load_site(DEMO), "T-204-CON", "ELECTRICIAN")


def test_tiling_waits_for_the_screed_to_cure(tmp_path):
    """Screed verified two days ago: tiling is HOLD until the cure time has passed, never CLEAR."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nS,Floor screed 1,1,,2026-12-10,2026-12-12\n"
                           "T,Floor tiling 1,1,,2026-12-17,2026-12-20\n",
                 STATE_HEAD + "S,100,on_site,,normal,SITE_ENGINEER,2026-12-14,\n")
    _, _, g = _gates(root)
    t = next(x for x in g["1"]["gates"] if x["task"] == "T")
    assert t["status"] == "HOLD" and "ready from 2026-12-21" in t["headline"]


def test_ceiling_and_wall_tiles_are_not_floor_tiling():
    from amber_site.foresight.rules import classify
    assert classify("Ceiling tiles Room 501") == (None, "unknown")
    assert classify("Wall tiling Room 501") == (None, "unknown")
    assert classify("Floor tiling Room 501") == ("tiling", "name")


def test_verified_unlinked_work_does_not_block_clear(tmp_path):
    """Plaster verified finished is not linked to the screed, but finished work can't be unfinished work under it."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "P,Wall plaster 1,1,,2026-12-06,2026-12-08\nS,Floor screed 1,1,,2026-12-22,2026-12-23\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nP,100,on_site,,normal,SITE_ENGINEER,2026-12-09,\n")
    _, _, g = _gates(root)
    s = next(x for x in g["1"]["gates"] if x["task"] == "S")
    assert s["status"] == "CLEAR", s


def test_a_far_off_hold_says_it_is_normal_sequence():
    _, _, g = _gates(DEMO)
    scr = next(x for x in g["202"]["gates"] if x["task"] == "T-202-SCR")
    assert scr["status"] == "HOLD" and "Normal sequence" in scr["headline"]
    con = next(x for x in g["204"]["gates"] if x["task"] == "T-204-SCR")
    assert "Normal sequence" not in con["headline"]


# ------------------------------------------------------------------ live smoke test (2026-12-17): order-only links

def test_confirming_the_order_link_the_live_model_proposes_never_clears_302(tmp_path):
    """The live model reads 'the raised floor must not be laid until the cabling is complete' as depends_on, which is
    true. Confirmed by a person, it made Room 302 CLEAR ('no covering work') with the cabling 60% done. Never again."""
    root = demo_copy(tmp_path)
    fx = root / "llm_fixtures" / "site_note_2026-12-15.txt.json"
    import json
    data = json.loads(fx.read_text(encoding="utf-8"))
    data["response"] = {"links": [{"relation": "depends_on", "arg1": "T-302-DAT", "arg2": "T-302-RAF",
                                   "quote": data["response"]["links"][0]["quote"]}]}
    fx.write_text(json.dumps(data), encoding="utf-8")
    record_link_confirmation(load_site(root), "depends_on(T-302-DAT,T-302-RAF)", "SITE_ENGINEER")
    site, graph, g = _gates(root)
    assert graph.find("depends_on(T-302-DAT,T-302-RAF)").status == "confirmed"
    assert g["302"]["status"] == "UNVERIFIED" and g["302"]["coverage"]["complete"]
    raf = next(x for x in g["302"]["gates"] if x["task"] == "T-302-RAF")
    assert any("nothing says whether it ends up under it" in r and "T-302-DAT" in r for r in raf["reasons"])
    from amber_site.foresight.report import key_line
    line = key_line(site, "302", g["302"], [])
    assert "T-302-DAT" in line and "known for 3 of 3" not in line


def test_a_schedule_order_between_two_unrecognised_tasks_never_clears(tmp_path):
    """No model at all: the schedule's predecessor column alone made both tasks 'known' and the room CLEAR."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish,predecessors\nA,Data cabling 9,9,,2026-12-10,2026-12-20,\n"
                           "B,Raised floor 9,9,,2026-12-22,2026-12-24,A\n", STATE_HEAD + "A,40,on_site,,normal,,,\n")
    _, _, g = _gates(root)
    assert g["9"]["coverage"]["complete"]
    assert g["9"]["status"] == "UNVERIFIED", g["9"]


def test_an_unverified_order_only_predecessor_blocks_clear_on_a_recognised_cover(tmp_path):
    """Screed's conduit is verified, but chilled water pipework must finish first (schedule) and isn't verified:
    'must finish first' says nothing about whether it is under the screed."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish,predecessors\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05,\n"
                           "P,Chilled water pipework 1,1,,2026-12-01,2026-12-20,\nS,Floor screed 1,1,,2026-12-22,2026-12-23,P\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nP,10,on_site,,normal,,,\n")
    _, _, g = _gates(root)
    s = next(x for x in g["1"]["gates"] if x["task"] == "S")
    assert s["status"] == "UNVERIFIED" and any("P)" in r and "nothing says" in r for r in s["reasons"])


def test_a_verified_order_only_predecessor_and_other_rooms_do_not_block(tmp_path):
    """The same, with the pipework verified: CLEAR. Unfinished work in another room never blocks this one."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish,predecessors\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05,\n"
                           "P,Chilled water pipework 1,1,,2026-12-01,2026-12-08,\nX,Chilled water pipework 2,2,,2026-12-01,2026-12-20,\n"
                           "S,Floor screed 1,1,,2026-12-22,2026-12-23,P;X\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nP,100,on_site,,normal,SITE_ENGINEER,2026-12-09,\n"
                 "X,10,on_site,,normal,,,\n")
    _, _, g = _gates(root)
    s = next(x for x in g["1"]["gates"] if x["task"] == "S")
    assert s["status"] == "CLEAR", s


def test_stray_spaces_and_case_in_a_proposal_are_normalised_but_the_quote_is_still_verbatim():
    from amber_site.foresight.extraction import ExtractionResult, validate
    site = load_site(DEMO)
    doc = "site_note_2026-12-15.txt"
    text = site.docs[doc]
    q = "the raised access floor panels must not be laid until the underfloor data cabling to the floor boxes is complete and tested"
    res = ExtractionResult()
    validate({"links": [{"relation": " Covers ", "arg1": " T-302-RAF", "arg2": "T-302-DAT ", "quote": q},
                        {"relation": "covers", "arg1": "T-302-RAF", "arg2": "T-302-DAT", "quote": q + " today"}]},
             doc, text, site, build_graph(site).edges, res)
    assert [a["id"] for a in res.accepted] == ["covers(T-302-RAF,T-302-DAT)"]
    assert len(res.rejected) == 1 and "quote does not appear" in res.rejected[0]["reason"]


# ------------------------------------------------------------------ final review: cure waits, the report, room-level CLEAR

CURE_STATE = STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nS,100,on_site,,normal,SITE_ENGINEER,2026-12-15,\n"


@pytest.mark.parametrize("with_predecessors", [False, True])
def test_the_cure_wait_holds_whether_or_not_the_schedule_has_predecessors(tmp_path, with_predecessors):
    """A P6 / MS Project export lists predecessors. The schedule edge and the rule edge then merge (provenance
    "schedule+rule:R-SCREED-TILE"); the cure wait used to be looked up from the provenance and was skipped: CLEAR one
    day after the screed was verified. It is looked up by the two trades now."""
    head = "code,name,zone,tags,start,finish" + (",predecessors" if with_predecessors else "") + "\n"
    rows = [("C", "Electrical conduit rough-in 1", "2026-12-01", "2026-12-05", ""),
            ("S", "Floor screed 1", "2026-12-10", "2026-12-12", "C"),
            ("T", "Floor tiling 1", "2026-12-17", "2026-12-20", "S")]
    sched = head + "".join(f"{c},{n},1,,{a},{b}" + (f",{p}" if with_predecessors else "") + "\n" for c, n, a, b, p in rows)
    root = _mini(tmp_path, sched, CURE_STATE)
    site, graph, g = _gates(root)
    if with_predecessors:
        assert graph.find("covers(T,S)").provenance == "schedule+rule:R-SCREED-TILE"
    t = next(x for x in g["1"]["gates"] if x["task"] == "T")
    assert t["status"] == "HOLD" and "ready from 2026-12-22" in t["headline"], t
    assert g["1"]["status"] == "HOLD"


def test_the_flood_test_wait_holds_with_predecessors_too(tmp_path):
    root = _mini(tmp_path, "code,name,zone,tags,start,finish,predecessors\nP,Plumbing rough-in 1,1,,2026-12-01,2026-12-05,\n"
                           "W,Waterproofing 1,1,,2026-12-10,2026-12-12,P\nS,Floor screed 1,1,,2026-12-06,2026-12-08,P\n"
                           "T,Floor tiling 1,1,,2026-12-16,2026-12-20,W;S\n",
                 STATE_HEAD + "P,100,on_site,,normal,SITE_ENGINEER,2026-12-05,\nS,100,on_site,,normal,SITE_ENGINEER,2026-12-08,\n"
                 "W,100,on_site,,normal,SITE_ENGINEER,2026-12-16,\n")
    _, _, g = _gates(root)
    t = next(x for x in g["1"]["gates"] if x["task"] == "T")
    assert t["status"] == "HOLD" and "flood test" in t["headline"] and "ready from 2026-12-17" in t["headline"]


def test_a_hold_that_is_only_a_cure_wait_renders_the_report_and_the_door(tmp_path):
    """Everything under the tiling is verified, only the cure time is left: the door's key line used to crash
    (IndexError) because it named the unverified work under the cover, and there is none."""
    from amber_site.foresight.engine import analyse
    from amber_site.foresight.report import door_page, foresight_card, room_markdown
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "S,Floor screed 1,1,,2026-12-10,2026-12-12\nT,Floor tiling 1,1,,2026-12-17,2026-12-20\n", CURE_STATE)
    rep = analyse(root, n=20)["rooms"]["1"]
    assert rep["status"] == "HOLD"
    assert rep["key_line"].startswith("HOLD — not yet. Floor tiling 1 (T") and "ready from 2026-12-22" in rep["key_line"]
    assert rep["forecasts"] == []  # nothing unfinished under it: nothing to forecast
    md, card, page = room_markdown(rep), foresight_card(rep), door_page(rep)
    assert "ready from 2026-12-22" in md and "ready from 2026-12-22" in card and "ready from 2026-12-22" in page


_FLOOR_SCREED = ("code,name,zone,tags,start,finish\nC1,Electrical conduit rough-in Room 1,R1,,2026-12-10,2026-12-18\n"
                 "C2,Electrical conduit rough-in Room 2,R2,,2026-12-10,2026-12-18\nS,Floor screed Level 2,L2,,2026-12-17,2026-12-19\n")


@pytest.mark.parametrize("schedule,state,room", [
    # the screed is booked for the whole floor, the conduit per room
    (_FLOOR_SCREED, STATE_HEAD + "C1,40,on_site,,normal,,,\nC2,40,on_site,,normal,,,\n", "R1"),
    # the covering work isn't in the schedule yet
    ("code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,R1,,2026-12-10,2026-12-18\n"
     "P,Painting 1,R1,,2027-01-10,2027-01-12\n", STATE_HEAD + "C,10,on_site,,normal,,,\n", "R1"),
    # the screed has no zone
    ("code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,R1,,2026-12-10,2026-12-18\n"
     "S,Floor screed 1,,,2026-12-17,2026-12-19\n", STATE_HEAD + "C,10,on_site,,normal,,,\n", "R1"),
    # one room written two ways
    ("code,name,zone,tags,start,finish\nC,Electrical conduit rough-in,204,,2026-12-10,2026-12-18\n"
     "S,Floor screed,Room 204,,2026-12-17,2026-12-19\n", STATE_HEAD + "C,10,on_site,,normal,,,\n", "204"),
    # reported finished but not verified is no different
    ("code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,R1,,2026-12-10,2026-12-18\n",
     STATE_HEAD + "C,100,on_site,,normal,,,\n", "R1"),
])
def test_unverified_work_with_nothing_over_it_in_its_room_is_never_clear(tmp_path, schedule, state, room):
    """A room with no covering work in its own zone used to come out CLEAR ("no covering work is waiting") with its
    conduit 10-40% done, although a floor-wide screed, an unzoned one, or one not scheduled yet could still go over it."""
    _, _, g = _gates(_mini(tmp_path, schedule, state))
    assert g[room]["status"] == "UNVERIFIED", g[room]
    assert "nothing scheduled in this room goes over it" in g[room]["headline"] and g[room]["reasons"]


def test_zone_problems_are_reported(tmp_path):
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in,204,,2026-12-10,2026-12-18\n"
                           "S,Floor screed,Room 204,,2026-12-17,2026-12-19\nX,Floor screed 2,,,2026-12-17,2026-12-19\n")
    _, graph, _ = _gates(root)
    assert any("No zone (room) for X" in p for p in graph.problems)
    assert any("'204' / 'Room 204'" in p for p in graph.problems)


def test_room_clear_cases_that_must_stay_clear(tmp_path):
    """The room-level check doesn't turn correct CLEARs into noise: a screed still to come over verified conduit (with
    no tiling scheduled) is CLEAR for the screed gang, and so is a room whose rough-in is all verified."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "S,Floor screed 1,1,,2026-12-20,2026-12-22\nD,Electrical conduit rough-in 2,2,,2026-12-01,2026-12-05\n"
                           "P,Painting 2,2,,2026-12-20,2026-12-22\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nD,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\n")
    _, _, g = _gates(root)
    assert g["1"]["status"] == "CLEAR" and g["2"]["status"] == "CLEAR"
    # once the screed reports itself finished but nobody verified it, and nothing in the room goes over it: scan first
    edit_csv(root / "site_state.csv", replace={"D,100": "S,100,on_site,,normal,,,\nD,100"})
    _, _, g = _gates(root)
    assert g["1"]["status"] == "UNVERIFIED" and "Floor screed 1 (S, 100% reported)" in g["1"]["headline"]


def test_an_unconfirmed_suggestion_blocks_room_clear_even_with_a_clear_gate(tmp_path):
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "S,Floor screed 1,1,,2026-12-20,2026-12-22\nP,Painting 1,1,,2026-12-28,2026-12-30\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\n",
                 docs={"n.txt": "Room 1: paint only after the screed."},
                 fixtures={"n.txt": {"links": [{"relation": "depends_on", "arg1": "S", "arg2": "P",
                                                "quote": "Room 1: paint only after the screed."}]}})
    _, graph, g = _gates(root)
    assert graph.find("depends_on(S,P)").status == "suggested"
    assert g["1"]["status"] == "UNVERIFIED" and "suggested link" in g["1"]["headline"]


def test_dropping_any_covering_task_never_leaves_unverified_work_under_a_clear_room(tmp_path):
    """Sweep over the demo: delete each covering task in turn (as if it were booked under another zone). No room that
    still has unverified conduit, pipework, membrane or screed may come out CLEAR."""
    covering = [t.code for t in load_site(DEMO).tasks.values() if t.trade in R.covering_types()]
    for i, code in enumerate(covering):
        root = demo_copy(tmp_path / str(i))
        edit_csv(root / "schedule.csv", drop_codes=(code,))
        edit_csv(root / "site_state.csv", drop_codes=(code,))
        site, _, g = _gates(root)
        for room, gr in g.items():
            open_work = [t.code for t in site.room_tasks(room) if t.trade in R.buried_types() and not t.verified]
            assert not (open_work and gr["status"] == "CLEAR"), (code, room, open_work)


# ------------------------------------------------------------------ final review N4, N5, N6

def test_a_finished_room_is_clear_even_with_unknown_trades(tmp_path):
    """N4: Room 302 has two trades the library doesn't know. Once every task in it is verified done, nothing
    unfinished can be under anything, so it is CLEAR (it used to stay UNVERIFIED for ever, after handover too)."""
    root = demo_copy(tmp_path)
    site = load_site(root)
    for code in ("T-302-DAT", "T-302-RAF", "T-302-PNT"):
        record_verification(site, code, "SITE_ENGINEER")
    _, _, g = _gates(root)
    assert g["302"]["status"] == "CLEAR" and "every task in this room is verified done" in g["302"]["headline"]
    assert not g["302"]["coverage"]["complete"]  # still reported: the links are unknown, the work is finished


def test_a_finished_room_where_a_cover_beat_its_cure_asks_for_a_check(tmp_path):
    from amber_site.foresight.report import key_line
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "S,Floor screed 1,1,,2026-12-08,2026-12-10\nT,Floor tiling 1,1,,2026-12-12,2026-12-14\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\nS,100,on_site,,normal,SITE_ENGINEER,2026-12-11,\n"
                 "T,100,on_site,,normal,SITE_ENGINEER,2026-12-15,\n")
    site, _, g = _gates(root)
    assert g["1"]["status"] == "UNVERIFIED" and g["1"]["headline"].startswith("UNVERIFIED — check Floor tiling 1 (T)")
    assert key_line(site, "1", g["1"], []) == g["1"]["headline"]


def test_a_verification_dated_after_the_site_date_is_refused(tmp_path):
    """N5: as_of is "today"; a check can't be dated later."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2027-03-01,\n")
    with pytest.raises(ValueError, match="after the site's date 2026-12-16"):
        load_site(root)


def test_a_check_recorded_after_a_fixed_site_date_is_reported_and_its_wait_is_not_shortened(tmp_path):
    """N5: site.yaml fixes as_of (the demo does); a person verifies the screed on a later real date. The cure wait
    counts from the real date of the check (never moved earlier), and the mismatch is reported."""
    import json
    root = _mini(tmp_path, "code,name,zone,tags,start,finish\nC,Electrical conduit rough-in 1,1,,2026-12-01,2026-12-05\n"
                           "S,Floor screed 1,1,,2026-12-08,2026-12-10\nT,Floor tiling 1,1,,2026-12-20,2026-12-22\n",
                 STATE_HEAD + "C,100,on_site,,normal,SITE_ENGINEER,2026-12-06,\n")
    site = load_site(root)
    record_verification(site, "S", "SITE_ENGINEER")
    data = json.loads(site.human_path.read_text(encoding="utf-8"))
    data["verifications"][0]["at"] = "2026-12-19T10:00:00+05:30"
    site.human_path.write_text(json.dumps(data), encoding="utf-8")
    _, graph, g = _gates(root)
    t = next(x for x in g["1"]["gates"] if x["task"] == "T")
    assert t["status"] == "HOLD" and "ready from 2026-12-26" in t["headline"]
    assert any("Verified after the site's date 2026-12-16" in p and "S on 2026-12-19" in p for p in graph.problems)


def test_checks_are_recorded_in_local_time_with_the_offset():
    from datetime import datetime

    from amber_site.foresight.site import _now
    stamp = datetime.fromisoformat(_now())
    assert stamp.utcoffset() is not None and stamp.date() == datetime.now().astimezone().date()


@pytest.mark.parametrize("schedule", ["code,name,zone,tags,start,finish\n", ""])
def test_an_empty_schedule_is_refused(tmp_path, schedule):
    """N6: no tasks used to give no rooms and no message."""
    with pytest.raises(ValueError, match="no tasks"):
        load_site(_mini(tmp_path, schedule))


def test_an_unrecognised_task_linked_only_to_another_room_is_still_gated(tmp_path):
    """Its only predecessor is in room 8 (normal in P6 exports), so it counted as known; conduit in its own room, 40%
    done and unlinked, could be under it. The raised floor must be gated, naming the conduit, not pass unnoticed."""
    root = _mini(tmp_path, "code,name,zone,tags,start,finish,predecessors\nX,Electrical conduit rough-in 8,8,,2026-12-01,2026-12-05,\n"
                           "C,Electrical conduit rough-in 9,9,,2026-12-01,2026-12-20,\nR,Raised floor 9,9,,2026-12-22,2026-12-24,X\n",
                 STATE_HEAD + "C,40,on_site,,normal,,,\n")
    _, _, g = _gates(root)
    assert g["9"]["coverage"]["complete"] and g["9"]["status"] == "UNVERIFIED", g["9"]
    r = next(x for x in g["9"]["gates"] if x["task"] == "R")
    assert any("Not linked" in s and "(C)" in s for s in r["reasons"])
