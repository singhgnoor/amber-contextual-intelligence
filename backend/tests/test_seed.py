import pytest

from amber_site.db import one, rows
from amber_site.seed import seed_all
from tests.conftest import PROJECTS


def test_seed_counts_and_citations(conn):
    el = one(conn, "SELECT * FROM elements WHERE tag = 'SB-2'")
    assert el["zone_id"] == "alpha-l3:Z304"
    assert el["design"]["sccr_kA"] == 50
    assert el["citation"]["doc"] == "elements.csv" and "SB-2" in el["citation"]["quote"]
    req = rows(conn, "SELECT * FROM requirements WHERE attribute = 'sccr_kA'")
    assert {r["value"] for r in req} == {50, 22}


def test_codes_survive_punctuation(conn):
    hits = rows(conn, "SELECT kind, ref_id FROM codes WHERE code_norm = 'DB3C'")
    assert hits == [{"kind": "element", "ref_id": "alpha-l3:DB-3C"}]
    assert one(conn, "SELECT ref_id FROM codes WHERE code_norm = '26241323C'")["ref_id"].endswith("§2.3.C")


def test_reseed_is_skipped_when_unchanged(conn):
    assert seed_all(conn, PROJECTS)[0]["seeded"] is False


# ------------------------------------------------------------------ how independent Amber is: a routing file, not code

COMMITS = {"order_change", "procurement_request", "drawing_revision"}


@pytest.mark.parametrize("routing", ["routing.yaml", "routing.autonomous.yaml"])
def test_routing_file_is_chosen_by_env_and_commits_always_wait(tmp_path, monkeypatch, routing):
    from amber_site.db import connect, init_schema, one
    from amber_site.raises import match_rule, routing_for
    monkeypatch.setenv("AMBER_ROUTING", routing)
    c = connect(tmp_path / "app.db")
    init_schema(c)
    seed_all(c, PROJECTS)
    meta = one(c, "SELECT meta FROM projects WHERE id = 'alpha-l3'")["meta"]
    assert meta["routing_file"] == routing
    r = routing_for(c, "alpha-l3")
    for kind in COMMITS:  # anything that commits money or changes a drawing waits for a person in every file
        assert (match_rule(r, "action", kind) or {}).get("dispatch", "on_approve") == "on_approve"
    notice = match_rule(r, "action", "vendor_notice")
    if routing == "routing.autonomous.yaml":
        assert notice["dispatch"] == "on_create"  # telling procurement about a short delivery commits nobody
        assert match_rule(r, "flag", "SOME_NEW_WARNING", "warning") is not None
    else:
        assert notice.get("dispatch", "on_approve") == "on_approve"
        assert match_rule(r, "flag", "SOME_NEW_WARNING", "warning") is None
    c.close()
