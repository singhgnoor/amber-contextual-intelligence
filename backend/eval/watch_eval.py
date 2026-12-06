"""Site watch eval: synthetic CCTV keyframe sequences through the real scene pipeline, scored on what the site manager
would be told.

    uv run python eval/run_eval.py --suite watch                         # replay: the recorded readings, no key
    AMBER_LLM_MODE=openai AMBER_RECORD=1 uv run python eval/run_eval.py --suite watch   # live, and save the readings

Metrics:
  cases fully correct    every expectation of the case met
  flag recall            expected flags that were opened (a missed warning)
  false flags            flags a case forbids that were opened (a false alarm; most cases are traps for these)
  severity accuracy      opened flags with the labelled severity
  perception recall      scene items the case says are visible that the reading contains (tags, activities, ...)
  people count           exact head count where labelled
  handoff accuracy       needs_human / unreadable as labelled
  confidently wrong      a case with an error whose last observation said needs_human = false
  keyframes, model cost and latency per keyframe
"""

from __future__ import annotations

import fnmatch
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
CASES = BACKEND / "eval" / "watch_cases.yaml"
FRAMES = BACKEND / "eval" / "watch_frames"


def load_cases() -> list[dict[str, Any]]:
    return yaml.safe_load(CASES.read_text(encoding="utf-8"))


def _camera(zone: str) -> str:
    from amber_site.scene import load_cameras
    cams = [c for c in load_cameras(S.get_app().settings.projects_dir, PROJECT).values() if c.zone == zone]
    if not cams:
        raise RuntimeError(f"no camera covers zone {zone} in cameras.yaml")
    return cams[0].camera_id


def _replay_all_but_keyframes(app: S.App) -> None:
    """In a live run only keyframe readings go to the model: the seed site walks a case loads are served from their
    recorded responses (and never re-recorded), so the eval costs what its keyframes cost and the demo's recordings
    stay untouched."""
    if app.settings.llm_mode != "openai":
        return
    from dataclasses import replace

    from amber_site.llm import build_llm
    rec = build_llm(replace(app.settings, llm_mode="replay"), sink=app._log_call)
    for name in ("structured", "transcribe", "vision_text", "embed"):
        setattr(app.llm, name, getattr(rec, name))


def run_case(case: dict[str, Any]) -> dict[str, Any]:
    import site_eval
    _replay_all_but_keyframes(S.get_app())
    site_eval._setup(case)
    cam = _camera(case["zone"])
    out = []
    for i, fr in enumerate(case["frames"]):
        data = (FRAMES / fr["file"]).read_bytes()
        r = S.ingest_scene_frame(PROJECT, cam, data, observed_at=fr["at"], uploaded_via="eval",
                                 client_capture_id=f"eval-{case['id']}-{i}",
                                 frame_meta={"reason": "eval", "source": fr["file"]})
        out.append(r)
    return {"camera": cam, "results": out}


