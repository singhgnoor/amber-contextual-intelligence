# Kaya Hack — Repo State & Plan to Submission

_Last updated: Dec 2, 2026 (snapshot table and the Dec 2 update below); sections 2 onward are the Nov 30 record · Companion to [build-plan.md](build-plan.md) (rules and judging) and [hackathon_info.md](hackathon_info.md)_
_Deadline: **Sunday, Dec 6, 2026, 11:45 PM IST** (Round 1 closes). Finale in Mumbai on Dec 17 for the top 10._

> **Status: the product is built and on `main`, and the Maps branch is now merged too. What's left is
> hardening, the deck, the video and submission.**
> Re-checked on Nov 30 at commit `1d629a6` (`main`, in sync with `origin/main`, clean tree) against the code,
> both test suites, the eval result files and the local seeded database (`backend/var/app.db`, last written
> Nov 29 21:46, i.e. the live seed run; it has not been re-seeded since).
> Not checked: a no-key replay run on a fresh clone, a real voice memo end to end, and MCP against the seeded DB.
> `build-plan.md` still says "Planning. No code yet." Its rules and judging sections are still right, but treat
> its schedule and status as history.

> **Dec 2 update.** Since Nov 30: door QR + room brief, what's behind this wall + drill check, notes on walls in 3D
> (Dec 1); install checks ("Seen installed ✓", ghosts) and RFIs (Dec 2, commit `84f8bb0`); a fixed-camera pilot
> (Parv, Dec 1, experimental, see [docs/camera-pilot.md](../docs/camera-pilot.md) and sprint plan Q7). Then the MCP
> hardening pass: one error envelope for every failure, a guarded `media_url` fetch (public addresses only, real media
> only), and lossless metadata stripping of every photo and recording at intake (sprint gap G6). Re-checked Dec 2 on a
> fresh no-key seed: MCP smoke test passes with **21 tools**; site map **71 passed**.
> Later on Dec 2: Q1 settled and built (`INSTALLED_IN_WRONG_ROOM`, `INSTALLED_AGAINST_DECISION`, ⚠ ghost with a line to
> the decision's spot); the site eval suite (`--suite site`, 14 install-check and RFI cases: offline 8/8 runnable
> correct, 6 need a live run with a key); the README key table and "no hosted demo" note (G4/Q5); `serve` starts the
> 3D map (G2). Backend **190 passed, 2 skipped**. Still open: the live site-eval run, Q7 (camera pilot).

> **Dec 2 (night): judge panel review.** See [panel-review-2026-12-02.md](panel-review-2026-12-02.md). Re-checked on a
> fresh no-key clone at `a799526`: 190 + 2 skipped and 71 tests pass, seed, site eval (8/8 runnable) and MCP smoke
> (21 tools) all reproduce. New P0 findings: concurrent-read 500s (B1), open REST approvals (B2), overconfident
> `lookup_spec` (B3), private repo with no licence (B4), plus B5–B8. Deck and video are still not started.

---

## 1. Snapshot

