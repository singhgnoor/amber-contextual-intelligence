# AGENTS.md

How to run, check, tour and summarise this repository. These notes are for anyone reviewing it, including an AI
agent that has never seen it before. The [README](README.md) explains the product. This file covers how to get it
running, where everything is, and what not to misread.

The run commands, expected outputs, routes, test results and offline eval results below were checked on a **fresh clone
on 2026-12-07** (Windows 11, uv 0.13.7). Every figure comes from [docs/NUMBERS.md](docs/NUMBERS.md). If this file and
NUMBERS.md ever disagree, NUMBERS.md is right and this file is out of date.

---

## What this is, in one paragraph

**Site Memory for Amber** is an entry in the Kaya AI Grand Challenge (Track 02, Contextual Intelligence) by Gurnoor
Singh and Parv Singla (IIT Ropar). It captures the decisions made on a construction site (voice memos, photos, typed
notes and fixed CCTV), pins each one to the spot it is about, checks it against the spec, purchase orders, deliveries
and schedule, and answers questions like *"why is this here?"* with its sources. The backend is Python (FastAPI,
LangGraph and SQLite). Around it are a React dashboard, a 2D/3D "Ideal" site map, an Android capture app, and an
**MCP server with 23 tools**, so Kaya's agent, Amber, can call it directly. The design rule throughout is **the LLM
extracts, code decides**. Anything uncertain goes to a person (`needs_human`) instead of being guessed.

## Run it: one command

