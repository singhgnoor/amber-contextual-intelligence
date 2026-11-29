"""Ported RAG pieces: loader (file + line provenance), fallback splitter, FAISS index, literal check,
sentence splitting with [n] citations, and the grounding checker with a stub detector."""

from __future__ import annotations

import numpy as np
import pytest

from amber_site.rag.grounding.checker import GroundingChecker
from amber_site.rag.grounding.lettuce import StubDetector, spans_for_phrases
from amber_site.rag.grounding.literals import code_in, extract_literals, literal_check
from amber_site.rag.grounding.policy import decide, finalize
from amber_site.rag.grounding.sentences import parse_labels, prepare
from amber_site.rag.grounding.types import Source
from amber_site.rag.loader import SkipFile, decode_text, load_folder
from amber_site.rag.splitter import split_file, split_spans
from amber_site.rag.vectors import VectorIndex

SPEC = Source("1", "26 24 13 §2.3.C Switchboards shall have a short-circuit current rating of not less than 50 kA "
                   "symmetrical at 480 V.")
DECISION = Source("2", "Site manager: We'll take the 35 kA switchboard we have in stock for SB-2.")


# ------------------------------------------------------------------ loader / splitter

def test_loader_keeps_lines_and_skips_bad_files(tmp_path):
    (tmp_path / "a.md").write_bytes(b"line one\r\nline two\nline three\n")  # bytes: write_text adds \r on Windows
    (tmp_path / "b.bin").write_bytes(b"\x00\x01")
    (tmp_path / "c.txt").write_bytes(b"")
    docs, report = load_folder(tmp_path, tmp_path)
    assert [d.rel_path for d in docs] == ["a.md"]
    src = docs[0]
    assert "\r" not in src.text and src.n_lines == 3
    assert src.line_at(src.text.index("line three")) == 3
    assert {r for _, r in report.skipped} == {"unsupported extension '.bin'", "empty file (0 bytes)"}
    with pytest.raises(SkipFile):
        decode_text(b"ab\x00cd")


def test_splitter_respects_size_overlap_and_lines(tmp_path):
    paras = [f"Paragraph {i}. " + "word " * 40 for i in range(12)]
    (tmp_path / "notes.md").write_text("\n\n".join(paras), encoding="utf-8")
    src = load_folder(tmp_path, tmp_path)[0][0]
    pieces = split_file(src, size=300, overlap=60)
    assert len(pieces) > 3
    assert all(len(p.text) <= 300 for p in pieces)
    assert all(src.text[p.start:p.end] == p.text for p in pieces)
    assert pieces[0].start_line == 1 and pieces[-1].end_line == src.n_lines
    joined = "".join(src.text[a:b] for a, b in split_spans(src.text, 300, 60))
    assert all(p.split(".")[0] in joined for p in paras)  # nothing is lost
    with pytest.raises(ValueError):
        split_spans("x", 10, 10)


# ------------------------------------------------------------------ FAISS

def test_vector_index_cosine_ranking_and_filter():
    vecs = np.array([[1, 0, 0], [0.9, 0.1, 0], [0, 1, 0], [-1, 0, 0]], dtype=np.float32)
    idx = VectorIndex.build(["a", "b", "c", "d"], vecs, "m", "k")
    hits = idx.search([2, 0, 0], k=3)
    assert [h[0] for h in hits] == ["a", "b", "c"]
    assert hits[0][1] == pytest.approx(1.0) and hits[2][1] == pytest.approx(0.0)
    assert [h[0] for h in idx.search([1, 0, 0], k=2, allowed={"c", "d"})] == ["c", "d"]
    with pytest.raises(ValueError):
        idx.search([1, 0], k=1)


# ------------------------------------------------------------------ literals / sentences

