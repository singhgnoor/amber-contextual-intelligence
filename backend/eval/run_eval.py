"""Run the labelled cases through the real pipeline and score them.

    OPENAI_API_KEY=... uv run python eval/run_eval.py              # live models (also what the README numbers come from)
    uv run python eval/run_eval.py --only C03,C04                   # a subset
    AMBER_LLM_MODE=replay uv run python eval/run_eval.py            # recorded responses, no key
    uv run python eval/run_eval.py --suite site                      # install checks and RFIs (eval/site_eval.py)
    uv run python eval/run_eval.py --suite watch                     # site watch: CCTV keyframes (eval/watch_eval.py)

Writes eval/results/<timestamp>.json and .md. Metrics:
  decision recall / precision  expected decisions found / produced decisions that were expected
  field accuracy               attribute, value, target room and verdict on matched decisions
  link accuracy                linked to the right element or order line (or correctly left unlinked)
  flag recall / false alarms   expected flag codes raised / forbidden flag codes raised
  handoff accuracy             needs_human as labelled
  confidently wrong            a produced item with needs_human = false that is wrong (the number to keep at 0)
  invented values              stored values that don't occur in the source transcript/reading (should be 0)
  calibration                  accuracy of matched decisions per confidence bucket
  cost / latency per case      from model_calls and run_steps
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from amber_site import services as S  # noqa: E402
from amber_site.config import Settings  # noqa: E402
from amber_site.db import one, rows  # noqa: E402
from amber_site.normalize import norm_code, parse_values, values_equal  # noqa: E402
from amber_site.vocab import convert  # noqa: E402

PROJECT = "alpha-l3"


def new_app(var_dir: Path) -> S.App:
    os.environ["AMBER_VAR_DIR"] = str(var_dir)
    app = S.App(Settings())
    S.set_app(app)
    return app


def run_input(app: S.App, case: dict[str, Any]) -> dict[str, Any]:
    inp = case["input"]
    loc = inp.get("location", {})
    # a fixed time on the project's calendar: the time is part of the model prompt, so "now" would never match a
    # recorded answer and the case could not replay offline
    n = int("".join(ch for ch in case["id"] if ch.isdigit()) or 0)
    fixed = inp.get("captured_at") or f"2027-02-03T{9 + n // 60:02d}:{n % 60:02d}:00+05:30"
    common = dict(project_id=PROJECT, client_capture_id=f"eval-{case['id']}", marker_id=loc.get("marker_id"),
                  zone_code=loc.get("zone_code"), x=loc.get("x_m"), y=loc.get("y_m"), title=case.get("title"), uploaded_via="eval",
                  captured_at=fixed)
    kind = inp["kind"]
    if kind == "ask":
        return S.ask_why(PROJECT, inp.get("element"), trigger="eval")
    if kind == "script":
        sc = yaml.safe_load((BACKEND / "projects" / PROJECT / "captures" / inp["file"]).read_text(encoding="utf-8"))
        loc = sc.get("location", {})
        common.update(marker_id=loc.get("marker_id"), zone_code=loc.get("zone_code"), x=loc.get("x_m"), y=loc.get("y_m"),
                      captured_at=sc.get("captured_at"))
        inp = {"segments": sc["segments"]}
        kind = "segments"
    if kind == "segments":
        segs, t = [], 0
        for s in inp["segments"]:
            dur = max(1500, int(len(s["text"].split()) / 2.6 * 1000))
            segs.append({**s, "t_start_ms": t, "t_end_ms": t + dur})
            t += dur + 400
        return S.ingest_capture(kind="text", text="\n".join(s["text"] for s in segs), meta={"segments": segs}, **common)
    if kind == "text":
        return S.ingest_capture(kind="text", text=inp["text"], **common)
    if kind == "photo":
        f = BACKEND / "projects" / PROJECT / inp["file"]
        return S.ingest_capture(kind="photo", media=f.read_bytes(), filename=f.name, mime="image/jpeg", **common)
    raise ValueError(f"unknown input kind {kind}")


def _num_eq(stored: str | None, value: float, unit: str | None) -> bool:
    if stored is None:
        return False
    for v in parse_values(stored):
        conv = convert(v.value, v.unit or unit, unit)
        if conv is not None and values_equal(conv, value):
            return True
    return False


def match_decision(app: S.App, exp: dict[str, Any], produced: list[dict[str, Any]]) -> dict[str, Any] | None:
    kinds = {exp["change_kind"], *exp.get("alt_change_kinds", [])}
    for d in produced:
        if d["change_kind"] not in kinds and not exp.get("optional_fields"):
            continue
        if "order_line" in exp:
            link = one(app.conn, "SELECT 1 FROM links WHERE from_id = ? AND to_type = 'order_line' AND to_id = ?",
                       (d["id"], f"{PROJECT}:{exp['order_line']}"))
            if link:
                return d
            continue
        if "material_contains" in exp:  # an install of an untagged item: match on what was said
            if d["element_id"] is None and exp["material_contains"].lower() in (d.get("element_ref") or "").lower():
                return d
            continue
        want = exp.get("element")
        if want is None and d["element_id"] is None:
            return d
        if want and d["element_id"] == f"{PROJECT}:{want}":
            return d
    return None


def field_checks(exp: dict[str, Any], d: dict[str, Any]) -> dict[str, bool]:
    out = {}
    if exp.get("optional_fields"):
        return out
    if "attribute" in exp:
        out["attribute"] = d["attribute"] == exp["attribute"]
    if "to_value" in exp:
        out["to_value"] = _num_eq(d["to_value"], float(exp["to_value"]), exp.get("unit"))
    if "target_zone" in exp:
        out["target_zone"] = d["target_zone_id"] == f"{PROJECT}:Z{exp['target_zone']}"
    if "verdict" in exp:
        out["verdict"] = d["verdict"] == exp["verdict"]
    return out


def invented_values(app: S.App, capture_id: str) -> list[str]:
    """Stored numeric values that don't occur (after unit conversion) in any span of the capture."""
    spans = rows(app.conn, "SELECT text FROM spans WHERE capture_id = ?", (capture_id,))
    said = [v for s in spans for v in parse_values(s["text"])]
    bad = []
    for d in rows(app.conn, "SELECT id, to_value FROM decisions WHERE capture_id = ? AND to_value IS NOT NULL", (capture_id,)):
        for v in parse_values(d["to_value"]):
            if not any((c := convert(x.value, x.unit or v.unit, v.unit)) is not None and values_equal(c, v.value) for x in said):
                bad.append(f"{d['id']}: {d['to_value']}")
    for o in rows(app.conn, "SELECT id, claims FROM observations WHERE capture_id = ?", (capture_id,)):
        texts = " ".join(s["text"] for s in spans)
        for c in o["claims"]:
            if c.get("value") and norm_code(str(c["value"])) not in norm_code(texts):
                bad.append(f"{o['id']}: {c['attribute']}={c['value']}")
    return bad


