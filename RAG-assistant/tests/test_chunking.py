from rag_assistant.chunking import (
    CHUNK_METADATA_KEYS, chunk_documents, markdown_headers, section_at, splitter_kind,
)
from rag_assistant.ingest import load_documents


def _chunks(root, cfg, **splitter):
    sc = cfg.splitter.model_copy(update=splitter)
    docs, _ = load_documents(root, cfg.ingest)
    return chunk_documents(docs, sc)


# AC-2.1
def test_chunk_size_changes_count_and_bounds(good_docs, cfg):
    counts = {}
    for size, overlap in [(120, 10), (300, 40), (800, 120)]:
        chunks = _chunks(good_docs, cfg, chunk_size=size, chunk_overlap=overlap)
        counts[(size, overlap)] = len(chunks)
        assert all(len(c.page_content) <= size for c in chunks), size
    assert counts[(120, 10)] > counts[(300, 40)] > counts[(800, 120)]
    # overlap only matters where the splitter merges pieces: use a long text file
    (good_docs / "long.txt").write_text(
        "\n".join(f"Line {i} of the long file talks about widget number {i}." for i in range(200)),
        encoding="utf-8")
    a = len(_chunks(good_docs, cfg, chunk_size=300, chunk_overlap=0))
    b = len(_chunks(good_docs, cfg, chunk_size=300, chunk_overlap=150))
    assert b > a


# AC-1.2 at chunk level: line ranges match the true positions
def test_chunk_line_ranges_match_text(good_docs, cfg):
    chunks = _chunks(good_docs, cfg, chunk_size=150, chunk_overlap=20)
    text_chunks = [c for c in chunks if c.metadata["file_type"] != "pdf"]
    assert len(text_chunks) > 5
    for c in text_chunks:
        lines = (good_docs / c.metadata["source"]).read_text(encoding="utf-8").split("\n")
        s, e = c.metadata["start_line"], c.metadata["end_line"]
        assert 1 <= s <= e <= len(lines)
        span = "\n".join(lines[s - 1:e])
        assert c.page_content in span
        chunk_lines = c.page_content.split("\n")
        assert lines[s - 1].endswith(chunk_lines[0]) or chunk_lines[0] in lines[s - 1]
        assert chunk_lines[-1] in lines[e - 1]


def test_all_metadata_keys_and_deterministic_ids(good_docs, cfg):
    a = _chunks(good_docs, cfg)
    b = _chunks(good_docs, cfg)
    assert [c.metadata["chunk_id"] for c in a] == [c.metadata["chunk_id"] for c in b]
    assert len({c.metadata["chunk_id"] for c in a}) == len(a)
    for c in a:
        assert set(CHUNK_METADATA_KEYS) <= set(c.metadata)
        sha, idx = c.metadata["chunk_id"].split(":")
        assert sha == c.metadata["file_sha256"][:16]
        assert idx == f"{c.metadata['chunk_index']:04d}"
        assert c.metadata["char_len"] == len(c.page_content)


def test_pdf_chunks_keep_pages(good_docs, cfg):
    pdf = [c for c in _chunks(good_docs, cfg) if c.metadata["file_type"] == "pdf"]
    assert sorted({c.metadata["page"] for c in pdf}) == [1, 2, 3]
    assert all(c.metadata["start_line"] is None for c in pdf)
    # chunk_index continues across pages of the same file
    assert [c.metadata["chunk_index"] for c in pdf] == list(range(len(pdf)))


def test_markdown_sections(good_docs, cfg):
    chunks = _chunks(good_docs, cfg, chunk_size=200, chunk_overlap=20)
    win = [c for c in chunks if "Python 3.11" in c.page_content]
    assert win and win[0].metadata["section"] == "Foo CLI > Installation > Windows"
    lin = [c for c in chunks if "pipx install" in c.page_content]
    assert lin[0].metadata["section"] == "Foo CLI > Installation > Linux"
    # header-only sections are merged into the following section, not emitted alone
    assert not any(c.page_content.strip() == "## Installation" for c in chunks)


def test_headers_inside_code_fences_ignored():
    text = "# Title\n\n```bash\n# not a header\n```\n\n## Real\nbody\n"
    hs = markdown_headers(text)
    assert [h[2] for h in hs] == ["Title", "Real"]
    assert section_at(hs, text.index("body")) == "Title > Real"


def test_splitter_kind():
    assert splitter_kind("auto", "md", None) == "markdown_aware"
    assert splitter_kind("auto", "code", "python") == "code_aware"
    assert splitter_kind("auto", "code", "json") == "recursive"
    assert splitter_kind("recursive", "md", None) == "recursive"
    assert splitter_kind("auto", "txt", None) == "recursive"
