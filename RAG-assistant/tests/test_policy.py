"""AC-4.5: every policy branch; retry at most max_retries times."""

import pytest

from rag_assistant.config import ThresholdsCfg
from rag_assistant.generate import RAGPipeline
from rag_assistant.grounding.checker import GroundingChecker
from rag_assistant.grounding.lettuce import StubDetector
from rag_assistant.grounding.policy import ABSTAIN_MSG, FLAG_NOTE, REMOVED_NOTE, decide
from rag_assistant.prompts import NOT_FOUND_SENTINEL, STRICT_RULE

from fakes import FOUR_CHUNKS, FakeChat, FixedRetriever, KeywordEmbeddings

GOOD = "Foo CLI requires Python 3.11 or newer on Windows [S1]. Install it with `pip install foo-cli` [S2]."
# 1 supported + 2 unsupported (literals not in any chunk) -> heuristic risk 0.67 ≥ reject 0.60
MOSTLY_BAD = ("Foo CLI requires Python 3.11 or newer on Windows [S1]. The default number of workers is 16 [S3]. "
              "Backups are encrypted with AES-512 [S4].")
ALL_BAD = "The default number of workers is 16 [S3]. Backups are encrypted with AES-512 [S4]."
# 1 unsupported of 3 -> 0.33 (flag tier)
ONE_OF_THREE = ("Foo CLI requires Python 3.11 or newer on Windows [S1]. Install it with `pip install foo-cli` [S2]. "
                "The default number of workers is 16 [S3].")


def _pipe(cfg, responses, max_retries=1, pairs=FOUR_CHUNKS):
    cfg = cfg.model_copy(deep=True)
    cfg.grounding.max_retries = max_retries
    det = StubDetector()
    checker = GroundingChecker(cfg.grounding, det, KeywordEmbeddings())
    llm = FakeChat(responses)
    ret = FixedRetriever(pairs + [(d, s - 0.3) for d, s in pairs])  # extra chunks for top_k + 2
    return RAGPipeline(cfg, ret, llm, checker), llm, ret


@pytest.mark.parametrize("risk,retries,expect", [
    (0.0, 0, "accept"), (0.29, 0, "accept"), (0.30, 0, "flag"), (0.59, 0, "flag"),
    (0.60, 0, "retry"), (1.0, 0, "retry"), (1.0, 1, "remove"), (0.7, 1, "remove"),
])
def test_decide(risk, retries, expect):
    assert decide(risk, ThresholdsCfg(flag=0.3, reject=0.6), retries, 1) == expect


def test_accept(cfg):
    p, llm, _ = _pipe(cfg, [GOOD])
    a = p.ask("How do I install it?")
    assert a.status == "answered" and not a.retried and len(llm.calls) == 1
    assert a.verification.risk < cfg.grounding.thresholds.flag
    assert [s.cited for s in a.sources[:2]] == [True, True]
    assert "verify" in a.timings_ms


def test_flag_highlights(cfg):
    p, llm, _ = _pipe(cfg, [ONE_OF_THREE])
    a = p.ask("q")
    assert a.status == "answered_flagged" and FLAG_NOTE in a.notes and len(llm.calls) == 1
    assert "16" in a.text  # kept, but highlighted by the UI via the verdict
    assert [s.verdict for s in a.verification.sentences] == ["supported", "supported", "unsupported"]


def test_retry_then_accept(cfg):
    p, llm, ret = _pipe(cfg, [MOSTLY_BAD, GOOD])
    a = p.ask("q")
    assert a.retried and a.status == "answered" and len(llm.calls) == 2
    assert [k for _, k in ret.calls] == [cfg.retrieval.top_k, cfg.retrieval.top_k + 2]
    assert STRICT_RULE in llm.calls[1][0].content and STRICT_RULE not in llm.calls[0][0].content
    assert a.raw_text == GOOD


def test_retry_then_remove_unsupported(cfg):
    p, llm, _ = _pipe(cfg, [MOSTLY_BAD, MOSTLY_BAD])
    a = p.ask("q")
    assert a.retried and len(llm.calls) == 2
    assert a.status == "answered_flagged" and REMOVED_NOTE in a.notes
    assert "16" not in a.text and "AES-512" not in a.text and "3.11" in a.text


def test_retry_then_abstain(cfg):
    p, llm, _ = _pipe(cfg, [ALL_BAD, ALL_BAD])
    a = p.ask("q")
    assert a.status == "abstained_unverified" and a.text == ABSTAIN_MSG
    assert a.sources and not any(s.cited for s in a.sources)  # retrieved sources still shown


def test_no_retry_when_max_retries_zero(cfg):
    p, llm, _ = _pipe(cfg, [ALL_BAD, GOOD], max_retries=0)
    a = p.ask("q")
    assert len(llm.calls) == 1 and not a.retried and a.status == "abstained_unverified"


@pytest.mark.parametrize("max_retries", [1, 2])
def test_retry_at_most_max_retries(cfg, max_retries):
    p, llm, _ = _pipe(cfg, [ALL_BAD], max_retries=max_retries)
    p.ask("q")
    assert len(llm.calls) == 1 + max_retries


def test_retry_returns_sentinel(cfg):
    p, llm, _ = _pipe(cfg, [ALL_BAD, NOT_FOUND_SENTINEL])
    a = p.ask("q")
    assert a.status == "not_found" and a.retried and len(llm.calls) == 2


def test_status_callback_on_retry(cfg):
    p, _, _ = _pipe(cfg, [ALL_BAD, GOOD])
    seen = []
    p.ask("q", on_status=seen.append)
    assert seen == ["Re-checking against sources…"]


def test_mis_cited_correction_shown(cfg):
    p, _, _ = _pipe(cfg, ["Install it with `pip install foo-cli` from a virtual environment [S1]."])
    a = p.ask("q")
    assert a.status == "answered" and "[S2]" in a.text and "[S1]" not in a.text
    cited = {s.label for s in a.sources if s.cited}
    assert cited == {"S2"}


def test_attempts_recorded(cfg):
    p, _, _ = _pipe(cfg, [MOSTLY_BAD, GOOD])
    a = p.ask("q")
    assert [x["action"] for x in a.attempts] == ["retry", "accept"]
    assert a.attempts[0]["raw_text"] == MOSTLY_BAD and a.attempts[0]["risk"] >= 0.6