You only need [uv](https://docs.astral.sh/uv/). uv fetches Python 3.12+ and every dependency on first use. You don't
need Node, because the built dashboard is committed in `web/dist/`. ffmpeg comes with the `imageio-ffmpeg` package.

From the **repo root**:

```bash
# macOS / Linux / Git Bash
export AMBER_LLM_MODE=replay && uv run --directory backend amber-site seed --reset --captures && uv run --directory backend amber-site serve
```

```powershell
# Windows PowerShell (5.1 or 7). If the seed step prints errors, stop and see "When something goes wrong".
$env:AMBER_LLM_MODE='replay'; uv run --directory backend amber-site seed --reset --captures; uv run --directory backend amber-site serve
```

`seed` loads the sample project and runs the scripted site walks and photos through the pipeline. `serve` starts the
dashboard, API, MCP server and 3D map. Run `seed` before `serve`: `serve` on its own loads the reference data but none
of the demo story. To add the CCTV demo, seed with `seed --reset --captures --scenes` instead (see
[Site watch](#site-watch-cctv)).

Then open:

| URL | What |
|---|---|
| http://127.0.0.1:8000/ | Dashboard |
| http://127.0.0.1:8000/map/ | 2D/3D Ideal site map (proxied from a second process on port 8001) |
| http://127.0.0.1:8000/room/304 | The room brief a door QR code opens (Electrical Room 304) |
| http://127.0.0.1:8000/foresight/room/204 | Site Foresight's door brief for a demo room: HOLD, options and decide-by date ([Site Foresight](#site-foresight-what-happens-next)) |
| http://127.0.0.1:8000/rooms/qr | Printable QR signs for every door |
| http://127.0.0.1:8000/map/build | Automatic build: drop in a drawing and documents, watch the Ideal map build itself ([README.sitemap.md](README.sitemap.md#automatic-build-drop-in-the-documents-the-map-builds-itself)) |
| http://127.0.0.1:8000/upload | Phone capture form (Eyes of Amber, web version) |
| http://127.0.0.1:8000/docs | REST API (OpenAPI) |
| http://127.0.0.1:8000/mcp | MCP server, streamable HTTP |

**What to expect.** The first run installs the dependencies, CPU-only torch included, which takes a few minutes on a
cold uv cache. Seeding then takes under a minute. It prints `LLM mode: replay (available: True)` and then JSON listing
**9 items, all `"status": "processed"`** (5 scripted site walks and 4 photos). `serve` keeps running in the
foreground. It prints `3D map: starting on port 8001` and `Uvicorn running on http://127.0.0.1:8000`. The map's
first start sets up a second uv environment at the repo root, so `/map/` can take a minute to answer.

### Why `AMBER_LLM_MODE=replay`, even if you have a key

The mode is picked in `backend/src/amber_site/config.py`:

- `AMBER_LLM_MODE`, if it is set. Otherwise:
- `openai` (live, paid calls) if `OPENAI_API_KEY` is set **anywhere in the environment**. Otherwise:
- `replay`, which serves the recorded model responses committed in `backend/replay/`. No network, no cost.

So a key that happens to be in your shell silently switches the demo to live calls. If that key is invalid, has no
credit, or can't use the configured models, **every seed capture comes back `"failed"`** (we reproduced this: a 401 on
all 9). Replay gives the demo exactly as recorded, offline and free. Use live mode only to try **new** inputs (your own
photos or voice memos), and only if the person whose key it is agrees to the spend. Check the key's access first with
`uv run --directory backend amber-site models-check`, which makes one tiny call per model.

## Show it to someone in 10 minutes

With `serve` running, this order shows the whole product. Every step works offline in replay mode.

1. **Amber's side, in its own words.** `cd backend && uv run python tools/amber_story.py` connects over MCP the way
   Amber would and prints each call and answer. You'll see 6 critical problems, the reason DB-3C sits where it does
   (with the recording timestamp), a drill check that says **stop** (a water pipe 37 mm away) and one that says
   **unknown** (no record of that wall, so scan it), and a spec answer next to a refusal where the spec says nothing.
   It is read-only.
2. **The dashboard** (`/`). It opens on **Today**: what to stop work on, what waits for your OK, late deliveries and
   open questions. The tabs are **Today · Equipment · Problems · Needs your OK · Questions · Stock · Installs ·
   Cameras · Site log**, and **More…** opens **Sent to people · Sent to phones · Add a note · Usage & cost**. Click DB-3C on the plan to
   see its whole decision trail. The badge on each answer (Sure, Likely, Check this, Needs a person) comes from
   evidence, not from the model.
3. **A person approves, the map moves.** Open `/map/` in a second tab. In **Needs your OK**, approve the DB-3C drawing
   revision and the panel moves into the corridor on the Ideal map, which becomes version 2. `uv run python
   tools/amber_story.py --with-person` does the same from Amber's side: a person approves, Amber delivers the raise,
   and the map updates. Approving changes the demo database (see [Reset](#reset-the-demo)).
4. **At the door.** `/room/304` is what a worker sees after scanning the QR sign on Electrical Room 304: what's planned
   there, open problems, approvals waiting, and what's behind the walls. `/rooms/qr` prints the signs.
5. **Inputs the demo never used.** `cd backend && uv run python eval/run_eval.py --suite judge` runs the **Judge Pack**
   ([eval/judge_cases.yaml](backend/eval/judge_cases.yaml)): 8 inputs, each with its expected result written from the
   project records before any run.
6. **The numbers.** [docs/NUMBERS.md](docs/NUMBERS.md) lists every figure we quote, the file it comes from, and the
   command that reproduces it.
7. **What happens next (Site Foresight).** `cd backend && uv run site-foresight run`, then open `/foresight/room/204`:
   *HOLD — do not screed Room 204*, with the last day to act, what each option costs and what doing nothing costs.
   The 3-minute script is [docs/site-foresight/DEMO_SCRIPT.md](docs/site-foresight/DEMO_SCRIPT.md).

## Check it works

Run these in `backend/` while `serve` is running. If `serve` is on another port, pass that URL. The expected results
are the figures in [docs/NUMBERS.md](docs/NUMBERS.md).

| Check | Command | Expected |
|---|---|---|
| Health | `curl http://127.0.0.1:8000/api/health` | `"ok":true,"llm_mode":"replay","llm_available":true` |
| MCP, end to end | `uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp` | Exit 0. `check_drill(18,33,1.15)` → `stop` (water pipe 37 mm away) · `lookup_spec` → `sccr_kA ≥ 50 kA` · `room_brief(QR-L3-304)` → `stop` · install check at CH-1 → `installed` · the SB-2 fault-rating RFI answered by `AMBER` · the riser-door RFI left open and raised to `SITE_MANAGER` |
| Backend tests (offline, a few minutes) | `uv run pytest -q` | NUMBERS.md, "Backend tests" |
| Site map tests (from the **repo root**) | `uv run pytest -q tests` | NUMBERS.md, "Site map tests" |
| Every eval suite, offline | `uv run python eval/run_eval.py --suite capture` (then `site`, `judge`, `watch`) | 30/30 · 22/22 · 8/8 · 17/17, the same results as the live runs, at $0 |
| CLI | `uv run amber-site ask DB-3C` · `uv run amber-site spot 304` · `uv run amber-site flags` | JSON envelopes |
| Site Foresight | `uv run site-foresight run` | One line per room: 101 CLEAR · 204 HOLD, decide by Wed 16 Dec 2026: expedite · 302 UNVERIFIED (1 of 3 known) · the rest HOLD with "no action is needed now" or "verify" ([NUMBERS.md](docs/NUMBERS.md#site-foresight-offline-2026-12-17)) |

Some test skips are expected. `test_lettuce_integration` skips when the LettuceDetect model isn't in the local
HuggingFace cache, `test_camera` skips without OpenCV (an optional extra), and one ffmpeg audio test skips on some
platforms.

The open RFI in the smoke test is correct behaviour, not a failure. With no model available, Amber refuses to answer
what it can't cite and routes the question to a person (`open by unavailable`).

Each eval run writes a report to `backend/eval/results/` (`<timestamp>-<suite>.md` and `.json`). Those files are there
to read. Don't commit them unless you were asked to.

### Reset the demo

`mcp_smoke.py` writes to the demo database (one CH-1 install check and two RFIs), and so do approvals and
`amber_story.py --with-person`. To get the clean demo back, stop `serve`, run
`uv run --directory backend amber-site seed --reset --captures` again, and restart `serve`.

### Calling the tools yourself (as Amber would)

- **HTTP:** while `serve` runs, any MCP client can connect to `http://127.0.0.1:8000/mcp` (streamable HTTP, no auth).
  `backend/tools/mcp_smoke.py` is a short working example client.
- **stdio:** `uv run --directory backend amber-site mcp`. Set `AMBER_LLM_MODE=replay` in the client's environment
  for offline use. There is an example Claude Desktop config in
  [docs/claude_desktop_config.example.json](docs/claude_desktop_config.example.json).
- Every tool returns the same envelope: `result, confidence, confidence_breakdown, needs_human, needs_human_reason,
  sources[], run_id, cost_usd, latency_ms, models[]`. Errors come back in that envelope too, with
  `needs_human_reason: "request_error"` or `"internal_error"`, never as a stack trace.
- Good first calls on the sample site: `ask_why(element="DB-3C")`, `check_spot(marker_id="QR-L3-304")`,
  `list_open_flags()`, `check_drill(x=18, y=33, z=1.15)`, `lookup_spec(question="what fault rating does SB-2 need?")`.
- The README's [MCP tools](README.md#mcp-tools) table describes all 23 tools.

### Site watch (CCTV)

`seed --reset --captures --scenes` adds 7 synthetic CCTV keyframes from three fixed cameras, all `processed`, with their
readings recorded. They raise `INSTALLED_AGAINST_DECISION` (DB-3C installed against its move decision),
`CAMERA_DRILLING_NEAR_SERVICES` and `CAMERA_POSSIBLE_OBSTRUCTION`, shown in the **Cameras** tab and through MCP
`get_site_activity`. `amber-site watch --source CAM-L3-303=projects/alpha-l3/cctv/cam-l3-303.mp4` (in `backend/`)
runs the edge worker on a clip or an RTSP stream. New footage without a key comes back `not_read`, which is correct
behaviour, not a failure. Details: [docs/site-watch.md](docs/site-watch.md).

## When something goes wrong

| Symptom | Cause | Fix |
|---|---|---|
| Seed prints `"failed"` for captures, and stderr shows `AuthenticationError`, `401` or `model_not_found` | A key is in the environment, so the mode is `openai` | Set `AMBER_LLM_MODE=replay` and run the seed again with `--reset` |
| Dashboard looks empty or still shows failed captures | `serve` was started before `seed --captures`, or the old database came from a failed seed | Stop the server, run `uv run amber-site seed --reset --captures`, start `serve` again. `--reset` deletes `backend/var/` (database, media, checkpoints), except Site Foresight's `var/foresight/` |
| `Port 8000 is already in use: another server answers there (often an earlier amber-site serve still running)` | Another server answers on 8000, often an earlier `serve` | Stop it, or use `amber-site serve --port 8010` (or `AMBER_PORT`) |
| `3D map: something already runs on port 8001; /map/ will use it.` and `/map/` shows the wrong thing | Another process holds 8001, often a map left over from an earlier run | Stop it, or set `SITEMAP_PORT=8011` |
| `/map/` says "Ideal map is not running" | The map process is still installing, failed, or `--no-map` was used | Wait a minute, or run it on its own with `uv run sitemap` from the repo root |
| Ports still busy after you stopped `serve` (Windows) | Killing the parent process hard can leave the backend and map processes running | Find and stop the processes listening on 8000 and 8001 |
| `uv sync` fails on `torch` | `download.pytorch.org` is blocked by a proxy (the CPU wheel comes from there on Windows and Linux) | Fix network or proxy access. macOS uses PyPI |
| The first *"why?"* or RFI answer is slow or hangs | First use downloads the LettuceDetect grounding model (about 600 MB from HuggingFace) | Wait, or set `AMBER_GROUNDING=off` (answers are then never marked "verified") |
| `UnicodeEncodeError` when printing `≥` or `→` | The Windows console code page | Set `PYTHONIOENCODING=utf-8` (the `amber-site` CLI already handles this; `tools/mcp_smoke.py` may need it) |
| A new photo or memo comes back `needs_human`, or an install check comes back `not_processed` | Replay mode only has responses for the sample inputs | Expected. Reading new media needs a live key, and it is never guessed |
| `ModuleNotFoundError: amber_site` when running pytest at the repo root | Pytest at the root also collects `backend/tests` | Run `uv run pytest -q tests` at the root, and run the backend tests from `backend/` |
| `uv sync` at the root didn't install the backend | There are **two separate uv projects**: the root is `sitemap` (the map), and `backend/` is `amber-site` | Use `--directory backend`, or `cd backend` first |

Config lives in environment variables, optionally in `backend/.env` (copy `backend/.env.example`, where every variable
is documented). Real environment variables win over `.env`. Never commit `.env`.

## Map

Read these first, in this order:

1. [README.md](README.md): what it does, a superintendent's day with it, the 23 MCP tools, results, models and cost.
   The [pitch deck](docs/pitch-deck.pdf) tells the same story in 10 slides: the problem we chose, why the
   design looks the way it does, and what we measured. The team's narration is in the speaker notes of
   [the PPTX](docs/pitch-deck.pptx).
2. [docs/NUMBERS.md](docs/NUMBERS.md): every figure we quote, its file and how to reproduce it.
3. [docs/REPORT.md](docs/REPORT.md): the technical report. Architecture (§3–5), grounding (§6), confidence and handoff
   (§7), actions and the outbox for Amber (§8), spec search (§9), MCP (§10.1), procurement context (§10.6), site watch
   (§10.7), evaluation (§11), design decisions (§15), limitations (§16).
4. [docs/DECISIONS.md](docs/DECISIONS.md): every gap we found, the number that made it matter, what we changed and
   what it measured afterwards.
5. The code, in `backend/src/amber_site/`:
   - `pipeline.py`: the LangGraph capture pipeline (transcribe or read → extract twice → ground → resolve → check → score → pin → draft actions)
   - `services.py`: everything the API, MCP and CLI share. `envelope()` defines the response shape
   - `mcp_server.py`: the 23 MCP tools · `api.py`: REST routes and pages · `cli.py`: `serve`, `seed`, `mcp`, `ask`, `watch`, …
   - `grounding.py`, `rag/grounding/`: checks that every extracted value really appears in its source
   - `checks.py`, `confidence.py`, `resolve.py`: rule checks in plain Python, confidence from evidence, linking tags across records
   - `installs.py`, `rfi.py`, `walls.py`, `inventory.py`, `raises.py`: install checks, RFIs, behind-the-wall records and the drill check, stock and unit moves, the outbox for Amber
   - `site_watch.py`, `scene.py`: CCTV keyframes read against the records
   - `llm.py`: the only place models are called, with replay, recording and a per-call cost log
   - `rag/`: clause-level spec search (labels, BM25 and embeddings) and rule extraction
6. Evidence: the result files linked from NUMBERS.md (`backend/eval/results/20261206-*.md`), and the labelled cases in
   `backend/eval/*.yaml`. The red-team regression tests are `backend/tests/test_redteam_*.py`.
   - `foresight/`: Site Foresight. `gate.py` (HOLD / UNVERIFIED / CLEAR, plain code), `graph.py` and `rules/` (which
     work covers which), `extraction.py` (the one LLM call: links with a verbatim quote), `simulator.py`, `model.py`,
     `rollout.py`, `planner.py` (world model and planner), `engine.py`, `report.py`, `cli.py`
7. Sample data: `backend/projects/alpha-l3/`, the single source of truth. All of it is synthetic (see `PROVENANCE.md`
   there). `routing.yaml` and `routing.autonomous.yaml` there decide what Amber may send on its own.

Other parts: `web/src/` is the dashboard source (React and Leaflet; `web/dist/` is its build). `src/sitemap/`,
`projects/` and `tests/` are the 2D/3D Ideal map, its own uv project at the root ([README.sitemap.md](README.sitemap.md)).
`mobile/` is the Android app ([mobile/README.md](mobile/README.md)). `samples/new-project/` holds starter files for
setting up a new site in the map.

## Skip when summarising

These are large, generated or not the current product, so reading them as product code gives a wrong picture:

- `.venv/`, `backend/.venv/`, `web/node_modules/`, `backend/var/`, `runtime/`: environments and runtime state.
- `backend/replay/*.json`: recorded model responses (data for replay mode, named by hash).
- `backend/projects/*/docs/specs/`: synthetic spec documents (input data).
- `backend/eval/watch_frames/`: synthetic CCTV stills for the site watch eval.
- `RAG-assistant/`: the team's earlier project (Oct 2026), kept for reference. Parts of it were ported into
  `backend/src/amber_site/rag/`. `RAG-assistant/eval/corpus/` is third-party documentation (the uv docs) used as a test
  corpus.
- `guide/`: internal planning notes from Nov 28 to Dec 2, each one a dated snapshot. The older ones describe earlier
  states (for example, `build-plan.md` says "no code yet"). Treat them as history. The README, NUMBERS.md and REPORT
  describe the current state.
- `projects/dc-alpha/`, `projects/house-g1/`: fixtures for the map compiler. `projects/alpha-l3/` is generated from
  `backend/projects/alpha-l3/` (`uv run sitemap-import`), and a test catches drift between the two.
- `web/dist/assets/*.js`: minified build output.
- `docs/REPORT.pdf`: a PDF export of `docs/REPORT.md` (Dec 8). The Markdown is the source.

## Behaviour that is intentional (don't "fix" it)

- **No authentication** on `/mcp` or the API, so judges can connect with no setup. The report says this is unfit for a
  real site (§10.1). It is also why there is no hosted demo.
- **No approve tool over MCP.** Agents draft actions, and only a person approves them in the dashboard. In both routing
  files, anything that commits money or changes a drawing waits for a person, and a test checks it.
- **`needs_human: true` is often the correct answer.** A replay miss, an ambiguous tag (`AMBIGUOUS_REFERENCE`), a vague
  instruction (`VAGUE_DECISION`) or a missing requirement (`needs_info`) must not become a guess.
- **`record_unit_move` refuses** to move a unit that has already been seen installed (that is a decision for a person),
  and refuses a move dated before the unit's newest record. The refusal is the envelope's `error`, starting
  "Not recorded:", with the reason.
- **Approvals record a role, never a person** (`decided_by_role`).
- **`unknown` is not `clear`** in `check_drill`: a wall with no record means "scan it", never "safe". Site Foresight's
  gate follows the same rule: a room whose dependencies aren't all known is **UNVERIFIED — scan before covering**, never
  CLEAR, and no forecast or model output can clear it. A HOLD next to a "do nothing" option is not a contradiction:
  the gate is a safety rule, the options table compares money at placeholder rates.
- **Unchecked is not missing** in install status, and `not_processed` is not "not installed".
- **No tracking of people:** roles and random device IDs, never names. GPS and device metadata is stripped from every
  upload. Site watch counts heads only, and reads no faces and no number plates.
- **Unit locations are "last recorded", never "is at".**
- **An unreadable photo is refused with 422** (`retake: true`) on the upload route and over MCP, and nothing is
  stored. Seed and eval inputs call the service directly and are not gated: `np-crah-blurred.jpg` is blurred on
  purpose. See [docs/DECISIONS.md](docs/DECISIONS.md#s1-a-photo-nobody-could-read-is-refused-on-the-phone--done-branch-subtle-additions).
- **Notices to phones are a pull** (`GET /api/projects/{id}/notices?device_id=…&zone=…`). Polling it creates notices
  from the records, so the first poll after a seed shows the holds. The room in the query is never stored.
- The older YOLO camera pilot (`amber-site camera`, [docs/camera-pilot.md](docs/camera-pilot.md)) is an experiment,
  outside MCP and outside the demo.

## Known limitations (stated by the team)

From REPORT §16:
- The voice eval is 10 memos from one speaker on one phone (10/10 live, [docs/NUMBERS.md](docs/NUMBERS.md)); it needs a key and the recordings, so it doesn't replay offline.
- The drill check is covered by offline tests only.
- Site watch was measured live on synthetic stills, not on real CCTV footage.
- A site created on the map's `/setup` or `/build` page doesn't export to the backend yet.
- The automatic build's scan path has one recorded model reading (gpt-6-luna, the sample scan in
  `samples/auto-build/`). Any other scan needs a live key (`AMBER_LLM_MODE=openai`).
- All data is synthetic.
- The "Current" map (as opposed to the Ideal map) is on the roadmap and not built.
- Site Foresight is trained and evaluated on a simulator, with placeholder rates; in its evaluation the planner never
  chose to expedite. Full list: [docs/site-foresight/EVALUATION.md](docs/site-foresight/EVALUATION.md) §8.

## Site Foresight: what happens next

Site Foresight (`backend/src/amber_site/foresight/`) looks forward. For every room it puts a **gate** on the door
(HOLD, UNVERIFIED or CLEAR, plain code over which work covers which and what an inspector verified), and for every
HOLD a **forecast** from a small trained world model: the chance the covering work goes on over unfinished work if
nothing is done, each option's expected cost, and the last day to act. Everything runs offline with the committed model
and recorded extractions. Start here: [docs/site-foresight/README.md](docs/site-foresight/README.md).

- `cd backend && uv run site-foresight run` gates and forecasts the demo site (a separate 3-floor block in
  `backend/demo/site_foresight/`, not Amber's sample project) and saves the door briefs. `uv run site-foresight explain
  --room 204` prints one room. `uv run site-foresight reset` forgets confirmations, checks and saved runs.
- With `serve` running: `/foresight/room/{room}` is the door brief and `/api/foresight/rooms/{room}` the JSON (gate
  recomputed live, forecast from the last `run`). `/room/{room}` shows it only for a room Amber's own project doesn't
  have: **`/room/301` and `/room/302` are Amber's data halls**, so open `/foresight/room/302` for Site Foresight's 302.
- `amber-site seed --reset` keeps `backend/var/foresight/`, so the forecast survives a reseed. A door on HOLD with no
  saved forecast says "No forecast saved yet": run `site-foresight run`.
- Live extraction is opt-in only (`AMBER_FORESIGHT_PROVIDER=openai`); a key in the environment never switches it on.
- Figures: [docs/NUMBERS.md](docs/NUMBERS.md#site-foresight-offline-2026-12-17). Not over MCP yet (roadmap).

## Ground rules for agents working here

- Default to replay mode. Ask the person before anything that spends money on their key: live mode, live eval runs,
  `extract-rules`, and `models-check`.
- Don't commit `.env`, `backend/var/`, eval result files, or new files in `backend/replay/` unless you were asked to
  (`AMBER_RECORD=1` writes them).
- Don't change product code to make a check pass without telling the person what you changed and why.
- Quote figures only from [docs/NUMBERS.md](docs/NUMBERS.md).
- License: **assigned to KAYA** under the Superdawn Hackathon IP terms. All rights, title and interest belong to KAYA,
  and any other use needs KAYA's permission. Third-party open source components stay under their own licenses
  ([LICENSE](LICENSE)).

Team: Gurnoor Singh and Parv Singla, IIT Ropar.
