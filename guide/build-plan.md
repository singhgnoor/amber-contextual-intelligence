# Kaya AI Grand Challenge — Build Plan & Context
 
_Last updated: Nov 29, 2026 · Track 02: Contextual Intelligence · Students division_
_Source for rules: https://kaya-ai-grand-challenge.devpost.com/ (read Nov 28, 2026)_
 
> Status: **Planning. No code yet.** Open decisions are in section 10. Settle them as a team before building.
 
---
 
## 1. Hackathon facts (from Devpost)
 
- **Name:** The Dawn of Superintelligence, Kaya AI Grand Challenge (Edition 2), organised by Kaya AI.
- **Window:** Nov 30 – Dec 6, 2026. **Round 1 deadline: Sunday, Dec 6, 2026.**
  - TODO: check the deadline time zone and whether there are rules about work done before Nov 30.
- **Round 2:** The top 10 teams refine their agents to work more like Amber and demo live at a finale in Mumbai. Dates not listed.
- **Prizes:** $1,500 to the winner of each division (Students / Professionals), plus The Chainsmokers live in Mumbai on Dec 18, 2026.
- **Team:** 2–4 members. Students and professionals are ranked separately.
- **Data:** None provided. Use public sources or our own sample data, and cite and explain the sources. No confidential client data.
- **Hardware/credits:** None provided. Mentor office hours run during Round 1 (times not listed).
- **Context:** Kaya AI is a construction supply-chain / procurement platform. Its agent **Amber** knows purchase orders, deliveries, schedules and submittals. Customers build data centers, hospitals and other mission-critical projects.
### Track 02: Contextual Intelligence
- Amber knows the project's records but **can't see the job site**.
- **No fixed problem statement.** Study how a site runs, find moments where people decide without context, and pick a problem. The best entries may be ideas Kaya hasn't thought of.
- Example pains given: a chiller installed on the wrong floor; a delivery signed for at the gate and later found short; a warehouse lead who can't find stored material.
- Suggested directions: *right thing, right place*; *what was decided* (verbal decisions that never reach the system); *location & surroundings*; *next action*.
- A phone camera is enough. Glasses and other devices are optional. Sample project data or public datasets are allowed.
- **Track 02 rules:**
  - Don't track or record real people. Use synthetic voices, device IDs and driver IDs.
  - Show the source of every answer (order line, drawing, record, moment in a recording).
  - If something can't be matched, **flag it, don't guess**.
### Requirements for every entry
- Structured output (JSON).
- **Callable by another agent as an MCP server.**
- Sources for every answer.
- Confidence score + handoff to a human when unsure.
- No made-up content (invented vendors, products, model numbers or sources are heavily penalised).
- Easy setup + README.
- Named AI models, with rough cost and speed per run.
### Submission (Round 1)
- Track + problem chosen + division.
- Repo link with a README (setup + how to run).
- **Demo video ≤ 5 min** solving a realistic example end to end.
- **Pitch deck, 8–10 slides.**
- Names and affiliations of all members.
### Judging (no weights given)
1. **Accuracy:** right answers on realistic examples.
2. **Customer value:** would a procurement manager or superintendent use it tomorrow?
3. **Trustworthiness:** cited sources, sensible confidence, nothing invented.
4. **Build quality:** easy to run, cost and speed per run, code quality.
---
 
## 2. Our direction (decided so far)
 
- **Track 02 (Contextual Intelligence).**
- **2D site map** (not 3D) with decisions and their reasons **pinned to locations**. Core question: *"Why is this here?"*
- Insights come from Gurnoor's own house construction: verbal on-site changes never reached the drawings, which caused clashes for the next trade.
**One-liner:** Every site decision is pinned to the spot where it was made, and linked to the drawing and the order it changes. So the next person who stands there knows *why*.
 
