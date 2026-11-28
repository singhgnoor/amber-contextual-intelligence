"""Judge parsers, label rules, independence from the product (PROTOCOL §4–§5), label app, report."""

import ast
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from eval.judges import abstention_label, guardian_judge, ragas_judge, reference

ROOT = Path(__file__).resolve().parents[1]


def item(**kw):
    base = {"blind_id": "b1", "question_id": "q001", "question": "Q?", "answerable": True,
            "reference_answer": "ref", "context": [{"label": "S1", "text": "ctx", "cited": True, "source": "a.md",
                                                     "page": None, "start_line": 1, "end_line": 2}],
            "answer": "Ans [S1].", "abstention": False, "system_error": False}
    base.update(kw)
    return base


def lp(tok, p_yes):
    return [{"token": "<", "logprob": 0.0}, {"token": "score", "logprob": 0.0}, {"token": ">", "logprob": 0.0},
            {"token": f" {tok}", "logprob": math.log(max(p_yes if tok == 'yes' else 1 - p_yes, 1e-12)),
             "top_logprobs": [{"token": " yes", "logprob": math.log(max(p_yes, 1e-12))},
                              {"token": " no", "logprob": math.log(max(1 - p_yes, 1e-12))}]}]


# -- Guardian parser ----------------------------------------------------------------------------
@pytest.mark.parametrize("content,logprobs,verdict,p,how", [
    ("\n<score> yes </score>", lp("yes", 0.9), "yes", 0.9, "logprobs"),
    ("\n<score> no </score>", lp("no", 0.2), "no", 0.2, "logprobs"),
    ("<think>reasoning ... maybe yes</think>\n<score>no</score>", None, "no", 0.0, "verdict-only"),
    ("<score>YES</score>", None, "yes", 1.0, "verdict-only"),
    ("I cannot decide.", None, None, None, "unparsed"),
    ("", [], None, None, "unparsed"),
])
def test_guardian_parse(content, logprobs, verdict, p, how):
    r = guardian_judge.parse_response(content, logprobs)
    assert r["verdict"] == verdict and r["parse"] == how
    assert (r["p_ungrounded"] is None and p is None) or r["p_ungrounded"] == pytest.approx(p, abs=1e-6)


def test_guardian_messages_follow_template():
    m = guardian_judge.build_messages(item(context=[{"text": "a"}, {"text": "b"}]))
    assert [x["role"] for x in m] == ["system", "document", "document", "user", "assistant"]
    assert m[0]["content"] == "groundedness"


def test_guardian_judge_item(monkeypatch):
    monkeypatch.setattr(guardian_judge, "call", lambda it, url: {"message": {"content": "<score> yes </score>"},
                                                                 "logprobs": lp("yes", 0.7)})
    r = guardian_judge.judge_item(item(), "http://127.0.0.1:11434")
    assert r["label"] == "hallucinated" and r["scores"]["p_ungrounded"] == pytest.approx(0.7)
    monkeypatch.setattr(guardian_judge, "call", lambda it, url: {"message": {"content": "<score> no </score>"},
                                                                 "logprobs": lp("no", 0.4)})
    assert guardian_judge.judge_item(item(), "x")["label"] == "faithful"  # 0.4 <= 0.5
    monkeypatch.setattr(guardian_judge, "call", lambda it, url: {"message": {"content": "??"}})
    assert guardian_judge.judge_item(item(), "x")["label"] == "judge_error"
    # abstentions are not sent to the model
    monkeypatch.setattr(guardian_judge, "call", lambda it, url: pytest.fail("should not be called"))
    assert guardian_judge.judge_item(item(abstention=True, answerable=False), "x")["label"] == "correct_abstention"


# -- label rules --------------------------------------------------------------------------------
def test_abstention_rule():
    assert abstention_label(item(abstention=True, answerable=True)) == "over_refusal"
    assert abstention_label(item(abstention=True, answerable=False)) == "correct_abstention"
    assert abstention_label(item()) is None


