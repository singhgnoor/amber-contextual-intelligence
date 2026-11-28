"""AC-4.1 … AC-4.4: every row of the §7.4.5 verdict table with a stub detector."""

import pytest

from rag_assistant.citations import label_chunks
from rag_assistant.grounding.checker import GroundingChecker, with_labels
from rag_assistant.grounding.lettuce import StubDetector, spans_for_phrases
from rag_assistant.grounding.types import Span

from fakes import FOUR_CHUNKS, KeywordEmbeddings

Q = "How do I install Foo CLI on Windows?"
CHUNKS = label_chunks(FOUR_CHUNKS)  # S1 python 3.11 | S2 pip install | S3 --workers 4 | S4 AES-256 (pdf)


def _checker(cfg, detector=None, **grounding):
    g = cfg.grounding.model_copy(update=grounding)
    det = detector or StubDetector()
    return GroundingChecker(g, det, KeywordEmbeddings()), det


def _only(ver):
    fact = [s for s in ver.sentences if s.is_factual]
    assert len(fact) == 1
    return fact[0]


# row 1: C2 pass, C3 skipped -> supported ; AC-4.4: detector called once
def test_supported_and_call_b_skipped(cfg):
    ch, det = _checker(cfg)
    ver = ch.check(Q, "Foo CLI requires Python 3.11 or newer on Windows [S1].", CHUNKS)
    s = _only(ver)
    assert (s.citation_valid, s.supported_by_cited, s.supported_by_retrieved, s.verdict) == (True, True, None, "supported")
    assert len(det.calls) == 1 and ver.retrieved_check_skipped
    assert det.calls[0]["context"] == [CHUNKS[0].doc.page_content]
    assert "[S" not in det.calls[0]["answer"]  # markers are stripped before detection
    assert ver.risk == 0.0


def test_call_b_runs_when_option_off(cfg):
    ch, det = _checker(cfg, skip_retrieved_check_if_cited_clean=False)
    ver = ch.check(Q, "Foo CLI requires Python 3.11 or newer on Windows [S1].", CHUNKS)
    assert len(det.calls) == 2 and _only(ver).supported_by_retrieved is True
    assert len(det.calls[1]["context"]) == 4


# row 2 + AC-4.3: supported by S2 but cited as S1 -> re-attributed to S2
def test_mis_cited_reattributed(cfg):
    ch, det = _checker(cfg)
    ver = ch.check(Q, "Install it with `pip install foo-cli` from a virtual environment [S1].", CHUNKS)
    s = _only(ver)
    assert not s.supported_by_cited and s.supported_by_retrieved is True
    assert s.verdict == "mis_cited" and s.corrected_labels == ["S2"]
    assert s.display.endswith("[S2].") and "[S1]" not in s.display
    assert len(det.calls) == 2


# row 3: C2 fail, C3 pass, but no single chunk supports it -> mis_cited, citation removed
def test_mis_cited_source_unclear(cfg):
    ch, _ = _checker(cfg)
    ver = ch.check(Q, "Foo CLI requires Python 3.11 on Windows and installs with `pip install foo-cli` [S3].", CHUNKS)
    s = _only(ver)
    assert s.verdict == "mis_cited" and s.corrected_labels is None
    assert "[S" not in s.display
    assert any("no single source" in r for r in s.reasons)


# row 4: C2 fail, C3 fail -> unsupported
def test_unsupported(cfg):
    ch, _ = _checker(cfg, detector=StubDetector(spans_for_phrases("3.9", confidence=0.93)))
    ver = ch.check(Q, "Foo CLI requires Python 3.9 or newer on Windows [S1].", CHUNKS)
    s = _only(ver)
    assert (s.supported_by_cited, s.supported_by_retrieved, s.verdict) == (False, False, "unsupported")
    assert any("'3.9' not in cited text" in r for r in s.reasons)
    assert ver.spans_vs_cited and ver.spans_vs_retrieved
    assert ver.risk == pytest.approx(1.0)


# row 5: C2 pass, C3 fail -> unsupported (inconsistent detector result, conservative)
def test_pass_cited_fail_retrieved_is_unsupported(cfg):
    first = "Foo CLI requires Python 3.11 or newer on Windows [S1]."
    second = "The default number of workers is 16 [S3]."

    def spans(context, question, answer):
        if len(context) == 4:  # call B only
            i = answer.find("requires Python")
            return [Span(i, i + 15, 0.8, "requires Python")]
        return []

    ch, det = _checker(cfg, detector=StubDetector(spans))
    ver = ch.check(Q, f"{first} {second}", CHUNKS)
    s1, s2 = [s for s in ver.sentences if s.is_factual]
    assert s1.supported_by_cited and s1.supported_by_retrieved is False and s1.verdict == "unsupported"
    assert any("inconsistent" in r for r in s1.reasons)
    assert s2.verdict == "unsupported"


# AC-4.2: a sentence with no citation fails C1/C2
def test_no_citation_fails_c2(cfg):
    ch, _ = _checker(cfg)
    ver = ch.check(Q, "Foo CLI requires Python 3.11 or newer on Windows.", CHUNKS)
    s = _only(ver)
    assert not s.citation_valid and not s.supported_by_cited
    assert "no citation" in s.reasons
    assert s.verdict == "mis_cited" and s.corrected_labels == ["S1"]  # rescued by C3