**What makes us different:** pinning photos to a plan already exists (OpenSpace, Procore photos and similar), so don't pitch that. Our edge:
1. We capture the **decision and the reason**, not just the image.
2. We **link it to Amber's records** (order lines, drawing elements, schedule).
3. We're **MCP-first**, so Amber can ask "what changed at this spot?"
---
 
## 3. The core loop
 
```
CAPTURE → UNDERSTAND → LINK → PIN → ASK / ACT
```
 
1. **Capture** (phone web app): tap your spot on the plan, record a voice note and/or take a photo. Meeting or call recordings can also be uploaded (several decisions in one file).
2. **Understand:** transcribe the audio and extract a structured decision: what / from → to / reason / who decided (a role, never a name) / element affected. Photos: read nameplates, labels and delivery notes.
3. **Link:** match to drawing elements, order lines and schedule tasks. No match = **unlinked flag**. Never guess.
4. **Pin:** show it on the 2D plan, colour-coded: confirmed / conflicts with drawing / needs review / unlinked.
5. **Ask & act:** "Why is this here?" returns an answer with sources and a confidence score. Draft next actions (drawing revision, order change) for a person to approve.
**Location from language:** "the panel in room 104" pins itself because we know where room 104 / DB-2 is on the plan. Anything we can't place goes into an "unplaced" tray for a person to drag onto the map.
 
---
 
## 4. Scenarios (= spec + demo + test set)
 
1. **Verbal move:** a board is moved on a site walk. Weeks later, "why is this here?" is answered with the voice-note timestamp.
2. **Right thing, right place:** the nameplate photo doesn't match the model in the drawing schedule at that spot. Flagged, with the photo and schedule row cited.
3. **Short delivery:** a photo of the delivery note is checked against order lines. Two items short.
4. **Too vague:** "shift that thing a bit" leads to asking for clarification, not a guess.
5. **Conflict:** a meeting said X, a later site walk said Y, at the same spot. Both are shown, and a person decides.
6. **Next action:** a decision changes a quantity, so we draft an order change for approval.
---
 
## 5. Architecture
 
- **Frontend:** React (Vite or Next.js), phone-friendly web app (PWA). Plan viewer is **Leaflet `CRS.Simple`** with the plan image as the base layer (zoom, pan, pins, room outlines). Capture uses the browser's camera and mic.
- **Backend:** Python + **FastAPI**, **SQLite**, files on disk, a small vector index (sqlite-vec or Chroma) for searching transcripts and records.
- **AI pipeline (LangGraph):** `transcribe → extract decision → resolve location → link records → validate → score confidence → pin`.
  - Speech-to-text: Whisper (API or faster-whisper).
  - Extraction and Q&A: an LLM with forced JSON-schema output.
  - Photos: a vision-capable model (nameplates, delivery notes).
  - Providers depend on available credits. **Log tokens, cost and latency on every call from day 1.**
- **MCP server (required)**, Python MCP SDK / FastMCP. Tools:
  - `log_site_observation(audio?, photo?, location)`
  - `ask_why(location | element_id)`
  - `check_spot(location)` → mismatches
  - `list_open_flags(zone?)`
  - All return JSON with `sources[]`, `confidence`, `needs_human`. Demo Claude Desktop or an "Amber" client calling them.
- **Location (no tracking of people):** tap on the plan for the main version. Stretch: QR stickers per room. Visual localization is deferred to Round 2 (too risky for 7 days).
### Data model
- `Plan` (sheet, floor, image, scale), `Zone` (room outline)
- `Element` (drawing item, e.g. DB-2, its position, spec reference)
- `OrderLine`, `Delivery`, `ScheduleTask`
- `Evidence` (audio with timestamped segments, photo, transcript)
- `Decision` (what / from / to / reason / role / time / location / linked IDs / status)
- `Flag` (type, severity, suggested action)
- `Pin` (location → decision / flag / evidence)
- **Every derived row carries `sources` + `confidence`.**
### Confidence (not just the LLM's own number)
Combine: how well IDs and model numbers match (exact vs fuzzy, after cleaning up OCR mix-ups like 0/O and 8/B) + how similar retrieved records are + whether all fields were filled + whether two extraction passes agree. Below the threshold, set `needs_human = true`. Unreadable nameplate → "retake photo". Never fill in a value.
 
