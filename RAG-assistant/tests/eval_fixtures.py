"""Synthetic run files for the evaluation-harness tests (no models)."""

import json

from eval.common import load_questions


def write_fake_run(results_dir, run_id="t1", n=6, statuses=None):
    """Writes outputs_<run>.jsonl + run_<run>_meta.json for systems KW, PROD, ABL-1, ABL-2."""
    qs = load_questions("dev")[:n]
    recs = []
    for sysname, sid in (("KW", "keyword_assistant@1.0.0"), ("PROD", "rag_assistant@1.0.0"),
                         ("ABL-1", "ABL-1[rag_assistant@1.0.0, grounding off]"), ("ABL-2", "ABL-2[BM25 + rag_assistant@1.0.0 checks]")):
        for i, q in enumerate(qs):
            gold = q["gold_sources"][0]["source"] if q["gold_sources"] else "index.md"
            status = (statuses or {}).get((sysname, i), "answered")
            ans = ("I couldn't produce an answer I can verify from the documents." if status == "abstained_unverified"
                   else "I could not find the answer in the provided documents." if status == "not_found"
                   else f"Answer number {i} about the question [S1].")
            recs.append({
                "run_id": run_id, "system": sysname, "system_id": sid, "question_id": q["id"], "split": "dev",
                "type": q["type"], "category": q["category"], "question": q["question"], "answer": ans,
                "raw_text": ans, "status": status, "retried": sysname == "PROD" and i == 0, "notes": [],
                "invalid_citations": [], "cited_labels": ["S1"] if status == "answered" else [],
                "raw_citation_mentions": ["S1"] if status == "answered" else [],
                "context": [{"label": "S1", "chunk_id": "x:0000", "source": gold, "page": None, "start_line": 1,
                             "end_line": 3, "score": 0.8, "cited": status == "answered", "excerpt": "t", "text": "text one"},
                            {"label": "S2", "chunk_id": "y:0001", "source": "other.md", "page": None, "start_line": 1,
                             "end_line": 2, "score": 0.5, "cited": False, "excerpt": "t", "text": "text two"}],
                "verification": None, "attempts": [], "timings_ms": {"total": 1000.0 + i}, "tokens_out": 10,
                "dropped_chunks": [],
            })
    (results_dir / f"outputs_{run_id}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    meta = {"run_id": run_id, "split": "dev", "protocol_sha256": "p", "questions_sha256": "q", "config_yaml_sha256": "c",
            "product_freeze": "f", "corpus_source_sha256": "s", "model_digests": {"llama3.1:8b": "abc123def456"},
            "blocked_network_attempts": []}
    (results_dir / f"run_{run_id}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return recs
