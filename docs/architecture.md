# Architecture

**Every site decision is pinned to the spot it is about and linked to the drawing, spec and order it changes. The next
person standing there can ask *"why is this here?"* and get an answer with sources.**

This page records the architecture decisions we took and why. It's the short version: the
[technical report](REPORT.md) walks through the code line by line, and the schema is in [data-model.md](data-model.md).

## System shape

```mermaid
flowchart LR
  APP[Eyes of Amber app] & WEB[/upload form/] & MCPIN[MCP log_site_observation<br/>log_install_check] -->|strip metadata → pipeline| PIPE
  CAM[Fixed CCTV · edge worker<br/>keyframes only] -->|POST /scene-frames · camera token| PIPE
  subgraph Backend["backend/ · one process · port 8000"]
    PIPE[LangGraph pipeline<br/>extract ×2 → ground → resolve → check → score → persist<br/>keyframe: read_scene → check_scene]
    SVC[services.py]
    DB[(SQLite app.db)]
    PIPE --> DB
    SVC --> DB
  end
  SVC --> API[FastAPI /api/* + dashboard]
  SVC --> MCP[MCP /mcp · stdio]
  MCP <--> AMBER[Amber agents]
  API --> SM[Site Maps · port 8001<br/>started by serve · read only]
```

FastAPI and MCP are thin layers over the **same service layer**
([services.py](../backend/src/amber_site/services.py)). The MCP streamable-HTTP app is mounted inside the FastAPI
process, so only one long-running process writes to the database. The stdio MCP server (for Claude Desktop) is the
only second process that touches it. `serve` also starts the Site Maps app as a child process, which only reads the
API, and the dashboard serves it at `/map/` (`--no-map` skips it).

## Decisions

