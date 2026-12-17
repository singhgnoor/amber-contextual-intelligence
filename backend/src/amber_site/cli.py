"""Command line for the API, demo data, camera worker, and inspection tools."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _port_taken(host: str, port: int) -> bool:
    """Something already answers on this port. Checked by connecting, not by binding: on Windows a server on
    0.0.0.0:8000 doesn't stop another from binding 127.0.0.1:8000, and the browser then reaches the old one."""
    import socket
    with socket.socket() as probe:
        probe.settimeout(1.0)
        return probe.connect_ex(("127.0.0.1" if host in {"0.0.0.0", "", "::"} else host, port)) == 0


def _start_map(backend_port: int):
    """Start the 3D Ideal map (the repo-root `sitemap` project, port 8001) next to the backend, so `serve` gives
    the dashboard, MCP and the 3D map in one command. The dashboard serves it at /map/. Skipped, with a hint, when
    it is already running, when uv isn't on PATH, or outside a full checkout; the backend runs either way."""
    import shutil
    import subprocess

    from .config import BACKEND_DIR
    root = BACKEND_DIR.parent
    if os.environ.get("SITEMAP_URL") or not (root / "src" / "sitemap").is_dir() or not (root / "pyproject.toml").is_file():
        return None  # the map runs elsewhere (SITEMAP_URL), or this isn't a full checkout
    port = int(os.environ.get("SITEMAP_PORT", "8001"))
    if _port_taken("127.0.0.1", port):
        print(f"3D map: something already runs on port {port}; /map/ will use it.", file=sys.stderr)
        return None
    uv = shutil.which("uv")
    if not uv:
        print("3D map not started: uv isn't on PATH. Run `uv run sitemap` from the repo root for /map/.", file=sys.stderr)
        return None
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # the map has its own environment
    env.update({"SITEMAP_PORT": str(port), "SITE_MEMORY_URL": f"http://127.0.0.1:{backend_port}"})
    print(f"3D map: starting on port {port} (open http://127.0.0.1:{backend_port}/map/). Skip it with --no-map.", file=sys.stderr)
    return subprocess.Popen([uv, "run", "--project", str(root), "sitemap"], cwd=root, env=env)


def _stop(proc) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001 - make sure it goes
        proc.kill()


KEEP_ON_RESET = {"foresight"}  # Site Foresight's own state; `site-foresight reset` clears it


def reset_var(var_dir: Path) -> None:
    """`seed --reset`: delete the demo database, media and checkpoints, but keep Site Foresight's folder (its saved
    forecast, people's confirmations and verifications, a retrained model). Deleting it too meant that following the
    demo script (`site-foresight run`, then `seed --reset`) left the Room 204 door with no options and no decide-by date.
    Anything that can't be deleted (a file a running server holds open) is left, as before."""
    import shutil
    if not var_dir.is_dir():
        return
    for p in var_dir.iterdir():
        if p.name in KEEP_ON_RESET:
            continue
        try:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()
        except OSError:
            pass


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252, which can't print → or ≥
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="amber-site", description="Site decision memory for Amber")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="API + dashboard + MCP at /mcp")
    s.add_argument("--host", default=os.environ.get("AMBER_HOST", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(os.environ.get("AMBER_PORT", "8000")))
    s.add_argument("--no-map", action="store_true", help="Don't start the 3D Ideal map (served at /map/) alongside")
    sub.add_parser("mcp", help="MCP over stdio (for Claude Desktop)")
    from .camera_worker import configure_camera_cli
    configure_camera_cli(sub)
    from .site_watch import configure_watch_cli
    configure_watch_cli(sub)
    sd = sub.add_parser("seed", help="Load reference data; --captures also runs the scripted site walks")
    sd.add_argument("--captures", action="store_true")
    sd.add_argument("--scenes", action="store_true", help="Also run the scripted CCTV keyframes (scenes.yaml) through site watch")
    sd.add_argument("--project")
    sd.add_argument("--reset", action="store_true", help="Delete var/ (database, media, checkpoints) first; Site Foresight's var/foresight/ is kept")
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
    if args.cmd == "watch":
        from .site_watch import run_watch
        try:
            run_watch(args)
        except (ValueError, RuntimeError) as exc:
            p.exit(2, f"{exc}\n")
        except KeyboardInterrupt:
            pass
        return
    if args.cmd == "serve":
        import uvicorn
        if _port_taken(args.host, args.port):
            sys.exit(f"Port {args.port} is already in use: another server answers there (often an earlier `amber-site serve` "
                     f"still running). Stop it, or start this one on another port: amber-site serve --port {args.port + 10}")
        map_proc = None if args.no_map else _start_map(args.port)
        try:
            uvicorn.run("amber_site.api:app", host=args.host, port=args.port, log_level="info")
        finally:
            _stop(map_proc)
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
            from .config import get_settings
            reset_var(get_settings().var_dir)
        app = S.get_app()
        print(f"LLM mode: {app.settings.llm_mode} (available: {app.llm.available})", file=sys.stderr)
        if args.captures or args.scenes:
            out = S.seed_demo_captures(args.project) if args.captures else []
            _print(out + (S.seed_demo_scenes(args.project) if args.scenes else []))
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
