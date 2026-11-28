# Kaya Hack — Repo State, Refined Direction & Execution Plan

_Last updated: Nov 29, 2026 · Companion to `claude/kaya-build-plan.md` (rules, judging and original plan live there)_
_Deadline: **Dec 6, 2026, 11 PM** (from the repo's guide/)_

> Status: **Plan proposed, waiting for Gurnoor's approval before any code changes.**

---

## 1. Repo state (as of Nov 29)

- 3 commits, all on Nov 28.
- `guide/`: research brief, hackathon info, target.
- `RAG-assistant/`: imported from an Oct 2026 project, frozen at v1.0.0.
  - Fully local stack: Ollama Llama 3.1 8B, nomic-embed-text, FAISS, LettuceDetect, Streamlit.
  - Ingest: PDF/MD/text/code, 800-char chunks, file and line provenance.
  - Retrieve: top 4 chunks above a 0.72 similarity cutoff.
  - Generate: a `[S1]` citation on every sentence, "not found" instead of guessing.
  - Grounding: LettuceDetect + a similarity check on every sentence; unsupported sentences flagged or removed, one stricter retry.
  - Extras: a keyword-search baseline assistant; a blind eval harness (3 non-Llama judges, bootstrap confidence intervals); about 25 test files.
  - Measured: retrieval 35 ms, first token 0.6 s, end-to-end median about 4 s (misses the <2 s target). Hallucination eval is only a 2-question smoke test, so it means nothing yet. The "40% fewer hallucinations than keyword" claim is unmeasured.
  - Sample docs are the uv docs, not construction documents.
- The commit message says "Import Kaya and RAG assistant", but there is no Kaya folder.
- **Not started:** construction data, Site Memory, Delivery Check, decision map, Amber/MCP integration.

## 2. Refined direction (from guide/)

**"Amber's eyes and memory on site"**: a 2D site decision map fed by two pipelines:
- **Site Memory:** chat or voice → structured decisions.
- **Delivery Check:** photo → verdict with citations.

**Demo story:** a foreman agrees to swap a 50 kA panel for a 35 kA one. The system flags the conflict with spec §2.3.C and drafts an approval request.

**Extended demo (proposed):**
1. **Act 1:** the swap is agreed in chat. Conflict with §2.3.C is detected, the map pin turns red, and an approval request is drafted.
2. **Act 2:** a 35 kA panel is delivered and its nameplate photographed. Delivery Check finds it doesn't match the PO line or the spec, and links it to the unapproved decision: "Hold, do not install".
3. **Act 3:** a superintendent taps MDP-2 on the map and asks "why is this flagged?", getting the full trail with sources. Amber calls `check_spot` via MCP.

## 3. Model decision: switch to the OpenAI API

Reasons: the local 8B model misses the latency target and is weaker at structured extraction and vision. Judges would also have to download Ollama models, which makes setup harder.

- Generation and extraction: OpenAI chat with **Structured Outputs (strict JSON schema)**.
- Embeddings: an OpenAI embedding model. Re-index; FAISS stays.
- Vision (delivery photos) and transcription (voice notes): same API, one key.
- One `llm.py` provider module. **Log tokens, latency and cost on every call** (the submission requires cost and speed per run).
- Use a small, fast model for extraction and a stronger model only for the final verdict. Confirm model names and prices on OpenAI's pricing page when setting up.
- Sample data is synthetic, so sending it to the API is fine.

## 4. Reuse plan for RAG-assistant

| Part | Plan |
|---|---|
| Ingestion with provenance | **Keep, change chunking:** split specs by clause (e.g. `26 24 16 §2.3.C`), not 800 chars. Citations name the clause. |
| FAISS retrieval | **Keep** + metadata filter by doc type (spec / PO / submittal / delivery) + **hybrid keyword search** (reuse the keyword baseline) for exact codes like `MDP-2` and `26 24 16`. |
| Cited answers + "not found" | **Keep.** |
| LettuceDetect grounding | **Replace as the main check with quote verification:** the model returns the exact clause text and code checks it appears word for word in the cited chunk. LettuceDetect becomes optional and off by default (its torch dependency makes setup heavy). |
| Streamlit UI | **Dropped.** Replaced by the web dashboard + Android capture app (section 6a). |
| Eval harness | **Keep**, pointed at construction test cases. This is where the accuracy numbers come from. |
| How we reuse | Don't edit the frozen `RAG-assistant/` in place. Copy the needed modules into `core/`. Credit and disclose the earlier code in the README; check the rules on prior work. |

## 5. Core design rule: the LLM extracts, code decides

- The LLM turns chat into a **Decision**: `{element: "MDP-2", attribute: "short_circuit_rating", from: 50 kA, to: 35 kA, reason, decided_by_role, approved: false}`.
- The LLM turns a spec clause into a **Requirement**: `{applies_to, attribute, operator: ">=", value: 50, unit: "kA", source: "26 24 16 §2.3.C", quote}`.
- **Python compares** 35 < 50 → `conflict`. The LLM never judges numbers.
- Confidence comes from: how well the element matched, whether the quote verified, whether the units parsed, retrieval score, and agreement across passes. Below the threshold → `needs_human`.

## 6. System shape

```
Android capture app ─┐
Web upload fallback ─┴─► FastAPI ─┬─► Site Memory ──► Decision ───────┐
                                  └─► Delivery Check ─► Observed item ┴─► Compliance check ─► Verdict + citations ─► Map pin ─► Approval draft (human approves)
                                                                              ▲
                                        Spec / PO / submittal / delivery index (hybrid RAG)
                                  Everything exposed as MCP tools for Amber
```

## 6a. Frontend decision: two clients, one backend (decided Nov 29)

The system has two clients, both talking to the same FastAPI backend. Neither one runs any AI logic itself.

- **Android capture app** (field side, reusing the Orbit app's setup): exactly three screens.
  1. Photo capture.
  2. Voice recording, saved in one fixed audio format we choose.
  3. A room picker or QR scan for location.
  - Each capture is sent to the backend as one multipart upload: media + location + device ID.
- **Web dashboard** (Vite + React + react-leaflet, served by FastAPI): the 2D decision map, "why is this here?" with sources, flags and approvals. This is the superintendent / project-engineer side.

Why native capture: the mic and camera work without HTTPS or a tunnel, the audio format is consistent, and the phone part of the demo looks polished.

Setup safety for judges: the APK is published in the repo's GitHub releases, and the dashboard keeps a **basic web upload form**, so the whole pipeline can be run and judged without an Android phone.

Scope guard: about 1 day of work, owned by whoever isn't on the AI pipeline. No offline mode, no on-device AI, no extra screens.

## 7. Proposed repo layout

```
core/            llm.py, ingest.py, retrieve.py, verify.py, schemas.py, costlog.py
pipelines/       site_memory.py, delivery_check.py, compliance.py
api/             FastAPI app (also serves web/ build + upload fallback form)
mcp_server/      FastMCP tools: log_site_message, check_delivery, check_spot, ask_why, list_open_flags
web/             map dashboard (Vite + React + react-leaflet)
mobile/          Android capture app (3 screens; APK in GitHub releases)
data/sample_project/  specs/, pos.csv, submittals.csv, deliveries.csv, plan.png, elements.json, chats/, audio/, photos/
eval/            cases.jsonl, run_eval.py
RAG-assistant/   frozen reference
```

## 8. Sample data to author (we write it, no copied spec text)

- Spec sections in CSI style: **26 24 16 Panelboards** (including §2.3.C, minimum short-circuit rating 50 kA). Distractor sections such as 26 05 19 conductors and 23 64 chillers so retrieval is a real test.
- `pos.csv` (40–60 lines; MDP-2 ordered at 50 kA), `submittals.csv` (approved MDP-2 submittal at 50 kA), `deliveries.csv`.
- `plan.png` + `elements.json` (element ID → room → plan x,y).
- Chat logs and TTS voice notes (synthetic voices); nameplate and delivery-note photos (no people).
- `eval/cases.jsonl`: 25–30 cases (conflicts, compliant changes, vague messages to flag, unmatched items, delivery shortfalls).

## 9. Execution schedule

| Day | Deliverable | Done when |
|---|---|---|
| Sun Nov 29 | Approve plan, make decisions, start data authoring | Spec 26 24 16 + PO/submittal CSVs drafted |
| Mon Nov 30 | `core/`: OpenAI provider, clause chunking, hybrid retrieval, quote verification, cost log | "What rating is required for MDP-2?" → answer citing §2.3.C, quote verified |
| Tue Dec 1 | Site Memory + compliance | Panel-swap chat → Decision JSON → `conflict` verdict + approval draft |
| Wed Dec 2 | Delivery Check | Nameplate photo → fields → PO/submittal/spec match → verdict, linked to the decision |
| Thu Dec 3 | FastAPI + MCP server + map UI | Pins, decision cards, approval draft; Claude Desktop calls `check_spot` |
| Dec 1–3 (parallel, non-pipeline owner) | Android capture app | Photo + voice + room/QR upload reaches FastAPI; APK builds |
| Fri Dec 4 | Eval run + polish. **Feature freeze** | Accuracy numbers + cost/latency per run in the README |
| Sat Dec 5 | README with one-command setup, demo video, deck, APK release | Fresh clone runs; video ≤5 min; 8–10 slides |
| Sun Dec 6 | Buffer, submit by evening (deadline 11 PM) | Submitted |

## 10. Open decisions

1. ~~UI choice~~ **Decided:** web dashboard (Vite + React + react-leaflet) + Android capture app, with a web upload fallback (section 6a).
2. Team: who owns data authoring, frontend, the Android app and pipelines?
3. OpenAI key and budget; confirm model choices and prices.
4. Check the rules on pre-existing code (RAG-assistant) and how to disclose it.