"""AC-5.1 … AC-5.3: verbatim excerpts, no dangling [S#], page vs line display."""

import random

import pytest

from rag_assistant.attribution import build_attributions, chunk_units, format_location, select_excerpt, source_title
from rag_assistant.chunking import chunk_documents
from rag_assistant.citations import label_chunks, parse_labels
from rag_assistant.generate import RAGPipeline
from rag_assistant.grounding.checker import GroundingChecker
from rag_assistant.grounding.lettuce import StubDetector
from rag_assistant.ingest import load_documents

from fakes import FOUR_CHUNKS, FakeChat, FixedRetriever, KeywordEmbeddings, doc

LONG = ("This is a deliberately long sentence that keeps going " * 12).strip() + ". Short tail sentence here."


def _fixture_pairs(good_docs, cfg, size=200):
    docs, _ = load_documents(good_docs, cfg.ingest)
    chunks = chunk_documents(docs, cfg.splitter.model_copy(update={"chunk_size": size, "chunk_overlap": 20}))
    return [(c, 0.9 - 0.01 * i) for i, c in enumerate(chunks)]


def _random_answer(rng, chunks, n_labels):
    parts = []
    for _ in range(rng.randint(1, 4)):
        c = rng.choice(chunks)
        units = chunk_units(c.page_content)
        a, b = rng.choice(units)
        sent = c.page_content[a:b].replace("\n", " ").rstrip(".")
        if rng.random() < 0.3:
            sent = "Bananas are grown in 42 tropical countries"
        lab = rng.choice([f"S{rng.randint(1, n_labels)}", f"S{n_labels + 3}", None])
        parts.append(sent + (f" [{lab}]." if lab else "."))
    return " ".join(parts)


# AC-5.1 and AC-5.2, property-style over many generated answers
@pytest.mark.parametrize("grounding", [True, False])
def test_excerpts_verbatim_and_no_dangling_labels(good_docs, cfg, grounding):
    rng = random.Random(7)
    pairs = _fixture_pairs(good_docs, cfg) + [(doc(LONG, "long.md", 99), 0.95)]
    n = 0
    for trial in range(60):
        sample = rng.sample(pairs, 4)
        chunks = [d for d, _ in sample]
        answer = _random_answer(rng, chunks, 4)
        c = cfg.model_copy(deep=True)
        c.grounding.enabled = grounding
        c.grounding.max_retries = 0
        checker = GroundingChecker(c.grounding, StubDetector(), KeywordEmbeddings()) if grounding else None
        p = RAGPipeline(c, FixedRetriever(sample), FakeChat([answer]), checker)
        a = p.ask("question")
        by_label = {s.label: s for s in a.sources}
        for s in a.sources:
            assert s.excerpt in s.text, (trial, s.label)
            assert 0 < len(s.excerpt) <= 300
        if a.status in ("answered", "answered_flagged"):
            for lab in parse_labels(a.text):
                assert lab in by_label, (trial, a.text)
                assert by_label[lab].cited
            n += 1
    assert n > 10


def test_long_sentence_excerpt_is_clipped_verbatim():
    ex = select_excerpt(LONG, ["deliberately long sentence keeps going"])
    assert ex in LONG and len(ex) <= 300
    assert select_excerpt(LONG, ["short tail sentence"]) == "Short tail sentence here."


def test_excerpt_picks_most_similar_sentence():
    text = "Logs are rotated weekly.\nThe default port is 8080.\nBackups run nightly at 2am."
    assert select_excerpt(text, ["The server listens on port 8080 by default."]) == "The default port is 8080."
    assert select_excerpt(text, []) == text[:300]  # uncited: start of the chunk


def test_excerpt_with_semantic_support():
    from rag_assistant.grounding.heuristics import SemanticSupport

    text = "Logs are rotated weekly.\nThe default port is 8080.\nBackups run nightly at 2am."
    sem = SemanticSupport(KeywordEmbeddings())
    assert select_excerpt(text, ["Backups run nightly"], sem) == "Backups run nightly at 2am."


def test_corrected_citation_attribution(cfg):
    c = cfg.model_copy(deep=True)
    checker = GroundingChecker(c.grounding, StubDetector(), KeywordEmbeddings())
    p = RAGPipeline(c, FixedRetriever(FOUR_CHUNKS),
                    FakeChat(["Install it with `pip install foo-cli` from a virtual environment [S1]."]), checker)
    a = p.ask("q")
    s1, s2 = a.sources[0], a.sources[1]
    assert not s1.cited and s2.cited
    assert "pip install foo-cli" in s2.excerpt
    assert s1.excerpt == s1.text[:300]


# AC-5.3
def test_page_vs_lines_display():
    srcs = build_attributions(label_chunks(FOUR_CHUNKS), "Backups use AES-256 [S4]. Needs 3.11 [S1].")
    pdf = [s for s in srcs if s.filename == "manual.pdf"][0]
    md = [s for s in srcs if s.filename == "install.md"][0]
    assert format_location(pdf) == "page 2" and "page 2" in source_title(pdf)
    assert format_location(md) == f"lines {md.start_line}–{md.end_line}"
    assert "lines" in source_title(md) and "cited ✓" in source_title(md)
    assert "page" not in format_location(md) and "lines" not in format_location(pdf)


def test_not_found_has_no_cited_sources(cfg):
    srcs = build_attributions(label_chunks(FOUR_CHUNKS), "")
    assert not any(s.cited for s in srcs)
    assert all(s.excerpt == s.text[:300] for s in srcs)
