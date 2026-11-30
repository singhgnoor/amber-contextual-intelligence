# Site Memory for Amber

**Kaya AI Grand Challenge, Track 02 (Contextual Intelligence).** Round 1 deadline: Sunday, Dec 6, 2026,
11:45 PM IST.

The repo holds two apps that run side by side:

- **The product** lives in [`backend/`](backend/): pipeline, API, dashboard and MCP server on port 8000. Run it
  from `backend/` (below).
- **The Site Maps viewer** (2D and 3D view of the versioned Ideal map) is a separate uv project at the repo root,
  on port 8001: see [README.sitemap.md](README.sitemap.md). Its sample project `projects/alpha-l3` is generated
  from the backend's (`uv run sitemap-import`), and a test fails if the two drift apart.

Every site decision is pinned to the spot it is about and linked to the drawing, spec and order it
changes. So the next person standing in front of a board can ask **"why is this here?"** and get the
answer, with the recording timestamp, the drawing row and the spec clause behind it.

Someone on a site walk says *"move DB-3C out to the spine corridor, the new cable tray clashes with it."*
Nobody updates drawing E-301. Three weeks later the next trade follows the drawing. This system makes
sure that decision is captured, placed on the plan, checked against the spec and the orders, and
answerable later, by a person or by Amber over MCP.

```
capture (voice, photo, text + where you are)
  → transcribe / read the photo (twice, independently)
  → extract decisions (LLM, forced JSON, every field quotes its evidence)
  → ground: code checks every quote and number against the real transcript/reading
  → resolve: tags, rooms, order lines (exact codes, aliases; ambiguity is reported, never guessed)
  → check: spec requirements, contradictions, drawings, orders, deliveries (plain Python)
  → score confidence from evidence → pin on the plan → draft actions for a person to approve
  → raise what someone off site must hear about (by role) to an outbox Amber delivers from
```

## Run it

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+. Node is only needed if you change the dashboard
(the built dashboard is committed).

```bash
cd backend
```

```bash
uv sync
```

```bash
cp .env.example .env    # then put your OPENAI_API_KEY in .env
```

```bash
uv run amber-site seed --captures    # load the sample project and run the scripted site walks + photos
```

```bash
uv run amber-site serve              # http://127.0.0.1:8000  (dashboard, /upload form, /docs, MCP at /mcp)
```

```bash
uv run amber-site models-check --download   # one tiny live call per configured model + fetch the grounding model
```

```bash
uv run amber-site extract-rules      # LLM-extract each spec clause's measurable rule; code checks every one
```

Without a key, `AMBER_LLM_MODE=replay` serves recorded model responses for the seeded demo (record them once
with `AMBER_RECORD=1`). New inputs then return `needs_human` instead of a guess.

Tests run offline with a scripted model: `uv run pytest -q` in `backend/` (131 tests; the one that needs the real
LettuceDetect model is skipped until it has been downloaded) and `uv run pytest -q tests` at the root (65, site map).

### Use it from Amber / Claude Desktop (MCP)

- **Streamable HTTP:** `http://127.0.0.1:8000/mcp`, served by the same process as the API.
- **stdio:** `uv run amber-site mcp`. Example Claude Desktop config: [docs/claude_desktop_config.example.json](docs/claude_desktop_config.example.json).
- Try it: `uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp`

