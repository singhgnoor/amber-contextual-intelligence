# Architecture (locked Nov 29, 2026)

> **Product in one line:** every site decision is pinned to the spot it is about and linked to the
> drawing, spec and order it changes, so the next person standing there can ask *"why is this here?"*
> and get an answer with sources.

This document records the decisions we agreed on. The data model is in [data-model.md](data-model.md).

## Decisions

| Topic | Decision |
|---|---|
| Map model | **Current state only.** One map of the site as it is now, built from drawings plus every captured decision and observation. (An Ideal-vs-Current map is a separate discussion and isn't part of this build.) |
| Storage | **SQLite**, one file (`var/app.db`), WAL mode, `busy_timeout=5000`, short write transactions. LangGraph checkpoints go in their own file (`var/checkpoints.db`). |
| Approvals | **No paused graph.** The pipeline ends by saving a *draft* `Action`. Approving or rejecting is a plain endpoint, and calling it twice is safe (`idem_key` + status check). Agents can draft actions but can't approve them. |
| Model provider | **OpenAI** (one API key). Model names live in config, and every call is logged with tokens, cost and latency. |
| Ownership | Shared. No split by component. |
| Code location | `backend/` (Python package `amber_site`). `RAG-assistant/` and the `Maps` branch are untouched. |

## System shape

```
Android capture app ─┐                         ┌─► Web dashboard (map, why?, flags, approvals)
Web upload form ─────┼─► POST /captures ─┐     │
MCP log_site_obs ────┘                    ▼     │
                    ┌──────────── LangGraph pipeline ─────────────┐
                    │ intake ─► transcribe | read_photo | text      │
                    │   ─► extract (2 passes) ─► ground ─► resolve  │
                    │   ─► check (pure Python) ─► score ─► persist  │
                    └───────────────────────────────────────────────┘
                                          │
                                 SQLite (app.db)  ◄── services ──► FastAPI /api/*  and  MCP (/mcp, stdio)
```

FastAPI and MCP are thin layers over the **same `services` module**. The MCP streamable-HTTP app
runs inside the FastAPI process, so only one long-running process writes to the database. The stdio
MCP server (for Claude Desktop) is the only second process, and its tools are read-mostly.

## Core rules

1. **The LLM extracts, code decides.** Models turn speech and photos into candidate fields. Python
   compares values, matches records and decides verdicts.
2. **Never state a field we can't trace to evidence.** Every extracted field must quote a transcript
   segment or a verbatim photo reading. Code verifies the quote (fuzzy, after cleanup) and parses the
   value back out of it. A field that fails either check is cleared and flagged.
3. **Flag, don't guess.** No element match means `UNLINKED`. No location means `UNPLACED`. An
   unreadable value means a `retake_photo` action. A missing requirement gives the verdict `needs_info`,
   never `compliant`.
4. **Every derived row carries `citations[]`, `confidence`, `confidence_breakdown` and `needs_human`.**
   `needs_human_reason` separates *"not sure"* (`low_confidence`, `ambiguous`, `illegible`) from
   *"sure, but this needs sign-off"* (`approval_required`).
5. **Repeating any request is safe.** Captures carry `client_capture_id`, actions carry `idem_key`, and
   flags carry `dedupe_key`.
6. **Cost per run is just a query.** `model_calls` rows are tied to a `run_id`.

## Location: where you are vs what it's about

- `captured_*`: where the person was (QR marker, then room picker, then a tap on the plan).
- `subject_*`: what the decision is about. Order: element tag in speech, then room name in speech,
  then the capture location (only if nothing was named), else the unplaced tray.
- Pins are shown at `subject_*`. `LOCATION_MISMATCH` is raised only when the speech points at the
  current spot ("this panel here") and the named element or room is somewhere else.

## Exact-code lookup

FTS5 splits `DB-2`, `2.3.C` and `26 24 13` into loose tokens, so exact codes go through a `codes` table
(`code_norm` = uppercase with every non-alphanumeric character removed). Queries get the same cleanup.
FTS5 is used only for prose, and user terms are always wrapped as quoted phrases. Semantic search uses
embeddings stored in SQLite, compared with NumPy cosine similarity. No sqlite-vec.

## Speech and photos

- **Audio:** converted to 16 kHz mono with ffmpeg (bundled by `imageio-ffmpeg`, so no system install),
  then sent to `whisper-1` with `verbose_json` to get segment timestamps. Meeting recordings are built
  from separate per-role TTS clips, so speaker labels are known without diarization.
- **Photos:** two separate steps. (1) A verbatim reading that writes down every visible piece of text,
  with no interpretation. (2) Extraction, which must quote that reading. Critical fields (model number,
  ratings, quantities) need a second independent reading to agree, or the result is `needs_human` with
  "retake photo".

## Network for the phone demo

A cloudflared quick tunnel (`cloudflared tunnel --url localhost:8000`) is the default. It gives HTTPS,
gets past campus Wi-Fi blocking devices from each other, and avoids Android's block on plain HTTP. The
fallback is the phone's hotspot. Test this on Day 1.