| Area | State | Where |
|---|---|---|
| Pipeline (capture → transcribe/read → extract → ground → resolve → check → confidence → pin → draft action) | **Done** | `backend/src/amber_site/pipeline.py` (LangGraph) |
| Label-aware search over specs + SQL over tables | **Done** | `backend/src/amber_site/rag/` |
| Spec rules: LLM extracts, code checks | **Done** (`extract-rules` → `spec_rules.json`) | `rag/rules.py` |
| Grounding checks on all model-written prose | **Done** | `grounding.py`, `rag/grounding/` |
| FastAPI + `/upload` form + `/app.apk` | **Done** | `api.py` |
| MCP server (Streamable HTTP at `/mcp` + stdio), **21 tools**, same envelope on errors, guarded media fetch | **Done** (Dec 2). No login, on purpose for the hackathon; stated in the README and report §10.1 | `mcp_server.py` |
| Web dashboard (map, Why, Feed, Flags, Approvals, Raised, RFIs, Installed?, Inventory, Capture, Cost, Connect phones QR, Door QR codes) | **Done**, built `web/dist/` committed | `web/` |
| Android app "Eyes of Amber" (photo, voice memo, note + room) | **Done**. Sends a random per-install device ID, never a name (gap 8). Debug APK attached to GitHub release `v0.1-round1` (private repo: judges need access or the repo made public) | `mobile/` |
| **Ideal site map** (Parv): compiler, versioning, 2D + 3D viewer | **Merged Nov 30**. Separate package and server; served through the dashboard at `/map`; its `projects/alpha-l3` is generated from the backend sample and a test catches drift (gap 14) | `src/sitemap/`, `projects/`, `README.sitemap.md` |
| Sample project "Project Alpha, Data Hall Level 3" | **Done**, all synthetic. One source of truth: `backend/projects/alpha-l3`; the map copy is generated (`uv run sitemap-import`); `projects/dc-alpha` is a compiler fixture | `backend/projects/alpha-l3/` |
| Replay mode (demo runs without an API key) | 104 recorded responses committed; **a no-key run on a fresh clone hasn't been tested** (Dec 4) | `backend/replay/` |
| Seeded demo story | **Fixed, re-checked Nov 30 via replay in a temp dir**: reversal linked as a contradiction, DB-3C move at 0.985 (goes to a person for the riser-work clash), wrong-unit photos go to a person, no stale failure flags. Your local `backend/var/app.db` is still the old seed: re-seed before recording | `backend/var/app.db` |
| Cost and latency per run | **Measured** on the live eval | README "Models, cost and speed" |
| Accuracy eval (30 cases) + search/rules/grounding suites | **Live Nov 30 on the final code: 28/30, handoff 1.00, 0 confidently wrong, 0 invented, 0 false actions**; search 33/35 dev + 12/15 held out | `backend/eval/results/20261130-155716.md`, `20261130-154456-rag.md` |
| Site eval: install checks + RFIs (14 cases) | **Offline Dec 2: 8/8 runnable correct, 0 confidently wrong, 0 false flags.** S05–S09 and R03 need a live run (`AMBER_RECORD=1 … --suite site`) | `backend/eval/site_cases.yaml`, `eval/results/20261202-134344-site.md` |
| Offline tests | Backend **190 passed, 2 skipped**, site map **71 passed** (Dec 2) | `backend/tests/`, `tests/` |
| Privacy: photo/recording metadata | **Stripped at intake** (Dec 2), losslessly; HEIC refused | `media_meta.py` |
| Raising to Amber: outbox, inventory, change impact, installs | **Done Nov 30** (section 4b); live eval 20/30 (22/30 re-scored), installs 5/5, 0 false actions | `raises.py`, `inventory.py`, `eval/results/20261130-130359.md` |
| README with setup | **Updated Nov 30** (gap 13); team names still to fill in | `README.md` |
| Pitch deck (8–10 slides) | **Not started** | — |
| Demo video (≤ 5 min) | **Not started** | — |
| Team names and affiliations in README / Devpost | **Not done** | — |
| Devpost submission | **Not done** | — |

## 2. What changed from the Nov 29 plan

The Nov 29 version of this doc proposed a plan. Here is how the build turned out differently:

- **Layout.** The plan had `core/`, `pipelines/`, `api/` and `mcp_server/` at the top level. Instead everything
  is one Python package, `backend/src/amber_site/`, managed by uv (`cd backend`, then `uv run amber-site …`).
  Since the Maps merge, the **repo root is a second uv project** (`pyproject.toml` name `sitemap`, its own
  `uv.lock` and `.venv`). Running `uv sync` at the root installs the site map, not the backend.
- **Sample project.** The plan was a panelboard `MDP-2` and spec 26 24 16. What we built is a data hall
  (Alpha L3, plan sheet A-301 rev C, 72 × 40 m), with **switchboard SB-2** and spec **26 24 13 §2.3.C (≥ 50 kA)**
  as the main conflict. 26 24 16 Panelboards is still in the specs.
