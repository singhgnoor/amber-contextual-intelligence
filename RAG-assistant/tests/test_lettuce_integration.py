"""AC-4.6 (integration): the real LettuceDetect flags a perturbed answer and passes the supported one."""

import pytest

from rag_assistant.config import load_config

pytestmark = pytest.mark.integration

CONTEXT = ["Foo CLI requires Python 3.11 or newer on Windows. "
           "Install it with `pip install foo-cli` from an activated virtual environment."]
Q = "Which Python version does Foo CLI require on Windows?"
PERTURBED = "Foo CLI requires Python 3.9 or newer on Windows."
SUPPORTED = "Foo CLI requires Python 3.11 or newer on Windows."


@pytest.fixture(scope="module")
def detector():
    from rag_assistant.envcheck import lettuce_cached
    from rag_assistant.grounding.lettuce import get_detector
    from rag_assistant.privacy import harden_env

    cfg = load_config()
    if not lettuce_cached(cfg.grounding.lettuce_model):
        pytest.skip(f"LettuceDetect model {cfg.grounding.lettuce_model} is not downloaded")
    harden_env(offline_hf=True)
    return get_detector(cfg.grounding.lettuce_model, cfg.grounding.device)


def test_flags_perturbed_number(detector):
    cfg = load_config()
    spans = [s for s in detector.predict_spans(CONTEXT, Q, PERTURBED) if s.confidence >= cfg.grounding.span_min_confidence]
    assert spans, "expected a hallucination span"
    i = PERTURBED.index("3.9")
    assert any(s.start <= i + 1 and s.end >= i + 2 for s in spans), spans


def test_passes_supported(detector):
    cfg = load_config()
    spans = [s for s in detector.predict_spans(CONTEXT, Q, SUPPORTED) if s.confidence >= cfg.grounding.span_min_confidence]
    assert spans == []


def test_checker_with_real_detector(detector):
    from rag_assistant.citations import label_chunks
    from rag_assistant.grounding.checker import GroundingChecker

    from fakes import KeywordEmbeddings, doc

    cfg = load_config()
    chunks = label_chunks([(doc(CONTEXT[0]), 0.9)])
    ch = GroundingChecker(cfg.grounding, detector, KeywordEmbeddings())
    bad = ch.check(Q, PERTURBED + " [S1]", chunks)
    good = ch.check(Q, SUPPORTED + " [S1]", chunks)
    assert [s.verdict for s in bad.sentences] == ["unsupported"]
    assert [s.verdict for s in good.sentences] == ["supported"]
    assert bad.risk >= cfg.grounding.thresholds.reject and good.risk == 0.0
    assert bad.latency_ms["lettuce_cited"] > 0
