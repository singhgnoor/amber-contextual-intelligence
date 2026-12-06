"""Site eval: install checks and RFIs through the real services, scored on what the person on site sees.

    uv run python eval/run_eval.py --suite site                       # replay: runs what has recorded responses
    OPENAI_API_KEY=... AMBER_RECORD=1 uv run python eval/run_eval.py --suite site   # live, and saves the responses

Metrics:
  outcome accuracy    the first finding's status (installed / wrong_item / against_decision / ...) or the RFI's
                      status and who answered it, as labelled
  handoff accuracy    needs_human as labelled
  confidently wrong   a wrong outcome with needs_human = false (the number to keep at 0)
  false flags         a flag code the case forbids was opened
  needs a key         cases that couldn't run without a live model (a photo or answer with no recorded response);
                      they are listed, never counted as passed or failed
"""

from __future__ import annotations

import shutil
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

from amber_site import services as S
from amber_site.db import rows

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = "alpha-l3"
CASES = BACKEND / "eval" / "site_cases.yaml"
JUDGE_CASES = BACKEND / "eval" / "judge_cases.yaml"  # the Judge Pack: new inputs the demo never used


def load_cases(path: Path = CASES) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _setup(case: dict[str, Any]) -> None:
    for step in case.get("setup") or []:
        if step in ("seed_captures", "seed_captures_and_photos"):
            S.seed_demo_captures(PROJECT, include_photos=step == "seed_captures_and_photos")
        elif isinstance(step, dict) and "approve" in step:
            el = f"{PROJECT}:{step['element']}"
            acts = [a for a in S.list_actions(PROJECT)["result"]["actions"] if a["type"] == step["approve"]
                    and S.one(S.get_app().conn, "SELECT 1 FROM decisions WHERE id = ? AND element_id = ?", (a["decision_id"], el))]
            if not acts:
                raise RuntimeError(f"setup: no draft {step['approve']} action for {step['element']}")
            S.decide_action(acts[0]["id"], "approve", "CONSULTANT_ELEC")
        else:
            raise ValueError(f"unknown setup step {step}")


def _run(case: dict[str, Any]) -> dict[str, Any]:
    inp = case["input"]
    if inp["kind"] == "install_check":
        photos = [((BACKEND / "projects" / PROJECT / p).read_bytes(), Path(p).name, "image/jpeg") for p in inp["photos"]]
        return S.log_install_check(project_id=PROJECT, zone=inp.get("zone"), x=inp.get("x"), y=inp.get("y"),
                                   element=inp.get("element"), photos=photos, reported_by_role="FOREMAN_ELEC",
                                   client_check_id=f"eval-{case['id']}", uploaded_via="eval")
    if inp["kind"] == "rfi":
        return S.raise_rfi(project_id=PROJECT, question=inp["question"], element=inp.get("element"), zone=inp.get("zone"),
                           raised_by_role="SITE_ENGINEER", client_rfi_id=f"eval-{case['id']}", trigger="eval")
    if inp["kind"] == "note":
        return S.ingest_capture(project_id=PROJECT, kind="text", text=inp["text"], zone_code=inp.get("zone"),
                                captured_at=inp.get("captured_at"), client_capture_id=f"eval-{case['id']}",
                                title=f"Judge pack {case['id']}", uploaded_via="eval")
    raise ValueError(f"unknown input kind {inp['kind']}")


def _open_flag_codes(app: S.App) -> set[str]:
    return {r["code"] for r in rows(app.conn, "SELECT code FROM flags WHERE project_id = ? AND status = 'open'", (PROJECT,))}