- **Two clients, as planned.** The Android app is real and works through a `cloudflared` tunnel (campus Wi-Fi
  blocks devices from talking to each other, and the browser needs HTTPS for the camera and mic). It does not
  use QR stickers per room: a worker scans the portal QR code once and picks the room in a list.
- **Grounding.** The plan was quote checks, with LettuceDetect optional. Both are in: quotes, numbers and codes
  are checked in code, and LettuceDetect runs locally on CPU as one more check on prose.
- **Models.** OpenAI as planned: `gpt-6.1-terra` (extraction, vision, rules, answers), `gpt-6-luna`
  (label suggestions from closed lists), `whisper-1`, `text-embedding-3-large`.
- **No approve tool over MCP, on purpose.** Agents draft actions; only a person approves them in the dashboard.
- **Ideal vs Current.** `docs/architecture.md` says the build has one map (current state only) and that
  Ideal-vs-Current is outside it. The Maps merge added a working **Ideal** map as a separate viewer. The
  **Current** map in its README is marked "next" and does not exist. The README now links to the site map
  viewer, but `architecture.md` hasn't been updated.

## 3. What's in the repo now

### 3.1 Backend (`backend/src/amber_site/`, about 6,900 lines of Python)

| File | Job |
|---|---|
| `pipeline.py` | LangGraph pipeline for a capture: transcribe or read the photo (twice) → extract decisions (2 passes) → ground → resolve → check → score → pin → draft actions |
| `grounding.py` | Every extracted field must quote its evidence; numbers and codes must really appear in it |
| `resolve.py`, `normalize.py`, `geometry.py` | Tags, aliases, spoken codes ("S B two"), rooms, QR markers, units, plan coordinates |
| `checks.py` | Plain-Python checks: spec rules, contradictions, drawings, orders, deliveries |
| `confidence.py` | Confidence from evidence with hard caps; sets `needs_human` and `needs_human_reason` |
| `services.py` | What the API, MCP and CLI share: why, spot, flags, history, spec lookup, approvals |
| `llm.py`, `pricing.yaml` | OpenAI calls, a cost and latency log for every call (`model_calls`), record and replay |
| `rag/` | Clause splitter for specs, label extractor, BM25 + FAISS + exact labels fused by rank, rule extraction, LettuceDetect grounding |
| `api.py` | REST API (18 `/api` routes), the `/upload` web form, `/app.apk`, and the built dashboard |
| `mcp_server.py` | `ask_why`, `check_spot`, `list_open_flags`, `get_spot_history`, `lookup_spec`, `list_pending_actions`, `log_site_observation`. All return the same envelope: `result`, `confidence`, `confidence_breakdown`, `needs_human`, `needs_human_reason`, `sources[]`, `run_id`, `cost_usd`, `latency_ms`, `models[]` |
| `cli.py` | `serve`, `mcp`, `seed [--captures]`, `report`, `ask`, `spot`, `flags`, `models-check`, `extract-rules` |
| `db.py`, `seed.py` | SQLite (WAL) store; loads the sample project and runs the scripted captures |

### 3.2 Sample project (`backend/projects/alpha-l3/`, all invented, see `PROVENANCE.md`)

- 16 elements, 11 zones, 18 order lines, 4 delivery lines, 10 schedule tasks.
- 7 CSI-style spec sections: 26 24 13 switchboards, 26 24 16 panelboards, 26 05 00, 26 05 19, 26 33 53 UPS,
  23 64 26 chillers, 23 81 23 CRAHs.
- 4 scripted captures (also the TTS input and the reference transcripts):
  1. Site walk in Electrical Room 304: **move DB-3C to the spine corridor** (cable tray clash, 1.2 m clearance),
     plus about 20 m more of 25 mm conduit.
  2. Phone call: SB-2 is three weeks late, so they **take a 35 kA unit instead of 50 kA** → conflict with
     26 24 13 §2.3.C, approval drafted.
  3. Site walk: the consultant **reverses it**, keep SB-2 at 50 kA → the decision trail shows both.
  4. Voice note: **"shift that thing a bit to the left"** → `VAGUE_DECISION`, no guess.
