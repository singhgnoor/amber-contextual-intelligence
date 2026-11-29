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
