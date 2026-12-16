"""Site Foresight, the safety core: rules, links, coverage and the HOLD / UNVERIFIED / CLEAR gate.

The property that matters most: missing data or an unconfirmed model suggestion can never produce CLEAR."""

import pytest

from amber_site.foresight import rules as R
from amber_site.foresight.engine import links
from amber_site.foresight.gate import gate_room, gate_task
from amber_site.foresight.graph import build_graph, edge_id, parse_edge_id
from amber_site.foresight.site import load_site, record_link_confirmation, record_verification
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