| Tool | What it returns |
|---|---|
| `ask_why(element \| x,y \| zone)` | Why it's here and like this: position vs drawing, decision trail, spec, orders, schedule |
| `check_spot(x,y \| zone \| marker_id)` | `ok / check / stop`, mismatches, open flags, pending approvals, items moved in or out |
| `list_open_flags(zone?, severity?)` | Open issues, most severe first |
| `get_spot_history(element \| zone)` | Every decision and observation over time, superseded ones included |
| `lookup_spec(question \| clause \| element, answer?)` | Matching spec clauses with why each was found, file and lines, the checked rules that apply ("sccr_kA ≥ 50 kA, because SB-2 is a switchboard"), optionally a checked answer |
| `list_pending_actions()` | Drafted actions waiting for a person |
| `log_site_observation(text \| media_url \| file_path, location)` | Runs a capture through the pipeline |
| `list_raises(status?, to_role?, since?)` | The outbox: what site memory raises to a role (bid leveler, engineer, MEP coordinator), with a code-built message, structured payload and sources |
| `acknowledge_raise(raise_id, picked_up_by, external_ref?)` | Amber has picked a queued raise up (safe to repeat; refused for held or closed raises) |
| `close_raise(raise_id, delivered \| failed, by)` | Amber reports delivery; `failed` puts it back in the queue. Never settles the flag or action behind it |
| `check_inventory(item? \| tag? \| po?, qty?, unit?)` | Ordered / received / free in the site store; with a quantity, whether a need can be covered |
| `check_change_impact(element, target_zone)` | Dry run of a move: what's already planned in the target room, which schedule tasks go stale. Saves nothing |

Every tool returns the same envelope: `result`, `confidence`, `confidence_breakdown`, `needs_human`,
`needs_human_reason`, `sources[]`, `run_id`, `cost_usd`, `latency_ms`, `models[]`.
**There is no approve tool, on purpose:** agents draft actions, people approve them.

### Raising things to Amber (outbox, inventory, change impact)

Site memory doesn't send mail and isn't the bid leveler. When the context shows something a person off site must
know, it **raises** it: a cited notice to a **role** (routed by `backend/projects/<id>/routing.yaml` to role
mailboxes, never names), which Amber's mail agent, bid leveler or Client Connect picks up over MCP or by webhook.

- **"Move this there" when something is already planned there.** Moving DB-3C into Spine Corridor 303 collides
  with riser fire-stopping planned at the riser door on the same days (task A-315). `MOVE_TARGET_CONFLICT` cites
  both sides and the spec's coordination clause, the move waits for a person, and a heads-up goes to the MEP
  coordinator (cc the site engineer who decided it and the planner).
- **"We have to install X here" when we don't have X.** An inventory ledger (orders, delivery notes, approved order
  changes and the site store, worked out on every call) answers it. A 32 A isolator for a new battery-room fan is
  on no order and not in the store, so a procurement request (quantity, needed-by date from the schedule, similar
  items we do have) is drafted for the bid leveler. Cable tray the store already holds is issued from stock instead.
  An unclear item ("that AC thing") or a missing size or quantity gets a question, **never** a procurement request.
- **Trust rules.** Anything that commits (order change, procurement, vendor notice, drawing revision) is **held**
  until a person approves it in the portal; heads-ups and requests for a decision go out at once and say so. Every
  raise carries citations and confidence, and closes on its own when its flag or action is settled.
- Optional push: set `AMBER_RAISE_WEBHOOK_URL` (+ `AMBER_RAISE_WEBHOOK_SECRET` for an HMAC-SHA256 signature).
  REST: `GET /api/projects/{id}/raises`, `POST /api/raises/{id}/ack|close`, `GET .../inventory`, `GET .../impact`.

### Phones on site: Eyes of Amber

Run `cloudflared tunnel --url localhost:8000`, click **Connect phones** in the dashboard and paste the tunnel
address there (or set `AMBER_PUBLIC_URL`). Workers scan the QR code with the
[Eyes of Amber Android app](mobile/README.md) and send photos, voice memos and notes from wherever they are.
Without the app, the same QR code opens the `/upload` web form. Whatever they send shows up in the dashboard's
**Feed** tab within a few seconds, and its decisions and flags land on the plan. Build the app with
`cd mobile; .\gradlew shareApk` and the portal hands it out at `/app.apk`; a debug build is also attached to the
GitHub release `v0.1-round1`. The app sends a random per-install device ID, never a person's name.
The tunnel gets past campus Wi-Fi blocking devices from each other, and HTTPS
lets the browser use the camera and mic. Set `AMBER_MCP_ALLOWED_HOSTS` to the tunnel hostname so a remote
Amber can call `/mcp`. Fallback: put the laptop on the phone's hotspot.