def test_literals_cover_site_codes():
    codes, numbers = extract_literals("SB-2 (VLX-SB3000-50, PO-1042) must meet 26 24 13 §2.3.C: 50 kA on 2026-11-12.")
    assert {"SB-2", "VLX-SB3000-50", "PO-1042", "26 24 13 §2.3.C", "2026-11-12"} <= set(codes)
    assert numbers == ["50"]
    assert code_in("SB-2", "take the board for S B 2 now") and not code_in("SB-2", "SB-20 and SB-1")
    assert not literal_check("SB-1 needs 50 kA.", [SPEC.text, DECISION.text])[0]
    assert literal_check("SB-2 gets a 35 kA board.", [DECISION.text]) == (True, [])
    assert literal_check("It must be at least 50 kA.", [SPEC.text]) == (True, [])
    assert literal_check("It must be at least 5 kA.", [SPEC.text]) == (False, ["5 kA"])
    assert literal_check("It must be at least 50 kV.", [SPEC.text]) == (False, ["50 kV"])  # unit matters
    assert literal_check("At most 50 kA is allowed.", [SPEC.text])[1] == ["'at most 50 kA' (the source says at least)"]
    assert literal_check("Chillers need at least 50 kA.", [SPEC.text])[1] == ["'Chillers'"]
    assert literal_check("Keep 1200 mm clear.", ["a clear working space of not less than 1.2 m"]) == (True, [])
    assert literal_check("SB-2 is rated 50 kA.", [SPEC.text, "SB-2,switchboard"]) == (True, [])  # no comparison claimed


def test_sentence_split_keeps_citations_and_clause_numbers():
    ans = "Spec 26 24 13 §2.3.C requires 50 kA [1]. The site chose 35 kA [2][1]. Here is why:"
    sents, clean = prepare(ans)
    assert [s.labels for s in sents] == [["1"], ["2", "1"], []]
    assert sents[0].clean == "Spec 26 24 13 §2.3.C requires 50 kA."
    assert [s.is_factual for s in sents] == [True, True, False]
    assert clean[sents[1].clean_start:sents[1].clean_end] == sents[1].clean
    assert parse_labels("x [1, 3] y [3]") == ["1", "3"]


# ------------------------------------------------------------------ checker / policy

def test_checker_accepts_supported_answer():
    det = StubDetector()
    ans = "Switchboards need at least 50 kA [1]. The site chose a 35 kA board for SB-2 [2]."
    ver = GroundingChecker(det).check("Why?", ans, [SPEC, DECISION])
    assert [s.verdict for s in ver.sentences] == ["supported", "supported"]
    assert ver.risk == 0.0 and decide(ver) == "accept"
    assert len(det.calls) == 1  # C3 skipped when everything passed C2


def test_checker_corrects_a_wrong_citation():
    ans = "The site chose a 35 kA board for SB-2 [1]."
    ver = GroundingChecker(StubDetector()).check("Why?", ans, [SPEC, DECISION])
    s = ver.sentences[0]
    assert s.verdict == "mis_cited" and s.corrected_labels == ["2"]
    assert decide(ver) == "flag"
    assert finalize(ans, ver, "flag").text == "The site chose a 35 kA board for SB-2 [2]."


def test_checker_rejects_invented_value_and_unknown_citation():
    det = StubDetector(spans_for_phrases("600 V", "was approved"))
    ans = "Switchboards need 50 kA at 600 V [1]. SB-2 was approved [7]."
    ver = GroundingChecker(det).check("Why?", ans, [SPEC, DECISION])
    assert [s.verdict for s in ver.sentences] == ["unsupported", "unsupported"]
    assert any("600" in r for r in ver.sentences[0].reasons)
    assert any("invalid citation 7" in r for r in ver.sentences[1].reasons)
    assert ver.risk >= 0.9 and decide(ver) == "remove"
    assert finalize(ans, ver, "remove").text is None


def test_checker_without_detector_is_never_verified():
    ans = "Switchboards need at least 50 kA [1]."
    ver = GroundingChecker(None, "model not downloaded").check("Why?", ans, [SPEC])
    assert ver.sentences[0].verdict == "supported"
    assert ver.detector.startswith("unavailable") and decide(ver) == "flag"
