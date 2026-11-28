import json
import subprocess
import sys
import textwrap

import pytest

from rag_assistant.chunking import CHUNK_METADATA_KEYS
from rag_assistant.config import load_config
from rag_assistant.embeddings import make_embeddings
from rag_assistant.index import (
    all_chunks, build_index, get_or_build_index, is_stale, load_vectorstore, read_manifest,
)

from conftest import ollama_models_or_skip


def _paths(tmp_path, good_docs):
    return dict(index_dir=tmp_path / "index", docs_dir=good_docs)


def _query_ids(vs, q, k=4):
    return [d.metadata["chunk_id"] for d, _ in vs.similarity_search_with_relevance_scores(q, k=k)]


LOAD_AND_QUERY = textwrap.dedent("""
    import json, sys
    from rag_assistant.config import load_config
    from rag_assistant.embeddings import make_embeddings
    from rag_assistant.index import load_vectorstore
    provider, index_dir, q = sys.argv[1], sys.argv[2], sys.argv[3]
    cfg = load_config(overrides={"embeddings": {"provider": provider}})
    vs = load_vectorstore(index_dir, make_embeddings(cfg.embeddings))
    res = vs.similarity_search_with_relevance_scores(q, k=4)
    print(json.dumps([d.metadata["chunk_id"] for d, _ in res]))
""")


def _ids_in_subprocess(provider, index_dir, q):
    r = subprocess.run([sys.executable, "-c", LOAD_AND_QUERY, provider, str(index_dir), q],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


# AC-2.2: build -> save -> load in a fresh process -> identical results
def test_reload_in_subprocess_same_results(tmp_path, good_docs, cfg):
    p = _paths(tmp_path, good_docs)
    st = build_index(cfg, **p)
    assert st.built and st.vectorstore is not None
    q = "How do I install Foo CLI on Windows?"
    assert _ids_in_subprocess("fake", p["index_dir"], q) == _query_ids(st.vectorstore, q)


# AC-2.4: all metadata keys survive save/load
def test_metadata_round_trip(tmp_path, good_docs, cfg):
    p = _paths(tmp_path, good_docs)
    st = build_index(cfg, **p)
    vs2 = load_vectorstore(p["index_dir"], make_embeddings(cfg.embeddings))
    before = {c.metadata["chunk_id"]: c.metadata for c in st.chunks}
    after = {c.metadata["chunk_id"]: c.metadata for c in all_chunks(vs2)}
    assert before == after
    for md in after.values():
        assert set(CHUNK_METADATA_KEYS) <= set(md)
    m = read_manifest(p["index_dir"])
    assert m["schema_version"] == 1 and m["distance"] == "cosine"
    assert m["embedding_dim"] == 768
    assert sum(f["n_chunks"] for f in m["files"].values()) == len(st.chunks)


def test_relevance_score_is_cosine(tmp_path, good_docs, cfg):
    st = build_index(cfg, **_paths(tmp_path, good_docs))
    c = st.chunks[2]
    (top, score), *rest = st.vectorstore.similarity_search_with_relevance_scores(c.page_content, k=3)
    assert top.metadata["chunk_id"] == c.metadata["chunk_id"]
    assert score == pytest.approx(1.0, abs=1e-4)
    assert all(s < score for _, s in rest)


# AC-2.3: staleness
def test_fresh_index_not_stale(tmp_path, good_docs, cfg):
    p = _paths(tmp_path, good_docs)
    assert is_stale(cfg, **p) == (True, "no index found")
    build_index(cfg, **p)
    assert is_stale(cfg, **p) == (False, "up to date")


@pytest.mark.parametrize("change,expect", [
    ("modify", "changed: notes.txt"),
    ("add", "added: extra.md"),
    ("remove", "removed: src/app.py"),
])
def test_stale_on_doc_change(tmp_path, good_docs, cfg, change, expect):
    p = _paths(tmp_path, good_docs)
    build_index(cfg, **p)
    if change == "modify":
        (good_docs / "notes.txt").write_text("totally different\n", encoding="utf-8")
    elif change == "add":
        (good_docs / "extra.md").write_text("# Extra\nnew doc\n", encoding="utf-8")
    else:
        (good_docs / "src" / "app.py").unlink()
    stale, reason = is_stale(cfg, **p)
    assert stale and expect in reason


@pytest.mark.parametrize("override,expect", [
    ({"embeddings": {"provider": "ollama", "model": "nomic-embed-text"}}, "embedding model"),
    ({"splitter": {"chunk_size": 500}}, "splitter"),
    ({"splitter": {"chunk_overlap": 50}}, "splitter"),
    ({"splitter": {"mode": "recursive"}}, "splitter"),
])
def test_stale_on_config_change(tmp_path, good_docs, cfg, override, expect):
    p = _paths(tmp_path, good_docs)
    build_index(cfg, **p)
    base = {"embeddings": {"provider": "fake"}}
    for k, v in override.items():
        base[k] = {**base.get(k, {}), **v}
    cfg2 = load_config(overrides=base)
    stale, reason = is_stale(cfg2, **p)
    assert stale and expect in reason


def test_stale_on_schema_change(tmp_path, good_docs, cfg):
    p = _paths(tmp_path, good_docs)
    build_index(cfg, **p)
    mpath = p["index_dir"] / "manifest.json"
    m = json.loads(mpath.read_text())
    m["schema_version"] = 0
    mpath.write_text(json.dumps(m))
    stale, reason = is_stale(cfg, **p)
    assert stale and "schema" in reason


def test_get_or_build_loads_then_rebuilds(tmp_path, good_docs, cfg):
    p = _paths(tmp_path, good_docs)
    assert get_or_build_index(cfg, **p).built is True
    st = get_or_build_index(cfg, **p)
    assert st.built is False and st.vectorstore is not None and st.chunks
    assert get_or_build_index(cfg, force=True, **p).built is True
    (good_docs / "notes.txt").write_text("changed\n", encoding="utf-8")
    assert get_or_build_index(cfg, **p).built is True


def test_empty_docs_dir(tmp_path, cfg):
    (tmp_path / "docs").mkdir()
    st = build_index(cfg, index_dir=tmp_path / "index", docs_dir=tmp_path / "docs")
    assert st.vectorstore is None and st.stale_reason == "no documents to index"


@pytest.mark.integration
def test_real_embeddings_reload_same_results(tmp_path, good_docs):
    ollama_models_or_skip(["nomic-embed-text"])
    cfg = load_config()
    p = _paths(tmp_path, good_docs)
    st = build_index(cfg, **p)
    q = "Which Python version is required on Windows?"
    ids = _query_ids(st.vectorstore, q)
    assert _ids_in_subprocess("ollama", p["index_dir"], q) == ids
    top = st.vectorstore.similarity_search(q, k=1)[0]
    assert "3.11" in top.page_content