- 4 photos: SB-2 nameplate at 35 kA, CRAH-A1 wrong model, CH-1 correct, delivery note DN-7734 with PDUs short.
- The TTS audio is made with `tools/make_audio.py` and is **not committed**. The seed runs the scripts as
  transcript segments.

### 3.3 Clients

- **Dashboard** (`web/`, React + Leaflet `CRS.Simple`): plan map with pins, the Why panel, flags, approvals,
  capture, a live Feed tab (polls every 5 s), a Cost tab and the Connect phones QR. `web/dist/` is committed,
  so judges don't need Node.
- **Eyes of Amber** (`mobile/`, Kotlin + Compose): scan the portal QR code, pick a room, send a photo (phone
  camera), a voice memo (AAC `.m4a`, Whisper on the server) or a note. Build it with `.\gradlew shareApk`;
  the portal serves it at `/app.apk`.

### 3.4 Ideal site map (`src/sitemap/`, merged from `Maps` on Nov 30)

**What it is.** Parv's branch (Nov 28 – Nov 30, 5 commits) added a separate FastAPI app, about 1,040 lines of
Python plus a static 2D/3D viewer. It compiles an **Ideal map** (what should be where, to what spec, by when)
from drawings, specs, POs and the schedule. Each fact cites its source row. Approved amendments are an
append-only log that produces map v2, v3 and so on. Run it with `uv sync` then `uv run sitemap` at the
**repo root**. There are no model calls, so it costs $0.

**The merge was clean.** It only adds files: `src/sitemap/`, `tests/test_ideal.py`, `projects/dc-alpha/`,
`projects/house-g1/`, the root `pyproject.toml` / `uv.lock`, and `README.sitemap.md`. It does **not** delete
`RAG-assistant/` and doesn't touch `backend/`, `web/` or `mobile/`. (The old worry in the Nov 29 doc came from
the branch's own history, where it was cut without `RAG-assistant/`; the merge kept it.) The `Maps` branch,
local and remote, has nothing that isn't in `main`.

**What doesn't fit yet (all checked Nov 30):**

- ~~**No link to the backend.**~~ Linked 2026-11-30: the site map polls the dashboard's REST API and turns
  approved moves and SB-2 decisions into Ideal-map versions. The dashboard links to the 3D view. See "Linked to
  Site Memory" in `README.sitemap.md`.
- **Its sample data is a separate, drifted copy.** Fixed 2026-11-30 for the demo: the new `projects/alpha-l3` is
  generated from the backend's files (`uv run sitemap-import`), and a test guards against drift. The old notes
  below still describe `dc-alpha`, which is kept as Parv's standalone sample. `projects/dc-alpha` claims to be the same "Project Alpha,
  Data Hall Level 3" as `backend/projects/alpha-l3`, but:
  - **DB-3C is missing**, though it's the element in demo act 1. So are ATS-1, CRAH-B2 and PDU-A2. GEN-1
    exists only in the Maps copy.
  - The zone IDs differ (`Z-ELEC-L3` vs `304`).
  - The SB-2 model number differs (`VLX-SB-3000-50` vs `VLX-SB3000-50`).
  - The attribute name differs (`rated_kA` vs `sccr_kA`).
  If both are shown in the video, a sharp judge will notice that the "same" site doesn't match.
- ~~**Both servers default to port 8000.**~~ Fixed 2026-11-30: Site Maps now defaults to 8001
  (`SITEMAP_PORT` to override); the dashboard stays on 8000. See the Ports table in `README.sitemap.md`.
- **The 3D view loads Three.js from cdnjs and jsDelivr.** Without internet (or on campus Wi-Fi that blocks
  them), 3D is blank. The 2D view works offline.
- **The docs contradict each other.** `README.md` (line 5) points to the site map; `docs/architecture.md` (line 13) says
  Ideal-vs-Current isn't part of this build.

### 3.5 Measured numbers (live, Nov 29, `backend/eval/results/20261129-194003.*`)

- **Captures (25 cases):** 15/25 fully correct, decision recall/precision 0.89 / 0.82, field accuracy 0.92,
  flag recall 1.00 with 0 false alarms, **0 invented values**, **1 confidently wrong**, handoff accuracy **0.67**.