## Search over site data (RAG built for labels, not paragraphs)

Questions about a site are full of labels: `SB-2`, `VLX-SB3000-50`, `PO-1042`, `26 24 13 §2.3.C`, "fault rating",
"35 kA", "the corridor panel". Embeddings blur exactly these (SB-1 and SB-2 embed almost the same), so search works
label-first ([backend/src/amber_site/rag/](backend/src/amber_site/rag/)):

- **Specs are split by clause, not every 800 characters.** `docs/specs/*.md` are numbered CSI sections; each
  clause (`§2.3.C`, `§1.2.B.1`) is one chunk with its file and lines, and cites as **Spec 26 24 13 §2.3.C**.
- **Tables stay out of the index.** Purchase orders, deliveries, the equipment list and the work schedule are
  answered with SQL and cited by their own key: **PO-1042 line 1**, **DN-7701 line 2**, **Schedule task A-310**.
- **One label extractor reads documents and questions:** tags (also spoken "S B two", model numbers, aliases),
  equipment types, attributes ("fault rating" → `sccr_kA`, longest phrase wins), values in base units
  (1200 mm = 1.2 m), clause numbers (full, compact `262413 2.3.C`, or partial `§2.2.B`), POs, deliveries, rooms.
- **Ranking:** exact label evidence first; BM25 (stemmed) and FAISS embeddings fused by reciprocal rank on top.
  An exact clause number always comes first, a clause about another equipment type is pushed down, and a weak
  match is dropped; with nothing left the answer is **not found**. Every hit says why it was returned.
- **The LLM pulls out facts, code decides.** `extract-rules` asks the model for each clause's rule
  `{attribute, op, value, unit, quote}`; code checks the quote is in the clause, the value and unit are in the
  quote, the comparison words match the op and the equipment type is named. A failing rule is never used and is
  flagged `SPEC_RULE_UNCLEAR`. Decisions are then compared in Python
  (`35 kA ≥ 50 kA? no → CONFLICT`, recorded with the rule's source) and the approval request is drafted.
- **Model-written prose is checked** before it is shown (`ask_why`, `lookup_spec answer=true`): every citation
  must exist; every number, unit, comparison, equipment type and site code must be in what it cites; and
  LettuceDetect must find no unsupported span. Otherwise the code-built explanation is shown instead.
- **When a question names nothing exactly**, GPT-6 Luna picks labels from the project's closed lists (it can't
  invent one); those are marked as suggested and the result's confidence is capped at 0.5.

## Why you can trust the answers

- **The LLM extracts, code decides.** Verdicts (35 kA < 50 kA → conflict) are computed by Python, never by a model.
- **Never states a field it can't trace to evidence.** Each extracted field quotes a transcript segment or a
  verbatim photo reading. Code fuzzy-matches the words, but numbers and codes must occur in the real text
  (a quote saying "35 kA" against a recording saying "25 kA" is rejected). Unverified fields are dropped and
  listed in `confidence_breakdown.cleared_fields`.
- **Photos are read twice.** A verbatim transcription, then extraction that must quote it. Model numbers,
  ratings and quantities must also appear in a second, independent reading, or the answer is "retake photo".
- **Flag, don't guess.** Unknown tag → `UNLINKED`. Two candidates → `AMBIGUOUS_REFERENCE`. "Shift that thing"
  → `VAGUE_DECISION` (the nearest element is shown as a hint, never assumed). No requirement to check against →
  `needs_info`, never "compliant".
- **Confidence from evidence, not self-assessment:** ID match, grounding, completeness, agreement between two
  extraction passes, and how the location was found, with hard caps (an ambiguous or ungrounded key field can
  never score as confident). `needs_human_reason` separates *"not sure"* from *"sure, but this needs sign-off"*.
- **Where you are ≠ what it's about.** Pins go where the decision applies (the element or room named), not where
  the phone was. `LOCATION_MISMATCH` fires only when someone says "this one here" and the named item is elsewhere.
