from rag_assistant.index import build_index
from rag_assistant.retrieval import DenseRetriever

from fakes import KeywordEmbeddings


def _retriever(tmp_path, good_docs, cfg, emb=None):
    emb = emb or KeywordEmbeddings()
    st = build_index(cfg, embeddings=emb, index_dir=tmp_path / "idx", docs_dir=good_docs)
    return DenseRetriever(st.vectorstore, emb), st


def test_known_query_returns_expected_chunk(tmp_path, good_docs, cfg):
    r, _ = _retriever(tmp_path, good_docs, cfg)
    chunks, t = r.retrieve("Which Python version does Windows require?", k=4)
    assert "Python 3.11" in chunks[0].doc.page_content
    assert [c.label for c in chunks] == ["S1", "S2", "S3", "S4"]
    assert all(a.score >= b.score for a, b in zip(chunks, chunks[1:]))
    assert all(0.0 <= c.score <= 1.0 for c in chunks)
    assert set(t) == {"embed", "search"}


def test_pdf_sentinel_query(tmp_path, good_docs, cfg):
    r, _ = _retriever(tmp_path, good_docs, cfg)
    chunks, _ = r.retrieve("giraffepagetwo vault backups", k=2)
    assert chunks[0].doc.metadata["page"] == 2


def test_scores_match_langchain_relevance(tmp_path, good_docs, cfg):
    r, st = _retriever(tmp_path, good_docs, cfg)
    q = "export command CSV"
    ours = [(c.chunk_id, round(c.score, 5)) for c in r.retrieve(q, k=3)[0]]
    lc = [(d.metadata["chunk_id"], round(s, 5)) for d, s in st.vectorstore.similarity_search_with_relevance_scores(q, k=3)]
    assert ours == lc


def test_off_topic_scores_low(tmp_path, good_docs, cfg):
    r, _ = _retriever(tmp_path, good_docs, cfg)
    chunks, _ = r.retrieve("banana smoothie recipe", k=4)
    assert max(c.score for c in chunks) < cfg.retrieval.min_relevance
