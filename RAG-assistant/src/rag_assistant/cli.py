"""Command line: ingest | ask | bench | check-env.

    .venv\\Scripts\\python.exe -m rag_assistant.cli ingest [--force]
    .venv\\Scripts\\python.exe -m rag_assistant.cli ask "How do I install it?"
    .venv\\Scripts\\python.exe -m rag_assistant.cli check-env
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_config


def _common(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--config", default=None, help="path to config.yaml")
    ap.add_argument("--docs-dir", default=None)
    ap.add_argument("--index-dir", default=None)
    ap.add_argument("--profile", default=None, choices=["default", "fast"])


def _cfg(args):
    over: dict = {}
    if args.docs_dir or args.index_dir:
        over["paths"] = {k: v for k, v in (("docs_dir", args.docs_dir), ("index_dir", args.index_dir)) if v}
    if getattr(args, "profile", None):
        over["llm"] = {"profile": args.profile}
    return load_config(args.config, over)


def print_report(report) -> None:
    if report is None:
        return
    print(f"Indexed files: {len(report.files_ok)}  documents: {report.n_documents}  pdf pages: {report.total_pages}")
    for src, why in report.skipped:
        print(f"  skipped {src}: {why}")
    for src, w in report.warnings:
        print(f"  warning {src}: {w}")


def cmd_ingest(args) -> int:
    from .index import get_or_build_index

    cfg = _cfg(args)
    st = get_or_build_index(cfg, force=args.force)
    print("built new index" if st.built else "loaded index (up to date)")
    print_report(st.report)
    print(f"chunks: {len(st.chunks)}")
    return 0 if st.vectorstore is not None else 1


def print_answer(ans) -> None:
    print(f"\n[{ans.status}] {ans.system}")
    print(ans.text)
    if ans.notes:
        for n in ans.notes:
            print(f"note: {n}")
    if ans.invalid_citations:
        print(f"invalid citations: {', '.join(ans.invalid_citations)}")
    if ans.verification is not None:
        v = ans.verification
        print(f"\nverification risk={v.risk:.2f} retried={ans.retried}")
        for s in v.sentences:
            if s.is_factual:
                print(f"  [{s.verdict}] {s.text[:90]}  reasons={s.reasons}")
    print("\nSources:")
    for s in ans.sources:
        mark = "cited" if s.cited else "     "
        print(f"  {s.label} {mark} {s.filename} {s.location} score={s.score:.3f}")
    print("\ntimings_ms:", json.dumps({k: round(v, 1) for k, v in ans.timings_ms.items() if v is not None}))


def cmd_ask(args) -> int:
    from .factory import build_pipeline

    cfg = _cfg(args)
    pipe, state = build_pipeline(cfg)
    if pipe is None:
        print(state)
        return 1
    ans = pipe.ask(args.question, on_token=(lambda t: print(t, end="", flush=True)) if args.stream else None)
    print_answer(ans)
    return 0 if ans.status != "error" else 2


def cmd_check_env(args) -> int:
    from .envcheck import main as env_main

    return env_main(["--download"] if args.download else [])


def main(argv: list[str] | None = None) -> int:
    from .privacy import harden_env

    harden_env()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("faiss", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(prog="rag_assistant")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest", help="build or load the index")
    _common(p)
    p.add_argument("--force", action="store_true", help="rebuild even if the index is up to date")
    p.set_defaults(fn=cmd_ingest)
    p = sub.add_parser("ask", help="ask a question")
    _common(p)
    p.add_argument("question")
    p.add_argument("--stream", action="store_true", help="print the draft tokens as they arrive")
    p.set_defaults(fn=cmd_ask)
    p = sub.add_parser("check-env", help="check the local environment")
    p.add_argument("--download", action="store_true")
    p.set_defaults(fn=cmd_check_env)
    p = sub.add_parser("bench", help="latency benchmark (see scripts/bench_latency.py)")
    p.add_argument("rest", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_bench)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except ValueError as e:  # config validation (e.g. non-loopback base_url): refuse to start
        if type(e).__name__ in ("ValidationError", "PrivacyError"):
            print(f"Configuration error, refusing to start:\n{e}", file=sys.stderr)
            return 2
        raise


def cmd_bench(args) -> int:
    import runpy
    from .config import PROJECT_ROOT

    sys.argv = ["bench_latency.py", *args.rest]
    runpy.run_path(str(PROJECT_ROOT / "scripts" / "bench_latency.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
