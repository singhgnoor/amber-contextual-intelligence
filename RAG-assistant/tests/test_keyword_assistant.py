"""AC-8.1 … AC-8.4 for the keyword-search assistant (BM25 baseline)."""

import ast
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from keyword_assistant.bm25_index import build, get_or_build, is_stale, keyword_index_dir, load, tokenize
from keyword_assistant.pipeline import SYSTEM_ID, BM25Retriever, KeywordPipeline
from rag_assistant.index import build_index
from rag_assistant.prompts import NOT_FOUND_SENTINEL

from conftest import make_test_config
from fakes import FakeChat, KeywordEmbeddings

ROOT = Path(__file__).resolve().parents[1]


def _kw(tmp_path, good_docs, cfg):
    idx, _ = build(cfg, out_dir=tmp_path / "kw", docs_dir=good_docs)
    return idx


def test_tokenizer_keeps_snake_and_dotted_names():
    toks = tokenize("Set UV_CACHE_DIR in pyproject.toml; run foo --version on Python 3.11, the CLI.")
    assert "uv_cache_dir" in toks and "pyproject.toml" in toks and "3.11" in toks
    assert "version" in toks and "the" not in toks and "on" not in toks


# AC-8.1
def test_exact_keyword_query_hits_chunk(tmp_path, good_docs, cfg):
    idx = _kw(tmp_path, good_docs, cfg)
    for kw in ["giraffepagetwo", "E102", "HTTPS_PROXY", "build_pipeline"]:
        hits = idx.search(f"what about {kw}?", k=cfg.retrieval.top_k)
        assert any(kw.lower() in d.page_content.lower() for d, _ in hits), kw
        assert kw.lower() in hits[0][0].page_content.lower(), kw


# AC-8.2
def test_same_chunk_id_set_as_faiss(tmp_path, good_docs, cfg):
    idx = _kw(tmp_path, good_docs, cfg)
    st = build_index(cfg, KeywordEmbeddings(), index_dir=tmp_path / "faiss", docs_dir=good_docs)
    assert set(idx.chunk_ids) == {c.metadata["chunk_id"] for c in st.chunks}
    assert len(idx.chunk_ids) == len(st.chunks)


# AC-8.3
def test_pipeline_answer_shape(tmp_path, good_docs, cfg):
    idx = _kw(tmp_path, good_docs, cfg)
    llm = FakeChat(["Foo CLI requires Python 3.11 or newer on Windows [S1]. Bogus [S9]."])
    a = KeywordPipeline(cfg, BM25Retriever(idx), llm).ask("Which Python version does Windows require?")
    assert a.system == SYSTEM_ID and a.system.startswith("keyword_assistant@")
    assert a.verification is None and a.status == "answered" and not a.retried
    assert a.text == a.raw_text  # raw answer, no citation correction
    assert a.invalid_citations == ["S9"]
    assert len(a.sources) == cfg.retrieval.top_k and a.sources[0].cited
    assert all(s.excerpt in s.text for s in a.sources)
    assert "search" in a.timings_ms and "ttft" in a.timings_ms
    assert len(llm.calls) == 1


def test_no_pregate_always_calls_llm(tmp_path, good_docs, cfg):
    idx = _kw(tmp_path, good_docs, cfg)
    llm = FakeChat([NOT_FOUND_SENTINEL])
    a = KeywordPipeline(cfg, BM25Retriever(idx), llm).ask("banana smoothie recipe")
    assert len(llm.calls) == 1 and a.status == "not_found"
    assert len(a.sources) == cfg.retrieval.top_k  # top-k is always sent


def test_same_prompt_as_product(tmp_path, good_docs, cfg):
    from rag_assistant.prompts import SYSTEM_PROMPT

    idx = _kw(tmp_path, good_docs, cfg)
    llm = FakeChat(["x [S1]."])
    KeywordPipeline(cfg, BM25Retriever(idx), llm).ask("q")
    assert llm.calls[0][0].content == SYSTEM_PROMPT


def test_persistence_and_staleness(tmp_path, good_docs, cfg):
    out = tmp_path / "kw"
    idx, _ = build(cfg, out_dir=out, docs_dir=good_docs)
    assert is_stale(cfg, out, good_docs) == (False, "up to date")
    again = load(out)
    assert again.chunk_ids == idx.chunk_ids
    q = "export command CSV"
    assert [d.metadata["chunk_id"] for d, _ in again.search(q, 3)] == [d.metadata["chunk_id"] for d, _ in idx.search(q, 3)]
    _, _, built = get_or_build(cfg, out_dir=out, docs_dir=good_docs)
    assert built is False
    (good_docs / "notes.txt").write_text("changed\n", encoding="utf-8")
    assert is_stale(cfg, out, good_docs)[0]
    _, _, built = get_or_build(cfg, out_dir=out, docs_dir=good_docs)
    assert built is True


def test_keyword_index_dir_naming():
    cfg = make_test_config()
    assert keyword_index_dir(cfg).name == "keyword_index"
    from rag_assistant.config import load_config

    c2 = load_config(overrides={"paths": {"index_dir": "data/eval_index_plain"}})
    assert keyword_index_dir(c2).name == "eval_index_plain_keyword"


# AC-8.4: import isolation (static and at runtime)
FORBIDDEN = ("rag_assistant.grounding", "rag_assistant.retrieval")


def test_static_import_isolation():
    for path in list((ROOT / "src" / "keyword_assistant").glob("*.py")) + [ROOT / "keyword_app.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            for n in names:
                assert not n.startswith(FORBIDDEN), f"{path.name} imports {n}"


def test_runtime_import_isolation(tmp_path, good_docs):
    code = textwrap.dedent(f"""
        import json, sys
        sys.path.insert(0, {str(ROOT / 'tests')!r})
        from conftest import make_test_config
        from fakes import FakeChat
        import keyword_assistant.cli, keyword_assistant.pipeline, keyword_assistant.bm25_index
        from keyword_assistant.bm25_index import build
        from keyword_assistant.pipeline import BM25Retriever, KeywordPipeline
        cfg = make_test_config()
        idx, _ = build(cfg, out_dir={str(tmp_path / 'kw')!r}, docs_dir={str(good_docs)!r})
        a = KeywordPipeline(cfg, BM25Retriever(idx), FakeChat(["Foo [S1]."])).ask("Which Python on Windows?")
        bad = [m for m in sys.modules if m.startswith({FORBIDDEN!r})]
        print(json.dumps({{"bad": bad, "status": a.status}}))
    """)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["bad"] == [] and out["status"] == "answered"


def test_keyword_app_smoke(tmp_path, good_docs):
    from streamlit.testing.v1 import AppTest

    cfg = make_test_config()
    idx, _ = build(cfg, out_dir=tmp_path / "kw", docs_dir=good_docs)
    llm = FakeChat(["Foo CLI requires Python 3.11 or newer on Windows [S1]."])

    def factory(cfg, force=False):
        return KeywordPipeline(cfg, BM25Retriever(idx), llm), None

    at = AppTest.from_file(str(ROOT / "keyword_app.py"), default_timeout=60)
    at.session_state["kw_factory"] = factory
    at.session_state["_base_cfg"] = cfg
    at.run()
    assert not at.exception
    at.text_input[0].input("Which Python version does Windows need?")
    [b for b in at.button if b.label == "Ask"][0].click()
    at.run()
    assert not at.exception
    assert any("3.11" in m.value for m in at.markdown)
    assert len([e for e in at.expander if e.label.startswith("[S")]) == cfg.retrieval.top_k
