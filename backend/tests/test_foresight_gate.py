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