def score(case: dict[str, Any], res: dict[str, Any], flags: set[str], live: bool) -> dict[str, Any]:
    exp, errors, got = case["expect"], [], {}
    out: dict[str, Any] = {"id": case["id"], "title": case.get("title"), "kind": case["input"]["kind"],
                           "cost_usd": res.get("cost_usd") or 0.0, "latency_ms": res.get("latency_ms")}
    if case["input"]["kind"] == "note":
        cap = res["result"]["capture"]
        got = {"status": cap["status"], "decisions": len(res["result"]["decisions"]),
               "flags": sorted({f["code"] for f in res["result"]["flags"]})}
        if not live and cap["status"] == "not_read":
            return {**out, "needs_key": "no recorded model reading for this note", "errors": []}
        if cap["status"] != "processed":
            errors.append(f"capture {cap['status']}: {cap.get('error')}")
        if exp.get("flags_include_any") and not set(exp["flags_include_any"]) & flags:
            errors.append(f"none of {exp['flags_include_any']} opened")
    elif case["input"]["kind"] == "install_check":
        f = (res["result"]["findings"] or [{}])[0]
        got = {"status": f.get("status"), "tag": f.get("tag"), "severity": f.get("severity")}
        if not live and f.get("status") == "not_processed":
            return {**out, "needs_key": "no recorded reading for this photo", "errors": []}
        for k in ("status", "tag", "severity"):
            if k in exp and got[k] != exp[k]:
                errors.append(f"{k}: got {got[k]}, want {exp[k]}")
    else:
        rfi = res["result"]["rfi"]
        got = {"status": rfi["status"], "answered_by": rfi.get("amber_answer_by"), "amber_status": rfi.get("amber_status"),
               "raised_to": [x["to_role"] for x in rfi.get("raises") or []]}
        if not live and rfi.get("amber_status") == "unavailable" and exp.get("status") == "answered":
            return {**out, "needs_key": "no recorded model answer for this question", "errors": []}
        if got["status"] != exp["status"]:
            errors.append(f"status: got {got['status']} ({got['amber_status']}), want {exp['status']}")
        if "answered_by" in exp and got["answered_by"] != exp["answered_by"]:
            errors.append(f"answered_by: got {got['answered_by']}, want {exp['answered_by']}")
        text = rfi.get("final_answer") or ""
        errors += [f"answer lacks {s!r}" for s in exp.get("answer_contains", []) if s not in text]
        if exp.get("answer_contains_any") and not any(s.lower() in text.lower() for s in exp["answer_contains_any"]):
            errors.append(f"answer mentions none of {exp['answer_contains_any']}")
        if "raised_to" in exp and exp["raised_to"] not in got["raised_to"]:
            errors.append(f"not raised to {exp['raised_to']}")
    outcome_ok = not errors
    missing = [c for c in exp.get("flags_include", []) if c not in flags]
    false_flags = [c for c in exp.get("flags_exclude", []) if c in flags]
    errors += [f"flag {c} not opened" for c in missing] + [f"false flag {c}" for c in false_flags]
    handoff_ok = "needs_human" not in exp or bool(res["needs_human"]) == exp["needs_human"]
    if not handoff_ok:
        errors.append(f"needs_human: got {res['needs_human']}, want {exp['needs_human']}")
    return {**out, "got": got, "needs_human": res["needs_human"], "needs_human_reason": res.get("needs_human_reason"),
            "outcome_ok": outcome_ok, "handoff_ok": handoff_ok, "false_flags": false_flags,
            "confidently_wrong": (not outcome_ok) and not res["needs_human"], "errors": errors}


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    ran = [r for r in results if "needs_key" not in r]

    def ratio(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None
    costs = [r["cost_usd"] for r in ran]
    lats = [r["latency_ms"] for r in ran if r.get("latency_ms")]
    return {
        "cases": len(results), "ran": len(ran), "needs_key": [r["id"] for r in results if "needs_key" in r],
        "cases_fully_correct": sum(1 for r in ran if not r["errors"]),
        "outcome_accuracy": ratio(sum(r.get("outcome_ok", False) for r in ran), len(ran)),
        "handoff_accuracy": ratio(sum(r.get("handoff_ok", False) for r in ran), len(ran)),
        "confidently_wrong": sum(1 for r in ran if r.get("confidently_wrong")),
        "false_flags": sum(len(r.get("false_flags", [])) for r in ran),
        "cost_usd_total": round(sum(costs), 5),
        "latency_ms_median": int(statistics.median(lats)) if lats else None,
    }


def run_site(only: set[str] | None = None, path: Path = CASES) -> dict[str, Any]:
    import run_eval as E
    cases = [c for c in load_cases(path) if not only or c["id"] in only]
    root = Path(tempfile.mkdtemp(prefix="amber-site-eval-"))
    results, meta = [], {}
    try:
        for case in cases:
            app = E.new_app(root / case["id"])
            live = app.settings.llm_mode == "openai"
            meta = {"llm_mode": app.settings.llm_mode, "models": app.llm.models}
            t0 = time.perf_counter()
            try:
                _setup(case)
                res = _run(case)
                r = score(case, res, _open_flag_codes(app), live)
            except Exception as exc:  # a crash is a failed case, not a failed eval
                r = {"id": case["id"], "title": case.get("title"), "kind": case["input"]["kind"], "cost_usd": 0.0,
                     "latency_ms": int((time.perf_counter() - t0) * 1000), "errors": [f"crashed: {type(exc).__name__}: {exc}"]}
            app.conn.close()
            results.append(r)
            mark = "key" if "needs_key" in r else ("ok " if not r["errors"] else "ERR")
            print(f"{mark} {r['id']} {(r.get('title') or '')[:66]:<66} {'; '.join(r['errors']) or r.get('needs_key', '')}"[:200])
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return {"meta": meta, "summary": summarise(results), "results": results}


def site_markdown(res: dict[str, Any], started: str) -> str:
    s = res["summary"]
    lines = [f"# {res.get('title', 'Site eval')} {started}", "", f"Mode: {res['meta'].get('llm_mode')}  ", f"Models: {res['meta'].get('models')}", "",
             "| Metric | Value |", "|---|---|"]
    lines += [f"| {k} | {', '.join(v) if isinstance(v, list) else v} |" for k, v in s.items()]
    lines += ["", "| Case | Title | Result | Got | Needs a person | Notes |", "|---|---|---|---|---|---|"]
    for r in res["results"]:
        if "needs_key" in r:
            lines.append(f"| {r['id']} | {r['title']} | needs a key | | | {r['needs_key']} |")
            continue
        got = ", ".join(f"{k}={v}" for k, v in (r.get("got") or {}).items() if v not in (None, []))
        lines.append(f"| {r['id']} | {r['title']} | {'ok' if not r['errors'] else 'FAIL'} | {got} | "
                     f"{r.get('needs_human_reason') or ('no' if r.get('needs_human') is False else '')} | {'; '.join(r['errors'])} |")
    return "\n".join(lines) + "\n"