| Topic | Decision | Why |
|---|---|---|
| **Verdicts** | The LLM extracts and code decides ([checks.py](../backend/src/amber_site/checks.py)) | *35 kA ≥ 50 kA?* must be right every time and explainable |
| **Storage** | SQLite, one file (`var/app.db`): WAL mode, `busy_timeout=5000`, short write transactions. LangGraph checkpoints live in their own `var/checkpoints.db` | Zero setup, one file to inspect, and a crashed run resumes from its last finished node |
| **Approvals** | No paused graph. The pipeline ends by saving a **draft** action, and approve/reject is a plain endpoint that is safe to call twice. There is no approve tool over MCP | Approvals can come days later from another device. Agents draft actions and people approve them |
| **Models** | OpenAI with one key. `gpt-6.1-terra` for extraction, vision, rules and answers; `gpt-6-luna` for closed-list labels; `text-embedding-3-large`; `whisper-1`. Every call is logged with tokens, cost and latency | Simple setup. Model names live in `.env`, and cost per run is a single query |
| **Retrieval** | Label-first hybrid search ([rag/](../backend/src/amber_site/rag/)): exact site labels, BM25 (FTS5, porter) and FAISS. Specs are split **by clause**, and tables are **never indexed**, only queried with SQL | Site questions hinge on codes (`SB-2`, `§2.3.C`, `PO-1042`) that embeddings blur |
| **Spec rules** | Extracted by the LLM, **checked by code** (`amber-site extract-rules` → `spec_rules.json`). Only rules that pass are used | Scales to new specs without hand-written rules, and nothing unproven reaches a verdict |
| **Prose answers** | Grounding-checked before they're shown: citation integrity, literal numbers/units/comparisons/types/codes, and LettuceDetect spans. A failing answer falls back to the code-built explanation | Never show a sentence the sources don't support |
| **Raising to Amber** | An **outbox, not a sender**. What an off-site role must know becomes a raise, routed by role ([routing.yaml](../backend/projects/alpha-l3/routing.yaml)) and delivered by Amber over MCP or a signed webhook. Anything that commits stays `held` until a person approves it | Amber owns the channels. We supply cited, idempotent notices |
| **Procurement context** | Late deliveries come from the same date rule as the Ideal map ([record_checks.py](../backend/src/amber_site/record_checks.py)) and are raised to the procurement lead. Each delivered unit has a *last recorded* place, from the newest of its delivery, a nameplate photo, an install check or a recorded move, and `record_unit_move` says where it came from | Amber is a procurement agent: it must hear about a delivery that will miss its work. *"Last recorded at"* is honest; *"is at"* would be a claim nobody checked |
| **Inventory** | Worked out on every call from orders, deliveries, approved changes and the site store. A procurement request is drafted only for a known item with a size and a quantity | No stale cache, and no orders placed on a guess |
| **Maps** | Site Memory holds the **current** state. A separate **Ideal map** app (2D/3D, versioned, port 8001, [README.sitemap.md](../README.sitemap.md)) reads its approvals one way | Design intent and site reality stay apart. Comparing them is Round 2 work |
| **Door QR and behind the walls** | Each room's QR opens a room brief written by code from the records (no model). Close-ups before boarding are stored as wall records with each pipe or conduit's path and height; `check_drill` measures the distance in 3D: stop / check / clear / unknown | A brief someone reads at a door must not invent anything. A wall nobody recorded is **unknown**, never clear |
| **Install checks** | Each photo runs the normal photo pipeline; code then decides what is *seen installed* from the printed model or tag both readings agree on, plus what says which unit (tap, item named, or the only unit of that model in the room). Statuses are derived on read, ghosts sit at the tap or a free spot in the room (marked approximate). A unit at its drawn spot while an open move decision puts it elsewhere is *installed against a move decision* (warning while the move awaits review, critical once approved) | The drawing stands until a person approves a change, but a crew installing from an overtaken drawing must hear about it before the unit is wired. Identical units share a model, so a nameplate alone never picks one. No "what equipment is this" vision call: it couldn't be grounded. Unchecked is never reported as missing, and seen-on-site never amends the Ideal map |
| **RFIs** | Amber answers first, only with a source: a checked spec rule (code-built, offline) or a grounding-checked answer. Otherwise an `RFI_OPEN` flag raises it to the site manager through the outbox; the answer is given in the portal | Reuses the outbox lifecycle (the raise closes when the flag resolves). "Not found", "not verified" and "no model" stay distinct. People answer, like approvals |
| **Privacy at intake** | Every photo and recording loses its GPS, device and owner metadata before it is stored or read by a model ([media_meta.py](../backend/src/amber_site/media_meta.py)). Lossless: image data and audio are copied byte for byte, the orientation is kept, HEIC/TIFF are refused | The rules forbid collecting where real people are. Lossless means clean files don't change, so the recorded demo still replays. The location is useful evidence, so keeping a checked one is a Phase 2 opt-in |
| **MCP robustness** | Every tool returns the envelope, failures included (`request_error` / `internal_error`, never a traceback). `media_url` is fetched only from public addresses (checked at each redirect), up to 25 MB, and only if the bytes are really media | An agent must be able to rely on one shape. A fetch tool must not become a way into the internal network |
| **Access** | No login on `/mcp` or the API, on purpose for the hackathon. DNS-rebinding protection limits hosts to localhost and the tunnel. Production adds a token per MCP client and a signed-in role for approvals, never a named person (the camera intake already uses a bearer token) | Judges and Amber's team connect with no setup. The trade-off is stated, not hidden ([report §10.1](REPORT.md#101-mcp-server)) |
| **Site watch (CCTV)** | An edge worker ([site_watch.py](../backend/src/amber_site/site_watch.py)) decodes each camera with the bundled ffmpeg and sends a keyframe only when the view changed and settled, plus a heartbeat, under an hourly cap. One structured vision call reads it into a closed schema; code checks it against scene memory and the records ([scene.py](../backend/src/amber_site/scene.py)). Every warning except smoke, fire and water needs a second keyframe; one flag per episode ([site-watch.md](site-watch.md)) | Cost follows activity, not hours of video. The records turn a detection into a finding (*"DB-3C installed against its move decision"*). Agreement across keyframes, not the model's confidence, confirms a warning. People are a count, never described |
| **Autonomy** | A routing file per project decides, per flag and action, who is told and whether Amber may send it alone or must wait for an approval. `routing.autonomous.yaml` is a more independent Amber (`AMBER_ROUTING`) | Each site sets how much Amber does alone. Anything that commits money or changes a drawing waits for a person in every file, and a test holds that |
| **Camera pilot** | The older YOLO motion worker ([camera-pilot.md](camera-pilot.md)): experimental, outside MCP, the eval and the demo; licence-plate reading removed on Dec 6 | Site watch covers cameras for the product. The pilot stays as an experiment for sites that want on-box detection |
| **Code location** | `backend/` (package `amber_site`), `web/`, `mobile/`, and Site Maps in `src/sitemap/`. `RAG-assistant/` is kept unchanged for reference | Each app runs and tests on its own |

