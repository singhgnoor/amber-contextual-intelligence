# Site Memory for Amber

**Kaya AI Grand Challenge, Track 02 (Contextual Intelligence).**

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

Without a key, `AMBER_LLM_MODE=replay` serves recorded model responses for the seeded demo (record them once
with `AMBER_RECORD=1`). New inputs then return `needs_human` instead of a guess.

Tests run offline with a scripted model: `uv run pytest -q` (45 tests).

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
| `list_pending_actions()` | Drafted actions waiting for a person |
| `log_site_observation(text \| media_url \| file_path, location)` | Runs a capture through the pipeline |

Every tool returns the same envelope: `result`, `confidence`, `confidence_breakdown`, `needs_human`,
`needs_human_reason`, `sources[]`, `run_id`, `cost_usd`, `latency_ms`, `models[]`.
**There is no approve tool, on purpose:** agents draft actions, people approve them.

### Phone demo

Run `cloudflared tunnel --url localhost:8000` and open the HTTPS URL on the phone (`/upload`, or the
dashboard's Capture tab). The tunnel gets past campus Wi-Fi blocking devices from each other, and HTTPS
lets the browser use the camera and mic. Set `AMBER_MCP_ALLOWED_HOSTS` to the tunnel hostname so a remote
Amber can call `/mcp`. Fallback: put the laptop on the phone's hotspot.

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
| Decision extraction (2 passes) | `gpt-4.1-mini`, strict JSON schema |
| Photo reading (2 independent readings) + field extraction | `gpt-4.1-mini` (vision) |
| "Why" answer (may only cite numbered sources; checked) | `gpt-4.1-mini` |

Every call is logged to `model_calls` (tokens, audio seconds, cost, latency, run). `uv run amber-site report` and
the dashboard's Cost tab show cost and latency **per run** and per input kind. Prices are in
[pricing.yaml](backend/src/amber_site/pricing.yaml); **check them before quoting numbers.**

> Measured cost and latency per run: *to be filled in from the first live eval run.*

## Accuracy

`uv run python eval/run_eval.py` runs 25 labelled cases ([backend/eval/cases.yaml](backend/eval/cases.yaml)):
moves, spec conflicts, a reversal, wrong-item and short-delivery photos, vague and ambiguous instructions,
non-decisions, spoken numbers, mm vs m, Hinglish, a multi-decision meeting. It reports decision
recall/precision, field and link accuracy, flag recall, false alarms, handoff accuracy, **confidently-wrong
count**, **invented values** (independently re-checked) and calibration by confidence bucket.

> Results: *to be filled in from the first live eval run (eval/results/).*

## Data

All sample data is synthetic and made by us: see [backend/projects/alpha-l3/PROVENANCE.md](backend/projects/alpha-l3/PROVENANCE.md).
Voices are synthetic (text-to-speech, one voice per role); photos are rendered samples marked as such.

## Repo map

```
backend/src/amber_site/   pipeline.py (LangGraph), grounding.py, resolve.py, checks.py, confidence.py,
                          llm.py (OpenAI + cost log + replay), services.py, api.py, mcp_server.py, cli.py
backend/projects/alpha-l3 sample project (drawings, spec, orders, schedule, scripts, photos)
backend/eval/             labelled cases + scorer
backend/tools/            make_audio.py (TTS), make_sample_photos.py, mcp_smoke.py
web/                      dashboard (React + Leaflet CRS.Simple); dist/ is served by FastAPI
docs/                     architecture.md, data-model.md
```

`RAG-assistant/` is an earlier, separate project kept for reference. Nothing in `backend/` imports it.
