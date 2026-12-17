"""Site Foresight: the only model call (candidate links from documents) and the code that checks every proposal.

The deliberately bad fixture (rfi_017_room_301.txt.json) holds an invented quote, an unknown task id, a wrong relation
type, a self-link and a loop: every one must be rejected, visibly, with its reason."""

import json

import pytest

from amber_site.foresight.extraction import (
    ExtractionResult,
    FixtureProvider,
    OpenAIProvider,
    extract_links,
    provider_from_env,
    quote_in_doc,
    validate,
)
from amber_site.foresight.graph import build_graph
from amber_site.foresight.site import load_site
from amber_site.llm import LLMUnavailable
from tests.foresight_helpers import DEMO, demo_copy


@pytest.fixture(autouse=True)
def _var(tmp_path, monkeypatch):
    monkeypatch.setenv("AMBER_VAR_DIR", str(tmp_path / "var"))
    monkeypatch.delenv("AMBER_FORESIGHT_PROVIDER", raising=False)


def _run(root=DEMO):
    site = load_site(root)
    return site, extract_links(site, FixtureProvider(site.root / "llm_fixtures"), build_graph(site).edges)


def test_every_fixture_is_labelled():
    for p in (DEMO / "llm_fixtures").glob("*.json"):
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["provenance"] in {"hand-authored", "recorded"} and "FIXTURE" in data["_comment"].upper()


def test_bad_fixture_is_rejected_line_by_line():
    _, res = _run()
    bad = [r for r in res.rejected if r["source_doc"] == "rfi_017_room_301.txt"]
    reasons = " | ".join(r["reason"] for r in bad)
    assert len(bad) == 5
    assert "quote does not appear in the document" in reasons
    assert "task id not in the schedule: T-301-DRN" in reasons
    assert "relation 'precedes' is not one of" in reasons
    assert "can't depend on or cover itself" in reasons
    assert "dependency loop" in reasons
    assert not [a for a in res.accepted if a["source_doc"] == "rfi_017_room_301.txt"]


def test_a_real_quote_that_doesnt_name_the_room_is_rejected():
    _, res = _run()
    r = next(r for r in res.rejected if r["source_doc"] == "method_statement_floor_finishes.txt")
    assert "don't name room 203" in r["reason"]


def test_accepted_links_are_only_suggestions_with_their_quote():
    site, res = _run()
    assert {a["id"] for a in res.accepted} == {"covers(T-302-RAF,T-302-DAT)", "covers(T-101-TIL,T-101-WPF)"}
    graph = build_graph(site, res.accepted)
    assert graph.find("covers(T-302-RAF,T-302-DAT)").status == "suggested"
    # the 101 one matches rule R-WP-TILE: code already knew it; the suggestion only corroborates
    assert graph.find("covers(T-101-TIL,T-101-WPF)").provenance == "rule:R-WP-TILE"
    assert graph.corroborated[0]["by"] == "rule:R-WP-TILE"


def test_quote_check_is_whitespace_only():
    doc = "The raised access floor panels must not\n   be laid until  the cabling is complete."
    assert quote_in_doc("The raised access floor panels must not be laid until the cabling is complete.", doc)
    assert not quote_in_doc("The raised access floor panels must not be laid until cabling is complete.", doc)  # a word missing
    assert not quote_in_doc("the raised access floor panels must not be laid until the cabling is complete.", doc)  # case
    assert not quote_in_doc("", doc)


def test_stale_fixture_is_refused(tmp_path):
    root = demo_copy(tmp_path)
    p = root / "docs" / "site_note_2026-12-15.txt"
    p.write_text(p.read_text(encoding="utf-8") + "\nEdited later.\n", encoding="utf-8")
    _, res = _run(root)
    assert any("different version" in r["reason"] for r in res.rejected)
    assert not any(a["source_doc"] == "site_note_2026-12-15.txt" for a in res.accepted)


def test_schema_mismatch_is_rejected():
    site = load_site(DEMO)
    res = ExtractionResult()
    validate({"links": [{"relation": "covers"}]}, "x.txt", "text", site, [], res)
    assert res.rejected and "schema" in res.rejected[0]["reason"] and not res.accepted


def test_duplicate_is_rejected():
    site = load_site(DEMO)
    doc = site.docs["site_note_2026-12-15.txt"]
    link = {"relation": "covers", "arg1": "T-302-RAF", "arg2": "T-302-DAT", "quote": "the raised access floor panels must not be laid"}
    res = ExtractionResult()
    validate({"links": [link, link]}, "site_note_2026-12-15.txt", doc, site, build_graph(site).edges, res)
    assert len(res.accepted) == 1 and "duplicate" in res.rejected[0]["reason"]


def test_covers_across_rooms_is_rejected():
    site = load_site(DEMO)
    doc = site.docs["site_note_2026-12-15.txt"]
    res = ExtractionResult()
    validate({"links": [{"relation": "covers", "arg1": "T-302-RAF", "arg2": "T-204-CON",
                         "quote": "the raised access floor panels must not be laid"}]}, "n", doc, site, [], res)
    assert "different rooms" in res.rejected[0]["reason"]


class _Down:
    mode = "openai"

    def structured(self, *a, **k):
        raise LLMUnavailable("APIConnectionError: network blocked")


def test_live_provider_failure_returns_nothing_and_never_crashes():
    site = load_site(DEMO)
    prov = OpenAIProvider(llm=_Down())
    res = extract_links(site, prov, build_graph(site).edges)
    assert res.accepted == [] and res.calls == 0 and res.failed == 3  # nothing answered: no "live calls" claimed
    assert all("live call failed" in r["reason"] for r in res.rejected)


class _Up:
    mode = "openai"

    def structured(self, *a, **k):
        from amber_site.foresight.extraction import LinkCandidates
        return LinkCandidates(links=[])


def test_live_calls_count_only_answers():
    """N7: "3 live calls" was printed when no key was set and nothing was sent. Answers and failures are counted
    apart."""
    site = load_site(DEMO)
    res = extract_links(site, OpenAIProvider(llm=_Up()), build_graph(site).edges)
    assert res.calls == 3 and res.failed == 0 and res.as_dict()["failed"] == 0


def test_default_provider_is_the_offline_fixture(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    assert isinstance(provider_from_env(load_site(DEMO)), FixtureProvider)
    monkeypatch.setenv("AMBER_FORESIGHT_PROVIDER", "openai")
    assert isinstance(provider_from_env(load_site(DEMO)), OpenAIProvider)
    monkeypatch.setenv("AMBER_FORESIGHT_PROVIDER", "magic")
    with pytest.raises(ValueError):
        provider_from_env(load_site(DEMO))


def test_error_messages_never_carry_the_key():
    from amber_site.foresight.extraction import scrub
    msg = "Error code: 401 - Incorrect API key provided: _GgQudWT****51sA. You can find your API key at https://x"
    assert "GgQud" not in scrub(msg) and "[hidden]" in scrub(msg)
    assert "abcdef123456" not in scrub("bad key sk-proj-abcdef123456 here")


class _AuthFail:
    mode = "openai"

    def structured(self, *a, **k):
        raise LLMUnavailable("AuthenticationError: Error code: 401 - Incorrect API key provided: sk-abc*****xyz1.")


def test_live_failure_reason_is_scrubbed():
    site = load_site(DEMO)
    res = extract_links(site, OpenAIProvider(llm=_AuthFail()), build_graph(site).edges)
    assert all("abc" not in r["reason"] and "[hidden]" in r["reason"] for r in res.rejected)
