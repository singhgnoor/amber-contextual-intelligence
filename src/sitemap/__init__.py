"""Ideal and Current 2D site maps for Amber."""


# The Site Memory dashboard (backend/, `amber-site serve`) owns port 8000: the phones, the
# cloudflared tunnel and the Vite dev proxy all point there. Site Maps defaults to 8001 so both
# can run side by side without flags.
DEFAULT_PORT = 8001


def main() -> None:
    import argparse
    import os
    import sys

    if sys.argv[1:2] == ["init"]:
        from .cli_init import main as init_main

        raise SystemExit(init_main(sys.argv[2:]))
    if sys.argv[1:2] == ["build"]:
        from .cli_build import main as build_main

        raise SystemExit(build_main(sys.argv[2:]))

    import uvicorn

    parser = argparse.ArgumentParser(description="Run the site map server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SITEMAP_PORT", DEFAULT_PORT)))
    args = parser.parse_args()
    uvicorn.run("sitemap.api:app", host=args.host, port=args.port)
