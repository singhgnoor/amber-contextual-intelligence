"""AC-6.1 … AC-6.3: AppTest with injected fakes, Ollama-down message, filename sanitization."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from rag_assistant.config import load_config
from rag_assistant.generate import RAGPipeline
from rag_assistant.grounding.checker import GroundingChecker
from rag_assistant.grounding.lettuce import LETTUCE_MISSING_MSG, StubDetector
from rag_assistant.index import IndexState
from rag_assistant.ingest import IngestReport
from rag_assistant.llm import OLLAMA_DOWN_MSG
from rag_assistant.ui import NO_DOCS_MSG, IndexStatus, sanitize_filename, save_uploads

from conftest import make_test_config
from fakes import FOUR_CHUNKS, FailingRetriever, FakeChat, FixedRetriever, KeywordEmbeddings

APP = str(Path(__file__).resolve().parents[1] / "app.py")
GOOD = ("Foo CLI requires Python 3.11 or newer on Windows [S1]. "
        "Install it with `pip install foo-cli` from a virtual environment [S1].")


class FakeServices:
    def __init__(self, exists=True, stale=False, ollama_ok=True, lettuce_ok=True, answer=GOOD, retriever=None):
        self.exists, self.stale, self.ollama_ok, self.lettuce_ok = exists, stale, ollama_ok, lettuce_ok
        self.answer, self.retriever = answer, retriever
        self.built = 0
        self.llm = None

    def index_status(self, cfg):
        if not self.exists:
            return IndexStatus(False, True, "no index found")
        return IndexStatus(True, self.stale, "documents changed (added: x.md)" if self.stale else "up to date",
                           3, 12, "2026-10-10T12:00:00+00:00",
                           {"type": "auto", "chunk_size": 800, "chunk_overlap": 120})

    def build_index(self, cfg, progress):
        self.built += 1
        progress(1.0, "Embedding chunks 12/12")
        self.exists = True
        rep = IngestReport(files_ok=["a.md", "b.pdf"], skipped=[("c.exe", "unsupported extension '.exe'")])
        return IndexState(None, {}, [object()] * 12, rep, built=True)

    def ollama_status(self, cfg):
        return self.ollama_ok, {cfg.llm.active.model: self.ollama_ok, cfg.embeddings.model: self.ollama_ok}

    def lettuce_status(self, cfg):
        return (True, "cpu", "") if self.lettuce_ok else (False, "cpu", LETTUCE_MISSING_MSG)

    def pipeline(self, cfg):
        self.llm = FakeChat([self.answer])
        checker = GroundingChecker(cfg.grounding, StubDetector(), KeywordEmbeddings())
        return RAGPipeline(cfg, self.retriever or FixedRetriever(FOUR_CHUNKS), self.llm, checker)


def _run(svc) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["services"] = svc
    at.session_state["_base_cfg"] = make_test_config()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _ask(at: AppTest, q: str) -> AppTest:
    at.text_input[0].input(q)
    [b for b in at.button if b.label == "Ask"][0].click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _all_text(at) -> str:
    parts = [m.value for m in at.markdown] + [e.value for e in at.error] + [w.value for w in at.warning] + \
            [i.value for i in at.info] + [s.value for s in at.success] + [c.value for c in at.caption]
    return "\n".join(str(p) for p in parts)


# AC-6.1
def test_app_renders(cfg):
    at = _run(FakeServices())
    assert at.title[0].value.endswith("Local Documentation Assistant")
    assert any("LettuceDetect loaded" in m.value for m in at.sidebar.markdown)


def test_empty_index_message():
    at = _run(FakeServices(exists=False))
    assert any(NO_DOCS_MSG in i.value for i in at.info)
    assert [b for b in at.button if b.label == "Ask"][0].disabled


def test_question_renders_answer_markers_and_sources():
    svc = FakeServices()
    at = _ask(_run(svc), "How do I install Foo CLI on Windows?")
    text = _all_text(at)
    assert "Supported by sources" in text
    assert "✅" in text and "[S1]" in text
    labels = [e.label for e in at.expander]
    source_exp = [lab for lab in labels if lab.startswith("[S")]
    assert len(source_exp) == len(FOUR_CHUNKS)
    assert "Why this verdict?" in labels
    assert any("cited ✓" in lab for lab in source_exp)
    assert any(c.value.startswith("Timings:") for c in at.caption)
    assert len(svc.llm.calls) == 1


def test_unsupported_sentence_highlighted():
    svc = FakeServices(answer="Foo CLI requires Python 3.11 or newer on Windows [S1]. "
                              "Install it with `pip install foo-cli` [S2]. The default number of workers is 16 [S3].")
    at = _ask(_run(svc), "q")
    text = _all_text(at)
    assert "<mark" in text and "⚠️" in text
    assert "Some statements may not be supported" in text


def test_stale_index_warning():
    at = _run(FakeServices(stale=True))
    assert any("out of date" in w.value for w in at.warning)


def test_reindex_button_shows_report():
    svc = FakeServices(exists=False)
    at = _run(svc)
    [b for b in at.button if b.label == "Index / Reindex"][0].click()
    at.run()
    assert svc.built == 1
    assert any(e.label.startswith("Ingest report: 2 files, 12 chunks") for e in at.expander)


def test_chunk_size_change_shows_reindex_required():
    at = _run(FakeServices())
    at.sidebar.number_input[1].set_value(400)
    at.run()
    assert any("Reindex required" in w.value for w in at.sidebar.warning)


# AC-6.2
def test_ollama_down_friendly_message():
    svc = FakeServices(ollama_ok=False, retriever=FailingRetriever(ConnectionError("connection refused")))
    at = _run(svc)
    assert any("Ollama isn't running" in e.value for e in at.error)
    at = _ask(at, "anything")
    assert any(OLLAMA_DOWN_MSG == e.value for e in at.error)
    assert not at.exception


def test_lettuce_missing_message():
    at = _run(FakeServices(lettuce_ok=False))
    assert any(LETTUCE_MISSING_MSG in e.value for e in at.error)
    assert [b for b in at.button if b.label == "Ask"][0].disabled


# AC-6.3
EXTS = load_config().ingest.extensions


@pytest.mark.parametrize("name,expect", [
    ("../../evil.py", "evil.py"),
    ("..\\..\\windows\\evil.py", "evil.py"),
    ("C:\\Users\\x\\notes.md", "notes.md"),
    ("guide.PDF", "guide.PDF"),
    ("CON.txt", "_CON.txt"),
    ('we<ird>:name?.md', "we_ird__name_.md"),
])
def test_sanitize_ok(name, expect):
    assert sanitize_filename(name, EXTS) == (expect, None)


@pytest.mark.parametrize("name", ["tool.exe", "archive.zip", "noext", "..", "../", "a..b.py", ".md"])
def test_sanitize_rejects(name):
    safe, why = sanitize_filename(name, EXTS)
    assert safe is None and why


def test_save_uploads(tmp_path):
    class F:
        def __init__(self, name, data):
            self.name, self._d = name, data

        def getvalue(self):
            return self._d

    cfg = load_config(overrides={"ingest": {"max_file_mb": 0.001}})
    saved, rejected = save_uploads([F("../../a.md", b"# hi\n"), F("b.exe", b"MZ"), F("big.txt", b"x" * 5000)],
                                   tmp_path, cfg)
    assert saved == ["a.md"] and (tmp_path / "a.md").read_bytes() == b"# hi\n"
    assert not (tmp_path.parent / "a.md").exists()
    assert {n for n, _ in rejected} == {"b.exe", "big.txt"}