- **Safe to repeat.** Captures (`client_capture_id`), actions (`idem_key`), flags (`dedupe_key`). Approving twice
  returns the stored result; a conflicting second decision is refused.

## Models, cost and speed

| Step | Model (configurable in `.env`) |
|---|---|
| Speech to text with segment timestamps | `whisper-1` (`verbose_json`) |
| Decision extraction (2 passes, different prompts) | `gpt-6.1-terra`, strict JSON schema |
| Photo reading (2 independent readings) + field extraction | `gpt-6.1-terra` (vision) |
| Spec rule extraction (`amber-site extract-rules`) | `gpt-6.1-terra`, strict JSON schema |
| "Why" and spec answers (may only cite numbered sources; grounding-checked) | `gpt-6.1-terra` |
| Labels for a question that names nothing exactly (closed lists) | `gpt-6-luna` |
| Search embeddings (stored per clause, only new text is embedded) | `text-embedding-3-large` |
| Grounding check on prose | LettuceDetect `KRLabsOrg/lettucedect-base-modernbert-en-v1`, CPU, local |

`uv run amber-site models-check` confirms your key can use each model before a demo. Models that reject the
`temperature` parameter are detected on the first call and called without it.

Every call is logged to `model_calls` (tokens, audio seconds, cost, latency, run). `uv run amber-site report` and
the dashboard's Cost tab show cost and latency **per run** and per input kind. Prices are in
[pricing.yaml](backend/src/amber_site/pricing.yaml), checked against OpenAI's pricing page on 2026-11-30.

Measured on the 30-case eval below (live models, 2026-11-30, `eval/results/20261130-155716.*`):

| Input | Cases | Avg cost per run | Median latency |
|---|---|---|---|
| Voice note (transcript segments) | 12 | $0.0063 | 13.5 s |
| Text message | 8 | $0.0054 | 13.9 s |
| Photo (nameplate / delivery note) | 4 | $0.0055 | 10.9 s |
| Scripted site walk / call (seed scripts) | 5 | $0.0090 | 22.0 s |
| "Why is this here?" question | 1 | $0.0037 | 13.5 s |
| **All 30** | 30 | **$0.0063** (total $0.19) | **13.5 s** (p90 24.4 s) |

The eval feeds voice notes as timestamped transcript segments, so Whisper's cost and time are not included.

## Accuracy

`uv run python eval/run_eval.py` runs 30 labelled cases ([backend/eval/cases.yaml](backend/eval/cases.yaml)):
moves, spec conflicts, a reversal, wrong-item and short-delivery photos, vague and ambiguous instructions,
non-decisions, spoken numbers, mm vs m, Hinglish, a multi-decision meeting, and (since Nov 30) installs: an item
not in inventory, one the site store covers, a vague item and a missing rating. It reports decision
recall/precision, field and link accuracy, flag recall, false alarms, **drafted actions that must or must not
exist** (a procurement request for an unclear item counts as a false action), handoff accuracy,
**confidently-wrong count**, **invented values** (independently re-checked) and calibration by confidence bucket.

Live run on the final code (2026-11-30, `gpt-6.1-terra`, `eval/results/20261130-155716.md`):

| Metric | Result |
|---|---|
| Cases fully correct | **28 / 30** |
| Handoff accuracy (`needs_human` as labelled) | **1.00** |
| Confidently wrong | **0** |
| Invented values | **0** |
| Drafted actions: false (e.g. a procurement request for "that AC thing") | **0** |
| Decision recall / precision | 0.95 / 0.96 |
| Field accuracy (matched decisions) | 1.00 |
| Flag recall / false-alarm flags | 0.91 / 0 |
| Cost / speed | $0.0063 per case, median 13.5 s, p90 24.4 s |

The two misses: C17 (a relative move given as "north", fixed after this run and passing live on its own) and
C30 (a Hinglish "socket" install the model left too vague to match the inventory, so nothing is ordered and a
person is asked; safe, but not the expected procurement request). What moved the numbers since the first
30-case run (20 / 30, handoff 0.76, `eval/results/20261130-130359.md`): any item carrying a mismatch flag now
always goes to a person; a move's destination restated as a "value" no longer caps it at 0.5; a confirmation
that changes nothing isn't recorded as a decision; tags spelled letter by letter resolve; and the unit heard
names a missing attribute.