- **Search (35 questions):** 33/35 with everything on (hit@1 1.00). Labels only 28, BM25 only 23, dense only 25.
- **Rules:** 6 of 7 expected rules found, 0 invented. **Grounding:** all 35 verdicts right.
- **Cost and speed:** $0.0062 per run on average ($0.15 for all 25), median 10.3 s, p90 15.4 s.
- No eval has been run since. The only `backend/` changes after it (`c201eb1`) add the capture feed, the
  public URL and the APK download (`api.py`, `services.py`, `config.py` and a new feed test). The pipeline,
  checks and confidence code is unchanged, so these numbers still describe `main`.

### 3.6 What the seeded demo actually produced (local DB, live seed run, Nov 29)

| Capture | Result | OK for the demo? |
|---|---|---|
| 01 Site walk, Electrical Room 304 | DEC-0001: DB-3C → Spine Corridor 303, status `needs_review`, confidence 0.5 (`needs_info`). Drafted: **E-301 drawing revision** (ACT-0001), schedule task A-312 stale (FLG-0001). DEC-0002: 25 mm conduit +20 m, confidence 0.96. Drafted: **PO-1085 line 1, 120 → 140 m** (ACT-0002) | Mostly. The move itself comes out unsure (0.5), which weakens the opening scene |
| 02 Call, SB-2 35 kA | DEC-0003 `conflicts` with 26 24 13 §2.3.C, confidence 1.0. FLG-0002 critical. Drafted: **deviation request** and **hold install** (ACT-0003, ACT-0004) | Yes |
| 03 Site walk, SB-2 reversal | DEC-0004 saved as a separate `requirement` (keep 50 kA, `compliant`). **Not linked to DEC-0003**: no contradiction flag, no resolve action, DEC-0003 stays `conflicts` | **No.** See gap 1 |
| 04 Vague voice note | DEC-0005 `VAGUE_DECISION` (FLG-0003), confidence 0.3, clarify action | Yes |
| Photo, CRAH-A1 | Nameplate BL-CR120 vs drawn/ordered BL-CR160: `WRONG_ITEM_AT_LOCATION` + spec conflict 23 81 23 §2.4.A, hold drafted | Yes |
| Photo, SB-2 | VLX-SB3000-35 vs ordered -50: wrong item + spec conflict, hold drafted; OBS-0002 linked to DEC-0003 as `evidence_of` | Yes |
| Photo, CH-1 | Nameplate CS-AC1500 matches, no flags | Yes |
| Photo, DN-7734 | First run **crashed** (FLG-0008 `PROCESSING_FAILED`, see gap 2); the retry found PO-1080 PDUs 1 short and drafted a vendor notice | Result yes, but the stale failure flag stays open on the dashboard |

## 4. Known gaps and risks (re-checked against the code on Nov 30 at `1d629a6`)

Ordered by how much they matter for judging. **Status Nov 30, evening: gaps 1–9 and 12–15 are fixed; 10 needs a phone; 11 is for the video edit.** The notes under each gap are the original diagnosis, kept for the record. Nothing since the Nov 29
evening commits has touched `backend/`; Nov 30 only added the site map and its 3D view, and updated this doc.

1. ✅ **Fixed Nov 30** (`_contradictions` now compares `substitute` and `requirement` on the same attribute; tests in
   `test_raises_inventory.py`). Original note: **The SB-2 reversal isn't linked to the 35 kA decision** (demo act 3, scenario 5 "conflict").
   `checks.py:309` `_contradictions()` queries earlier decisions with `change_kind = ?`, i.e. the **same**
   kind. The call is saved as `substitute` and the reversal as `requirement`, so they never meet, although
   the code right below (line 313) already handles both kinds the same way. Fix: query
   `change_kind IN ('substitute', 'requirement')` when the new one is either of those (the attribute check at
   line 314 already keeps it to the same attribute). Add a test, then re-seed.