---
 
## 6. Sample project (needs an owner)
 
- **Building:** suggested one floor of a small clinic or a data hall / electrical room (close to Kaya's customers). The house build is where the story and insights come from. _(Decision pending.)_
- **Plan:** our own drawing (draw.io/Figma) or a properly licensed public one, plus an equipment schedule.
- **Records:** 40–60 order lines, delivery records and a schedule as CSV, with deliberate mismatches for the scenarios.
- **Audio:** scripted site walks and meetings, generated with TTS (synthetic voices are required).
- **Photos:** real nameplates, panels, AC units and pipe runs (campus / house), **no people in frame**. Handwritten-style delivery notes.
- **Test set:** 25–30 labelled captures with expected decisions, links and flags. Report the numbers in the README and deck (link accuracy, 0 invented values, % of unmatched cases flagged).
---
 
## 7. Roles (3–4 people)
 
- **A, Map & capture UI:** React, Leaflet, capture, approval screens.
- **B, AI pipeline (likely Gurnoor):** extraction, linking, Q&A, confidence, LangGraph.
- **C, Backend & MCP:** schema, FastAPI, MCP server, one-command setup, cost/speed logging.
- **D, Data & story:** sample project, scripts, TTS, photos, test set, video, deck.
- With 3 people, split C between A and B. Never drop D.
---
 
## 8. Schedule
 
| When | Goal |
|---|---|
| Nov 28–29 | Lock problem, scenarios, data model, roles. Start sample data. API keys. Check deadline time zone and rules. |
| Day 1, Nov 30 | Repo, FastAPI, SQLite schema, plan with pins from sample data. Plan, schedule and orders done. |
| Day 2, Dec 1 | Capture pipeline end to end (audio + location → decision → pin). TTS audio. |
| Day 3, Dec 2 | Linking, flags, photo checks (nameplate vs schedule, delivery note vs order lines). |
| Day 4, Dec 3 | "Why is this here?" Q&A with sources, confidence, MCP server. |
| Day 5, Dec 4 | Next-action drafts + approval, test numbers, UI polish. **Stop adding features at end of day.** |
| Day 6, Dec 5 | Bug fixes, README, cost/speed figures, video, deck. |
| Day 7, Dec 6 | Buffer. **Submit hours early.** |
 
---
 
## 9. Video & deck
 
**Video (≤5 min):**
- Hook: the clash, from the house build (30s).
- Capture a decision on a site walk (60s).
- Weeks later at the same spot: "why is this here?" with sources (60s).
- Nameplate mismatch and short delivery, both flagged (60s).
- Amber calling our MCP tool (30s).
- Test numbers, cost and speed (30s).
**Deck (9 slides):** Problem → Insight (decisions are tied to places) → Product → How it works → Trust → Accuracy numbers → Amber integration → Cost & speed → Round 2 roadmap.
 
### Risks
- Scope creep (live voice, visual localization, too many record types). Say no until Day 5 is done.
- Sample data takes longer than expected. Start early.
- Bad OCR or audio: clean up the text, show the raw reading, and flag it.
- Live demo failing: the video is the real submission. Host a demo link if possible.
- Round 2 wants it closer to Amber. Building MCP-first covers that.
---
 
## 10. Open decisions
 
1. Demo building: clinic / data hall (suggested) or the house?
2. Team size, members, and who's strongest at frontend?
3. Which model providers do we have credits for?
4. Location: tap only, or tap + QR stickers?
5. Product name: candidates *WhyMap*, *SiteLore*, *Pinpoint*.
**Next step after these:** write the 6 scenarios and the data schema in detail.
 