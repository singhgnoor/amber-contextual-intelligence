"""Retrieval, rule-extraction and grounding suites (run through eval/run_eval.py --suite rag|rules|grounding).

rag        35 labelled questions (eval/rag_cases.yaml) against the seeded project, under four configurations
           (full, labels only, BM25 only, dense only) to show what each channel adds. hit@1, hit@3, MRR,
           abstention on unanswerable questions, SQL record and rule accuracy, near-miss labels, with bootstrap
           intervals and an exact McNemar test of full vs each single channel. --calibrate sweeps the dense
           thresholds (needs embeddings).
rules      LLM rule extraction on every clause (needs a model) vs eval/rules_cases.yaml: rules found, invented
           rules (an active rule on a clause that holds none), rules the code check rejected.
grounding  correct answers and four kinds of corrupted answers (changed number, flipped comparison, wrong
           equipment type, wrong unit) built from the spec rules, checked literal-only and with LettuceDetect.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

from rag_metrics import hit_at_k, mrr  # noqa: E402  (eval/ is on sys.path when run via run_eval.py)
from stats import mcnemar_exact, rate_ci  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = "alpha-l3"
CONFIGS = {
    "full": {},
    "labels_only": {"use_bm25": False, "use_dense": False},
    "bm25_only": {"use_labels": False, "use_dense": False},
    "dense_only": {"use_labels": False, "use_bm25": False},
}


def _fresh_db(tmp: Path):
    from amber_site.db import connect, init_schema
    from amber_site.seed import seed_all
    conn = connect(tmp / "rag-eval.db")
    init_schema(conn)
    seed_all(conn, BACKEND / "projects")
    return conn


def _llm():
    from amber_site.config import Settings
    from amber_site.llm import build_llm
    return build_llm(Settings())


# ------------------------------------------------------------------ rag

def _score_case(case: dict[str, Any], r) -> dict[str, Any]:
    from amber_site.rag.search import unanswered_words
    got = [h.citation["locator"] for h in r.hits if h.citation]
    gold = case.get("gold") or []
    # what lookup_spec does with these hits before any model reads them: not confident if search found no clause or
    # the question's topic words aren't in the clauses (then a model, when there is one, reads them to decide)
    missing = unanswered_words(case["q"], r.labels, [h.text for h in r.hits])
    out: dict[str, Any] = {"id": case["id"], "q": case["q"], "tags": case.get("tags", []), "got": got[:3],
                           "abstained": r.abstained, "not_confident": bool(r.abstained or not r.hits or missing),
                           "unanswered": missing, "errors": []}
    if gold:
        out["hit1"], out["hit3"], out["mrr"] = hit_at_k(got, gold, 1), hit_at_k(got, gold, 3), mrr(got, gold)
        if r.abstained:
            out["errors"].append("abstained on an answerable question")
        elif case.get("top") and not out["hit1"]:
            out["errors"].append(f"first hit {got[:1]} is not gold")
        elif not out["hit3"]:
            out["errors"].append("gold not in the top 3")
    if case.get("abstain"):
        out["abstain_ok"] = int(r.abstained)
        out["not_confident_ok"] = int(out["not_confident"])
        if not out["not_confident"]:
            out["errors"].append(f"not in the spec, but lookup_spec would be confident on {got[:2]}")
    for kind, want in (case.get("records") or {}).items():
        have = [x["citation"]["locator"] for x in r.records.get(kind, [])]
        ok = sorted(have) == sorted(want)
        out.setdefault("records_ok", []).append(int(ok))
        if not ok:
            out["errors"].append(f"{kind}: {have} != {want}")
    if case.get("rules"):
        have = {x["rule"] for x in r.records["rules"]}
        ok = set(case["rules"]) <= have
        out["rules_ok"] = int(ok)
        if not ok:
            out["errors"].append(f"rules {sorted(have)} miss {case['rules']}")
    if case.get("no_label"):
        kind, value = case["no_label"].split(":", 1)
        ok = value not in r.labels.get(kind)
        out["no_label_ok"] = int(ok)
        if not ok:
            out["errors"].append(f"read {case['no_label']} from a near-miss")
    return out


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def vals(k):
        return [r[k] for r in rows if r.get(k) is not None]
    recs = [v for r in rows for v in r.get("records_ok", [])]
    return {"cases": len(rows), "fully_correct": sum(1 for r in rows if not r["errors"]),
            "hit@1": rate_ci(vals("hit1")), "hit@3": rate_ci(vals("hit3")), "mrr": rate_ci(vals("mrr")),
            "abstain_on_unanswerable": rate_ci(vals("abstain_ok")),
            "false_abstain": sum(1 for r in rows if r.get("hit1") is not None and r["abstained"]),
            "never_confident_when_not_in_spec": rate_ci(vals("not_confident_ok")),
            "unsure_on_answerable": sum(1 for r in rows if r.get("hit1") is not None and r["not_confident"]),
            "records": rate_ci(recs), "rules": rate_ci(vals("rules_ok")), "near_miss_labels": rate_ci(vals("no_label_ok"))}


def run_rag(calibrate: bool = False, only: set[str] | None = None) -> dict[str, Any]:
    from amber_site.config import Settings
    from amber_site.rag.search import SearchConfig, reset_index_cache, search
    cases = yaml.safe_load((BACKEND / "eval" / "rag_cases.yaml").read_text(encoding="utf-8"))
    if only:
        cases = [c for c in cases if c["id"] in only]
    st = Settings()
    tmp = Path(tempfile.mkdtemp(prefix="amber-rag-eval-"))
    conn = _fresh_db(tmp)
    llm = _llm()
    reset_index_cache()
    base = {"min_dense": st.rag_min_dense, "min_dense_with_keywords": st.rag_min_dense_with_keywords, "k": 5}
    out: dict[str, Any] = {"configs": {}, "embeddings": llm.models["embed"], "llm_mode": st.llm_mode}
    per_config: dict[str, list[dict[str, Any]]] = {}
    try:
        dense_state = search(conn, llm, PROJECT, "switchboard rating", SearchConfig(**base)).channels.get("dense", "")
        for name, flags in CONFIGS.items():
            if name == "dense_only" and not dense_state.startswith("on"):
                out.setdefault("skipped", {})[name] = f"embeddings {dense_state}"
                continue
            rows = []
            for c in cases:
                r = search(conn, llm, PROJECT, c["q"], SearchConfig(**base, **flags))
                if name == "full":
                    out.setdefault("channels", r.channels)
                rows.append(_score_case(c, r))
            per_config[name] = rows
            out["configs"][name] = {"summary": _summary(rows), "results": rows}
        full = per_config["full"]
        # held-out cases were written after the search was tuned; report them apart so the dev numbers aren't quoted alone
        out["split"] = {name: _summary(rs) for name, rs in
                        (("dev", [r for r in full if "held_out" not in r["tags"]]),
                         ("held_out", [r for r in full if "held_out" in r["tags"]])) if rs}
        out["full_vs"] = {}
        for name in (n for n in ("labels_only", "bm25_only", "dense_only") if n in per_config):
            a = [int(not r["errors"]) for r in full]
            b = [int(not r["errors"]) for r in per_config[name]]
            out["full_vs"][name] = mcnemar_exact(a, b)
        if calibrate:
            out["calibration"] = _calibrate(conn, llm, [c for c in cases if "held_out" not in c.get("tags", [])],
                                            search, SearchConfig)
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def _calibrate(conn, llm, cases, search, SearchConfig) -> dict[str, Any]:
    """Sweep the dense thresholds; balanced score = (answerable gold@3 + unanswerable abstained) / 2."""
    probe = search(conn, llm, PROJECT, "switchboard rating", SearchConfig())
    if not probe.channels.get("dense", "").startswith("on"):
        return {"skipped": f"embeddings unavailable ({probe.channels.get('dense')})"}
    grid = []
    for md in (0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60):
        for mk in (0.10, 0.15, 0.20, 0.25, 0.30, 0.35):
            if mk > md:
                continue
            rows = [_score_case(c, search(conn, llm, PROJECT, c["q"], SearchConfig(min_dense=md, min_dense_with_keywords=mk)))
                    for c in cases]
            ans = [r["hit3"] and not r["abstained"] for r in rows if r.get("hit3") is not None]
            una = [r["abstain_ok"] for r in rows if "abstain_ok" in r]
            score = (sum(ans) / len(ans) + sum(una) / len(una)) / 2 if ans and una else 0
            grid.append({"min_dense": md, "min_dense_with_keywords": mk, "balanced": round(score, 4),
                         "fully_correct": sum(1 for r in rows if not r["errors"])})
    best = max(grid, key=lambda g: (g["balanced"], g["fully_correct"], g["min_dense"]))
    return {"best": best, "grid": grid,
            "set": f"AMBER_RAG_MIN_DENSE={best['min_dense']} AMBER_RAG_MIN_DENSE_KW={best['min_dense_with_keywords']}"}


def rag_markdown(res: dict[str, Any]) -> str:
    def f(x):
        if isinstance(x, dict) and "mean" in x:
            return f"{x['mean']:.2f} [{x['lo']:.2f}, {x['hi']:.2f}] n={x['n']}"
        return "–" if x is None else str(x)
    lines = [f"# Search eval ({res['embeddings']}, mode {res['llm_mode']})", "", f"Channels: {res.get('channels')}", "",
             "| Config | fully correct | hit@1 | hit@3 | MRR | abstains when it should | false abstains | records | rules |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, c in res["configs"].items():
        s = c["summary"]
        lines.append(f"| {name} | {s['fully_correct']}/{s['cases']} | {f(s['hit@1'])} | {f(s['hit@3'])} | {f(s['mrr'])} | "
                     f"{f(s['abstain_on_unanswerable'])} | {s['false_abstain']} | {f(s['records'])} | {f(s['rules'])} |")
    for name, why in (res.get("skipped") or {}).items():
        lines.append(f"| {name} | skipped: {why} | | | | | | | |")
    if res.get("split"):
        lines += ["", "Full config, development cases vs held-out cases (written after tuning, never tuned on):", "",
                  "| Set | fully correct | hit@1 | hit@3 | search abstains when it should | lookup_spec never confident "
                  "when not in spec | lookup_spec unsure on answerable (a model then reads) |", "|---|---|---|---|---|---|---|"]
        for name, s in res["split"].items():
            lines.append(f"| {name} | {s['fully_correct']}/{s['cases']} | {f(s['hit@1'])} | {f(s['hit@3'])} | "
                         f"{f(s['abstain_on_unanswerable'])} | {f(s['never_confident_when_not_in_spec'])} | {s['unsure_on_answerable']} |")
    lines += ["", "Full vs single channel (exact McNemar on fully-correct cases):", ""]
    for name, t in res["full_vs"].items():
        lines.append(f"- full vs {name}: full-only wins {t['n10']}, {name}-only wins {t['n01']}, p = {t['p_value']}")
    if res.get("calibration"):
        lines += ["", f"Calibration: {res['calibration'].get('best') or res['calibration'].get('skipped')}"]
    lines += ["", "| Case | Question | First hits | OK | Errors |", "|---|---|---|---|---|"]
    for r in res["configs"]["full"]["results"]:
        lines.append(f"| {r['id']} | {r['q']} | {'; '.join(r['got'])} | {'yes' if not r['errors'] else 'no'} | "
                     f"{'; '.join(r['errors'])} |")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ rules

def _same_rule(got: dict[str, Any], want: dict[str, Any]) -> bool:
    from amber_site.normalize import values_equal
    from amber_site.vocab import convert, unit_for
    unit = unit_for(want["attribute"])
    v = convert(float(got["value"]), got["unit"], unit)
    return (got["attribute"] == want["attribute"] and got["op"] == want["op"] and v is not None
            and values_equal(v, float(want["value"])) and set(got["applies_types"]) == set(want["applies_types"]))


def run_rules() -> dict[str, Any]:
    from amber_site.rag.rules import check_rule, extract_project_rules
    llm = _llm()
    if not llm.available:
        return {"skipped": "needs a model (set OPENAI_API_KEY, or AMBER_LLM_MODE=replay with recordings)"}
    exp = yaml.safe_load((BACKEND / "eval" / "rules_cases.yaml").read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp(prefix="amber-rules-eval-"))
    projects = tmp / "projects"
    shutil.copytree(BACKEND / "projects", projects, ignore=shutil.ignore_patterns("captures", "photos"))
    from amber_site.db import connect, init_schema, rows
    from amber_site.seed import seed_all
    conn = connect(tmp / "rules.db")
    init_schema(conn)
    seed_all(conn, projects)
    try:
        rf, report = extract_project_rules(conn, llm, PROJECT, projects / PROJECT, force=True)
        types = {r["type"] for r in rows(conn, "SELECT DISTINCT type FROM elements")}
        texts = {c["locator"]: (c["text"], c["section_title"] or "") for c in rows(conn, "SELECT * FROM spec_clauses")}
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)
    by = rf.by_locator()
    found, missing, invented, rejected = 0, [], [], []
    for loc, wants in exp["rules"].items():
        got = by.get(loc)
        active = [r for r in (got.rules if got else []) if check_rule(r, *texts[loc], types, set()).ok]
        for w in wants:
            if any(_same_rule(g, w) for g in active):
                found += 1
            else:
                missing.append(f"{loc}: {w['attribute']} {w['op']} {w['value']} {w['unit']}")
    for c in rf.clauses:
        exp_rules = exp["rules"].get(c.locator, [])
        for r in c.rules:
            ok = check_rule(r, *texts[c.locator], types, set()).ok
            if not ok:
                rejected.append(f"{c.locator}: {r['attribute']} {r['op']} {r['value']} {r['unit']}")
            elif not any(_same_rule(r, w) for w in exp_rules):
                invented.append(f"{c.locator}: {r['attribute']} {r['op']} {r['value']} {r['unit']}")
    n_exp = sum(len(v) for v in exp["rules"].values())
    none_ok = [loc for loc in exp["none"] if not [r for r in (by[loc].rules if loc in by else [])
                                                   if check_rule(r, *texts[loc], types, set()).ok]]
    return {"model": llm.models["rules"], "expected_rules": n_exp, "found": found, "missing": missing,
            "invented_active_rules": invented, "rejected_by_code_check": rejected,
            "none_clauses_clean": f"{len(none_ok)}/{len(exp['none'])}", "unclear": report["unclear"],
            "model_calls": report["model_calls"], "clauses": len(rf.clauses)}


# ------------------------------------------------------------------ grounding

_OP_WORDS = {"gte": "at least", "lte": "at most", "eq": "exactly"}
_FLIP = {"gte": "at most", "lte": "at least", "eq": "at least"}
_OTHER_TYPE = {"switchboard": "chillers", "panelboard": "CRAH units", "ups": "panelboards", "chiller": "switchboards",
               "crah": "UPS modules"}
_WRONG_UNIT = {"kA": "kV", "V": "A", "m": "mm", "kVA": "kW", "kW": "kVA"}
_PLURAL = {"switchboard": "switchboards", "panelboard": "panelboards", "ups": "UPS modules", "chiller": "chillers",
           "crah": "CRAH units"}


def grounding_items() -> list[dict[str, Any]]:
    from amber_site.rag.loader import load_folder
    from amber_site.rag.spec_parser import parse_spec
    from amber_site.vocab import attributes
    exp = yaml.safe_load((BACKEND / "eval" / "rules_cases.yaml").read_text(encoding="utf-8"))
    root = BACKEND / "projects" / PROJECT
    clauses = {c.locator: c for d in load_folder(root / "docs" / "specs", root)[0] for c in parse_spec(d).clauses}
    items = []
    for loc, rules in exp["rules"].items():
        src = f"Spec {loc}: {clauses[loc].text}"
        for r in rules:
            t = r["applies_types"][0]
            label = attributes()[r["attribute"]]["label"]
            v = f"{r['value']:g}" if isinstance(r["value"], float) else str(r["value"])
            good = f"{_PLURAL[t].capitalize()} need a {label} of {_OP_WORDS[r['op']]} {v} {r['unit']} [1]."
            bad_v = f"{float(r['value']) * 0.7:g}"
            items += [
                {"kind": "correct", "source": src, "answer": good, "should_flag": False},
                {"kind": "changed_number", "source": src, "should_flag": True,
                 "answer": good.replace(f" {v} {r['unit']}", f" {bad_v} {r['unit']}")},
                {"kind": "flipped_comparison", "source": src, "should_flag": True,
                 "answer": good.replace(_OP_WORDS[r["op"]], _FLIP[r["op"]])},
                {"kind": "wrong_equipment", "source": src, "should_flag": True,
                 "answer": good.replace(_PLURAL[t].capitalize(), _OTHER_TYPE[t].capitalize())},
                {"kind": "wrong_unit", "source": src, "should_flag": True,
                 "answer": good.replace(f"{v} {r['unit']}", f"{v} {_WRONG_UNIT[r['unit']]}")},
            ]
    return items


def run_grounding(lettuce_model: str | None = None) -> dict[str, Any]:
    from amber_site.rag.grounding.checker import GroundingChecker
    from amber_site.rag.grounding.lettuce import LettuceUnavailable, get_detector
    from amber_site.rag.grounding.types import Source
    items = grounding_items()
    checkers = {"literal_only": GroundingChecker(None, "literal checks only")}
    try:
        checkers["lettucedetect"] = GroundingChecker(get_detector(lettuce_model or os.environ.get(
            "AMBER_LETTUCE_MODEL", "KRLabsOrg/lettucedect-base-modernbert-en-v1")))
    except LettuceUnavailable as exc:
        checkers["lettucedetect"] = None
        skipped = str(exc)
    out: dict[str, Any] = {"items": len(items), "checkers": {}}
    for name, chk in checkers.items():
        if chk is None:
            out["checkers"][name] = {"skipped": skipped}
            continue
        by_kind: dict[str, list[int]] = {}
        for it in items:
            ver = chk.check("What does the spec require?", it["answer"], [Source("1", it["source"])])
            flagged = any(s.verdict != "supported" for s in ver.sentences if s.is_factual)
            by_kind.setdefault(it["kind"], []).append(int(flagged == it["should_flag"]))
        out["checkers"][name] = {k: {"correct_verdicts": f"{sum(v)}/{len(v)}", "rate": round(sum(v) / len(v), 3)}
                                 for k, v in by_kind.items()}
    return out
