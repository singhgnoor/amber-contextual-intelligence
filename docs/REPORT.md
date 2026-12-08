# Site Memory for Amber: Technical Report

**Kaya AI Grand Challenge 2026 · Track 02, Contextual Intelligence**<br>
Repository: `singhgnoor/amber-contextual-intelligence` · Report state: 2026-12-08, `main`

> [!NOTE]
> This report is the complete reference for the project: what we built, why each decision was taken, which file and
> line does what, how we measured it, and how to reproduce every number. The [README](../README.md) is the short
> version, and every figure we quote is listed with its source file in [NUMBERS.md](NUMBERS.md). Line numbers refer to
> `main` on 2026-12-08. Every link opens the exact file.

## Contents

1. [Summary](#1-summary)
2. [The problem and the user](#2-the-problem-and-the-user)
3. [System overview](#3-system-overview)
4. [One capture, end to end](#4-one-capture-end-to-end)
5. [The capture pipeline, node by node](#5-the-capture-pipeline-node-by-node)
6. [Grounding: how we stop invented values](#6-grounding-how-we-stop-invented-values)
7. [Checks, flags, confidence and handoff](#7-checks-flags-confidence-and-handoff)
8. [Actions, approvals and the outbox for Amber](#8-actions-approvals-and-the-outbox-for-amber)
9. [Search over site data, built for labels](#9-search-over-site-data-built-for-labels)
10. [Interfaces: MCP, API, dashboard, phones, Site Maps](#10-interfaces-mcp-api-dashboard-phones-site-maps)
11. [Evaluation](#11-evaluation)
12. [Models, cost and latency](#12-models-cost-and-latency)
13. [Reliability and operations](#13-reliability-and-operations)
14. [Reproducing everything](#14-reproducing-everything)
15. [Design decisions and alternatives we rejected](#15-design-decisions-and-alternatives-we-rejected)
16. [Limitations and roadmap](#16-limitations-and-roadmap)
17. [Appendix: file index](#17-appendix-file-index)

---

## 1. Summary

Amber, Kaya's AI agent, knows every PO, delivery and schedule, but it can't see the job site, where decisions are
made out loud and rarely reach the drawings. **Site Memory** turns voice memos, photos and text from site into cited
**decisions** and **observations**. It pins each one to its spot and checks it against the spec, orders, deliveries,
site store and schedule. It drafts follow-ups for a person to approve and raises what an off-site role must know. All
of it is exposed to Amber as an **MCP server**.

Measured live on the final code (2026-12-06): **30/30** capture cases fully correct, **8/8** on a Judge Pack of inputs
the demo never used, **22/22** install checks and RFIs, **0** confidently wrong, **0** invented values, handoff accuracy
**1.00**, **$0.0062** and **9.7 s** median per capture. Every suite is recorded and replays offline with the same result,
and the four headline suites were run live again after site watch was merged, with the same scores
([NUMBERS.md](NUMBERS.md#evaluations-live-runs-2026-12-06-after-the-red-team-fixes)).
Tests: 448 backend (1 skipped: the locally cached LettuceDetect model) + 76 site map, all passing offline. Every figure,
with its file, is in [NUMBERS.md](NUMBERS.md).
On Dec 8, ten voice memos recorded on a real phone scored **10/10** live ([§11.6](#116-voice-suite-memos-recorded-on-a-real-phone-10-cases)).

On top of the capture core, all measured in the numbers above:

- **Dec 1–2, on-site checks** ([§10.5](#105-on-site-checks-door-qr-behind-the-walls-install-checks-and-rfis)): a **QR
  code on every room door** (the room brief), **what's behind this wall** with a drill check, **install checks from
  photos** (*"Seen installed ✓"*, wrong unit, ghost markers) and **RFIs that Amber answers first**. Metadata is
  stripped from every photo and recording at intake, and the MCP server guards the media it fetches
  ([§13](#13-reliability-and-operations)).
- **Dec 5–6, procurement context** ([§10.6](#106-procurement-context-for-amber-late-deliveries-where-goods-are-moves)):
  late deliveries raised to the procurement lead, where each delivered unit was last recorded, and unit moves.
- **Dec 6, Amber's side** ([§10.8](#108-amber-in-6-calls-and-how-independent-it-is)): a scripted MCP story, an
  autonomy setting per problem and action, and a **Judge Pack** of inputs the demo never used ([§11.3](#113-judge-pack-inputs-the-demo-never-used)).
  A red team then found six confidently wrong answers and three contradictions; all are fixed with tests.
- **Dec 6, site watch** ([§10.7](#107-site-watch-fixed-cctv-read-against-the-records)): fixed CCTV streams read
  against the records, with its own labelled suite (**17/17**, 0 false alarms, [§11.5](#115-site-watch-suite-cctv-keyframes-17-labelled-cases)).

The MCP server has **23 tools** ([§10.1](#101-mcp-server)).

Three rules shape every component:

1. **The LLM extracts, code decides.** Models turn speech and pixels into candidate fields. Python compares values,
   matches records and issues verdicts.
2. **Never state a field we can't trace to evidence.** Every extracted field must quote its source, and code re-checks
   the numbers and codes against the real text.
3. **Flag, don't guess.** Unknown, ambiguous, vague or unreadable inputs become flags and questions for a person,
   never defaults.

## 2. The problem and the user

**The user** is the superintendent or site manager, along with the site engineers, MEP coordinators and workers who
report to them. The **consumer** is Amber: its mail agent, its bid leveler and Client Connect.

**The failure we target.** On a walk, someone decides *"move DB-3C to the spine corridor, the cable tray clashes."*
Nobody revises drawing E-301. Weeks later the next trade installs from the drawing. The cost is rework, schedule slip
and disputes over who decided what. The same pattern hits substitutions (*"use the 35 kA board we have in stock"*,
when the spec requires 50 kA), deliveries that arrive short, wrong units installed, and items needed on site that were
never ordered.

**What the user needs tomorrow morning:** to send a decision in seconds from the spot, without a form (the **Eyes of
Amber** app or `/upload`); to ask any spot *"why is this here?"* and get the recording timestamp, drawing row, spec
clause and order line behind the answer; to see every conflict with its evidence, most severe first; to approve
drafted follow-ups in one place, knowing nothing goes out on its own; and to have the right off-site role hear about
it through Amber, without the site team writing emails.

**Our sample site** is `alpha-l3`, a synthetic data-centre level: 11 rooms, 17 drawn elements, 7 spec sections in
CSI format, POs, delivery notes, a work schedule and a site store, plus five scripted voice captures, four rendered
photos and seven synthetic CCTV keyframes from three fixed cameras ([PROVENANCE.md](../backend/projects/alpha-l3/PROVENANCE.md)). The voices are text-to-speech, one per role.
Vendors and model numbers are invented and marked *(synthetic)*.

## 3. System overview

```mermaid
flowchart LR
  subgraph Site
    APP[Eyes of Amber<br/>Android app]
    WEB[/upload web form/]
    DASHC[Dashboard<br/>Add a note]
    CAM[Fixed CCTV<br/>edge worker · site_watch.py]
  end
  subgraph Backend["backend/ · one process · port 8000"]
    API[FastAPI<br/>api.py]
    MCP[MCP server<br/>/mcp · mcp_server.py]
    SVC[services.py<br/>one service layer]
    PIPE[LangGraph pipeline<br/>pipeline.py]
    RAG[Label-first search<br/>rag/]
    DB[(SQLite app.db<br/>WAL)]
    CP[(checkpoints.db)]
  end
  subgraph Amber
    AG[Mail agent · bid leveler<br/>Client Connect]
  end
  SM[Site Maps · port 8001<br/>Ideal map 2D/3D]
  OAI[OpenAI models]
  LD[LettuceDetect<br/>local CPU]

  APP & WEB & DASHC -->|POST /captures| API
  CAM -->|keyframes only · POST /scene-frames| API
  API --> SVC
  MCP --> SVC
  SVC --> PIPE --> DB
  PIPE --- CP
  SVC --> RAG --> DB
  PIPE & RAG --> OAI
  SVC --> LD
  AG <-->|MCP tools · signed webhook| MCP
  SM -->|polls approvals + photos, read only| API
```

**One process, one service layer.** FastAPI ([api.py](../backend/src/amber_site/api.py)) and the MCP server
([mcp_server.py](../backend/src/amber_site/mcp_server.py)) are thin wrappers over the same functions in
[services.py](../backend/src/amber_site/services.py). The MCP streamable-HTTP app is mounted inside the FastAPI
process ([api.py:36](../backend/src/amber_site/api.py#L36), [api.py:53](../backend/src/amber_site/api.py#L53)), so
only one long-running process writes to the database. The stdio MCP server (`amber-site mcp`, for Claude Desktop) is
the only second process.

**Storage.** A single SQLite file in WAL mode with `busy_timeout=5000` and short write transactions
([db.py:214](../backend/src/amber_site/db.py#L214), `tx()` at [db.py:263](../backend/src/amber_site/db.py#L263)).
IDs are readable prefixes (`DEC-0007`, `FLG-0012`, `ACT-0001`), allocated in the same transaction as the row
([db.py:276](../backend/src/amber_site/db.py#L276)). LangGraph checkpoints live in a separate file so they never
compete with app writes.

**Two apps, one command.** The product is `backend/`. The Site Maps viewer (`src/sitemap/`, port 8001) is a separate
uv project that compiles the versioned **Ideal map** and reads Site Memory's REST API without writing to it
([§10.4](#104-site-maps-ideal-map-3d-and-photos-on-walls)). `amber-site serve` starts it as a child process and the
dashboard serves it at `/map/`, so the 3D view is always there; `--no-map` skips it
([cli._start_map](../backend/src/amber_site/cli.py#L24)).

## 4. One capture, end to end

This trace follows the first scripted walk,
[01-walk-electrical-room.yaml](../backend/projects/alpha-l3/captures/01-walk-electrical-room.yaml): six transcript
segments from a site engineer and an MEP coordinator in Electrical Room 304.

1. **Intake.** [services.ingest_capture](../backend/src/amber_site/services.py#L180) validates the input, strips
   location and owner metadata from photos and recordings ([§13](#13-reliability-and-operations)), hashes the
   media, and returns the existing capture if this `client_capture_id` was seen before. It then resolves *where the person
   was* (QR marker first, then the room picker, then a tap on the plan, in
   [resolve.capture_location](../backend/src/amber_site/resolve.py#L196)) and starts the pipeline.
2. **Two independent extractions.** [extract_decisions](../backend/src/amber_site/pipeline.py#L332) calls the model
   twice with different system prompts (`variant="a"` and `"b"`) under a strict JSON schema. Each field comes back with
   evidence: `{span_id, quote}`.
3. **Grounding.** [ground_decisions](../backend/src/amber_site/pipeline.py#L375) keeps a field only if its quote is
   found in the transcript and, for values, the number is in the *real* segment text. *"about twenty metres"* parses
   to 20 m and is found. A destination like *"one metre north"* is recognised as a move within the room, not a place on
   the plan ([pipeline.py:408](../backend/src/amber_site/pipeline.py#L408)).
4. **Resolution.** `DB-3C` matches the `codes` table exactly. *"spine corridor"* resolves to room 303 by name. The
   decision is pinned at the **subject** (the corridor), not where the phone was.
5. **Checks** (pure Python). The move collides with riser fire-stopping planned at the same door on the same days (task
   A-315), so it raises `MOVE_TARGET_CONFLICT` and cites the spec's coordination clause. Schedule task A-312 still plans
   DB-3C in room 304, so it raises `SCHEDULE_ZONE_STALE`. The conduit change becomes an order-line delta, checked
   against inventory.
6. **Score.** Confidence is computed from evidence ([§7.3](#73-confidence-from-evidence)). The move scores high, but it
   is a conflict, so it goes to a person with reason `target_conflict`.
7. **Persist.** The pipeline saves decisions, flags, links and **draft** actions (`ACT-0001` revise E-301,
   `ACT-0002` change PO-1085 line 1 from 120 to 140 m) and creates **raises** according to
   [routing.yaml](../backend/projects/alpha-l3/routing.yaml).
8. **Later.** `ask_why("DB-3C")` assembles the trail with sources. Approving `ACT-0001` in the dashboard releases the
   held raise to Amber and, in Site Maps, produces a new Ideal map version with DB-3C in the corridor.

This exact flow was reproduced from an empty database with no API key ([§14.2](#142-verify-the-numbers)).

## 5. The capture pipeline, node by node

The graph is built in [pipeline.build_graph](../backend/src/amber_site/pipeline.py#L985). A conditional edge after
`intake` routes audio, text, photos, CCTV keyframes and camera-pilot events
([route](../backend/src/amber_site/pipeline.py#L205), [pipeline.py:995](../backend/src/amber_site/pipeline.py#L995)),
and every branch meets at `score → persist`.

```mermaid
flowchart LR
  I[intake] -->|audio| T[transcribe]
  I -->|text| ST[segment_text]
  I -->|photo| RP[read_photo<br/>2 readings]
  I -->|CCTV keyframe| RS[read_scene<br/>1 structured reading]
  I -->|camera pilot event| CC[check_camera]
  T --> ED[extract_decisions<br/>2 passes]
  ST --> ED
  ED --> GD[ground_decisions] --> RD[resolve_decisions] --> CD[check_decisions] --> SC[score]
  RP --> EP[extract_photo] --> GP[ground_photo] --> CPH[check_photo] --> SC
  RS --> CS[check_scene<br/>scene memory + records] --> SC
  CC --> SC
  SC --> PS[persist]
```

| Node | Code | What it does, and why |
|---|---|---|
| `intake` · `segment_text` | [pipeline.py:197](../backend/src/amber_site/pipeline.py#L197) · [:319](../backend/src/amber_site/pipeline.py#L319) | Load the capture and its location. Text, or scripted segments with roles, take the same path as speech |
| `transcribe` | [pipeline.py:305](../backend/src/amber_site/pipeline.py#L305) | ffmpeg (bundled) to 16 kHz mono ([to_wav16k](../backend/src/amber_site/pipeline.py#L176)), then `whisper-1` `verbose_json`. **Segments with timestamps** become `spans`, which is what makes a citation like *"01:12 in the recording"* possible |
| `extract_decisions` | [pipeline.py:332](../backend/src/amber_site/pipeline.py#L332) | Two structured calls with different prompts (schema in [schemas.py](../backend/src/amber_site/schemas.py)). Agreement between independent passes is evidence that doesn't rely on the model rating itself |
| `ground_decisions` | [pipeline.py:375](../backend/src/amber_site/pipeline.py#L375) | Checks every field's quote and value, records `cleared` fields with a reason, and computes `grounding` and [`agreement`](../backend/src/amber_site/pipeline.py#L357) ([§6](#6-grounding-how-we-stop-invented-values)) |
| `resolve_decisions` | [pipeline.py:469](../backend/src/amber_site/pipeline.py#L469) | Resolves element, room and order line, and the subject location. Raises `LOCATION_MISMATCH` only for "here" references. Drops confirmations that change nothing ([_confirms_current](../backend/src/amber_site/pipeline.py#L560)) |
| `check_decisions` | [pipeline.py:585](../backend/src/amber_site/pipeline.py#L585) → [check_decision](../backend/src/amber_site/checks.py#L165) | Spec, contradictions, move target, schedule, orders, inventory and install checks, in pure Python |
| `read_photo` · `extract_photo` | [pipeline.py:620](../backend/src/amber_site/pipeline.py#L620) · [:640](../backend/src/amber_site/pipeline.py#L640) | **Two independent verbatim readings**, then structured fields that must quote the first reading. Transcription is kept apart from interpretation |
| `ground_photo` | [pipeline.py:656](../backend/src/amber_site/pipeline.py#L656) | The value must be printed in the cited line, and critical values must also be in the second reading ([appears_in_reading](../backend/src/amber_site/grounding.py#L91)). Otherwise: "retake photo" |
| `check_photo` | [pipeline.py:723](../backend/src/amber_site/pipeline.py#L723) → [check_nameplate](../backend/src/amber_site/checks.py#L605), [check_delivery_note](../backend/src/amber_site/checks.py#L714) | Wrong item at location, observed spec conflict, short/over/unmatched delivery lines, and where the delivery went |
| `read_scene` · `check_scene` | [pipeline.py:211](../backend/src/amber_site/pipeline.py#L211) · [:226](../backend/src/amber_site/pipeline.py#L226) | Site watch: one structured reading of a CCTV keyframe, then scene memory and the record checks ([§10.7](#107-site-watch-fixed-cctv-read-against-the-records)) |
| `check_camera` | [pipeline.py:273](../backend/src/amber_site/pipeline.py#L273) | The experimental camera pilot's structured events (no model call) |
| `score` · `persist` | [pipeline.py:785](../backend/src/amber_site/pipeline.py#L785) · [:872](../backend/src/amber_site/pipeline.py#L872) | Confidence and handoff ([§7.3](#73-confidence-from-evidence)), then decisions, flags (`dedupe_key`), links, draft actions (`idem_key`) and raises, all safe to repeat |

**Every node is logged.** The [`@node` decorator](../backend/src/amber_site/pipeline.py#L83) writes a `run_steps` row
with status, latency, an output summary and the error, and it tags every model call made inside with the run and node
(context variables `current_run` / `current_node`). That is how cost per run becomes a single query.

**Every node is resumable.** [Pipeline](../backend/src/amber_site/pipeline.py#L1008) compiles the graph with a
`SqliteSaver` checkpointer, keyed by `thread_id = run_id`. `resume(run_id)` continues from the last finished node.
When no model could read a capture (no key, replay has no recording for it, or the model service didn't answer), the
capture is marked `not_read` and an info flag `NOT_READ` says so in plain words: stored, nothing guessed, send it
again or read it by hand. A real error marks it `failed` with a short `PROCESSING_FAILED` warning that names the run.
The exception itself stays in the run log, never in front of people on site, and neither flag is ever a room's "most
serious" issue. A later successful run of the same capture resolves either flag automatically
([pipeline.py](../backend/src/amber_site/pipeline.py), `Pipeline._invoke`).

## 6. Grounding: how we stop invented values

Invented values are the most heavily penalised failure in the challenge, so grounding sits at three layers.

### 6.1 Speech and text: quote + value

[grounding.py](../backend/src/amber_site/grounding.py):

- **[quote_score](../backend/src/amber_site/grounding.py#L32):** both strings are simplified (case, punctuation, spoken
  numbers), then checked for an exact substring or a `rapidfuzz.partial_ratio`. The threshold is `QUOTE_MIN = 90`.
- **[ground_evidence](../backend/src/amber_site/grounding.py#L41):** the quote must be in the cited span. If the model
  pointed at the wrong segment but the words are real, the citation is *re-pointed* to the segment that contains them.
- **[ground_value](../backend/src/amber_site/grounding.py#L61):** the decisive check. A fuzzy quote match would accept
  "35 kA" against a recording that says "25 kA", so the **number must be parsed out of the real segment text** and
  equal the claimed value after unit conversion (1200 mm = 1.2 m). On failure, the reason names what was actually said:
  *"value 35 kA is not in the recording (it says: 25 kA)"*.
- **Codes** (`DB-3C`, *"S B two"*) must literally occur in the source after normalisation
  ([code_in_text](../backend/src/amber_site/grounding.py#L110)). That check is applied in
  [pipeline.py:395](../backend/src/amber_site/pipeline.py#L395).

A field that fails is **cleared** (set to `null`) and listed in `confidence_breakdown.cleared_fields` with its reason.
If a key field is cleared, confidence is capped at 0.5 ([§7.3](#73-confidence-from-evidence)).

### 6.2 Photos: two readings

A photo is read verbatim twice, independently. Extraction must quote the first reading. The quoted value must appear
character for character in that line ([pipeline.py:672](../backend/src/amber_site/pipeline.py#L672)). Critical values
(model number, ratings, quantities) must also appear in the second reading. If they don't, the observation gets the
gate `unreadable_critical_field` (cap 0.5, reason `illegible`) and a `retake_photo` action.

### 6.3 Model-written prose: checked before it's shown

`ask_why` and `lookup_spec(answer=true)` can produce a model-written answer that may only cite numbered sources
([services.grounded_answer](../backend/src/amber_site/services.py#L751)). Before it is shown, the
[checker](../backend/src/amber_site/rag/grounding/checker.py) verifies:

1. **Citation integrity:** every `[n]` exists, and mis-cited sentences are corrected or flagged.
2. **Literals** ([literals.py](../backend/src/amber_site/rag/grounding/literals.py)): every number, unit, comparison
   word, equipment type and site code must be present in the cited source.
3. **LettuceDetect** ([lettuce.py](../backend/src/amber_site/rag/grounding/lettuce.py)): a ModernBERT token
   classifier that marks unsupported spans, running locally on CPU.

[policy.decide](../backend/src/amber_site/rag/grounding/policy.py) maps the result to accept, flag or remove. Without the
detector, an answer can be at best *flagged*, never *verified*. When an answer is removed, **the code-built explanation
is shown instead**. There is no retry loop that could talk the model into passing. LettuceDetect alone misses most non-number
corruptions, which is why the literal checks exist ([§11.2](#112-retrieval-rules-and-grounding-suites)).

## 7. Checks, flags, confidence and handoff

### 7.1 Resolution: linking records across systems

[resolve.resolve_element](../backend/src/amber_site/resolve.py#L65) tries, in order:

1. **Exact code** through the `codes` table. `code_norm` is uppercase with every non-alphanumeric character removed,
   so `DB-3C`, `db 3c` and *"D B three C"* (after words-to-numbers) all match. If one tag matches, the method is
   `exact` (1.0), or `normalized` (0.95) when the literal spelling differs. More than one match gives `ambiguous` (0.4)
   and lists the candidates.
2. **Model number** spoken instead of a tag gives `model` (0.8).
3. **Aliases and type names** (*"the transfer switch"*), with `token_set_ratio ≥ ALIAS_MIN`. If several are within
   2 points of the best, the result is ambiguous.

Rooms, materials and order lines resolve the same way ([resolve_zone](../backend/src/amber_site/resolve.py#L101),
[resolve_material](../backend/src/amber_site/resolve.py#L255)). Why not let the model pick? Because a wrong link is
a confidently wrong answer, and ambiguity is information the site needs.

### 7.2 Checks and flag codes

[checks.py](../backend/src/amber_site/checks.py) holds every verdict in plain Python. A rule is compared with
[meets(op, actual, required)](../backend/src/amber_site/checks.py#L85), using rules from `requirements` (seeded from
the code-checked `spec_rules.json`, [§9.4](#94-spec-rules-extracted-by-the-llm-checked-by-code)).

| Group | Flags and when they fire |
|---|---|
| Spec and records | `DECISION_CONFLICTS_SPEC` / `OBSERVED_SPEC_CONFLICT`: a decided or photographed value breaks a checked rule (35 kA vs ≥ 50 kA). `CONTRADICTORY_DECISIONS`: a newer decision reverses an open one ([_contradictions](../backend/src/amber_site/checks.py#L565)). `WRONG_ITEM_AT_LOCATION`: the nameplate differs from what is drawn and ordered there |
| Moves | `MOVE_TARGET_CONFLICT`: something is already planned in the target room on overlapping dates ([move_target_conflicts](../backend/src/amber_site/checks.py#L372)). `SCHEDULE_ZONE_STALE`: a task still plans the item in its old room. `MOVE_POSITION_APPROX`: a direction but no exact position. `LOCATION_MISMATCH`: "this one here", while the named item is elsewhere |
| Deliveries and stock | `SHORT_DELIVERY` / `OVER_DELIVERY` / `UNMATCHED_DELIVERY_LINE`: a delivery note vs its PO lines. `NOT_IN_INVENTORY` / `INSUFFICIENT_STOCK` / `STOCK_AVAILABLE`: an install or quantity change vs the ledger ([_check_install](../backend/src/amber_site/checks.py#L470)) |
| Install checks | `WRONG_ITEM_AT_LOCATION`: the nameplate photographed at a planned item is another model. `INSTALLED_IN_WRONG_ROOM`: an identified unit was photographed in a room it isn't planned for. `INSTALLED_AGAINST_DECISION`: a unit was photographed where the drawing puts it, but a recorded move decision puts it elsewhere (warning while the move waits for review, critical once approved) ([installs.py](../backend/src/amber_site/installs.py)) |
| Procurement context | `LATE_DELIVERY`: a promised date after the task that needs the item, or an overdue line. `SCHEDULE_ZONE_MISMATCH`: a task plans the item in another room than the drawing. `DELIVERY_LOCATION_MISMATCH`: the delivery note and the photo disagree on where the goods went ([record_checks.py](../backend/src/amber_site/record_checks.py), [§10.6](#106-procurement-context-for-amber-late-deliveries-where-goods-are-moves)) |
| On-site checks | `DRILL_STRIKE_RISK`: a recorded pipe or conduit near a drill point. `RFI_OPEN`: an RFI Amber couldn't answer from the records ([§10.5](#105-on-site-checks-door-qr-behind-the-walls-install-checks-and-rfis)) |
| Site watch | `CAMERA_POSSIBLE_OBSTRUCTION`, `CAMERA_DRILLING_NEAR_SERVICES`, `CAMERA_ITEM_IN_WRONG_ROOM`, `CAMERA_UNSCHEDULED_WORK`, `CAMERA_UNEXPECTED_DELIVERY`, `CAMERA_SAFETY_CONDITION`, plus `INSTALLED_AGAINST_DECISION` from a camera ([§10.7](#107-site-watch-fixed-cctv-read-against-the-records)) |
| Flag, don't guess | `UNLINKED`, `AMBIGUOUS_REFERENCE`, `VAGUE_DECISION`, `DECISION_NEEDS_INFO` (each with a `clarify` action), `ILLEGIBLE`, `UNPLACED`, `NOT_READ`, `PROCESSING_FAILED`, and `SPEC_RULE_UNCLEAR` / `SPEC_RULE_STALE` (a rule failed the code check, or its clause changed) |

Every code, with its severity and meaning, is listed in [data-model.md](data-model.md#flag-codes).
Codes in `MISMATCH_CODES` ([checks.py:26](../backend/src/amber_site/checks.py#L26)) **always** send the item to a
person, however confident the reading. A confident reading of a mismatch is still a mismatch.

### 7.3 Confidence from evidence

[confidence.score](../backend/src/amber_site/confidence.py#L44) takes a weighted mean of five components, then
applies hard caps:

| Component | Weight | Values |
|---|---|---|
| `id_match` | 0.30 | exact 1.0 · normalised 0.95 · alias/model 0.8 · ambiguous 0.4 · none 0 ([method_score](../backend/src/amber_site/confidence.py#L68)) |
| `grounding` | 0.25 | Share of filled fields whose quote (and value) verified |
| `agreement` | 0.20 | Field agreement between the two extraction passes or the two photo readings |
| `completeness` | 0.15 | Required fields present for this change kind ([REQUIRED](../backend/src/amber_site/pipeline.py#L754)) |
| `location` | 0.10 | Element named 1.0 · room named 0.85 · tap 0.8 · picker 0.7 · capture spot 0.6 ([LOC_SCORE](../backend/src/amber_site/pipeline.py#L777)) |

Components that don't apply are left out and the weights renormalised. **Gates** cap the score whatever the mean says
([pipeline.py:790](../backend/src/amber_site/pipeline.py#L790)):

| Gate | Cap | Reason |
|---|---|---|
| Key field (element, value, material) not in the recording | 0.50 | `needs_info` |
| Ambiguous reference | 0.45 | `ambiguous` |
| Install item unclear / size or quantity missing | 0.50 | `needs_info` |
| Vague instruction with nothing linked | 0.30 | `needs_info` |
| Not a final decision (*"maybe we should…"*) | 0.60 | `low_confidence` |
| Unreadable critical photo field | 0.50 | `illegible` |

Below the confirm threshold of **0.85** an item is `needs_review`. **`needs_human_reason`** is chosen by priority
([REASON_PRIORITY](../backend/src/amber_site/confidence.py#L23)) and separates *"not sure"* (`illegible`, `ambiguous`,
`needs_info`, `low_confidence`) from *"sure, but this needs sign-off"* (`approval_required`, `target_conflict`,
`contradiction`, `mismatch`). The full breakdown (components, weights, mean, gates applied, threshold) is returned
with every answer, so Amber can see *why* a number is what it is. In the eval, every matched decision in every
confidence bucket was correct (calibration table in [§11](#11-evaluation)).

## 8. Actions, approvals and the outbox for Amber

### 8.1 Drafts, not a paused graph

The pipeline **ends** by saving draft actions: `drawing_revision`, `order_change`, `procurement_request`,
`vendor_notice`, `deviation_request`, `resolve_contradiction`, `hold_install`, `issue_from_stock`, `retake_photo`,
`clarify` ([data-model.md](data-model.md#action-types)). Approval is a plain
endpoint, [services.decide_action](../backend/src/amber_site/services.py#L1644):

- The role must be a role label such as `ENGINEER_OF_RECORD`, never a personal name (regex-checked).
- Approving the same action twice returns the stored outcome (`already_decided: true`). A conflicting second decision
  is refused with 409.
- **It is not an MCP tool.** Agents can draft actions but can't approve them.

### 8.2 Raises: routed by role, delivered by Amber

Site Memory doesn't send mail. When the context shows something an off-site person must know, it creates a
**raise** ([raises.py](../backend/src/amber_site/raises.py)): a code-built message, a structured payload, citations
and confidence, addressed to a **role** by [routing.yaml](../backend/projects/alpha-l3/routing.yaml) (role mailboxes
on `example.com`, never names). The same file sets how independent Amber is, per problem and per action
([§10.8](#108-amber-in-6-calls-and-how-independent-it-is)).

**Lifecycle.** An action that commits (an order change, procurement, a vendor notice, a drawing revision) starts as
`held`. A heads-up or a request for a decision starts as `queued`. When a person approves the action, `held` becomes
`queued`. Amber then moves it to `picked_up` (`acknowledge_raise`) and to `closed` (`close_raise delivered`), or
back to `queued` if delivery failed. A raise also closes when its source flag or action is settled, or when the action
is rejected.

- [create](../backend/src/amber_site/raises.py#L230) and [sync_raises](../backend/src/amber_site/raises.py#L325)
  keep raises in step with their sources. A raise closes by itself when its flag or action is settled, and approving
  an action moves its held raise to `queued`.
- Amber uses `list_raises`, `acknowledge_raise` and `close_raise` over MCP. All three are safe to repeat, and
  `close_raise` never settles the underlying flag or action.
- Optional push: [deliver_webhooks](../backend/src/amber_site/services.py#L2321) POSTs queued raises to
  `AMBER_RAISE_WEBHOOK_URL`, signed with `X-Amber-Signature: sha256=<HMAC-SHA256>`, with three tries per raise.

### 8.3 Inventory and change impact

- **Inventory ledger** ([inventory.ledger](../backend/src/amber_site/inventory.py#L230)), worked out on every call
  from order lines + delivery lines + approved order changes + the site store − reservations. Nothing is cached, so
  nothing goes stale.
- **"We have to install X"** ([check_need](../backend/src/amber_site/inventory.py#L452)). The item is identified from
  a closed vocabulary ([identify_item](../backend/src/amber_site/inventory.py#L52)). Stock that covers the need gives
  `STOCK_AVAILABLE` and the item is issued from the store. An item that isn't covered gets a procurement request with
  the quantity, a needed-by date from the schedule ([needed_by_in_zone](../backend/src/amber_site/inventory.py#L560))
  and similar items we do have. **An unclear item, size or quantity gets a `clarify` question, never a request.**
  In the eval, *"that AC thing"* drew no procurement request (false actions: 0).
- **Change impact** ([services.change_impact](../backend/src/amber_site/services.py#L2283)) is a dry run of a move. It
  shows what is already planned in the target room and which tasks would go stale, and it saves nothing.

## 9. Search over site data, built for labels

Site questions are full of labels: `SB-2`, `VLX-SB3000-50`, `PO-1042`, `26 24 13 §2.3.C`, *"fault rating"*, *"35 kA"*.
Embeddings blur exactly these (SB-1 and SB-2 embed almost the same), so search works label-first. The code is in
[backend/src/amber_site/rag/](../backend/src/amber_site/rag/). Its loader, FAISS index, LettuceDetect checker and eval
metrics were ported from our earlier `RAG-assistant/` project (Oct 2026), which is kept unchanged in the repo.

### 9.1 Specs split by clause, tables never indexed

[spec_parser.parse_spec](../backend/src/amber_site/rag/spec_parser.py#L96) parses CSI-format sections
(`SECTION 26 24 13` → `PART 2` → `2.3` → `C.` → `1.` → `a.`, regexes at
[spec_parser.py:30](../backend/src/amber_site/rag/spec_parser.py#L30)). Each numbered unit becomes **one chunk**
with its file and line range, and its searchable text carries the section/article path and its parents' lead-in.
Duplicate clause numbers are an error. Results cite as **Spec 26 24 13 §2.3.C**. Purchase orders, deliveries, the
equipment list and the schedule are answered with **SQL** and cited by key (*PO-1042 line 1*, *DN-7701 line 2*,
*Schedule task A-310*). Chunking a table loses its rows.

### 9.2 One label extractor for documents and questions

[labels.extract_labels](../backend/src/amber_site/rag/labels.py#L131) reads every chunk at load time (stored in
`chunk_labels`) and every question with the same code. It finds tags, including spoken ones, model numbers, aliases,
equipment types, attributes (*"fault rating"* → `sccr_kA`, longest synonym wins), values in base units, clause numbers
(full, compact `262413 2.3.C`, partial `§2.2.B`), POs, deliveries, tasks and rooms. When a question names nothing
exactly, `gpt-6-luna` picks labels from the project's **closed lists**, so it can't invent one
([suggest_labels](../backend/src/amber_site/rag/labels.py#L273)). Suggested labels count half
(`SUGGESTED_FACTOR = 0.5`) and cap the result's confidence at 0.5.

### 9.3 Ranking

[search.search](../backend/src/amber_site/rag/search.py#L461) combines four channels: labels, SQL records, BM25
(SQLite FTS5 with the porter stemmer) and FAISS `IndexFlatIP` over normalised `text-embedding-3-large` vectors. For
each candidate chunk:

```
final = ( ls / (ls + 4)  +  0.5 · RRF(bm25, dense) / max_RRF ) · factor   (+1.0 if it is the clause asked for by number)
RRF   = Σ_channels 1 / (10 + rank)
```

- `ls` is the label evidence score. `LABEL_HALF = 4`, so 4 points give 0.5 and 9 give 0.69
  ([search.py:43-68](../backend/src/amber_site/rag/search.py#L43)).
- A keyword hit counts only if the chunk covers at least two of the question's content words (or the only one).
- A chunk is **kept** only with strong label evidence (≥ 3), full keyword coverage, or meaning similarity above the
  calibrated floor (`AMBER_RAG_MIN_DENSE = 0.40`, or 0.25 with a keyword match).
- **Pushed down** (`× 0.35`): a clause about another equipment type, or a transcript about another tag.
- With nothing left, the result is **not found**, and every returned hit says *why* it was returned.
- Embeddings are stored per chunk with the model name and a text hash, so only new text is embedded
  ([vectors.py](../backend/src/amber_site/rag/vectors.py)). Without embeddings, labels and BM25 still answer, and say so.

### 9.4 Spec rules: extracted by the LLM, checked by code

`amber-site extract-rules` asks the model for each clause's measurable rule `{attribute, op, value, unit, quote,
applies_types, applies_tags}`. [rules.check_rule](../backend/src/amber_site/rag/rules.py#L75) then requires:

- the attribute is in the vocabulary and numeric
- the quote is verbatim in the clause
- the value and unit are in the quote, after conversion
- the comparison words around the value match the op (*"not less than"* → `gte`, regexes at
  [rules.py:33](../backend/src/amber_site/rag/rules.py#L33))
- every equipment type or tag it applies to exists on the project **and** is named in the clause or section title

A rule that fails is stored as `rejected` (flag `SPEC_RULE_UNCLEAR`). A rule whose clause text hash changed becomes
`stale` (`SPEC_RULE_STALE`). Neither is ever used for a verdict. The checked rules are committed in
[spec_rules.json](../backend/projects/alpha-l3/spec_rules.json), so the demo needs no extraction call.

## 10. Interfaces: MCP, API, dashboard, phones, Site Maps

### 10.1 MCP server

[mcp_server.build_mcp](../backend/src/amber_site/mcp_server.py#L201) registers 23 tools:

| Group | Tools |
|---|---|
| Why and what's here | `ask_why`, `check_spot`, `list_open_flags`, `get_spot_history`, `lookup_spec`, `room_brief` |
| Before acting | `check_inventory`, `check_change_impact`, `check_drill`, `whats_behind_wall` |
| Drafts and the outbox | `list_pending_actions`, `list_raises`, `acknowledge_raise`, `close_raise` |
| Recording from site | `log_site_observation`, `log_install_check`, `record_wall_contents`, `record_unit_move` |
| Installed and RFIs | `install_status`, `raise_rfi`, `list_rfis`, `get_rfi` |
| Cameras | `get_site_activity` |

Each one runs its service function in a worker thread and returns the **envelope**
([services.envelope](../backend/src/amber_site/services.py#L136)):

```json
{ "result": {...}, "confidence": 0.95, "confidence_breakdown": {...}, "needs_human": true,
  "needs_human_reason": "target_conflict", "sources": [{"source_type": "capture", "ref_id": "...",
  "locator": "Site walk, Electrical Room 304 @ 00:41", "quote": "..."}], "run_id": "RUN-0012",
  "cost_usd": 0.0037, "latency_ms": 1350, "models": ["gpt-6.1-terra"] }
```

**Errors use the same envelope.** [_call](../backend/src/amber_site/mcp_server.py#L99) never lets an exception
escape. A bad request (unknown tag, room outside the plan, broken base64, a URL that isn't a photo) comes back as
`result: null`, an `error` message written for the caller and `needs_human_reason: "request_error"`. Anything
unexpected comes back as `internal_error`, with the traceback logged on the server and never shown to the caller.
Either way the reply still has `sources`, `run_id`, `cost_usd`, `latency_ms` and `models`, so Amber parses one shape
every time.

**Media in.** `log_site_observation` and `log_install_check` take `media_url` (preferred), base64 (a `data:` URL is
fine) or, on the local stdio server only, a file path. A `media_url` is fetched by [_fetch](../backend/src/amber_site/mcp_server.py#L133)
with guards against being used to reach inside the network (server-side request forgery):

- http(s) only, no user name or password in the URL;
- every address the host resolves to must be public: loopback, private, link-local (such as the cloud metadata
  address `169.254.169.254`) and reserved ranges are refused ([_public_host](../backend/src/amber_site/mcp_server.py#L117));
- redirects are followed by hand, at most 3, and each hop is checked again;
- 25 MB at most, checked against `Content-Length` and while streaming;
- the bytes must really be an image, a recording or a video (checked from the file's first bytes); an HTML page,
  JSON or anything unrecognised is refused and never stored.

`AMBER_MCP_ALLOW_PRIVATE_URLS=1` lifts the address check for a closed site network where photos live on a local
server. An install check refuses more than 3 media items before downloading any of them.

**Transport and access.** Transport security ([_security](../backend/src/amber_site/mcp_server.py#L77)) keeps
DNS-rebinding protection on and allows only localhost, plus the tunnel host given in `AMBER_MCP_ALLOWED_HOSTS`.
**There is no authentication on `/mcp` or on the REST API, on purpose for the hackathon:** judges and Amber's team can
connect with no setup. It also means that, behind a public tunnel, anyone with the address can call the write tools,
and the approve endpoints in the dashboard are open too. Agents still have no approve tool, but that's a boundary of
the MCP interface, not of the network. A real site deployment adds a bearer token per client on `/mcp`, a separate
signed-in approver role on `/api/actions/*/approve` and `/api/rfis/*/answer`, and TLS on the site's own domain. The
camera intake already works this way (`AMBER_CAMERA_TOKEN`, compared in constant time), so the pattern is in the code.

### 10.2 REST API and dashboard

The same functions are served under `/api/*` (OpenAPI at `/docs`). `GET /upload` serves the phone web form
([api.py:522](../backend/src/amber_site/api.py#L522)) and `GET /app.apk` serves the Android build. The dashboard is React +
react-leaflet with `CRS.Simple`, so the plan is drawn in metres, not on a world map
([PlanMap.jsx:20](../web/src/components/PlanMap.jsx#L20)). Its built `web/dist/` is committed, so Node isn't needed. It opens
on **Today**: what to stop work on, what waits for an OK, late deliveries and open questions, one line per problem.
The other tabs are **Equipment** (why an element or spot is like this), **Problems** (open flags), **Needs your OK**
(approve or reject drafts as a role), **Questions** (RFIs), **Stock** (the inventory ledger and where units were last
recorded), **Installs** (install checks), **Cameras** (site watch) and **Site log** (every capture, polled every 5 s).
**More…** adds **Sent to people** (the raises), **Add a note** and **Usage & cost**. Header buttons open the **3D
site** map, print **Door QR signs** for every room and **Connect phones**.

### 10.3 Eyes of Amber: phones on site

The Android app is written in Kotlin + Jetpack Compose ([mobile/](../mobile/README.md)). The worker scans the
dashboard's **Connect phones** QR code once, picks a room, and sends photos (taken with the phone's own camera app, so
the app needs no camera permission), voice memos (AAC, recorded in the app; the microphone permission is requested only
on first use) or notes. [MainViewModel.sendAll](../mobile/app/src/main/java/com/amber/eyes/MainViewModel.kt#L215)
uploads drafts one by one. Each draft keeps its `client_capture_id`, so a retry never creates a duplicate, and unsent
photos and memos survive an app restart ([restoreDrafts](../mobile/app/src/main/java/com/amber/eyes/MainViewModel.kt#L256)).
The sender is a random per-install `device_id` and never a name.
[Portal.kt](../mobile/app/src/main/java/com/amber/eyes/Portal.kt) handles link parsing, health checks, rooms and
multipart upload. A cloudflared quick tunnel gives HTTPS (which the camera and mic need in the browser) and gets past
campus Wi-Fi blocking devices from each other. The fallback is the phone's hotspot. A debug APK built from the current
code is attached to the [latest GitHub release](https://github.com/singhgnoor/amber-contextual-intelligence/releases/latest).

### 10.4 Site Maps: Ideal map, 3D and photos on walls

A separate package at the repo root ([README.sitemap.md](../README.sitemap.md)) holds the **Ideal map**: what should
be where, to what spec and by when.

- **Compiler** ([compiler.compile_baseline](../src/sitemap/compiler.py#L304)) joins zones, the equipment schedule,
  spec clauses, PO lines and schedule by normalised tag. [derive_flags](../src/sitemap/compiler.py#L354) checks the
  joined records against each other (`PO_SPEC_CONFLICT`, `LATE_DELIVERY`, `NOT_ORDERED`, `POSITION_OUTSIDE_ZONE`…).
  Every fact carries a citation (file, row, excerpt) that `POST /citations/resolve` turns back into source text. One
  bad row becomes `BAD_RECORD` and never breaks the map. The compiler holds no project-specific logic: `house-g1`, with
  different file names, column orders and L-shaped rooms, compiles with the same code.
- **Versions are never edited.** v1 is the baseline, and each approved amendment, citing its decision, produces
  v(N+1) in an append-only event log ([store.py](../src/sitemap/store.py),
  [apply_amendment](../src/sitemap/compiler.py#L317)).
- **Linked to Site Memory, one way, read only.** [site_memory.sync](../src/sitemap/site_memory.py#L112) polls the
  dashboard's approvals at most every 3 s and [translates](../src/sitemap/site_memory.py#L71) them: an approved
  `drawing_revision` becomes `move_item`, and an approved `deviation_request` or `resolve_contradiction` becomes
  `set_requirement`. The amendment id is the action id, so a replay never applies it twice.
  `projects/alpha-l3` is generated from the backend sample by `uv run sitemap-import`
  ([from_backend.py](../src/sitemap/from_backend.py)), and a test fails if the two drift apart.
- **3D view** (Three.js): rooms are extruded to floor height, and equipment boxes use real or *assumed* (marked `*`)
  dimensions. There are modes for orbit, top-down, **Present** and **Download PNG**. Moved items animate between versions.
- **Photos on walls** ([photos.py](../src/sitemap/photos.py)). Captures from Site Memory are proxied same-origin and
  shown as cards on the wall they show. A pinned photo sits where a person put it. An unpinned one goes on the nearest
  wall of the room it was taken in and is marked **assumed wall**. A photo with no room is listed, not drawn. The frame
  is red or amber when the photo was flagged and green when it was read cleanly, and a camera marks where it was taken
  when a tap position was recorded. Pins are validated against real walls ([check_pin](../src/sitemap/photos.py#L58)),
  stored in `runtime/<project>/photo_pins.json`, and never change the Ideal map.
- **New site in about 2 minutes** ([setup.py](../src/sitemap/setup.py), `/setup`). Upload the PDF plan and the PO
  register / programme exports. Set the scale with two clicks (83.6 × 59.1 m measured against a true 84 × 59.4 m, within
  0.5%). Trace rooms, then click each tag where the drawing shows it. Column headers are matched exactly from a fixed
  table, and date formats are *declared*, never guessed.

### 10.5 On-site checks: door QR, behind the walls, install checks and RFIs

Four features added on Dec 1–2. Each one is a service function first, so the dashboard, the phone pages, the 3D map
and Amber (over MCP) all get the same answer.

- **Door QR and the room brief** ([services.room_brief](../backend/src/amber_site/services.py), page in
  [pages.py](../backend/src/amber_site/pages.py)). Every room has a printable sign (`/rooms/qr`). Scanning it with a
  phone camera opens `/room/<marker>`, with no app needed: what's planned in the room (and moved in or out), open flags,
  approvals waiting, recent changes, notes left there, upcoming schedule work and what's behind the walls, with a
  `stop / check / ok` verdict. The summary sentences are written by code from the records, with no model involved. MCP: `room_brief`.
- **What's behind this wall** ([walls.py](../backend/src/amber_site/walls.py)). A close-up before boarding is stored
  as a `wall_record`, with the pipes and conduits it found as `hidden_services` (kind, size, what it carries, and its
  path along the wall line in plan metres, with height above the floor). A path that isn't on that room's walls is
  refused, not snapped. [drill_check](../backend/src/amber_site/walls.py#L231) measures the 3D distance to every
  recorded run: **stop** within 150 mm, **check** within 400 mm (or when no height is given), **clear** only for a
  recorded wall with nothing near, and **unknown** for a wall nobody recorded, which is never reported as clear. With
  `flag_if_risky` it opens a `DRILL_STRIKE_RISK` flag raised to the site team. The 3D map draws the runs inside the
  walls. MCP: `whats_behind_wall`, `check_drill`, `record_wall_contents`.
- **Install checks: "Seen installed ✓"** ([installs.py](../backend/src/amber_site/installs.py),
  [services.log_install_check](../backend/src/amber_site/services.py#L1292)). A worker finishes a job, picks the room
  and sends 1–3 photos of the nameplate or tag, or one short pan (cut into three frames with the bundled ffmpeg; the
  video itself is never stored). Each photo goes through the normal two-reading photo pipeline. Code then decides one
  finding per photo: `installed`, `installed_with_issue`, `wrong_item`, `wrong_room` or `unknown_unit` (both with a
  ghost marker where the unit was seen), `against_decision`, `ambiguous`, `unreadable` or `not_processed`. Identity comes only from printed
  text both readings agree on. A nameplate alone never picks between identical units (CH-1/CH-2): that needs the tap on
  the plan, the item's name, or being the only unit of that model in the room. A planned item no photo shows is
  *unchecked*, never *missing*. Statuses are derived from the captures and open flags on every read, so they can't go
  stale. Wrong units and units in the wrong room open a critical flag raised to the site manager. MCP:
  `log_install_check`, `install_status`.
  **Installs against a move decision.** The drawing is what the Ideal map shows until a person approves a change, but
  a crew may still install from a drawing that a recorded decision has already overtaken. So a unit photographed at
  its drawn spot while an open move decision (recorded, needs review or approved; not rejected or superseded) puts it
  in another room is `against_decision`: a ⚠ ghost with a dashed line to where the decision puts it, and an
  `INSTALLED_AGAINST_DECISION` flag raised to the MEP coordinator (site manager copied), a **warning** while the move
  waits for review and **critical** once it is approved. A unit photographed at the move's target before approval is
  `installed`, but sent to a person with `approval_required`, because the drawing doesn't show it there yet. A rejected
  move leaves the drawing standing, so the unit at its drawn spot is simply installed
  ([installs.open_move](../backend/src/amber_site/installs.py#L94)).
- **RFIs: Amber answers first** ([rfi.py](../backend/src/amber_site/rfi.py),
  [services.raise_rfi](../backend/src/amber_site/services.py#L1448)). A site engineer asks a question. Amber answers
  only with a source: first a **checked spec rule** built by code (works offline, e.g. *"Spec 26 24 13 §2.3.C requires
  at least 50 kA … 35 kA would not meet it"*); the order line and its deliveries for *"is it late / has it
  arrived?"*; for *"where is the generator stored?"*, the unit's **last recorded place** (delivery, nameplate photo,
  recorded move or install check), the room and work that still need it, and any move recorded for it that nobody has
  approved yet; or, for a *why* that names the element and what changed, its **decision trail** with the reason given
  on the recording (*"Why was DB-3C moved?"* → DEC-0001, *"Reason given: Keeps the tray straight …"*, cited to the
  walk at 00:24). Then a short **model answer** over the decision trail, spec clauses,
  transcripts and orders, used only if the grounding check returns `verified`. Otherwise the RFI opens as an
  `RFI_OPEN` flag raised to the site manager through the outbox, with the closest records attached and labelled
  *not an answer*. `not_found`, `insufficient`, `unverified`, `low_confidence` and `unavailable` are kept apart. People
  answer in the portal, which resolves the flag and closes the raise. MCP: `raise_rfi`, `list_rfis`, `get_rfi`.

### 10.6 Procurement context for Amber: late deliveries, where goods are, moves

Added on Dec 5–6, because Amber is Kaya's procurement agent. Each item has its story in
[DECISIONS.md](DECISIONS.md#the-procurement-context-gaps-g1g3-dec-5).

- **Late deliveries reach Amber** ([record_checks.py](../backend/src/amber_site/record_checks.py)). The order lines,
  deliveries and schedule raise `LATE_DELIVERY` (promised after the task that needs it, or overdue) and
  `SCHEDULE_ZONE_MISMATCH`, with the same rule the Ideal map uses. These flags show in `list_open_flags`, room briefs
  and the outbox, raised to the procurement lead. *"Is the SB-2 delivery late?"* is answered by code. A planning flag
  makes a room `check`, never `stop`.
- **Where delivered goods are** ([inventory.where_is](../backend/src/amber_site/inventory.py)). Each delivery records
  which room it went into, and how that is known: the photo's location, the note's *Deliver to* line, or only the
  order's receiving point. Each unit gets its last recorded place, from the newest of its delivery, a nameplate photo,
  an install check or a recorded move. It is always *"last recorded at"*, never *"is at"*. A unit not yet where it is
  planned gets `move_to`: the room, and the task that needs it there by its start date. A planned unit photographed
  in the laydown is `in_storage`, not a wrong room. MCP: `check_inventory` (`received_into`, `where`), `room_brief`.
- **A unit moved after delivery** ([services.record_unit_move](../backend/src/amber_site/services.py)). A site role
  records that a unit went from the laydown to its room. The reply says it out loud, with what was known before:
  *"GEN-1 moved from Loading Bay 308 (last recorded there 2027-01-29: delivery DN-7741 …) to Hoist Landing 311 …"*.
  - **Refused, with the reason and nothing saved:** a unit already seen installed (moving it is a decision for a
    person) or a move dated before the unit's newest record.
  - **By role, never by name.**
  - MCP: `record_unit_move`; REST: `POST /api/projects/{id}/unit-moves`.
- **The organisers' example, end to end.** GEN-1, a standby generator, is ordered (PO-1090), delivered into the
  Loading Bay (DN-7741) and needed by A-370 at the Hoist Landing. `check_inventory(item="genset")` and *"Has the
  generator arrived?"* answer with the order line, the laydown and the work that needs it.
- **A flag that comes back is raised again.** Flags count their reopenings. Each episode gets one raise, whose body
  starts *"Open again"* and names the earlier raise, so a problem everyone thought was settled reaches Amber again.

### 10.7 Site watch: fixed CCTV read against the records

Added on Dec 6 ([docs/site-watch.md](site-watch.md)). An edge worker
([site_watch.py](../backend/src/amber_site/site_watch.py)) runs one thread per camera listed in the project's
`cameras.yaml`. The bundled ffmpeg decodes each stream (RTSP, HTTP or a file) at 2 fps into 960x540 frames, with no
OpenCV needed. A **KeyframeGate** sends a frame only when the share of a 64x36 grey thumbnail that changed since the
last keyframe passes 2 % **and** the view has then settled; the sharpest settled frame (variance of the Laplacian) is
sent, so a model never reads a frame blurred by movement. A slow heartbeat lets a still object be seen again, and an
hourly cap per camera bounds spend. On the demo clips, 480 frames per camera become 3 keyframes. Only PNG keyframes
leave the edge (`POST /scene-frames`, camera token).

The backend adds two pipeline nodes. `read_scene` makes one structured vision call
([llm.vision_structured](../backend/src/amber_site/llm.py)) into a closed schema
([scene.SceneReading](../backend/src/amber_site/scene.py)): objects with category and placement, printed text copied
verbatim, activities, a few conditions, and people as a number only. `check_scene` folds the reading into **scene
memory** (`scene_items`, one row per thing per camera). A thing confirmed by a second keyframe counts, and a thing the
latest keyframe doesn't show is `not_seen`, not gone. It then checks the reading against the records:
- a printed tag resolved exactly to an element, at its drawn spot against an open move decision
  (`INSTALLED_AGAINST_DECISION`, the same rule as install checks) or in another room (`CAMERA_ITEM_IN_WRONG_ROOM`);
- drilling in a room whose wall record lists critical live services (`CAMERA_DRILLING_NEAR_SERVICES`);
- an object staying in a keep-clear route past `dwell_seconds` (`CAMERA_POSSIBLE_OBSTRUCTION`);
- work with no scheduled task in that room that day (`CAMERA_UNSCHEDULED_WORK`);
- unloading with no open order line due within ±7 days (`CAMERA_UNEXPECTED_DELIVERY`);
- smoke or water (`CAMERA_SAFETY_CONDITION`).

Confidence comes from temporal agreement (the share of what the keyframe shows that an earlier keyframe showed too),
the camera's room and the tag match, never from the model. Each condition raises one flag per episode. Flags cite the
keyframe (camera, time, clip position) and the record. MCP `get_site_activity` returns what each camera sees now, its
open flags and its latest readings.

### 10.8 Amber in 6 calls, and how independent it is

Added on Dec 6, so a judge sees the product from Amber's side, not only the dashboard's.

- **The story** ([tools/amber_story.py](../backend/tools/amber_story.py)). A short MCP client plays Amber against the
  running server and prints what it learns, call by call: the critical problems (`list_open_flags`), why DB-3C is
  where it is (`ask_why`), a drill check that says **stop** and one that says **unknown** (`check_drill`), a spec answer
  and a refusal (`lookup_spec`), and the outbox (`list_raises`: what Amber may deliver now and what waits for a
  person). With `--with-person` a person approves the DB-3C drawing revision in the portal, Amber picks up and
  delivers the released raise (`acknowledge_raise`, `close_raise`) and the Ideal map becomes version 2. No model is
  called, so it is free in replay mode. The README shows the six calls and their answers.
- **Autonomy is a setting, not code.** `routing.yaml` decides, per flag code and per action type, which role is told
  and whether Amber may send it on its own (`dispatch: on_create`) or must wait for an approval (`on_approve`).
  [routing.autonomous.yaml](../backend/projects/alpha-l3/routing.autonomous.yaml) is a more independent Amber for the
  same site: warnings also reach a person, and the short-delivery notice to procurement goes out at once. Choose it with
  `AMBER_ROUTING=routing.autonomous.yaml` at seed time. In every routing file, anything that commits money or changes
  a drawing waits for a person ([test_seed.py](../backend/tests/test_seed.py) checks both files), and no MCP tool can
approve ([test_raises_inventory.py](../backend/tests/test_raises_inventory.py)).

## 11. Evaluation

All suites live in [backend/eval/](../backend/eval/). Results are committed with timestamps in `eval/results/`.

### 11.1 Capture suite (30 labelled cases)

[run_eval.py](../backend/eval/run_eval.py) runs each case in [cases.yaml](../backend/eval/cases.yaml) through the
real pipeline on a fresh database. It scores decisions (matched on element and change kind), fields, links, flags
(recall and false alarms), drafted actions that **must** or **must not** exist, handoff, *confidently wrong* (a
decision that is wrong but not sent to a person), *invented values* (independently re-checked against the source text)
and calibration.

**Freeze run on the final code** ([20261206-175803.md](../backend/eval/results/20261206-175803.md), `gpt-6.1-terra`,
2026-12-06, after the red-team fixes): **30 / 30** fully correct; decision recall and precision 1.00; field, flag,
action and handoff accuracy 1.00; **0** false alarms, **0** false actions, **0** confidently wrong, **0** invented
values; $0.0062 per case ($0.18 total), median 9.7 s, p90 16.0 s. Both earlier misses (C17, C30) now pass. Recorded,
so it replays offline with the same result.

**Earlier run, Nov 30** ([20261130-155716.md](../backend/eval/results/20261130-155716.md)), kept for history:

| Metric | Value | Metric | Value |
|---|---|---|---|
| Cases fully correct | **28 / 30** | Flag recall / false-alarm flags | 0.913 / 0 |
| Decision recall / precision | 0.955 / 0.962 | Action recall / false actions | 0.833 / 0 |
| Field accuracy (matched decisions) | 1.00 | Handoff accuracy | **1.00** |
| Confidently wrong | **0** | Invented values | **0** |
| Cost per case (avg) / total | $0.00634 / $0.19 | Latency median / p90 | 13.5 s / 24.4 s |

Calibration: matched decisions were 100% correct in every confidence bucket (n = 2, 3, 18).

**The two misses on Nov 30, and how they were closed.** *C17* (a meeting with several decisions) left out
`MOVE_POSITION_APPROX` when the model wrote a move's target as just "1 m" and dropped "north". *C30* (a Hinglish
*"socket"* install) was left too vague to match inventory, so nothing was ordered and a person was asked: safe, but not
the expected procurement request. Both were model variance, so the fix is in code, not the prompt: when the model
leaves a field out, code reads it from the quoted line, only if exactly one known item type (or one rating whose digits
are in the words as spoken) is there, and a target that only says where within the room is a relative move
([DECISIONS.md](DECISIONS.md#c17--c30-two-capture-misses-the-model-dropped-a-word-the-code-needed--accuracy-bc8998f-af49520)).
Both pass in the Dec 6 freeze run. C17 can still vary on a different word ("add 15 m of tray" read as an install), so we
call it variance, not fixed.

**How we got here.** The numbers went from 15/25 (Nov 29, 1 confidently wrong, handoff 0.67) to 20/30 (handoff 0.76)
to 28/30 (Nov 30) and 30/30 (Dec 6). Each step came from a rule, not a prompt tweak:

- Any item carrying a mismatch flag now always goes to a person.
- A move's destination restated as a "value" no longer caps it at 0.5.
- A confirmation that changes nothing isn't recorded as a decision (`_confirms_current`).
- Tags spelled letter by letter resolve.
- The unit heard (*"1600 kilowatt"*) names a missing attribute when exactly one attribute uses that unit.

### 11.2 Retrieval, rules and grounding suites

`uv run python eval/run_eval.py --suite rag|rules|grounding`:

| Suite | What | Result |
|---|---|---|
| `rag` | 35 development questions + **15 held-out questions written afterwards and never tuned on**, each run under full / labels-only / BM25-only / dense-only | Full: **33/35 dev, 12/15 held-out** (held-out hit@1 0.92) ([20261130-154456-rag.md](../backend/eval/results/20261130-154456-rag.md)). For questions the spec doesn't cover, `lookup_spec` with an answer returns `not_found` (4/4 live) |
| `rules` | LLM rule extraction vs the expected rule of every measurable clause | 6 of 7 expected rules found (missed the 480 V half of §2.3.C), **0 invented**, 0 rejected, 7/7 clauses with no rule left clean |
| `grounding` | 7 correct answers + 28 corrupted ones (changed number, flipped comparison, wrong equipment, wrong unit) | **35/35 verdicts right**. LettuceDetect alone caught 1/21 non-number corruptions, so the literal checks carry those |

**Dec 6 freeze run** ([20261206-180348-rag.md](../backend/eval/results/20261206-180348-rag.md)): the held-out set has
grown to 25 cases; full config **35/35 development, 23/25 held-out** (hit@1 0.89, n = 18), and `lookup_spec` was never
confident on a question the spec doesn't cover (7/7). The 12/15 above is the older, smaller set: don't compare the two.

We report held-out numbers next to development numbers, and new held-out cases are added rather than changing search
to pass existing ones.

### 11.3 Judge Pack: inputs the demo never used

[judge_cases.yaml](../backend/eval/judge_cases.yaml), run with `--suite judge`: three new nameplate renders (a correct
UPS, a wrong CRAH, a PDU in a room with none), an RFI the spec answers, one nobody recorded the answer to, a vague note,
an ambiguous "the PDU in Data Hall A", and a note that reverses the DB-3C move. The expected outcome of each was written
from the records before the run. Live ([20261206-174329-judge.md](../backend/eval/results/20261206-174329-judge.md)):
**8 / 8**, 0 confidently wrong, 0 false flags, $0.034, median 9.8 s. Recorded, so it replays offline.

A red-team agent then tried only to make the system confidently wrong. It found six cases (a wall with no record called
clear, sizes matched on bare numbers, a "maximum" question answered with the spec's minimum, clause numbers that don't
exist, unit moves dated in the future or for undelivered units) and three contradictions between tools. All nine are
fixed, each with a test in `backend/tests/test_redteam_*.py`.

### 11.4 Site suite: install checks and RFIs (22 labelled cases)

`uv run python eval/run_eval.py --suite site` runs [site_cases.yaml](../backend/eval/site_cases.yaml) through
[site_eval.py](../backend/eval/site_eval.py): each case gets a fresh database, optionally the five seed captures (so the
DB-3C move is on record, waiting for review) and an approval, then one install check or RFI through the real services.
It scores the outcome (the finding's status, tag and severity, or the RFI's status and who answered), handoff,
*confidently wrong* (a wrong outcome not sent to a person) and false flags. A case whose photo or answer has no
recorded model response is listed as **needs a key**, never counted as passed or failed.

| Cases | What they test |
|---|---|
| S01–S04 | CH-1 tapped → installed; no tap between identical chillers → ambiguous; a chiller in Data Hall B → wrong room, one flag not two; the wrong CRAH model → wrong unit |
| S05 | A nameplate too blurred to read → unreadable, nothing confirmed |
| S06–S09 | DB-3C at its drawn spot while the move waits for review → `against_decision` warning; after the move is approved → critical; at the move's target before approval → installed, `approval_required`; with no move → installed |
| S10–S11 | A chiller and the GEN-1 generator photographed in the Loading Bay (the laydown) → *in storage*, not a wrong room; GEN-1 with its order line and the work that needs it |
| R01–R05 | Spec-rule RFIs answered by code (SB-2's fault rating, *"can we use 35 kA?"*); *"why was DB-3C moved?"* answered by code from its decision trail, with the reason quoted from the site walk; two questions nobody recorded the answer to → raised to the site manager |
| R06–R11 | Procurement RFIs answered by code from the order lines and deliveries (*"is the SB-2 delivery late?"*, the overdue UPS modules with no made-up date, PDUs received on PO-1080, *"has the generator arrived?"*); *"why is SB-2 late?"*, which nothing records, raised to the site manager even with SB-2's rating decisions on record |

**Freeze run, live** ([20261206-174603-site.md](../backend/eval/results/20261206-174603-site.md), 2026-12-06): **22 / 22**,
0 confidently wrong, 0 false flags, $0.058. Recorded, so all 22 replay offline with the same result.

*History:* on Dec 2 the suite had 14 cases and 8 of them could run offline (8/8,
[20261202-134344-site.md](../backend/eval/results/20261202-134344-site.md)); on Dec 4, 13/14 live. A case whose photo
or answer has no recorded response is still listed as **needs a key**, never counted as passed or failed.

### 11.5 Site watch suite: CCTV keyframes (17 labelled cases)

`uv run python eval/run_eval.py --suite watch` runs [watch_cases.yaml](../backend/eval/watch_cases.yaml) through
[watch_eval.py](../backend/eval/watch_eval.py). There are 17 sequences of synthetic CCTV keyframes (30 stills, five
cameras), each on a fresh database. Every check has a positive case. There are 9 traps (a pallet against the wall, a
pallet seen once or for one minute, a delivery crate in the bay, a unit at its move's target, the same unit with no
move decided, a clear corridor, people standing, a dark frame). In a live run, only the keyframes go to the model, and
the seed site walks are replayed. Two live runs (`gpt-6.1-terra`, Dec 6) both scored 17/17, flag recall 1.00, 0 false
alarms, 0 confidently wrong, at $0.0027 and about 5 s per keyframe. A run before them scored 16/17: the definition of
`walkway` covered the whole corridor floor, so cartons against the wall were a false alarm. The definition was
tightened. Details and limits: [docs/site-watch.md](site-watch.md#does-it-work-the-eval).

### 11.6 Voice suite: memos recorded on a real phone (10 cases)

Ten memos recorded in the Eyes of Amber app, each the spoken version of a labelled text case with the same expected
result ([voice_cases.yaml](../backend/eval/voice_cases.yaml), [FIELD_TEST.md](../backend/eval/FIELD_TEST.md)). Live on
Dec 8 ([20261208-023056-voice.md](../backend/eval/results/20261208-023056-voice.md)): **10 / 10** fully correct, 0
confidently wrong, 0 invented values, handoff accuracy 1.00, mean word error rate 0.07, no equipment tag lost, $0.0063
per memo, median 13.9 s. The first run on the same recordings scored 9 / 10 with 1 confidently wrong (a confirmation
recorded as a decision); that was fixed, along with two other voice faults
([DECISIONS.md](DECISIONS.md)). One speaker, one phone. The audio stays off the repo, so this suite doesn't replay
offline.

## 12. Models, cost and latency

Models: `whisper-1` (speech, `verbose_json` timestamps); `gpt-6.1-terra` (both extraction passes, both photo readings,
rule extraction, "why" answers, all with a strict JSON schema); `gpt-6-luna` (closed-list labels, the cheap job);
`text-embedding-3-large` (stored per chunk); LettuceDetect `KRLabsOrg/lettucedect-base-modernbert-en-v1` (local CPU,
about 600 MB, downloaded once).

The models are set in `.env` ([config.py](../backend/src/amber_site/config.py)). Models that reject `temperature` are
detected on the first call and called without it from then on
([llm.py:158](../backend/src/amber_site/llm.py#L158)). Every call goes through
[LLM._log](../backend/src/amber_site/llm.py#L118) into `model_calls` (tokens, audio seconds, cost from
[pricing.yaml](../backend/src/amber_site/pricing.yaml), checked against OpenAI's pricing page on 2026-11-30, latency,
run, node). Per input kind on the Dec 6 freeze run of the 30 capture cases
([20261206-175803.json](../backend/eval/results/20261206-175803.json); $0.0062 and 9.7 s per capture overall):

| Input | Cases | Avg cost | Median latency |
|---|---|---|---|
| Voice note (transcript segments) | 12 | $0.0062 | 9.9 s |
| Text message | 8 | $0.0049 | 9.3 s |
| Photo (nameplate / delivery note) | 4 | $0.0055 | 10.2 s |
| Scripted site walk / call | 5 | $0.0091 | 16.0 s |
| "Why is this here?" | 1 | $0.0037 | 7.1 s |

A site watch keyframe costs about $0.0027 and takes about 5 s ([§11.5](#115-site-watch-suite-cctv-keyframes-17-labelled-cases)).

The capture eval feeds voice as timestamped segments, so these figures don't include Whisper (about $0.006 per audio
minute). The [voice suite](#116-voice-suite-memos-recorded-on-a-real-phone-10-cases) runs real audio.
`uv run amber-site report` and the dashboard's **Usage & cost** tab show cost and latency per run.

## 13. Reliability and operations

- **Idempotency everywhere.** Captures have `client_capture_id`, defaulting to a hash of the content. Actions have
  `idem_key` (UNIQUE), flags have `dedupe_key` and raises have their own keys, so phones can retry freely and approvals
  can be clicked twice.
- **Crash recovery.** Checkpoints are kept per node; unread captures become `NOT_READ` and failed runs
  `PROCESSING_FAILED` flags, and both resolve on a later successful run. Logging can never break a run ([llm.py:128](../backend/src/amber_site/llm.py#L128)).
- **Model outages.** Network errors, quota and refusals become `LLMUnavailable`, never an answer
  ([llm.py:148](../backend/src/amber_site/llm.py#L148)). The second extraction pass and the second photo reading are
  optional. Without them, agreement is *unknown*, not 1.0.
- **Record and replay.** With `AMBER_RECORD=1`, every live response is saved under `backend/replay/`, keyed by a hash
  of the request ([LLM._replay](../backend/src/amber_site/llm.py#L131)). With no key, `AMBER_LLM_MODE` defaults to
  `replay`, and recorded usage is re-logged with `cached=true`. Replies then report `cost_usd` 0, because nothing was
  spent; the run log and the dashboard's **Usage & cost** tab show what the live run cost, labelled as recorded.
  `off` disables model calls entirely.
- **Privacy by design.** Only roles and device IDs are stored, never names, and role mailboxes use `example.com`.
- **Metadata stripped at intake.** Phones write GPS position, device serial numbers, owner names and software into
  photos (EXIF, XMP, IPTC) and into recordings (container tags, such as an iPhone voice memo's location). Track 02's
  rules say we must not collect or infer where real people are, so
  [services.ingest_capture](../backend/src/amber_site/services.py#L180) cleans every photo and recording before it
  is stored or sent to a model, whichever way it arrived (dashboard, Eyes of Amber, `/upload`, install check, MCP).
  [media_meta.py](../backend/src/amber_site/media_meta.py) does it **losslessly**: JPEG, PNG and WebP keep their
  image data byte for byte, plus the colour profile and the photo's orientation (rewritten as a one-tag EXIF block).
  Recordings are copied into a fresh container with `ffmpeg -c copy`, with no re-encoding. A clean file comes out
  unchanged, so the recorded demo responses (keyed by file hash) still match. HEIC and TIFF photos can't be cleaned
  without re-encoding, so they are refused with a message telling the user how to switch the phone to JPEG. What was
  removed is listed in the capture's `meta.metadata_removed`. Where a photo was taken comes only from the spot the
  worker tapped on the plan.
  **We know this throws useful information away.** A photo's GPS fix and timestamp could place a sighting without a
  tap, or confirm which building a delivery note was photographed in. On a real project, with the workers' consent
  and the site's agreement, the same intake step could keep a *checked* location (inside the site boundary, accurate
  enough to name a room) and add it to Amber's records as evidence with its own confidence, still never used to
  track a person. That's an opt-in for Phase 2, not a default.
- **MCP hardening.** One error envelope for every failure, a guarded `media_url` fetch, and size and count limits on
  media ([§10.1](#101-mcp-server)). Tests in [test_media_meta.py](../backend/tests/test_media_meta.py).

## 14. Reproducing everything

### 14.1 Run the product

Follow the [README quick start](../README.md#quick-start): `uv sync`, then
`uv run amber-site seed --reset --captures --scenes`, then `uv run amber-site serve` in `backend/`. `--captures` runs
the scripted site walks and photos (9 items), and `--scenes` adds the seven CCTV keyframes for the **Cameras** tab.
`serve` also starts the 3D Ideal map and the dashboard serves it at `/map/` (the first start sets up its environment
with uv; `--no-map` skips it). `uv sync` picks CPU-only torch automatically. Without a key, the seed and the dashboard
run on the recorded responses in `backend/replay/`. `--reset` deletes `backend/var/` first. The 3D map keeps its own
version log in `runtime/alpha-l3/events.jsonl`: delete it too when you re-seed, or the map keeps moves approved
before the reset.

**What needs a key.** Everything built by code works with no key: the drill check, what's behind the walls, room
briefs, `check_spot`, inventory, change impact, flags, approvals, raises, spec-rule RFI answers, and the decision trail
behind *"why?"*. `lookup_spec` finds clauses by labels and BM25 offline; a key adds dense search and a short written
answer. A key is **needed** to read a new photo or voice memo (the sample ones are recorded), to write RFI and *"why?"*
prose, to extract rules from a new spec, and for live eval runs. Without a key a new input is stored, cleaned of
metadata, and marked `needs_human`, never guessed. The [README](../README.md#what-needs-a-key) has the full table.

**No hosted demo.** The API and MCP endpoint have no login for the hackathon ([§10.1](#101-mcp-server)), and every new
input is paid model calls, so a public URL would be an open, paid endpoint. The demo runs where it is cloned: offline
on the recorded responses, or with the reviewer's own key.

### 14.2 Verify the numbers

| Check | Command (in `backend/`) | Expected |
|---|---|---|
| Unit and integration tests | `uv run pytest -q` | 448 passed, 1 skipped |
| Site map tests (repo root) | `uv run pytest -q tests` | 76 passed |
| MCP end to end | `uv run python tools/mcp_smoke.py http://127.0.0.1:8000/mcp` (on Windows, set `PYTHONIOENCODING=utf-8`) | 23 tools listed; `ask_why DB-3C`, `check_spot QR-L3-304` → `stop`, `lookup_spec` → `sccr_kA ≥ 50 kA`, `check_drill(18, 33, 1.15)` → `stop`, install check at CH-1 → `installed`, RFI on SB-2's fault rating answered by AMBER |
| Amber's story | `uv run python tools/amber_story.py` (add `--with-person` to approve and deliver) | The six calls of [§10.8](#108-amber-in-6-calls-and-how-independent-it-is), $0 in replay |
| Capture eval | `uv run python eval/run_eval.py --suite capture` | 30/30, 0 confidently wrong, 0 invented values ([§11.1](#111-capture-suite-30-labelled-cases)) |
| Judge Pack | `uv run python eval/run_eval.py --suite judge` | 8/8 ([§11.3](#113-judge-pack-inputs-the-demo-never-used)) |
| Install checks and RFIs | `uv run python eval/run_eval.py --suite site` | 22/22 ([§11.4](#114-site-suite-install-checks-and-rfis-22-labelled-cases)) |
| Site watch | `uv run python eval/run_eval.py --suite watch` | 17/17, 0 false flags ([§11.5](#115-site-watch-suite-cctv-keyframes-17-labelled-cases)) |
| Retrieval / rules / grounding | `uv run python eval/run_eval.py --suite rag` (or `rules`, `grounding`) | As in [§11.2](#112-retrieval-rules-and-grounding-suites) |

Every eval row replays offline with no key and gives the result shown; with `OPENAI_API_KEY` set (and
`AMBER_LLM_MODE` unset) the same command runs live and writes a new file in `eval/results/`. Add
`AMBER_RECORD=1` to record the live responses for replay.

**What we verified on a fresh clone (2026-12-07):** 420 backend tests passed (1 skipped) and 76 site map tests passed;
`seed --reset --captures` in replay mode processed 9 / 9 captures; every eval suite replayed offline with the results
above.

**What we verified for this report (2026-12-06, `main` after PR #10, fresh checkout):** both test suites
passed (420 + 1 skipped, and 76). `seed --reset --captures` gave 9/9 items processed (18 open flags, 6 critical,
11 drafts, 7 decisions); `--scenes` added 7 keyframes, all processed, with the three expected camera warnings. The
capture, site, Judge Pack and site watch suites replayed 30/30, 22/22, 8/8 and 17/17 with 0 confidently wrong, and
run live with our key on the same code they scored the same (30/30 at $0.192, 22/22, 8/8, 17/17). `serve`
started, and the MCP smoke test and `amber_story.py --with-person` passed against a `--scenes` seed, including the
install check, both RFIs and the Ideal map moving to version 2. `models-check` passed
on every configured model with our key. The dashboard screenshots in `docs/img/` (`dashboard.jpg`, `cameras.jpg`,
`flags-approvals-raised.jpg`) were retaken on Dec 6 from this seed; the 3D map and phone screenshots are from Nov 30–Dec 1.

Site Maps, phones, Claude Desktop and the sample-media tools are covered in the [README](../README.md#quick-start),
[README.sitemap.md](../README.sitemap.md) and [mobile/README.md](../mobile/README.md).

## 15. Design decisions and alternatives we rejected

The story behind each decision, with the metric that forced it and the result afterwards, is in
[DECISIONS.md](DECISIONS.md).

| Decision | Alternative | Why we chose ours |
|---|---|---|
| **Code decides verdicts** | Ask the LLM "does this comply?" | A comparison like 35 ≥ 50 must be right every time and explainable. Models are used only where language is the problem |
| **Quote + re-parse grounding** | Trust structured output · self-reported confidence | Structured output guarantees shape, not truth. Re-parsing the number from the source is what catches 25 → 35 |
| **Two extraction passes and two photo readings** | One pass + self-confidence | Independent agreement is evidence. A model rating itself is not |
| **Drafts + plain approve endpoint** | LangGraph `interrupt()` paused graphs | Approvals can come days later from another device. A paused graph per decision is fragile, and a plain endpoint is idempotent and agent-proof |
| **SQLite, one writer process** | Postgres · a vector DB | Zero setup for judges, one file to inspect, transactional IDs. FAISS rebuilds in memory from stored vectors in milliseconds at site scale |
| **Label-first hybrid search; tables via SQL** | Embedding-only RAG with 800-character chunks | Site questions hinge on exact codes that embeddings blur. Clause chunks cite precisely, and table rows must never be split |
| **LLM-extracted, code-checked spec rules** | Hand-written rules · trusting extracted rules | Scales to new specs without writing rules by hand, and a rule is used only when its quote, value, unit, comparison and scope are proven in the clause text |
| **Raise to roles, Amber delivers** | Send email ourselves | Amber owns the channels (mail, bid leveler, Client Connect). We provide cited, structured, idempotent notices, and holding anything that commits until a person approves is the trust boundary |
| **CCTV: a keyframe gate, one structured reading, code checks** | Send every frame or a video to a model · a per-class detector (YOLO) | A frame is read only when the view changed and settled, so cost follows activity, not hours of video. A closed schema plus the records lets code say *"this tag is installed against a move decision"*, which a detector can't. A second keyframe, not the model's confidence, confirms a warning |
| **Autonomy in a routing file** | Hard-code what Amber may send alone | Each site decides per problem and per action. Anything that commits money or changes a drawing waits for a person in every file, and a test holds that line |
| **Trace the PDF for a new site** | CAD/BIM import · site walks | Every site has the PDF and the superintendent already works from it. It takes 2 minutes with nothing installed. IFC/DXF import is a Phase 2 adapter onto the same compiler inputs |

## 16. Limitations and roadmap

**Known limitations.** The **voice path** (Whisper on a phone recording) is measured on only 10 memos from one
speaker on one phone (10/10 live, Dec 8; [NUMBERS.md](NUMBERS.md)), and that suite needs a key to re-run. Hinglish install requests like C30 can end
up as `clarify` instead of a procurement request (safe, but slower). Rule extraction missed half of one compound clause
(the 480 V part; the 50 kA part was found). A site created in Site Maps `/setup` doesn't export to
`backend/projects/<id>` yet, so phones can't capture against it. All data is synthetic, because we had no real project
we could show: every photo and CCTV frame is a clean render with large, legible text, so real nameplates and real
camera footage (glare, night, tags too small to read from a ceiling) are untested. The drill check is covered by
offline tests only; it is pure code over the wall records, with no model involved. **The API and MCP are open** (no
authentication; see [§10.1](#101-mcp-server)), which is fine on a laptop or a private tunnel for the hackathon, and not
for a real site. Site watch keyframes are stored and served like photos, so a real camera feed also needs that access
control, plus blurring or retention limits. Site watch reads one keyframe once: a second keyframe stands in for a
second reading, so a model that misreads the same thing the same way twice isn't caught ([site-watch.md](site-watch.md#limits)).
The older YOLO **fixed-camera pilot** (`amber-site camera`) stays an experiment outside MCP and the eval, now without
licence-plate reading ([docs/camera-pilot.md](camera-pilot.md)).

**Roadmap (Round 2).**
(1) **Current map vs Ideal map:** observations merged into item status and location, with confidence that fades as
evidence ages, plus a diff engine with a time slider.
(2) Export from setup into the backend, so a traced site is live on phones at once.
(3) Lead-time forecasts given as ranges, from delivery history (`LATE_DELIVERY` today is a single date comparison).
(4) IFC/DXF import as another compiler adapter, with vision-assisted tracing that a person confirms.
(5) A wider voice eval (more speakers, real site noise) and more held-out retrieval questions.
(6) Production access control: a token per MCP client, a signed-in role for approvals (a role, never a named person: we don't track people), and audit of who called which tool.
(7) Opt-in, checked photo location (see [§13](#13-reliability-and-operations)), so a sighting can be placed with the
workers' consent when no one tapped the plan.

## 17. Appendix: file index

| Area | Files (lines) |
|---|---|
| Pipeline and verdicts | [pipeline.py](../backend/src/amber_site/pipeline.py) (1,087) · [checks.py](../backend/src/amber_site/checks.py) (883) · [grounding.py](../backend/src/amber_site/grounding.py) (113) · [confidence.py](../backend/src/amber_site/confidence.py) (70) · [resolve.py](../backend/src/amber_site/resolve.py) (275) · [normalize.py](../backend/src/amber_site/normalize.py) (194) · [schemas.py](../backend/src/amber_site/schemas.py) (228) |
| Services and interfaces | [services.py](../backend/src/amber_site/services.py) (2,362) · [mcp_server.py](../backend/src/amber_site/mcp_server.py) (457) · [api.py](../backend/src/amber_site/api.py) (584) · [cli.py](../backend/src/amber_site/cli.py) (186) · [pages.py](../backend/src/amber_site/pages.py) (148) |
| Outbox, stock and procurement | [raises.py](../backend/src/amber_site/raises.py) (443) · [inventory.py](../backend/src/amber_site/inventory.py) (568) · [record_checks.py](../backend/src/amber_site/record_checks.py) (171): late deliveries and schedule-room checks |
| On-site checks | [installs.py](../backend/src/amber_site/installs.py) (417) · [rfi.py](../backend/src/amber_site/rfi.py) (296) · [walls.py](../backend/src/amber_site/walls.py) (397) · [geometry.py](../backend/src/amber_site/geometry.py) (42) |
| Site watch (CCTV) | [scene.py](../backend/src/amber_site/scene.py) (418): schema, prompt, scene memory, checks · [site_watch.py](../backend/src/amber_site/site_watch.py) (332): the edge worker |
| Camera pilot (experimental) | [camera_worker.py](../backend/src/amber_site/camera_worker.py) (414) · [camera_events.py](../backend/src/amber_site/camera_events.py) (46) |
| Privacy | [media_meta.py](../backend/src/amber_site/media_meta.py) (252): lossless metadata stripping at intake |
| Storage, models, setup | [db.py](../backend/src/amber_site/db.py) (323; 32 tables + an FTS5 index) · [llm.py](../backend/src/amber_site/llm.py) (274) · [models_check.py](../backend/src/amber_site/models_check.py) (89) · [seed.py](../backend/src/amber_site/seed.py) (365) · [config.py](../backend/src/amber_site/config.py) (89) |
| Search | [rag/search.py](../backend/src/amber_site/rag/search.py) (619) · [labels.py](../backend/src/amber_site/rag/labels.py) (309) · [rules.py](../backend/src/amber_site/rag/rules.py) (222) · [spec_parser.py](../backend/src/amber_site/rag/spec_parser.py) (195) · [vectors.py](../backend/src/amber_site/rag/vectors.py) (120) · [grounding/](../backend/src/amber_site/rag/grounding/) (776) |
| Evaluation and tools | [backend/eval/](../backend/eval/) (1,633; eight suites) · [results/](../backend/eval/results/) · [backend/tools/](../backend/tools/) (962: Amber's story, the MCP smoke test, sample photos, audio and CCTV renders) |
| Tests | [backend/tests/](../backend/tests/) (44 files, 4,705 lines) · [tests/](../tests/) (Site Maps) |
| Dashboard · phones | [web/src/](../web/src/) (1,759, React) · [mobile/…/eyes/](../mobile/app/src/main/java/com/amber/eyes/) (898, Kotlin) |
| Site Maps | [src/sitemap/](../src/sitemap/) (2,494 Python + 2,594 JavaScript for the 2D/3D viewer): compiler, store, Site Memory sync, photos, walls, setup, API |

**Team** (Student division): **Gurnoor Singh**, B.Tech CSE, IIT Ropar · **Parv Singla**, B.Tech AI, IIT Ropar