def score_case(app: S.App, case: dict[str, Any], res: dict[str, Any]) -> dict[str, Any]:
    exp = case.get("expect", {})
    r = res.get("result") or {}
    out: dict[str, Any] = {"id": case["id"], "title": case.get("title"), "errors": [], "cost_usd": res.get("cost_usd", 0.0),
                           "latency_ms": res.get("latency_ms"), "confidence": res.get("confidence"),
                           "needs_human": res.get("needs_human")}
    if case["input"]["kind"] == "ask":
        expl = (r.get("explanation") or "") + " " + (r.get("answer") or "")
        for s in exp.get("explanation_contains", []):
            ok = s in expl
            out.setdefault("checks", {})[f"contains:{s}"] = ok
            if not ok:
                out["errors"].append(f"explanation lacks '{s}'")
        types = {s.get("source_type") for s in res.get("sources", [])}
        for t in exp.get("source_types", []):
            ok = t in types
            out.setdefault("checks", {})[f"source:{t}"] = ok
            if not ok:
                out["errors"].append(f"no {t} source")
        if "needs_human" in exp:
            out["handoff_ok"] = res["needs_human"] == exp["needs_human"]
        return out

    produced = r.get("decisions", [])
    flags = {f["code"] for f in r.get("flags", [])}
    out["produced"] = [{k: d[k] for k in ("id", "element_id", "change_kind", "attribute", "to_value", "target_zone_id", "verdict",
                                          "status", "confidence", "needs_human")} for d in produced]
    out["flags"] = sorted(flags)
    matched_ids, exp_found, exp_total, fields = set(), 0, 0, {}
    for e in exp.get("decisions", []):
        d = match_decision(app, e, [p for p in produced if p["id"] not in matched_ids])
        if not e.get("optional"):
            exp_total += 1
        if d is None:
            if not e.get("optional"):
                out["errors"].append(f"missing decision {e.get('element') or e.get('order_line') or e.get('material_contains')} "
                                     f"{e['change_kind']}")
            continue
        matched_ids.add(d["id"])
        exp_found += 0 if e.get("optional") else 1
        fc = field_checks(e, d)
        fields.update({f"{d['id']}.{k}": v for k, v in fc.items()})
        for k, v in fc.items():
            if not v:
                out["errors"].append(f"{d['id']} wrong {k} (got {d.get(k if k != 'target_zone' else 'target_zone_id')})")
        ok = all(fc.values())
        out.setdefault("calibration", []).append({"confidence": d["confidence"], "correct": ok})
        if ok is False and not d["needs_human"]:
            out.setdefault("confidently_wrong", []).append(d["id"])
    extra = [p for p in produced if p["id"] not in matched_ids]
    if exp.get("no_decisions") or "decisions" in exp:
        for p in extra:
            out["errors"].append(f"unexpected decision {p['id']} ({p['change_kind']} {p['element_id']})")
            if not p["needs_human"]:
                out.setdefault("confidently_wrong", []).append(p["id"])
    out["decisions_expected"], out["decisions_found"] = exp_total, exp_found
    out["decisions_produced"] = len(produced)
    out["decisions_unexpected"] = len(extra) if (exp.get("no_decisions") or "decisions" in exp) else 0
    out["fields"] = fields
    if "observation" in exp:
        obs = r.get("observations", [])
        want = f"{PROJECT}:{exp['observation']['element']}"
        linked = any(o["element_id"] == want for o in obs) or any(
            one(app.conn, "SELECT 1 FROM links WHERE from_id = ? AND to_id = ?", (o["id"], want)) for o in obs)
        out["fields"]["observation.element"] = linked
        if not linked:
            out["errors"].append(f"observation not linked to {exp['observation']['element']}")
    inc = exp.get("flags_include", [])
    out["flag_hits"] = sum(1 for f in inc if f in flags)
    out["flag_expected"] = len(inc)
    out["false_alarms"] = [f for f in exp.get("flags_exclude", []) if f in flags]
    for f in inc:
        if f not in flags:
            out["errors"].append(f"missing flag {f}")
    for f in out["false_alarms"]:
        out["errors"].append(f"unwanted flag {f}")
    # drafted actions: e.g. a procurement request must exist for a known item that's missing, and must NOT exist
    # when the item, size or quantity is unclear (a false request to the bid leveler is a trust failure)
    acts = {a["type"] for a in r.get("actions", [])}
    out["actions"] = sorted(acts)
    for t in exp.get("actions_include", []):
        out["action_expected"] = out.get("action_expected", 0) + 1
        if t in acts:
            out["action_hits"] = out.get("action_hits", 0) + 1
        else:
            out["errors"].append(f"missing action {t}")
    out["false_actions"] = [t for t in exp.get("actions_exclude", []) if t in acts]
    for t in out["false_actions"]:
        out["errors"].append(f"unwanted action {t}")
    if "needs_human" in exp:
        out["handoff_ok"] = bool(res["needs_human"]) == exp["needs_human"]
        if not out["handoff_ok"]:
            out["errors"].append(f"needs_human {res['needs_human']} (expected {exp['needs_human']})")
    if exp.get("needs_human_if_any") and produced:
        out["handoff_ok"] = all(p["needs_human"] for p in produced)
        if not out["handoff_ok"]:
            out["errors"].append("a produced decision should have gone to a human")
    cap = r.get("capture") or {}
    out["invented"] = invented_values(app, cap["id"]) if cap.get("id") else []
    for v in out["invented"]:
        out["errors"].append(f"invented value {v}")
    out["status"] = cap.get("status")
    return out


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    def ratio(a, b):
        return round(a / b, 3) if b else None
    exp_total = sum(r.get("decisions_expected", 0) for r in results)
    found = sum(r.get("decisions_found", 0) for r in results)
    produced = sum(r.get("decisions_produced", 0) for r in results)
    unexpected = sum(r.get("decisions_unexpected", 0) for r in results)
    fields = [v for r in results for v in (r.get("fields") or {}).values()]
    flag_exp = sum(r.get("flag_expected", 0) for r in results)
    flag_hit = sum(r.get("flag_hits", 0) for r in results)
    handoff = [r["handoff_ok"] for r in results if "handoff_ok" in r]
    calib = [c for r in results for c in r.get("calibration", [])]
    buckets = {}
    for lo, hi in [(0, 0.5), (0.5, 0.85), (0.85, 1.01)]:
        inb = [c for c in calib if lo <= c["confidence"] < hi]
        buckets[f"{lo:.2f}-{min(hi, 1):.2f}"] = {"n": len(inb), "accuracy": ratio(sum(c["correct"] for c in inb), len(inb))}
    costs = [r["cost_usd"] for r in results if r.get("cost_usd") is not None]
    lats = [r["latency_ms"] for r in results if r.get("latency_ms")]
    return {
        "cases": len(results), "cases_fully_correct": sum(1 for r in results if not r["errors"]),
        "decision_recall": ratio(found, exp_total), "decision_precision": ratio(produced - unexpected, produced),
        "field_accuracy": ratio(sum(fields), len(fields)), "flag_recall": ratio(flag_hit, flag_exp),
        "false_alarm_flags": sum(len(r.get("false_alarms", [])) for r in results),
        "action_recall": ratio(sum(r.get("action_hits", 0) for r in results), sum(r.get("action_expected", 0) for r in results)),
        "false_actions": sum(len(r.get("false_actions", [])) for r in results),
        "handoff_accuracy": ratio(sum(handoff), len(handoff)),
        "confidently_wrong": sum(len(r.get("confidently_wrong", [])) for r in results),
        "invented_values": sum(len(r.get("invented", [])) for r in results),
        "calibration": buckets,
        "cost_usd_total": round(sum(costs), 5), "cost_usd_per_case_avg": round(statistics.mean(costs), 5) if costs else None,
        "latency_ms_median": int(statistics.median(lats)) if lats else None,
        "latency_ms_p90": int(sorted(lats)[int(0.9 * (len(lats) - 1))]) if lats else None,
    }