def score(case: dict[str, Any], run: dict[str, Any], live: bool) -> dict[str, Any]:
    exp, errors = case["expect"], []
    app = S.get_app()
    res = run["results"]
    base = {"id": case["id"], "title": case.get("title"), "keyframes": len(res),
            "cost_usd": round(sum(r.get("cost_usd") or 0 for r in res), 5),
            "latency_ms": [r.get("latency_ms") for r in res]}
    if any(r["result"]["capture"]["status"] == "not_read" for r in res):
        if not live:
            return {**base, "needs_key": "no recorded reading for a keyframe", "errors": []}
        errors.append("a keyframe was not read")
    flags = {f["code"]: f for f in rows(app.conn, "SELECT code, severity FROM flags WHERE project_id = ? AND status = 'open' "
                                                  "AND code NOT IN ('NOT_READ', 'PROCESSING_FAILED')", (PROJECT,))}
    # only what the camera raised counts; seeded captures raise their own flags
    cam_ids = [r["result"]["capture"]["id"] for r in res]
    cam_flags = {f["code"]: f for r in res for f in r["result"]["flags"]}
    want, forbid = exp.get("flags_include", []), exp.get("flags_exclude", [])
    missed = [c for c in want if c not in cam_flags]
    false_flags = [c for c in forbid if c in cam_flags]
    errors += [f"missed {c}" for c in missed] + [f"false alarm {c}" for c in false_flags]
    sev_checks = [(c, s, cam_flags[c]["severity"]) for c, s in (exp.get("severity") or {}).items() if c in cam_flags]
    errors += [f"{c} severity {got}, want {s}" for c, s, got in sev_checks if got != s]
    items = {it["item_key"] for it in rows(app.conn, "SELECT item_key FROM scene_items WHERE project_id = ? AND camera_id = ?",
                                           (PROJECT, run["camera"]))}
    sees = exp.get("sees", [])
    seen_ok = [p for p in sees if any(fnmatch.fnmatchcase(k, p) for k in items)]
    errors += [f"didn't see {p}" for p in sees if p not in seen_ok]
    last = res[-1]["result"]
    obs = (last["observations"] or [{}])[0]
    reading = (last["capture"]["meta"] or {}).get("scene_reading") or {}
    people = reading.get("people_count")
    if "people" in exp and people != exp["people"]:
        errors.append(f"people {people}, want {exp['people']}")
    handoff = []
    if "unreadable" in exp:
        handoff.append(bool(reading) and (not reading.get("readable", True)) == exp["unreadable"])
    if "needs_human" in exp:
        handoff.append(bool(obs.get("needs_human")) == exp["needs_human"])
    if handoff and not all(handoff):
        errors.append(f"handoff: readable={reading.get('readable')}, needs_human={obs.get('needs_human')}")
    return {**base, "flags": sorted(cam_flags), "items": sorted(items), "people": people,
            "caption": reading.get("caption"), "needs_human": obs.get("needs_human"),
            "flag_hits": len(want) - len(missed), "flag_expected": len(want), "false_flags": false_flags,
            "sev_ok": sum(1 for c, s, got in sev_checks if got == s), "sev_total": len(sev_checks),
            "seen_ok": len(seen_ok), "seen_total": len(sees),
            "people_ok": (people == exp["people"]) if "people" in exp else None,
            "handoff_ok": all(handoff) if handoff else None,
            "confidently_wrong": bool(errors) and not obs.get("needs_human"), "errors": errors,
            "capture_ids": cam_ids, "all_flags": sorted(flags)}


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    ran = [r for r in results if "needs_key" not in r and "flag_expected" in r]

    def ratio(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None
    lats = [x for r in ran for x in r["latency_ms"] if x]
    frames = sum(r["keyframes"] for r in ran)
    cost = sum(r["cost_usd"] for r in ran)
    return {
        "cases": len(results), "ran": len(ran), "needs_key": [r["id"] for r in results if "needs_key" in r],
        "crashed": [r["id"] for r in results if "flag_expected" not in r and "needs_key" not in r],
        "cases_fully_correct": sum(1 for r in ran if not r["errors"]),
        "flag_recall": ratio(sum(r["flag_hits"] for r in ran), sum(r["flag_expected"] for r in ran)),
        "false_flags": sum(len(r["false_flags"]) for r in ran),
        "trap_cases_quiet": f"{sum(1 for r in ran if not r['flag_expected'] and not r['false_flags'])}/"
                            f"{sum(1 for r in ran if not r['flag_expected'])}",
        "severity_accuracy": ratio(sum(r["sev_ok"] for r in ran), sum(r["sev_total"] for r in ran)),
        "perception_recall": ratio(sum(r["seen_ok"] for r in ran), sum(r["seen_total"] for r in ran)),
        "people_count_exact": ratio(sum(1 for r in ran if r["people_ok"]), sum(1 for r in ran if r["people_ok"] is not None)),
        "handoff_accuracy": ratio(sum(1 for r in ran if r["handoff_ok"]), sum(1 for r in ran if r["handoff_ok"] is not None)),
        "confidently_wrong": sum(1 for r in ran if r["confidently_wrong"]),
        "keyframes": frames,
        "cost_usd_total": round(cost, 4),
        "cost_usd_per_keyframe": round(cost / frames, 5) if frames else None,
        "latency_ms_median_per_keyframe": int(statistics.median(lats)) if lats else None,
    }


def run_watch(only: set[str] | None = None) -> dict[str, Any]:
    import run_eval as E
    cases = [c for c in load_cases() if not only or c["id"] in only]
    root = Path(tempfile.mkdtemp(prefix="amber-watch-eval-"))
    results, meta = [], {}
    try:
        for case in cases:
            app = E.new_app(root / case["id"])
            live = app.settings.llm_mode == "openai"
            meta = {"llm_mode": app.settings.llm_mode, "models": app.llm.models}
            t0 = time.perf_counter()
            try:
                r = score(case, run_case(case), live)
            except Exception as exc:  # a crash is a failed case, not a failed eval
                r = {"id": case["id"], "title": case.get("title"), "keyframes": 0, "cost_usd": 0.0,
                     "latency_ms": [int((time.perf_counter() - t0) * 1000)], "errors": [f"crashed: {type(exc).__name__}: {exc}"]}
            app.conn.close()
            results.append(r)
            mark = "key" if "needs_key" in r else ("ok " if not r["errors"] else "ERR")
            print(f"{mark} {r['id']} {(r.get('title') or '')[:70]:<70} {'; '.join(r['errors']) or r.get('needs_key', '')}"[:220])
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return {"meta": meta, "summary": summarise(results), "results": results}


def watch_markdown(res: dict[str, Any], started: str) -> str:
    s = res["summary"]
    lines = [f"# Site watch eval {started}", "",
             "Synthetic CCTV keyframes (eval/watch_frames, rendered by tools/make_watch_eval.py) through the real scene "
             "pipeline: one vision reading per keyframe, code checks against scene memory and the project records. "
             "Labels come from the records (eval/watch_cases.yaml).", "",
             f"Mode: {res['meta'].get('llm_mode')}  ", f"Vision model: {(res['meta'].get('models') or {}).get('vision')}", "",
             "| Metric | Value |", "|---|---|"]
    lines += [f"| {k} | {', '.join(v) if isinstance(v, list) else v} |" for k, v in s.items()]
    lines += ["", "| Case | Situation | Result | Flags raised | Seen (scene items) | Notes |", "|---|---|---|---|---|---|"]
    for r in res["results"]:
        if "needs_key" in r:
            lines.append(f"| {r['id']} | {r['title']} | needs a key | | | {r['needs_key']} |")
            continue
        items = ", ".join(i for i in r.get("items", []) if not i.startswith("object:fixture"))
        if r.get("people"):
            items += f"; people {r['people']}"
        lines.append(f"| {r['id']} | {r['title']} | {'ok' if not r['errors'] else 'FAIL'} | {', '.join(r.get('flags', [])) or '—'} | "
                     f"{items} | {'; '.join(r['errors'])} |")
    return "\n".join(lines) + "\n"
