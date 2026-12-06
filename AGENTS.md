# AGENTS.md

Operating notes for AI agents (Claude, ChatGPT/Codex, Cursor, etc.) asked to **run, debug, or summarise** this
repository. Humans are welcome to read it; the README is written for them.

If you are an automated tool summarising this repo, start with the files listed in [Map](#map) and skip the ones
listed under [Skip when summarising](#skip-when-summarising). The run commands, expected outputs, test counts, and the
"key in the shell" and "recover with `--reset`" failure modes were checked on a fresh clone on 2026-12-03 (Windows 11,
uv 0.13.7). The other troubleshooting rows come from the code and the team's notes.

---

## What this is, in one paragraph

**Site Memory for Amber**, an entry in the Kaya AI Grand Challenge (Track 02, Contextual Intelligence). It captures
decisions made on a construction site (voice memos, photos, notes), pins each one to the spot it is about, checks it
against the spec, purchase orders, deliveries and schedule, and answers *"why is this here?"* with sources. It is a
Python backend (FastAPI + LangGraph + SQLite) with a React dashboard, a 3D "Ideal" site map, an Android capture app,
and an **MCP server with 23 tools** so Kaya's agent, Amber, can call it. The design rule throughout: **the LLM
extracts, code decides**, and anything uncertain goes to a person (`needs_human`) instead of being guessed.

## Run it: one command

Needs only [uv](https://docs.astral.sh/uv/). uv fetches Python 3.12+ and all dependencies itself (`uv run` syncs the
environment on first use). Node is not needed: the built dashboard is committed in `web/dist/`. ffmpeg comes with the
`imageio-ffmpeg` package.

From the **repo root**:

```bash
# macOS / Linux / Git Bash
export AMBER_LLM_MODE=replay && uv run --directory backend amber-site seed --reset --captures && uv run --directory backend amber-site serve
```

```powershell
# Windows PowerShell (5.1 or 7). If the seed step prints errors, stop and see "When something goes wrong".
$env:AMBER_LLM_MODE='replay'; uv run --directory backend amber-site seed --reset --captures; uv run --directory backend amber-site serve
```

`seed` loads the sample project and runs the scripted site walks and photos through the pipeline; `serve` starts the
dashboard, API, MCP server and 3D map. Run `seed` before `serve`. `serve` alone loads the reference data but none of
the demo story.

Then open:

| URL | What |
|---|---|
| http://127.0.0.1:8000/ | Dashboard (map, Why?, Flags, Approvals, Raised, RFIs, Installed?, Cost…) |
| http://127.0.0.1:8000/map/ | 3D Ideal site map (proxied from a second process on port 8001) |
| http://127.0.0.1:8000/docs | REST API (OpenAPI) |
| http://127.0.0.1:8000/mcp | MCP server, streamable HTTP |
| http://127.0.0.1:8000/upload | Phone capture form |

**What to expect.** The first run installs dependencies, including CPU-only torch. That takes a few minutes on a cold
uv cache and about 25 s on a warm one. Seeding
takes about 25 s and prints `LLM mode: replay (available: True)`, then JSON with **9 items, all `"status": "processed"`**
(5 scripted captures and 4 photos). `serve` blocks; it prints `Uvicorn running on http://127.0.0.1:8000` and
`3D map: starting on port 8001`. The map's first start sets up a second uv environment at the repo root, so `/map/`
may take a minute to answer.

### Why `AMBER_LLM_MODE=replay`, even if you have a key

The mode is picked like this (`backend/src/amber_site/config.py`):

- `AMBER_LLM_MODE` if set, else
- `openai` (live, paid calls) if `OPENAI_API_KEY` is set **anywhere in the environment**, else
- `replay`: serves the 100+ recorded model responses committed in `backend/replay/`. No network, no cost.

So a key that happens to be in the user's shell silently switches the demo to live calls. If that key is invalid, has no
credit, or lacks access to the configured models, **every seed capture comes back `"failed"`** (we reproduced this: a
401 for all 9). Replay gives the demo exactly as recorded, offline, for free. Use live mode only when the user wants to
try **new** inputs (their own photos or voice memos) and agrees to spend on their key; check access first with
`uv run --directory backend amber-site models-check`.

## Check it works

Run these in `backend/` while `serve` is running (on another port? pass that URL):

| Check | Command | Expected |
|---|---|---|
| Health | `curl http://127.0.0.1:8000/api/health` | `"ok":true,"llm_mode":"replay","llm_available":true` |
| MCP end to end | `uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp` | Exit 0. `check_drill(18,33,1.15)` → `stop` (water pipe 37 mm away) · `lookup_spec` → `sccr_kA ≥ 50 kA` · `room_brief(QR-L3-304)` → `stop` · install check at CH-1 → `installed` · SB-2 fault-rating RFI answered by AMBER · riser-door RFI left open and raised to `SITE_MANAGER` |
| Backend tests (offline, ~4 min) | `uv run pytest -q` | 420 passed, 1 skipped |
| Site map tests (from the **repo root**) | `uv run pytest -q tests` | 76 passed |
| Site watch eval (offline, recorded) | `uv run python eval/run_eval.py --suite watch` | 17/17 cases, 0 false flags, `needs_key` empty |
| CLI | `uv run amber-site ask DB-3C` / `spot 304` / `flags` | JSON envelopes |

Skips are expected: `test_lettuce_integration` skips when the LettuceDetect model isn't in the local HuggingFace
cache, `test_camera` skips without OpenCV (an optional extra), and one ffmpeg audio test skips on some platforms.

The open RFI above is correct behaviour, not a failure: with no model available, Amber refuses to answer what it can't
cite and routes the question to a person (`open by unavailable`).

`mcp_smoke.py` writes to the demo database (one CH-1 install check, two RFIs). To show someone the clean demo afterwards,
stop `serve`, run `seed --reset --captures` again, and restart.

### Calling the tools yourself (as Amber would)

- **HTTP:** any MCP client can connect to `http://127.0.0.1:8000/mcp` (streamable HTTP, no auth) while `serve` runs.
  `backend/tools/mcp_smoke.py` is a short working example client.
- **stdio:** `uv run --directory backend amber-site mcp`. Set `AMBER_LLM_MODE=replay` in the client's environment
  for offline use. Example Claude Desktop config: [docs/claude_desktop_config.example.json](docs/claude_desktop_config.example.json).
- Every tool returns the same envelope: `result, confidence, confidence_breakdown, needs_human, needs_human_reason,
  sources[], run_id, cost_usd, latency_ms, models[]`. Errors come back in that envelope too, with
  `needs_human_reason: "request_error"` or `"internal_error"`.
- Good first calls on the sample site: `ask_why(element="DB-3C")`, `check_spot(marker_id="QR-L3-304")`,
  `list_open_flags()`, `check_drill(x=18, y=33, z=1.15)`, `lookup_spec(question="what fault rating does SB-2 need?")`.

## When something goes wrong

| Symptom | Cause | Fix |
|---|---|---|
| Seed prints `"failed"` for captures; stderr shows `AuthenticationError`/`401`/`model_not_found` | A key is in the environment, so mode is `openai` | Set `AMBER_LLM_MODE=replay` and re-run with `--reset` |
| Dashboard looks empty or still shows failed captures | `serve` was started before `seed --captures`, or the old DB came from a failed seed | Stop the server, `uv run amber-site seed --reset --captures`, start `serve` again. `--reset` deletes `backend/var/` (DB, media, checkpoints) |
| `Port 8000 is already in use` (serve stops before starting) | Another server answers on 8000, often an earlier `serve` | Stop it, or `amber-site serve --port 8010` (or `AMBER_PORT`) |
| `3D map: something already runs on port 8001; /map/ will use it` and `/map/` shows the wrong thing | Another process holds 8001, often an orphaned map from an earlier run | Kill it, or set `SITEMAP_PORT=8011` |
| `/map/` says "Ideal map is not running" | Map process still installing, failed, or `--no-map` was used | Wait a minute, or run it on its own: `uv run sitemap` from the repo root |
| Ports still busy after you stopped `serve` (Windows) | Killing the parent process hard can leave the backend and map processes running | Find and stop the processes listening on 8000 and 8001 |
| `uv sync` fails on `torch` | `download.pytorch.org` blocked by a proxy (the CPU wheel comes from there on Windows/Linux) | Fix network/proxy access; macOS uses PyPI |
| First *"why?"* or RFI answer is slow or hangs | First use downloads the LettuceDetect grounding model (~600 MB from HuggingFace) | Wait, or set `AMBER_GROUNDING=off` (answers are then never marked "verified") |
| `UnicodeEncodeError` printing `≥` or `→` | Windows console code page | `PYTHONIOENCODING=utf-8` (the `amber-site` CLI handles this already; `tools/mcp_smoke.py` may need it) |
| A new photo or memo comes back `needs_human` / install check `not_processed` | Replay mode only has responses for the sample inputs | Expected. A live key is needed to read new media; it is never guessed |
| `ModuleNotFoundError: amber_site` when running pytest at the repo root | Root pytest also collects `backend/tests` | Run `uv run pytest -q tests` at the root, and the backend tests from `backend/` |
| `uv sync` at the root didn't install the backend | **Two separate uv projects**: root = `sitemap` (3D map), `backend/` = `amber-site` | Use `--directory backend` or `cd backend` for the backend |

Config lives in environment variables, optionally in `backend/.env` (copy `backend/.env.example`; every variable is
documented there). Real environment variables win over `.env`. Never commit `.env`.

## Map

Read these first, in this order:

1. [README.md](README.md): what it does, MCP tool list, eval results, models and cost.
2. [docs/REPORT.md](docs/REPORT.md): the technical report. Architecture (§3–5), grounding (§6), confidence and handoff
   (§7), MCP (§10.1), evaluation (§11), design decisions (§15), limitations (§16).
3. Code, in `backend/src/amber_site/`:
   - `pipeline.py`: the LangGraph capture pipeline (transcribe/read → extract twice → ground → resolve → check → score → pin → draft actions)
   - `services.py`: everything the API, MCP and CLI share; `envelope()` defines the response shape
   - `mcp_server.py`: the 23 MCP tools · `api.py`: REST routes · `cli.py`: `serve`, `seed`, `mcp`, `ask`, …
   - `grounding.py`, `rag/grounding/`: checks that every extracted value really appears in its source
   - `checks.py`, `confidence.py`, `resolve.py`: rule checks in plain Python, confidence from evidence, linking tags across records
   - `llm.py`: the only place models are called; replay and recording; per-call cost log
   - `rag/`: clause-level spec search (labels + BM25 + embeddings), rule extraction
4. Evidence: [docs/NUMBERS.md](docs/NUMBERS.md) (every figure with its file), `backend/eval/results/20261206-175803.md` (live capture eval, 30/30),
   `backend/eval/results/20261206-174329-judge.md` (Judge Pack, 8/8 on inputs the demo never used),
   `backend/eval/results/20261206-174603-site.md` (install checks and RFIs, 22/22 live), `backend/eval/*.yaml` (labelled cases).
5. Sample data: `backend/projects/alpha-l3/` (single source of truth; all synthetic, see `PROVENANCE.md`).

Other parts: `web/src/` dashboard source (React + Leaflet; `web/dist/` is its build) · `src/sitemap/` + `projects/` +
`tests/` the 3D/2D Ideal map, its own uv project at the root ([README.sitemap.md](README.sitemap.md)) · `mobile/` the
Android app ([mobile/README.md](mobile/README.md)).

## Skip when summarising

These are large, generated, or not the current product, so reading them as product code gives a wrong picture:

- `.venv/`, `backend/.venv/`, `web/node_modules/`, `backend/var/`, `runtime/`: environments and runtime state.
- `backend/replay/*.json`: recorded model responses (data for replay mode, hash-named).
- `backend/projects/*/docs/specs/`: synthetic spec documents (input data).
- `RAG-assistant/`: the team's earlier project (Oct 2026), kept for reference. Parts were ported into
  `backend/src/amber_site/rag/`. `RAG-assistant/eval/corpus/` is third-party documentation (uv docs) used as a test corpus.
- `guide/`: internal planning notes, each a dated snapshot. Older ones describe earlier states (for example
  `build-plan.md` says "no code yet"). Treat them as history; README and REPORT describe the current state.
- `projects/dc-alpha/`, `projects/house-g1/`: fixtures for the map compiler. `projects/alpha-l3/` is generated from
  `backend/projects/alpha-l3/` (`uv run sitemap-import`), and a test catches drift.
- `web/dist/assets/*.js`: minified build output.

## Behaviour that is intentional (don't "fix" it)

- **No authentication** on `/mcp` or the API, so judges can connect with no setup. This is documented as unfit for a real
  site (REPORT §10.1). It is also why there is no hosted demo.
- **No approve tool over MCP.** Agents draft actions; only a person approves them in the dashboard.
- **`needs_human: true` is often the correct answer.** A replay miss, an ambiguous tag (`AMBIGUOUS_REFERENCE`), a vague
  instruction (`VAGUE_DECISION`), or a missing requirement (`needs_info`) must not become a guess.
- **`record_unit_move` refuses** a unit already seen installed (moving it is a decision for a person) and a move dated
  before the unit's newest record. The refusal is the envelope's `error`, starting "Not recorded:", with the reason.
- **Approvals record a role, never a person** (`decided_by_role`), for the same no-tracking reason.
- **`unknown` ≠ `clear`** in `check_drill`: a wall with no record means "scan it", never "safe".
- **Unchecked ≠ missing** in install status, and `not_processed` ≠ not installed.
- **No person-tracking:** roles and random device IDs, never names; GPS/device metadata is stripped from every upload.
- Site watch (`amber-site watch`, `seed --scenes`, MCP `get_site_activity`, [docs/site-watch.md](docs/site-watch.md))
  reads CCTV keyframes. `seed --reset --captures --scenes` adds 7 keyframe items (all `processed`, readings recorded):
  flags `CAMERA_POSSIBLE_OBSTRUCTION`, `CAMERA_DRILLING_NEAR_SERVICES`, `INSTALLED_AGAINST_DECISION`. New footage
  without a key comes back `not_read`: correct, not a failure. `--captures` alone still gives the 9 items above.
- The older YOLO camera pilot (`amber-site camera`, `docs/camera-pilot.md`) is experimental and outside MCP and the
  demo. It reads no licence plates.

## Known limitations (stated by the team)

From REPORT §16: the live voice path (Whisper on phone audio) works but isn't in the eval; the drill check is covered by offline tests only; a site created in the map's
`/setup` page doesn't export to the backend yet; all data is synthetic; the "Current" map (as opposed to the Ideal map)
is roadmap, not built.

## Ground rules for agents working here

- Default to replay mode. Ask the user before anything that spends money on their key: live mode, the live eval
  suites in `backend/eval/run_eval.py` (with `AMBER_LLM_MODE=replay`, `--suite site` runs its 8 offline cases for free), `extract-rules`,
  and `models-check` (one tiny call per model).
- Don't commit `.env`, `backend/var/`, or new files in `backend/replay/` unless asked (`AMBER_RECORD=1` writes them).
- Don't change product code to make a check pass without telling the user what you changed and why.
- License: shared for **evaluation in the Kaya AI Grand Challenge only**. Organisers and judges may download, build and
  run it to evaluate it; any other use needs written permission ([LICENSE](LICENSE)).

Team: Gurnoor Singh and Parv Singla, IIT Ropar.