def to_markdown(meta: dict[str, Any], summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = [f"# Eval run {meta['started']}", "", f"Models: {meta['models']}  ", f"Mode: {meta['llm_mode']}", "",
             "| Metric | Value |", "|---|---|"]
    for k, v in summary.items():
        if k != "calibration":
            lines.append(f"| {k} | {v} |")
    lines += ["", "Calibration (accuracy of matched decisions by confidence):", "", "| Confidence | n | Accuracy |", "|---|---|---|"]
    for b, v in summary["calibration"].items():
        lines.append(f"| {b} | {v['n']} | {v['accuracy']} |")
    lines += ["", "| Case | Title | OK | Cost $ | Latency ms | Errors |", "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['id']} | {r.get('title', '')} | {'yes' if not r['errors'] else 'no'} | {r.get('cost_usd', 0):.5f} | "
                     f"{r.get('latency_ms') or ''} | {'; '.join(r['errors'])} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252, which can't print → or ≥
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="capture", choices=["capture", "rag", "rules", "grounding", "site", "judge", "watch", "all"],
                    help="capture: labelled site captures (default); rag: search; rules: spec rule extraction; "
                         "grounding: answer checking; site: install checks and RFIs; judge: the Judge Pack, new "
                         "inputs the demo never used (eval/judge_cases.yaml); watch: site watch CCTV keyframes")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--keep", action="store_true", help="keep the temp databases")
    ap.add_argument("--calibrate", action="store_true", help="rag: sweep the dense thresholds (needs embeddings)")
    args = ap.parse_args()
    suites = ["capture", "rag", "rules", "grounding", "site", "judge", "watch"] if args.suite == "all" else [args.suite]
    started = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = BACKEND / "eval" / "results"
    out_dir.mkdir(exist_ok=True)
    for suite in suites:
        if suite == "capture":
            run_capture_suite(args, started)
            continue
        sys.path.insert(0, str(BACKEND / "eval"))
        if suite == "watch":
            import watch_eval
            res = watch_eval.run_watch(only=set(args.only.split(",")) if args.only else None)
            md = watch_eval.watch_markdown(res, started)
            (out_dir / f"{started}-watch.md").write_text(md, encoding="utf-8")
            print("\n" + md.split("\n| Case |")[0])
            print(f"written: eval/results/{started}-watch.md")
        elif suite in ("site", "judge"):
            import site_eval
            res = site_eval.run_site(only=set(args.only.split(",")) if args.only else None,
                                     path=site_eval.JUDGE_CASES if suite == "judge" else site_eval.CASES)
            res["title"] = "Judge Pack eval" if suite == "judge" else "Site eval"
            md = site_eval.site_markdown(res, started)
            (out_dir / f"{started}-{suite}.md").write_text(md, encoding="utf-8")
            print("\n" + md.split("\n| Case |")[0])
            print(f"written: eval/results/{started}-{suite}.md")
        elif suite == "rag":
            import rag_eval as R
            res = R.run_rag(calibrate=args.calibrate, only=set(args.only.split(",")) if args.only else None)
            md = R.rag_markdown(res)
            (out_dir / f"{started}-rag.md").write_text(md, encoding="utf-8")
            print(md.split("\n| Case |")[0])
        elif suite == "rules":
            import rag_eval as R
            res = R.run_rules()
            print(json.dumps(res, indent=1, ensure_ascii=False))
        else:
            import rag_eval as R
            res = R.run_grounding()
            print(json.dumps(res, indent=1, ensure_ascii=False))
        (out_dir / f"{started}-{suite}.json").write_text(json.dumps(res, indent=1, default=str, ensure_ascii=False),
                                                         encoding="utf-8")
        print(f"written: eval/results/{started}-{suite}.json")


def run_capture_suite(args, started: str) -> None:
    cases = yaml.safe_load((BACKEND / "eval" / "cases.yaml").read_text(encoding="utf-8"))
    if args.only:
        wanted = set(args.only.split(","))
        scen = {c.get("scenario") for c in cases if c["id"] in wanted and c.get("scenario")}
        cases = [c for c in cases if c["id"] in wanted or (c.get("scenario") in scen and c.get("scenario"))]
    root = Path(tempfile.mkdtemp(prefix="amber-eval-"))
    results, apps = [], {}
    meta: dict[str, Any] = {"started": started}
    for case in cases:
        key = case.get("scenario") or case["id"]
        if key not in apps:
            apps[key] = new_app(root / key)
        app = apps[key]
        S.set_app(app)
        meta.update(llm_mode=app.settings.llm_mode, models=app.llm.models)
        t0 = time.perf_counter()
        try:
            res = run_input(app, case)
            scored = score_case(app, case, res)
        except Exception as exc:  # a crash is a failed case, not a failed eval
            scored = {"id": case["id"], "title": case.get("title"), "errors": [f"crashed: {type(exc).__name__}: {exc}"],
                      "cost_usd": 0.0, "latency_ms": int((time.perf_counter() - t0) * 1000)}
        results.append(scored)
        mark = "ok " if not scored["errors"] else "ERR"
        print(f"{mark} {case['id']} {case.get('title', '')[:50]:<50} ${scored.get('cost_usd', 0):.5f} "
              f"{scored.get('latency_ms') or 0:>6} ms  {'; '.join(scored['errors'])[:120]}")
    summary = summarise(results)
    out_dir = BACKEND / "eval" / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"{started}.json").write_text(json.dumps({"meta": meta, "summary": summary, "results": results}, indent=1,
                                                        default=str), encoding="utf-8")
    (out_dir / f"{started}.md").write_text(to_markdown(meta, summary, results), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=1))
    print(f"\nwritten: eval/results/{started}.md")
    if not args.keep:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
