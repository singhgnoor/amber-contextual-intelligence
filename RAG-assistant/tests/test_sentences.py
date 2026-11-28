import pytest

from rag_assistant.grounding.sentences import is_factual, prepare, split_chunk_sentences, split_sentences
from rag_assistant.prompts import NOT_FOUND_SENTINEL


def test_basic_split_keeps_markers():
    t = "Foo requires Python 3.11 [S1]. Install it with `pip install foo-cli` [S2]. Done [S1][S3]."
    assert split_sentences(t) == [
        "Foo requires Python 3.11 [S1].",
        "Install it with `pip install foo-cli` [S2].",
        "Done [S1][S3].",
    ]


def test_markers_after_period_attach_to_previous():
    t = "The default is 4. [S1]. Logs rotate weekly. [S2] Next fact here [S3]."
    sents, _ = prepare(t)
    assert [s.labels for s in sents] == [["S1"], ["S2"], ["S3"]]
    assert sents[0].text == "The default is 4. [S1]."


def test_marker_only_paragraph_attaches_to_last_sentence():
    t = "First fact. Second fact.\n\n[S1][S2]"
    sents, _ = prepare(t)
    assert len(sents) == 2
    assert sents[0].labels == [] and sents[1].labels == ["S1", "S2"]


def test_versions_abbrevs_and_inline_code_do_not_split():
    t = "Use v2.3.1 e.g. on Windows [S1]. Run `foo. Bar` now [S2]."
    assert len(split_sentences(t)) == 2


def test_bullets_and_code_blocks_are_sentences():
    t = "Steps:\n- Install Python 3.11 [S1]\n- Run `pip install foo-cli` [S2]\n\n```bash\nfoo --version\n```\nThat's it [S2]."
    sents, clean = prepare(t)
    kinds = [s.kind for s in sents]
    assert kinds == ["text", "bullet", "bullet", "code", "text"]
    assert not sents[0].is_factual  # "Steps:"
    assert sents[3].is_factual and "foo --version" in sents[3].clean
    for s in sents:
        assert clean[s.clean_start:s.clean_end] == s.clean
        assert t[s.orig_start:s.orig_end] == s.text


def test_clean_offsets_and_marker_removal():
    t = "A is 1 [S1]. B is 2 [S2][S3]."
    sents, clean = prepare(t)
    assert clean == "A is 1. B is 2."
    assert [clean[s.clean_start:s.clean_end] for s in sents] == ["A is 1.", "B is 2."]


@pytest.mark.parametrize("text,factual", [
    ("Here is what the documentation says:", False),
    ("According to the docs:", False),
    (NOT_FOUND_SENTINEL, False),
    ("The documents do not mention the price of the enterprise plan.", False),
    ("The context does not specify a default port.", False),
    ("Sure!", False),
    ("What is missing: The location of the log files.", False),
    ("Missing information: the default port.", False),
    ("The location of the log files is not mentioned.", False),
    ("The retention period is not specified in the provided context.", False),
    ("Logs are not rotated on Windows.", True),
    ("Note: The answer only partially answers the question as it does not specify the maximum.", False),
    ("Note: the default is 4.", True),
    ("Foo requires Python 3.11.", True),
    ("According to the docs, the default is 4.", True),
    ("Here is the command: `pip install foo`.", True),
])
def test_is_factual(text, factual):
    assert is_factual(text) is factual


def test_chunk_sentences():
    out = split_chunk_sentences("# Title\n\nFirst sentence. Second one here.\nThird line")
    assert "First sentence." in out and "Second one here." in out