2. ✅ **Fixed Nov 30** (the node wrapper initialises before `try` and logs any `BaseException` as itself; a later successful
   run resolves the capture's `PROCESSING_FAILED` flag). Original note: **A crash hides its own cause.** In `pipeline.py:82–96` `node()`, only `Exception` is caught. If a step
   raises something else (a cancel, a timeout, `KeyboardInterrupt`), the `finally` block reads `out` and
   `status` before they are set, so `UnboundLocalError` replaces the real error and the step isn't logged.
   That's what happened to DN-7734 in `extract_photo`. Fix: set `out, status, err = {}, "error", None` before
   the `try`, then find the real cause.
   **Also:** `_invoke()` (`pipeline.py:791–805`) creates a `PROCESSING_FAILED` flag on failure, but nothing
   closes it when a later run of the same capture succeeds. Close the flag with
   `dedupe_key = 'PROCESSING_FAILED:<capture_id>'` when status is `done`.
3. ✅ **Fixed Nov 30** (mismatch flags always hand off; moves no longer capped by a restated destination; live handoff 1.00). Original note: **Handoff accuracy is 0.67** (Trustworthiness). It's wrong in both directions: C01, C10 and C14 hand off when
   they shouldn't; C05, C15 and C22 don't when they should. Fix it in `confidence.py` (caps and thresholds) and
   in the `needs_human_reason` rules, then re-run the eval.
4. ✅ **Fixed Nov 30** (`_confirms_current` in `pipeline.py`: a value equal to the drawing, with no open decision and no reversal, isn't recorded; live 0 confidently wrong). Original note: **One confidently wrong case (C25).** A confirmation that changes nothing is saved as a decision at
   confidence 1.0. A "this changes nothing" check (to equals the current value or the drawing) should turn it
   into a non-decision.
5. ✅ **Fixed Nov 30** (spelled-out tags resolve, the heard unit names a missing attribute, C11 accepts either kind like C04, a bare direction is a relative move). Still missing live: C30 (Hinglish socket install left too vague; nothing is ordered). Original note: **Other misses:** C11, C19, C21 and C25 produce an unexpected or wrongly typed decision. C10's compliant
   substitution gets `needs_info` instead of `compliant`.
6. ✅ **Fixed Nov 30** (0.985 in a fresh seed; cause: the destination restated as `to_value` was cleared and gated at 0.5). Original note: **The DB-3C move comes out unsure.** In the seeded demo DEC-0001 lands at confidence 0.5 with
   `needs_info`, although the walk names the element, the target and the reason. Find out which part of the
   confidence breakdown pulls it down before it opens the video.
7. ✅ **Fixed Nov 30** (15 held-out cases, reported apart: 12/15; `lookup_spec` now answers `not_found` when no clause answers). Original note: **The search numbers are on a development set.** We wrote the questions while building the search. Add
   10–15 unseen questions to `eval/rag_cases.yaml` before quoting 33/35. R30 and R31 should answer "not found"
   but return weak matches.
8. ✅ **Fixed Nov 30** (random per-install device ID, name field removed). Original note: **Track 02 rule risk in the phone app.** `MainViewModel.kt:223` builds the device label as
   `"Eyes of Amber · " + workerName` (falling back to the phone model), and `Portal.kt:91` sends it as
   `device_id`. The rules say don't track real people and use device IDs. Change it to a role picker or a
   random per-install device ID before the demo.
9. ✅ **Fixed Nov 30** (all default models checked on OpenAI's pricing page). Original note: **Prices partly unverified.** `pricing.yaml` line 3 still says only the GPT-6 rates were confirmed and the
   others (Whisper $0.006/min, `text-embedding-3-large` $0.13/M) are "from memory". Check them on OpenAI's
   pricing page before quoting cost.
10. **Open: needs a phone.** **The live voice path isn't in the eval.** The eval feeds transcript segments, so Whisper's cost and time
    aren't counted. Run at least one real voice memo from the phone and record its cost and latency.
11. **Latency is around 10 s per capture.** That's fine for a capture. In the video, cut the waits or say
    they're happening and why (two extraction passes plus grounding).
12. ✅ **Fixed Nov 30** (release `v0.1-round1` with the debug APK; the repo is private). Original note: **No GitHub Release with the APK yet.** `gh release list` is empty. A debug APK was built locally on
    Nov 30; attach it to a release (e.g. `v0.1-round1`) and link it from the README, which promises judges
    can install it.
13. ✅ **Fixed Nov 30** (counts, deadline, two-apps note, repo map, numbers; `architecture.md` updated; team names still to add). Original note: **Small README fixes:**
    - `README.md:63` says 92 tests (it's now 94 in `backend/`, plus 21 for the site map).
    - Add the team section and cite the deadline time zone.
    - The layout block (around line 220) doesn't list `src/sitemap/`, `projects/` or the root
      `pyproject.toml`.
    - Make clear that judges run the main product from `backend/` and the site map from the root.
    - Update `docs/architecture.md:13`, which still says the Ideal map is out of scope.
14. ✅ **Already resolved by the merge** (`projects/alpha-l3` is generated from the backend and is the map's default); a drift test was added Nov 30. Original note: **Site map vs backend mismatch** (new, section 3.4). The two halves use different sample data and aren't
    linked. Minimum fix if the map is shown in the video: bring `projects/dc-alpha` in line with
    `backend/projects/alpha-l3` (add DB-3C, ATS-1, CRAH-B2, PDU-A2; use the same model numbers and attribute
    names). Linking approvals to amendments is Round 2 work unless the team decides otherwise (section 6).
15. ✅ **Fixed Nov 30** (deleted). Original note: **Leftover empty folder** `.claude/worktrees/eyes-of-amber-mobile-d0206b`. Git no longer tracks it
    (`git worktree list` shows only `main`), but the folder was still on disk on Nov 30. Delete it after a
    restart.

## 4b. Added Nov 30: raising things to Amber (see [integration-plan.md](integration-plan.md))

- **Outbox (`raises`)**, routed by role from `routing.yaml`: heads-ups and decision requests go out at once, anything
  that commits is held until approved. MCP grows from 7 to 12 tools (`list_raises`, `acknowledge_raise`, `close_raise`,
  `check_inventory`, `check_change_impact`); dashboard gets **Raised** and **Inventory** tabs and a "Raise to…" button.
- **Inventory ledger** + site store (`stock.csv`); `install` decisions ("we have to install X here") draft a
  procurement request only for a known item with a size and quantity.
- **Move-target check**: new synthetic task **A-315** (riser fire-stopping, Spine Corridor 303, 27 Jan–6 Feb) makes the
  DB-3C move a `MOVE_TARGET_CONFLICT`. **Demo act 1 changes:** DB-3C now stays as drawn (needs review) until a person
  approves the E-301 revision, and the MEP coordinator gets a heads-up. C01/C02 expectations changed for that reason
  (new data, not a handoff fix; gap 3 is still open).
- New scripted capture **05** (Battery Room 306: a 32 A isolator not in inventory + cable tray from the store) and eval
  cases C26–C30. The extraction prompt changed, so the replay recordings were re-recorded.

## 5. Plan to the deadline

| Day | Do | Done when |
|---|---|---|
| **Mon Nov 30** | Gaps 1–2 (the reversal link, the crash wrapper + closing stale failure flags), then 3–6: handoff, C25, the other misses, DB-3C confidence. Re-seed and re-run the live eval. **Decide what to do with the site map (section 6.2)** | The reversal shows a contradiction flag and a resolve action; handoff ≥ 0.85; 0 confidently wrong; README table updated |
| **Tue Dec 1** | Gaps 7–10: unseen search questions, the phone app's device ID, verified prices, one live voice memo end to end. Make the APK release (gap 12). If the map is in the demo, align `dc-alpha` with `alpha-l3` (gap 14) | Numbers in the README are honest and current; the APK is on GitHub Releases |
| **Wed Dec 2** | Pitch deck: problem (house build story), the core loop, the demo acts, why we're not photo-pinning, trust design, numbers, cost and speed, Round 2 (Ideal vs Current) | 8–10 slides reviewed by the team |
| **Thu Dec 3** | Video script + dry run on a fresh seed, including MCP in Claude Desktop (act 6). Record the TTS audio. **Feature freeze at end of day** | Every act below shows what it says; script times out under 5 min |
| **Fri Dec 4** | Record and edit the video. Fresh-clone setup test on another machine, with and without a key (replay), for **both** `backend/` and the root site map | Video ≤ 5 min; a clean clone runs `seed` + `serve` (and `uv run sitemap`, on 8001) with no fixes |
| **Sat Dec 5** | README + `architecture.md` final pass (team, deadline, links to the video, deck and APK release). **Submit on Devpost** | Submitted |
| **Sun Dec 6** | Buffer only. Deadline 11:45 PM IST | — |

### Demo story for the video (uses the seeded data; status from section 3.6)

1. **Site walk, Electrical Room 304 (changed Nov 30):** the move of DB-3C to Spine Corridor 303 runs into riser
   fire-stopping planned there the same days (A-315): `MOVE_TARGET_CONFLICT`, a heads-up to the MEP coordinator, and
   DB-3C stays as drawn until a person approves the E-301 revision (then it pins in 303). Old text: DB-3C moves to Spine Corridor 303 and pins itself there. A drawing
   revision for E-301 and a conduit order change (PO-1085 line 1, 120 → 140 m) are drafted, and schedule task
   A-312 is flagged as stale. _Works; the move's 0.5 confidence needs looking at (gap 6)._
2. **Phone call:** SB-2 swapped to 35 kA to save the date. Python finds 35 < 50 kA against 26 24 13 §2.3.C,
   the pin turns red, and a deviation request and an install hold are drafted, not sent. _Works._
3. **Site walk, the consultant reverses it:** keep SB-2 at 50 kA. Both decisions are kept, flagged as
   contradicting, and a person picks which stands; approving marks the 35 kA one superseded.
   _Fixed Nov 30 (gap 1): the reversal is linked, flagged as contradicting, with a resolve action._
4. **Photo:** the SB-2 nameplate reads VLX-SB3000-35. It doesn't match the order or the spec, it's linked to
   the 35 kA decision as evidence, and an install hold is drafted. _Works._ (CRAH-A1's wrong model and
   DN-7734's short PDUs are backups for this act.)
5. **Vague voice note:** "shift that thing a bit". Flagged for a person with a clarify action, never guessed.
   _Works._
6. **Amber over MCP:** in Claude Desktop, `check_spot` on the Electrical Room, then `ask_why SB-2`, which
   returns the decision trail with the recording timestamps, the spec clause, the order line, the confidence
   and the cost of the run. _Not yet run against the seeded DB; check in the Dec 3 dry run._
7. **(Optional, about 20 s) The Ideal map:** the site map viewer in 2D/3D, showing the versioned "what should
   be here" and its PO-vs-spec flags, framed as the start of Ideal vs Current. _Only if gap 14's data fix is
   done; needs internet for 3D._

## 6. Open decisions

1. **Team:** names and affiliations for the README and Devpost. Who records the video, who builds the deck?
2. **The site map, now merged.** The Nov 29 question (merge or not) is settled: it's in `main` as a separate
   package. The new question is how much of it to show:
   - (a) Leave it out of the video and pitch it as Round 2 (Ideal vs Current).
   - (b) Show it for about 20 s after aligning its sample data (gap 14). **Recommended.**
   - (c) Wire approvals in the dashboard to amendments in the map.
   (c) is real integration work in feature-freeze week and risks the core demo. Parv should agree.
3. **Prior code:** `RAG-assistant/` (Oct 2026) was ported into `backend/src/amber_site/rag/` and the README
   says so. The Rules page says Round 1 started on Nov 9, but Devpost's schedule shows submissions opening on
   Nov 30. Confirm with the organisers or mentors that disclosed earlier code is fine.
4. **Demo setup:** live tunnel + phone on camera, or a recorded phone screen? A live tunnel can fail on campus
   Wi-Fi; the phone hotspot is the fallback.
