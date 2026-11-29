# Kaya Hack — Repo State & Plan to Submission

_Last updated: Nov 30, 2026 · Companion to [build-plan.md](build-plan.md) (rules and judging) and [hackathon_info.md](hackathon_info.md)_
_Deadline: **Sunday, Dec 6, 2026, 11:45 PM IST** (Round 1 closes). Finale in Mumbai on Dec 17 for the top 10._

> **Status: the product is built and on `main`. What's left is hardening, the deck, the video and submission.**
> Checked on Nov 30 (commit `5318a2f`) against the code, the test run, the eval result files and the local
> seeded database (`backend/var/app.db`, a live seed run from Nov 29, opened read-only). Not checked: a
> no-key replay run on a fresh clone, and a real voice memo end to end.
> `build-plan.md` still says "No code yet". Its rules and judging sections are still right, but treat its
> schedule and status as history.

---

## 1. Snapshot

| Area | State | Where |
|---|---|---|
| Pipeline (capture → transcribe/read → extract → ground → resolve → check → confidence → pin → draft action) | **Done** | `backend/src/amber_site/pipeline.py` (LangGraph) |
| Label-aware search over specs + SQL over tables | **Done** | `backend/src/amber_site/rag/` |
| Spec rules: LLM extracts, code checks | **Done** (`extract-rules` → `spec_rules.json`) | `rag/rules.py` |
| Grounding checks on all model-written prose | **Done** | `grounding.py`, `rag/grounding/` |
| FastAPI + `/upload` form + `/app.apk` | **Done** | `api.py` |
| MCP server (Streamable HTTP at `/mcp` + stdio), 7 tools | **Done** | `mcp_server.py` |
| Web dashboard (map, Why, Flags, Approvals, Capture, Feed, Cost, Connect phones QR) | **Done**, built `web/dist/` committed | `web/` |
| Android app "Eyes of Amber" (photo, voice memo, note + room) | **Done** (debug APK, not yet on GitHub Releases) | `mobile/` |
| Sample project "Project Alpha, Data Hall Level 3" | **Done**, all synthetic | `backend/projects/alpha-l3/` |
| Replay mode (demo runs without an API key) | 104 recorded responses committed; **a no-key run on a fresh clone hasn't been tested** (Dec 4) | `backend/replay/` |
| Seeded demo story | Runs, but **the SB-2 reversal isn't linked** and two smaller issues remain (section 3.5) | `backend/var/app.db` |
| Cost and latency per run | **Measured** on the live eval | README "Models, cost and speed" |
| Accuracy eval (25 cases) + search/rules/grounding suites | **Run once live** (Nov 29); weak spots in section 4 | `backend/eval/` |
| Offline tests | **94 passed** on Nov 30 (85 s) | `backend/tests/` |
| README with setup | **Done**, a few small things are stale (section 4) | `README.md` |
| Pitch deck (8–10 slides) | **Not started** | — |
| Demo video (≤ 5 min) | **Not started** | — |
| Team names and affiliations in README / Devpost | **Not done** | — |
| Devpost submission | **Not done** | — |

## 2. What changed from the Nov 29 plan

The Nov 29 version of this doc proposed a plan. Here is how the build turned out differently:

- **Layout.** The plan had `core/`, `pipelines/`, `api/` and `mcp_server/` at the top level. Instead everything
  is one Python package, `backend/src/amber_site/`, managed by uv (`uv run amber-site …`).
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

### 3.4 Measured numbers (live, Nov 29, `backend/eval/results/20261129-194003.*`)

- **Captures (25 cases):** 15/25 fully correct, decision recall/precision 0.89 / 0.82, field accuracy 0.92,
  flag recall 1.00 with 0 false alarms, **0 invented values**, **1 confidently wrong**, handoff accuracy **0.67**.