## Core rules

1. **The LLM extracts, code decides.** Models turn speech and photos into candidate fields. Python compares values,
   matches records and decides verdicts.
2. **Never state a field we can't trace to evidence.** Every field must quote a transcript segment or a verbatim photo
   reading. Code verifies the quote and parses the value back out of the real text. A field that fails is cleared and
   flagged.
3. **Flag, don't guess.** No element match gives `UNLINKED`, no location gives `UNPLACED`, an unreadable value gives
   `retake_photo`, and a missing requirement gives `needs_info`, never `compliant`.
4. **Every derived row carries `citations[]`, `confidence`, `confidence_breakdown` and `needs_human`.**
   `needs_human_reason` separates *"not sure"* (`low_confidence`, `ambiguous`, `illegible`) from *"sure, but this needs
   sign-off"* (`approval_required`).
5. **Repeating any request is safe.** Captures carry `client_capture_id`, actions `idem_key` and flags `dedupe_key`.
6. **Cost per run is just a query.** Every `model_calls` row is tied to a `run_id`.

## Where you are vs what it's about

| Field | Meaning |
|---|---|
| `captured_*` | Where the person was: QR marker, then room picker, then a tap on the plan |
| `subject_*` | What the decision is about: an element named in speech, then a room named in speech, then the capture location (only if nothing was named), otherwise the unplaced tray |

Pins are shown at `subject_*`. `LOCATION_MISMATCH` fires only when the speech points at the current spot (*"this panel
here"*) and the named element or room is somewhere else.

## Search, in order

FTS5 splits `DB-2`, `2.3.C` and `26 24 13` into loose tokens, so exact codes go through a `codes` table (`code_norm` =
uppercase with every non-alphanumeric character removed). Questions get the same cleanup.

1. **Labels** ([labels.py](../backend/src/amber_site/rag/labels.py)): one extractor reads every chunk at load time and
   every question. It finds tags, model numbers, aliases, equipment types, attributes, values in base units, clause
   numbers, POs, deliveries, tasks and rooms.
2. **SQL records** for the codes in the question, plus the active rules that apply to the tags and types asked about.
3. **Prose ranking** over clause and transcript chunks: label evidence `ls/(ls+4)` plus `0.5 ×` the reciprocal-rank
   fusion of BM25 and FAISS cosine. Exact clause numbers come first, other equipment types and tags are pushed down,
   weak matches are dropped, and an empty result is reported as **not found**.

Embeddings are stored per chunk in SQLite with the model name and a text hash, so only new text is embedded. The
FAISS `IndexFlatIP` is rebuilt in memory, and nothing is unpickled. Without embeddings, labels and BM25 still answer
and the response says so.

## Specs, speech and photos

- **Specs:** [spec_parser.py](../backend/src/amber_site/rag/spec_parser.py) turns each numbered CSI unit
  (`SECTION 26 24 13` → `PART 2` → `2.3` → `C.`) into one clause with its file and line range. `spec_rules.json` holds
  one rule set per clause, with the clause text's hash. A rule that fails the check becomes `rejected`
  (`SPEC_RULE_UNCLEAR`), a changed clause makes its rules `stale` (`SPEC_RULE_STALE`), and neither is ever used.
- **Audio:** ffmpeg (bundled through `imageio-ffmpeg`) converts to 16 kHz mono, then `whisper-1` `verbose_json` gives
  segment timestamps. Scripted meetings are built from per-role TTS clips, so the speaker labels are known.
- **Photos:** metadata is stripped at intake (see above), then (1) a verbatim reading of every visible piece of text, then (2) extraction that must quote it. Critical
  fields (model number, ratings, quantities) must also agree with a second, independent reading. If they don't, the
  result is `needs_human` with "retake photo".

## Phones on site

A cloudflared quick tunnel (`cloudflared tunnel --url localhost:8000`) gives HTTPS (which the camera and mic need) and
gets past campus Wi-Fi blocking devices from each other. The fallback is the phone's hotspot. See
[mobile/README.md](../mobile/README.md).