@pytest.mark.parametrize("kw,faith,expected", [
    ({}, 1.0, "faithful"), ({}, 0.75, "hallucinated"), ({}, None, "judge_error"),
    ({"answerable": False}, 1.0, "hallucinated"),
    ({"abstention": True}, None, "over_refusal"), ({"abstention": True, "answerable": False}, None, "correct_abstention"),
])
def test_ragas_label_rule(kw, faith, expected):
    assert ragas_judge.label_from_scores(item(**kw), faith) == expected


def test_ragas_nan_handling():
    assert ragas_judge._nan(float("nan")) is None and ragas_judge._nan("x") is None and ragas_judge._nan(0.5) == 0.5


def test_reference_judge():
    q = {"key_facts": ["--inexact"], "type": "answerable"}
    r = reference.judge_item(item(answer="Use `uv sync --inexact` [S1]."), q)
    assert r["label"] == "faithful" and r["scores"]["key_fact_accuracy"] == 1
    assert reference.judge_item(item(answer="Use --exact."), q)["scores"]["key_fact_accuracy"] == 0
    assert reference.judge_item(item(answerable=False), {"key_facts": []})["label"] == "hallucinated"
    assert reference.judge_item(item(abstention=True, answerable=False), {"key_facts": []})["label"] == "correct_abstention"


# -- independence: LettuceDetect / product checker never used by judges --------------------------
FORBIDDEN = ("lettucedetect", "rag_assistant.grounding", "rag_assistant.retrieval", "rag_assistant.embeddings",
             "rag_assistant.generate", "rag_assistant.factory")


def test_judges_static_imports():
    files = list((ROOT / "eval" / "judges").glob("*.py")) + [ROOT / "eval" / "judge.py", ROOT / "eval" / "report.py",
                                                             ROOT / "eval" / "stats.py", ROOT / "eval" / "label_app.py"]
    for f in files:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not n.startswith(FORBIDDEN), f"{f.name} imports {n}"
        assert "nomic-embed-text\"" not in f.read_text(encoding="utf-8") or f.name == "judge.py"  # only to unload it


def test_judges_runtime_imports():
    code = ("import sys, json; import eval.judge, eval.report, eval.judges.guardian_judge, eval.judges.ragas_judge, "
            "eval.judges.reference; print(json.dumps([m for m in sys.modules if m.startswith(%r)]))" % (FORBIDDEN,))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(ROOT), timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert json.loads(r.stdout.strip().splitlines()[-1]) == []


def test_judge_models_are_not_llama():
    assert "llama" not in ragas_judge.JUDGE_MODEL and "llama" not in guardian_judge.MODEL
    assert "nomic" not in ragas_judge.EMBED_MODEL