- **Search (35 questions):** 33/35 with everything on (hit@1 1.00). Labels only 28, BM25 only 23, dense only 25.
- **Rules:** 6 of 7 expected rules found, 0 invented. **Grounding:** all 35 verdicts right.
- **Cost and speed:** $0.0062 per run on average ($0.15 for all 25), median 10.3 s, p90 15.4 s.

### 3.5 What the seeded demo actually produced (local DB, live seed run, Nov 29)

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

## 4. Known gaps and risks (checked Nov 30)

Ordered by how much they matter for judging.

1. **The SB-2 reversal isn't linked to the 35 kA decision** (demo act 3, scenario 5 "conflict"). In
   `checks.py` `_contradictions()`, the query only looks at earlier decisions with the **same** `change_kind`.
   The call is saved as `substitute` and the reversal as `requirement`, so they never meet. Fix: treat
   `substitute` and `requirement` on the same attribute as comparable. Add a test, then re-seed.
2. **A crash hides its own cause.** In `pipeline.py` `node()`, if a step raises something that isn't an
   `Exception` (for example a cancel or timeout), the `finally` block reads `out` before it is set. Then
   `UnboundLocalError` replaces the real error and the step isn't logged. That's what happened to DN-7734 in
   `extract_photo`. Fix: set `out = {}` before the `try`, then find the real cause. Also: a successful retry
   should close the old `PROCESSING_FAILED` flag.
3. **Handoff accuracy is 0.67** (Trustworthiness). It's wrong in both directions: C01, C10 and C14 hand off when
   they shouldn't; C05, C15 and C22 don't when they should. Fix it in `confidence.py` (caps and thresholds) and
   in the `needs_human_reason` rules, then re-run the eval.
4. **One confidently wrong case (C25).** A confirmation that changes nothing is saved as a decision at
   confidence 1.0. A "this changes nothing" check (to equals the current value or the drawing) should turn it
   into a non-decision.
5. **Other misses:** C11, C19, C21 and C25 produce an unexpected or wrongly typed decision. C10's compliant
   substitution gets `needs_info` instead of `compliant`.
6. **The DB-3C move comes out unsure.** In the seeded demo DEC-0001 lands at confidence 0.5 with
   `needs_info`, although the walk names the element, the target and the reason. Find out which part of the
   confidence breakdown pulls it down before it opens the video.
7. **The search numbers are on a development set.** We wrote the questions while building the search. Add
   10–15 unseen questions to `eval/rag_cases.yaml` before quoting 33/35. R30 and R31 should answer "not found"
   but return weak matches.
8. **Track 02 rule risk in the phone app.** `MainViewModel.kt` puts the worker's typed **name** into
   `device_id` ("Eyes of Amber · <name>"). The rules say don't track real people and use device IDs. Change it
   to a role picker or a random device ID before the demo.
9. **Prices partly unverified.** `pricing.yaml` says the Whisper and embedding prices are "from memory". Check
   them on OpenAI's pricing page before quoting cost.
10. **The live voice path isn't in the eval.** The eval feeds transcript segments, so Whisper's cost and time
    aren't counted. Run at least one real voice memo from the phone and record its cost and latency.
11. **Latency is around 10 s per capture.** That's fine for a capture. In the video, cut the waits or say
    they're happening and why (two extraction passes plus grounding).
