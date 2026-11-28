from rag_assistant.ingest import SCANNED_WARNING, decode_text, load_documents, SkipFile

import pytest

from conftest import PDF_SENTINELS

SMALL_LIMIT_MB = 0.004  # ~4 KB: big.txt (5000 B) is over it, the good fixtures are under it


def _ingest(root, cfg, max_mb=SMALL_LIMIT_MB):
    ic = cfg.ingest.model_copy(update={"max_file_mb": max_mb})
    return load_documents(root, ic)


# AC-1.1: PDF pages are 1-based and match sentinel words
def test_pdf_pages_are_one_based(good_docs, cfg):
    docs, report = _ingest(good_docs, cfg)
    pdf_docs = [d for d in docs if d.metadata["file_type"] == "pdf"]
    assert len(pdf_docs) == 3
    assert report.total_pages == 3
    for d in pdf_docs:
        page = d.metadata["page"]
        assert page in (1, 2, 3)
        assert PDF_SENTINELS[page - 1] in d.page_content
        for i, s in enumerate(PDF_SENTINELS):
            if i != page - 1:
                assert s not in d.page_content
        assert d.metadata["start_line"] is None and d.metadata["end_line"] is None
        assert d.metadata["filename"] == "manual.pdf"


# AC-1.2: text files carry filename/source and true line ranges
def test_text_metadata_and_lines(good_docs, cfg):
    docs, report = _ingest(good_docs, cfg)
    by_src = {d.metadata["source"]: d for d in docs if d.metadata["file_type"] != "pdf"}
    assert set(by_src) == {"guides/install.md", "notes.txt", "src/app.py"}
    for src, d in by_src.items():
        raw = (good_docs / src).read_text(encoding="utf-8")
        lines = raw.splitlines()
        assert d.metadata["filename"] == src.split("/")[-1]
        assert d.metadata["start_line"] == 1
        assert d.metadata["end_line"] == len(lines)
        assert d.page_content.splitlines() == lines
        assert len(d.metadata["file_sha256"]) == 64
    assert by_src["guides/install.md"].metadata["file_type"] == "md"
    assert by_src["notes.txt"].metadata["file_type"] == "txt"
    assert by_src["src/app.py"].metadata["file_type"] == "code"
    assert by_src["src/app.py"].metadata["language"] == "python"
    assert sorted(report.files_ok) == ["guides/install.md", "manual.pdf", "notes.txt", "src/app.py"]


# AC-1.3: bad files are skipped with reasons, the run continues
def test_bad_files_skipped_with_reason(mixed_docs, cfg):
    root, expected = mixed_docs
    docs, report = _ingest(root, cfg)
    skipped = dict(report.skipped)
    for src, reason_part in expected.items():
        if src == "scanned.pdf":
            continue  # covered by AC-1.4
        assert src in skipped, f"{src} not skipped"
        assert reason_part in skipped[src].lower(), skipped[src]
    # the good files still made it through
    assert {"guides/install.md", "manual.pdf", "notes.txt", "src/app.py"} <= set(report.files_ok)
    assert docs


# AC-1.4: a text-less PDF produces the scanned warning
def test_scanned_pdf_warning(mixed_docs, cfg):
    root, _ = mixed_docs
    _, report = _ingest(root, cfg)
    warns = [(s, m) for s, m in report.warnings if s == "scanned.pdf"]
    assert warns and warns[0][1] == SCANNED_WARNING
    assert "scanned.pdf" not in report.files_ok


def test_decode_fallbacks():
    assert decode_text("héllo\r\nworld".encode("utf-8")) == "héllo\nworld"
    assert decode_text("﻿bom".encode("utf-8")) == "bom"
    assert decode_text("caf\xe9".encode("cp1252")) == "café"
    with pytest.raises(SkipFile):
        decode_text(b"\x81\x8d\x8f")


def test_missing_docs_dir(tmp_path, cfg):
    docs, report = load_documents(tmp_path / "nope", cfg.ingest)
    assert docs == [] and report.files_ok == []