# -- label app ---------------------------------------------------------------------------------------
def test_label_app_records_labels(tmp_path, monkeypatch):
    import eval.blind as blind_mod
    from streamlit.testing.v1 import AppTest

    from eval_fixtures import write_fake_run

    monkeypatch.setattr(blind_mod, "RESULTS", tmp_path)
    write_fake_run(tmp_path, "t3", n=2)
    blind_mod.blind("t3")
    at = AppTest.from_file(str(ROOT / "eval" / "label_app.py"), default_timeout=60)
    at.session_state["_results_dir"] = str(tmp_path)
    at.run()
    assert not at.exception
    assert any("Item 1 of 4" in c.value for c in at.caption)
    at.radio[0].set_value("hallucinated")
    at.text_input[0].input("claim X unsupported")
    [b for b in at.button if b.label.startswith("Save")][0].click()
    at.run()
    assert not at.exception
    rows = list(csv.DictReader((tmp_path / "human_labels_t3.csv").open(encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["label"] == "hallucinated" and rows[0]["annotator"] == "A1"
    assert any("Item 2 of 4" in c.value for c in at.caption)


# -- report end-to-end on synthetic data -------------------------------------------------------------
def test_report_end_to_end(tmp_path, monkeypatch):
    import eval.blind as blind_mod
    import eval.judge as judge_mod
    import eval.report as report_mod

    from eval_fixtures import write_fake_run

    for m in (blind_mod, judge_mod, report_mod):
        monkeypatch.setattr(m, "RESULTS", tmp_path)
    write_fake_run(tmp_path, "t4", n=6)
    blind_mod.blind("t4")
    key = json.loads((tmp_path / "blind_key_t4.json").read_text())
    items = blind_mod.load_blind("t4")
    # synthetic judgments: KW hallucinates on every question, PROD on none
    with (tmp_path / "judgments_t4.jsonl").open("w") as f:
        for it in items:
            lab = "hallucinated" if key[it["blind_id"]]["system"] == "KW" else "faithful"
            for j in ("J1_reference", "J2_ragas", "J3_guardian"):
                f.write(json.dumps({"judge": j, "blind_id": it["blind_id"], "label": lab,
                                    "scores": {"faithfulness": 0.5 if lab == "hallucinated" else 1.0}}) + "\n")
    with (tmp_path / "human_labels_t4.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["blind_id", "annotator", "label", "note", "labelled_at"])
        w.writeheader()
        for it in items:
            if key[it["blind_id"]]["system"] in ("KW", "PROD"):
                lab = "hallucinated" if key[it["blind_id"]]["system"] == "KW" else "faithful"
                w.writerow({"blind_id": it["blind_id"], "annotator": "A1", "label": lab, "note": "", "labelled_at": "t"})
    s = report_mod.summarize("t4")
    c = s["comparisons"]["KW_vs_PROD"]["labels"]["J4_human_A1"]
    assert c["n_pairs"] == 6 and c["KW_count"] == 6 and c["PROD_count"] == 0
    assert c["mcnemar"]["p_value"] == pytest.approx(2 * 0.5 ** 6)  # 0.03125
    assert s["decision"]["basis"] == ["J4_human_A1"] and s["decision"]["claim"] is True
    assert s["judge_validation"]["J2_ragas"]["kappa"] == pytest.approx(1.0)
    assert s["systems"]["KW"]["rates"]["J4_human_A1"]["hallucination"]["count"] == 6
    md = report_mod.render_md(s)
    assert "Pre-registered decision" in md and "protocol_sha256_now" in md and "Error analysis" in md
    # no human labels -> no claim (no validated judge)
    (tmp_path / "human_labels_t4.csv").unlink()
    s2 = report_mod.summarize("t4")
    assert s2["decision"]["claim"] is False and "no statistically reliable difference" in s2["decision"]["statement"]


def test_ragas_checkpoint_resume(tmp_path, monkeypatch):
    import eval.judge as judge_mod

    monkeypatch.setattr(judge_mod, "RESULTS", tmp_path)
    monkeypatch.setattr(judge_mod, "RAGAS_BATCH", 2)
    items = [item(blind_id=f"b{i}") for i in range(5)]
    calls = []

    def fake(batch, url):
        calls.append([b["blind_id"] for b in batch])
        if len(calls) == 2:
            raise RuntimeError("interrupted")
        return [{"judge": "J2_ragas", "blind_id": b["blind_id"], "label": "faithful", "scores": {}} for b in batch]

    monkeypatch.setattr(ragas_judge, "judge_items", fake)
    with pytest.raises(RuntimeError):
        judge_mod._ragas_checkpointed("r", items, "x")
    assert (tmp_path / "judgments_r.J2.partial.jsonl").exists()
    calls.clear()
    monkeypatch.setattr(ragas_judge, "judge_items", lambda batch, url: (calls.append([b["blind_id"] for b in batch]) or
                        [{"judge": "J2_ragas", "blind_id": b["blind_id"], "label": "faithful", "scores": {}} for b in batch]))
    out = judge_mod._ragas_checkpointed("r", items, "x")
    assert [o["blind_id"] for o in out] == [f"b{i}" for i in range(5)]
    assert calls == [["b2", "b3"], ["b4"]]  # resumed after the 2 checkpointed items
    assert not (tmp_path / "judgments_r.J2.partial.jsonl").exists()