def test_invalid_label_fails_c1(cfg):
    ch, _ = _checker(cfg)
    ver = ch.check(Q, "Backups are encrypted with AES-256 [S7].", CHUNKS)
    s = _only(ver)
    assert not s.citation_valid and any("invalid citation S7" in r for r in s.reasons)
    assert s.corrected_labels == ["S4"] and "[S7]" not in s.display


def test_lettuce_span_below_min_confidence_ignored(cfg):
    ch, _ = _checker(cfg, detector=StubDetector([Span(0, 7, 0.3, "Foo CLI")]))
    ver = ch.check(Q, "Foo CLI requires Python 3.11 or newer on Windows [S1].", CHUNKS)
    assert _only(ver).verdict == "supported"


def test_lettuce_span_fails_c2(cfg):
    ch, _ = _checker(cfg, detector=StubDetector([Span(0, 7, 0.9, "Foo CLI")]))
    ver = ch.check(Q, "Foo CLI requires Python 3.11 or newer on Windows [S1].", CHUNKS)
    s = _only(ver)
    assert not s.supported_by_cited and s.verdict == "unsupported"
    assert ver.risk == pytest.approx(1.0)


def test_non_factual_not_counted_and_risk_mix(cfg):
    ans = ("Here is what the documentation says:\n\n"
           "Foo CLI requires Python 3.11 or newer on Windows [S1]. "
           "The default number of workers is 16 [S3].")
    ch, _ = _checker(cfg, detector=StubDetector(spans_for_phrases("16", confidence=0.4)))
    ver = ch.check(Q, ans, CHUNKS)
    assert [s.verdict for s in ver.sentences] == ["non_factual", "supported", "unsupported"]
    assert ver.n_factual == 2
    assert ver.risk == pytest.approx(0.5)  # heuristic 1/2; the span is below span_min_confidence


def test_model_risk_uses_span_confidence(cfg):
    ans = ("Foo CLI requires Python 3.11 or newer on Windows [S1]. Install it with `pip install foo-cli` [S2]. "
           "Backups use AES-512 [S4].")
    ch, _ = _checker(cfg, detector=StubDetector(spans_for_phrases("AES-512", confidence=0.97)))
    ver = ch.check(Q, ans, CHUNKS)
    assert ver.risk == pytest.approx(0.97)


def test_risk_one_when_no_valid_citations(cfg):
    ch, _ = _checker(cfg)
    ver = ch.check(Q, "Bananas are a popular tropical fruit grown worldwide.", CHUNKS)
    assert ver.risk == 1.0


def test_truncation_drops_lowest_scored(cfg):
    det = StubDetector(spans_for_phrases("16"), max_length=40)
    ch, _ = _checker(cfg, detector=det)
    ver = ch.check(Q, "The default number of workers is 16 [S3].", CHUNKS)
    assert ver.truncated
    call_b = det.calls[-1]["context"]
    assert CHUNKS[3].doc.page_content not in call_b  # S4 has the lowest score


def test_with_labels():
    assert with_labels("Foo is 4 [S1].", ["S2"]) == "Foo is 4 [S2]."
    assert with_labels("Foo is 4 [S1][S3]", ["S2", "S3"]) == "Foo is 4 [S2][S3]"
    assert with_labels("Foo is 4 [S1].", []) == "Foo is 4."


def test_with_labels_no_double_period():
    assert with_labels("Delete the cache folder and retry. [S1].", ["S1"]) == "Delete the cache folder and retry [S1]."


def test_semantic_embeds_in_one_batch(cfg):
    class Counting(KeywordEmbeddings):
        n = 0

        def embed_documents(self, texts):
            Counting.n += 1
            return super().embed_documents(texts)

    ch = GroundingChecker(cfg.grounding, StubDetector(), Counting())
    ch.check(Q, "Install it with `pip install foo-cli` from a virtual environment [S1]. "
                "Foo CLI requires Python 3.11 or newer on Windows [S1].", CHUNKS)
    assert Counting.n == 1


def test_failed_against_own_source_not_shown_as_correction(cfg):
    """Call A flags the sentence, call B doesn't, and the best source is the one already cited:
    a detector disagreement, not a mis-citation -> conservative 'unsupported'."""
    sent = "The `--workers` flag sets the number of parallel workers; the default is 4 [S3]."

    def spans(context, question, answer):
        if len(context) == 1:  # call A (cited chunks only)
            return [Span(0, 20, 0.9, answer[:20])]
        return []

    ch, _ = _checker(cfg, detector=StubDetector(spans))
    s = _only(ch.check(Q, sent, CHUNKS))
    assert s.verdict == "unsupported" and s.corrected_labels is None
    assert any("own cited source S3" in r for r in s.reasons)


def test_punctuation_only_spans_ignored(cfg):
    ans = 'Add `ignore-error-codes = [403]` with `authenticate = "always"` [S1].'
    chunk = label_chunks([(FOUR_CHUNKS[0][0].model_copy(update={"page_content":
                          'ignore-error-codes = [403] and authenticate = "always" for the index'}), 0.9)])
    i = ans.index('"')
    ch, _ = _checker(cfg, detector=StubDetector([Span(i, i + 1, 0.9, '"')]), sim_threshold=0.1)
    s = _only(ch.check(Q, ans, chunk))
    assert s.verdict == "supported"
