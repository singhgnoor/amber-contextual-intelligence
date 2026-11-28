import pytest

from rag_assistant.generate import SYSTEM_ID, RAGPipeline
from rag_assistant.llm import OLLAMA_DOWN_MSG, friendly_error
from rag_assistant.prompts import NOT_FOUND_SENTINEL

from fakes import FOUR_CHUNKS, FailingRetriever, FakeChat, FixedRetriever, doc


def _pipe(cfg, responses, pairs=FOUR_CHUNKS):
    # Phase-3 behaviour (generation + citations) is tested in the explicit ablation mode;
    # the grounding checks and policy are covered by test_checker.py / test_policy.py.
    cfg = cfg.model_copy(deep=True)
    cfg.grounding.enabled = False
    llm = FakeChat(responses)
    return RAGPipeline(cfg, FixedRetriever(pairs), llm), llm


# AC-3.1
def test_cited_answer_sources(cfg):
    p, llm = _pipe(cfg, ["Foo CLI requires Python 3.11 [S1]. Install it with `pip install foo-cli` [S2]."])
    a = p.ask("How do I install Foo CLI on Windows?")
    assert a.status == "answered"
    assert a.system == SYSTEM_ID and a.system.startswith("rag_assistant@")
    assert len(llm.calls) == 1
    assert [s.label for s in a.sources] == ["S1", "S2", "S3", "S4"]
    assert [s.cited for s in a.sources] == [True, True, False, False]
    assert a.sources[0].chunk_id == FOUR_CHUNKS[0][0].metadata["chunk_id"]
    assert a.invalid_citations == []
    assert a.raw_text.startswith("Foo CLI requires")
    assert {"embed", "search", "ttft", "generate", "total"} <= set(a.timings_ms)
    assert a.tokens_out is not None


# AC-3.2
def test_pre_gate_skips_llm(cfg):
    low = [(d, 0.1) for d, _ in FOUR_CHUNKS]
    p, llm = _pipe(cfg, ["should never be produced [S1]"], pairs=low)
    a = p.ask("What is the airspeed of an unladen swallow?")
    assert a.status == "not_found"
    assert a.text == NOT_FOUND_SENTINEL
    assert len(llm.calls) == 0
    assert all(not s.cited for s in a.sources)


def test_pre_gate_no_chunks(cfg):
    p, llm = _pipe(cfg, ["x"], pairs=[])
    a = p.ask("anything")
    assert a.status == "not_found" and len(llm.calls) == 0


# AC-3.3
def test_invalid_citation_recorded(cfg):
    p, _ = _pipe(cfg, ["Backups use AES-256 [S7]."])
    a = p.ask("How are backups encrypted?")
    assert a.invalid_citations == ["S7"]


# AC-3.4
@pytest.mark.parametrize("resp", [NOT_FOUND_SENTINEL, "  i COULD not find the answer in the provided documents  "])
def test_sentinel_maps_to_not_found(cfg, resp):
    p, llm = _pipe(cfg, [resp])
    a = p.ask("What is the SLA for the paid tier?")
    assert a.status == "not_found" and len(llm.calls) == 1
    assert a.text == NOT_FOUND_SENTINEL


# AC-3.5
def test_overflow_guard_drops_lowest_scored(cfg):
    big = "word " * 900  # ~4500 chars ≈ 1125 tokens each
    pairs = [(doc(f"chunk {i} " + big, idx=i), s) for i, s in enumerate([0.5, 0.9, 0.7, 0.6])]
    p, llm = _pipe(cfg, ["ok [S1]."], pairs=pairs)
    a = p.ask("q")
    dropped_scores = sorted(s for d, s in pairs if d.metadata["chunk_id"] in a.dropped_chunks)
    kept_scores = sorted(s.score for s in a.sources)
    assert a.dropped_chunks, "expected the guard to drop something"
    assert max(dropped_scores) < min(kept_scores)
    prompt = llm.calls[0][1].content
    for cid in a.dropped_chunks:
        i = int(cid.split(":")[1])
        assert f"chunk {i} " not in prompt
    assert len(prompt) // 4 <= cfg.llm.active.num_ctx - cfg.llm.num_predict


def test_streaming_callback(cfg):
    p, _ = _pipe(cfg, ["Foo needs Python 3.11 [S1]."])
    toks = []
    a = p.ask("q", on_token=toks.append)
    assert "".join(toks) == a.raw_text and a.timings_ms["ttft"] is not None


def test_grounding_requires_checker(cfg):
    with pytest.raises(ValueError):
        RAGPipeline(cfg, FixedRetriever(FOUR_CHUNKS), FakeChat(["x"]))


def test_ollama_down_is_friendly(cfg):
    cfg = cfg.model_copy(deep=True)
    cfg.grounding.enabled = False
    p = RAGPipeline(cfg, FailingRetriever(ConnectionError("[WinError 10061] actively refused")), FakeChat(["x"]))
    a = p.ask("q")
    assert a.status == "error" and a.text == OLLAMA_DOWN_MSG


def test_friendly_missing_model():
    class ResponseError(Exception):
        pass

    msg = friendly_error(ResponseError("model 'llama3.1:8b' not found, try pulling it first"), "llama3.1:8b")
    assert msg == "Model `llama3.1:8b` isn't installed. Run: `ollama pull llama3.1:8b`."
