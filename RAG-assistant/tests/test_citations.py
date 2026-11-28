import pytest

from rag_assistant.citations import (
    all_label_mentions, build_sources, invalid_labels, is_not_found, label_chunks,
    normalize_citation_groups, parse_labels, remove_labels,
)
from rag_assistant.prompts import NOT_FOUND_SENTINEL

from fakes import FOUR_CHUNKS


def test_parse_label_forms():
    t = "A [S1]. B [S2][S3]. C [S1, S4]. D [S5;S2]. E [ S6 ]."
    assert parse_labels(t) == ["S1", "S2", "S3", "S4", "S5", "S6"]
    assert all_label_mentions(t) == ["S1", "S2", "S3", "S1", "S4", "S5", "S2", "S6"]
    assert parse_labels("no citations here [x] [1]") == []


# AC-3.3
def test_invalid_labels():
    assert invalid_labels("Something … [S7].", {"S1", "S2", "S3", "S4"}) == ["S7"]
    assert invalid_labels("ok [S1][S4]", {"S1", "S2", "S3", "S4"}) == []


# AC-3.4
@pytest.mark.parametrize("text", [
    NOT_FOUND_SENTINEL,
    NOT_FOUND_SENTINEL.upper(),
    "  i could   not find the answer\nin the provided documents.  ",
    "I could not find the answer in the provided documents",
    '"I could not find the answer in the provided documents."',
    "I could not find the answer in the provided documents. [S1]",
])
def test_sentinel_variants(text):
    assert is_not_found(text)


@pytest.mark.parametrize("text", [
    "Foo needs Python 3.11 [S1].",
    "I could not find the answer in the provided documents, but the CLI needs Python 3.11 [S1].",
    "",
])
def test_not_sentinel(text):
    assert not is_not_found(text)


def test_remove_and_normalize():
    assert remove_labels("A [S1][S7]. B [S7].", {"S7"}) == "A [S1]. B."
    assert remove_labels("C [S2, S7] end", {"S7"}) == "C [S2] end"
    assert normalize_citation_groups("X [S1, S3].") == "X [S1][S3]."


def test_build_sources_cited_flags():
    chunks = label_chunks(FOUR_CHUNKS)
    srcs = build_sources(chunks, "Needs 3.11 [S1]. Workers default 4 [S3].")
    assert [s.label for s in srcs] == ["S1", "S2", "S3", "S4"]
    assert [s.cited for s in srcs] == [True, False, True, False]
    assert srcs[3].page == 2 and srcs[3].location == "page 2"
    assert srcs[0].location.startswith("lines ")
    for s, c in zip(srcs, chunks):
        assert s.excerpt in c.doc.page_content and len(s.excerpt) <= 300