Earlier runs, for comparison: Nov 29 on the 25 original cases, 15 / 25 fully correct, 1 confidently wrong,
handoff 0.67 (`eval/results/20261129-194003.md`).

`uv run python eval/run_eval.py --suite rag|rules|grounding` scores the retrieval layer:

| Suite | What it measures | Result so far |
|---|---|---|
| `rag` | 35 development questions written while building the search, plus 15 held-out questions written afterwards from the spec text and never tuned on (codes, aliases, synonyms, spoken numbers, clause numbers, near-miss tags, unanswerable, table lookups), each under full / labels-only / BM25-only / dense-only | Live (`text-embedding-3-large`, `eval/results/20261130-154456-rag.md`): full **33/35 dev, 12/15 held out** (held-out hit@1 0.92). Retrieval returns the nearest clauses even for questions the spec doesn't cover (0/2 held-out, R30, R31); end to end, `lookup_spec` with an answer then reports `not_found` because the answer model finds no clause that answers it (4/4 of those questions, live) |
| `rules` | LLM rule extraction vs the expected rule of every measurable clause; invented and code-rejected rules | 6 of 7 expected rules found (missed the 480 V part of 26 24 13 §2.3.C; its 50 kA rule was found); **0 invented**, 0 rejected by the code check, 7/7 clauses with no rule left clean |
| `grounding` | 7 correct answers and 28 corrupted ones (changed number, flipped comparison, wrong equipment, wrong unit) | All 35 verdicts right (live run). LettuceDetect alone caught 1 of the 21 non-number corruptions, so those are checked by code |

Quote the held-out numbers alongside the development ones; to grow the held-out set, add new `held_out` cases
rather than changing the search to pass existing ones.

## Team

_Names and affiliations: to be filled in before submission._

## Data

All sample data is synthetic and made by us: see [backend/projects/alpha-l3/PROVENANCE.md](backend/projects/alpha-l3/PROVENANCE.md).
Voices are synthetic (text-to-speech, one voice per role); photos are rendered samples marked as such.

## Repo map

```
backend/src/amber_site/   pipeline.py (LangGraph), grounding.py, resolve.py, checks.py, confidence.py,
                          llm.py (OpenAI + cost log + replay), services.py, api.py, mcp_server.py, cli.py,
                          raises.py (outbox for Amber), inventory.py (ledger + "can we cover this?")
backend/src/amber_site/rag/  loader.py, spec_parser.py (clauses), labels.py, search.py (labels + BM25 + FAISS),
                          vectors.py, rules.py (extraction + code checks), grounding/ (LettuceDetect checker)
backend/projects/alpha-l3 sample project (drawings, docs/specs, spec_rules.json, orders, schedule, site store,
                          routing.yaml, scripts, photos)
backend/eval/             labelled cases + scorers (captures, search, rules, grounding)
backend/tools/            make_audio.py (TTS), make_sample_photos.py, mcp_smoke.py
web/                      dashboard (React + Leaflet CRS.Simple); dist/ is served by FastAPI
mobile/                   Eyes of Amber Android app (Kotlin + Compose): scan the portal QR, send photo/voice/note
docs/                     architecture.md, data-model.md
src/sitemap/, pyproject.toml  Site Maps viewer (separate uv project at the root, port 8001): Ideal-map compiler,
                          versioned amendments, 2D + 3D viewer, project setup from a traced PDF
projects/                 site map projects: alpha-l3 (generated from the backend sample), dc-alpha (compiler
                          fixture with deliberately messy data), house-g1
tests/                    site map tests
```

`RAG-assistant/` is an earlier, separate project kept unchanged for reference. Its loader, FAISS index,
LettuceDetect check and eval metrics were ported (copied and adapted) into `backend/src/amber_site/rag/` and
`backend/eval/`; nothing in `backend/` imports it.
