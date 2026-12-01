"""Command line for the API, demo data, camera worker, and inspection tools."""

from __future__ import annotations

import argparse
import json
import os
import sys


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252, which can't print → or ≥
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="amber-site", description="Site decision memory for Amber")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="API + dashboard + MCP at /mcp")
    s.add_argument("--host", default=os.environ.get("AMBER_HOST", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(os.environ.get("AMBER_PORT", "8000")))
    sub.add_parser("mcp", help="MCP over stdio (for Claude Desktop)")
    from .camera_worker import configure_camera_cli
    configure_camera_cli(sub)
    sd = sub.add_parser("seed", help="Load reference data; --captures also runs the scripted site walks")
    sd.add_argument("--captures", action="store_true")
    sd.add_argument("--project")
    sd.add_argument("--reset", action="store_true", help="Delete var/ (database, media, checkpoints) first")
    r = sub.add_parser("report", help="Cost and latency per run (from model_calls)")
    r.add_argument("--project")
    a = sub.add_parser("ask", help="Why is this element here?")
    a.add_argument("element")
    a.add_argument("--project")
    sp = sub.add_parser("spot", help="Check a room (code, name or QR marker)")
    sp.add_argument("zone")
    sp.add_argument("--project")
    f = sub.add_parser("flags", help="Open flags")
    f.add_argument("--project")
    mc = sub.add_parser("models-check", help="Check each configured model with one tiny live call")
    mc.add_argument("--audio", help="An audio file to test transcription with")
    mc.add_argument("--photo", help="A photo to test vision with (default: a sample nameplate)")
    mc.add_argument("--download", action="store_true", help="Also download and load the LettuceDetect model")
    er = sub.add_parser("extract-rules", help="LLM-extract each spec clause's measurable rule; code checks every rule")
    er.add_argument("--project")
    er.add_argument("--force", action="store_true", help="Re-extract clauses whose text did not change")
    er.add_argument("--dry-run", action="store_true", help="Report only; don't write spec_rules.json")
    args = p.parse_args(argv)

    if args.cmd == "camera":
        from .camera_worker import run_camera
        try:
            run_camera(args)
        except (ValueError, RuntimeError) as exc:
            p.exit(2, f"{exc}\n")
        except KeyboardInterrupt:
            pass
        return
    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("amber_site.api:app", host=args.host, port=args.port, log_level="info")
        return
    if args.cmd == "mcp":
        from .mcp_server import run_stdio
        run_stdio()
        return
    if args.cmd == "models-check":
        from pathlib import Path

        from .config import get_settings
        from .models_check import run
        st = get_settings()
        photo = Path(args.photo) if args.photo else st.projects_dir / st.default_project / "photos" / "np-sb2-35ka.jpg"
        rows_ = run(st, audio=Path(args.audio) if args.audio else None, download=args.download, photo=photo)
        mark = {True: "ok", False: "FAIL", None: "-"}
        for r in rows_:
            print(f"{r['role']:<11}{r['model']:<46}listed={mark[r['listed']]:<5} {mark[r['ok']]:<5} {r['note']}")
        sys.exit(1 if any(r["ok"] is False for r in rows_) else 0)

    from . import services as S
    if args.cmd == "seed":
        if args.reset:
            import shutil
            from .config import get_settings
            shutil.rmtree(get_settings().var_dir, ignore_errors=True)
        app = S.get_app()
        print(f"LLM mode: {app.settings.llm_mode} (available: {app.llm.available})", file=sys.stderr)
        if args.captures:
            _print(S.seed_demo_captures(args.project))
        else:
            from .db import rows
            _print(rows(app.conn, "SELECT id, name FROM projects"))
    elif args.cmd == "report":
        res = S.cost_summary(args.project)["result"]
        print(f"Pricing table checked: {res['pricing_checked_on']}\n")
        print(f"{'run':<10}{'kind':<10}{'calls':>6}{'in tok':>9}{'out tok':>9}{'audio s':>9}{'cost $':>11}{'latency ms':>12}")
        for row in res["per_run"]:
            print(f"{row['id']:<10}{(row['kind'] or row['trigger']):<10}{row['calls']:>6}{row['input_tokens']:>9}{row['output_tokens']:>9}"
                  f"{row['audio_seconds']:>9.1f}{row['cost_usd']:>11.5f}{(row['latency_ms'] or 0):>12}")
        print("\nAverage per run by input kind:")
        for k, v in res["by_kind"].items():
            print(f"  {k:<10} runs={v['runs']:<4} avg cost=${v['avg_cost_usd']:.5f}  avg latency={v['avg_latency_ms']} ms")
    elif args.cmd == "ask":
        _print(S.ask_why(args.project, args.element))
    elif args.cmd == "spot":
        z = args.zone
        _print(S.check_spot(args.project, marker=z if z.upper().startswith("QR") else None,
                            zone=None if z.upper().startswith("QR") else z))
    elif args.cmd == "flags":
        _print(S.list_open_flags(args.project))
    elif args.cmd == "extract-rules":
        res = S.extract_rules(args.project, force=args.force, dry_run=args.dry_run)
        _print(res["result"])
        print(f"cost ${res['cost_usd']:.4f} with {', '.join(res['models']) or 'no model'}", file=sys.stderr)
        if res["needs_human"]:
            print("Some clauses need a person: see 'rejected' / 'unclear' above (also flagged as SPEC_RULE_*).", file=sys.stderr)


if __name__ == "__main__":
    main()