12. **No GitHub Release with the APK yet.** The README promises judges can install it. Make a release.
13. **Small README fixes:** it says 92 tests (it's now 94); add the team section; cite the deadline time zone.
14. **Unmerged `Maps` branch** (Parv, Nov 28–29): a separate `sitemap` package with an "Ideal site map" (shared
    data model, compiler, versioning, 2D viewer) and two sample projects (`dc-alpha`, `house-g1`). It branches
    from before the backend existed, and it deletes `RAG-assistant/`, so merging it as-is would break things.
    `docs/architecture.md` says Ideal-vs-Current is outside this build. **Decide as a team (section 6).**
15. **Leftover empty folder** `.claude/worktrees/eyes-of-amber-mobile-d0206b`. Git no longer tracks the
    worktree (removed Nov 30), but a running process still holds the folder. Delete it after a restart.

## 5. Plan to the deadline

| Day | Do | Done when |
|---|---|---|
| **Mon Nov 30** | Gaps 1–2 (the reversal link, the crash wrapper), then 3–6: handoff, C25, the other misses, DB-3C confidence. Re-seed and re-run the live eval | The reversal shows a contradiction flag and a resolve action; handoff ≥ 0.85; 0 confidently wrong; README table updated |
| **Tue Dec 1** | Gaps 7–10: unseen search questions, the phone app's device ID, verified prices, one live voice memo end to end. Make the APK release | Numbers in the README are honest and current; the APK is on GitHub Releases |
| **Wed Dec 2** | Pitch deck: problem (house build story), the core loop, the demo acts, why we're not photo-pinning, trust design, numbers, cost and speed, Round 2 | 8–10 slides reviewed by the team |
| **Thu Dec 3** | Video script + dry run on a fresh seed. Record the TTS audio. **Feature freeze at end of day** | Every act below shows what it says; script times out under 5 min |
| **Fri Dec 4** | Record and edit the video. Fresh-clone setup test on another machine, with and without a key (replay) | Video ≤ 5 min; a clean clone runs `seed` + `serve` with no fixes |
| **Sat Dec 5** | README final pass (team, deadline, links to the video and deck). **Submit on Devpost** | Submitted |
| **Sun Dec 6** | Buffer only. Deadline 11:45 PM IST | — |

### Demo story for the video (uses the seeded data; status from section 3.5)

1. **Site walk, Electrical Room 304:** DB-3C moves to Spine Corridor 303 and pins itself there. A drawing
   revision for E-301 and a conduit order change (PO-1085 line 1, 120 → 140 m) are drafted, and schedule task
   A-312 is flagged as stale. _Works; the move's 0.5 confidence needs looking at (gap 6)._
2. **Phone call:** SB-2 swapped to 35 kA to save the date. Python finds 35 < 50 kA against 26 24 13 §2.3.C,
   the pin turns red, and a deviation request and an install hold are drafted, not sent. _Works._
3. **Site walk, the consultant reverses it:** keep SB-2 at 50 kA. Both decisions are kept, flagged as
   contradicting, and a person picks which stands; approving marks the 35 kA one superseded.
   _**Broken today** (gap 1): the reversal is saved but not linked._
4. **Photo:** the SB-2 nameplate reads VLX-SB3000-35. It doesn't match the order or the spec, it's linked to
   the 35 kA decision as evidence, and an install hold is drafted. _Works._ (CRAH-A1's wrong model and
   DN-7734's short PDUs are backups for this act.)
5. **Vague voice note:** "shift that thing a bit". Flagged for a person with a clarify action, never guessed.
   _Works._
6. **Amber over MCP:** in Claude Desktop, `check_spot` on the Electrical Room, then `ask_why SB-2`, which
   returns the decision trail with the recording timestamps, the spec clause, the order line, the confidence
   and the cost of the run. _Not yet run against the seeded DB; check in the Dec 3 dry run._

## 6. Open decisions

1. **Team:** names and affiliations for the README and Devpost. Who records the video, who builds the deck?
2. **The `Maps` branch:** (a) leave it out and mention the Ideal map as Round 2 work, (b) port only its ideas
   (versioning, the `house-g1` story data) into `backend/`, or (c) merge it properly. **(a) is safest this
   week.** Parv should agree.
3. **Prior code:** `RAG-assistant/` (Oct 2026) was ported into `backend/src/amber_site/rag/` and the README
   says so. The Rules page says Round 1 started on Nov 9, but Devpost's schedule shows submissions opening on
   Nov 30. Confirm with the organisers or mentors that disclosed earlier code is fine.
4. **Demo setup:** live tunnel + phone on camera, or a recorded phone screen? A live tunnel can fail on campus
   Wi-Fi; the phone hotspot is the fallback.
