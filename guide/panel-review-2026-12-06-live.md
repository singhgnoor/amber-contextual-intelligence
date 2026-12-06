# Judge panel review, live re-run (Dec 6, 2026, evening)

_Mock judging of Site Memory for Amber, Track 02 Contextual Intelligence. This replaces the morning's replay-only
re-run (§00 of [panel-review-2026-12-02.md](panel-review-2026-12-02.md)). The earlier file keeps the history and the
full write-up of each item (B1–B12, G1–G8, N1–N11)._

_**Code under test:** `main` at **`2451044`** (PR #9 merged), in a fresh worktree. **Mode:** `AMBER_LLM_MODE=openai`,
live on Gurnoor's key, with his permission and a $0.30–0.40 budget. `AMBER_RECORD` was off, so nothing was recorded or
committed to `main`. **Spend: about $0.37** (server cost log $0.104, site $0.057, capture $0.184; rag, rules and
grounding don't log a cost, about $0.02 by the Dec 4 figure). Run 18:10–19:10 IST by Claude. Raw outputs:
[panel-rerun-2026-12-06/live/](panel-rerun-2026-12-06/live/)._

> Scores are **our estimate** of how a panel would score us, not a measurement. Every result below was produced in
> this run, unless it says otherwise.

---

## 1. Verdict

**With the key, the PR #9 code passes every check the panel has, with no gaps.** The headline feature an offline judge
couldn't see this morning (*installed against a move decision*, S06–S08) passes live, and so does the GEN-1 photo (S11).
The capture eval reached **30/30** (Dec 4: 28/30). There are 0 confidently wrong answers and 0 invented values in any
suite. Every trust fix (B1–B3, B6, B10–B12) behaves the same live as in replay.

Two things are still open on this code, and both fail safe:
- **N9:** "Where is X?" as an RFI. Confirmed live: even with a model, it goes to a person.
- **N12 (new):** a typed note that says a unit was set in place records nothing. A person is asked.

**And `main` has since moved on to `e8f9a52`** (freeze run, PR #10, docs). An offline check there ($0) passes
everything that needed a key this morning (§5).

| | Weighted score (est.) |
|---|---|
| Dec 2 review | ≈ 7.1 |
| Dec 6 morning, replay only, `2451044` | ≈ 8.3 |
| **Dec 6 evening, live, `2451044`** | **≈ 8.5** |
| Current `main` `e8f9a52` (offline check + this live run) | **≈ 8.8** |

---

## 2. What ran (all live unless marked)

| Check | Result | vs this morning (replay) |
|---|---|---|
| `seed --reset --captures` | **9/9 processed**, 22 live model calls, none cached, $0.070 | same |
| Judge probe, ~45 MCP + REST calls ([probe-live.txt](panel-rerun-2026-12-06/live/probe-live.txt)) | Pass. Every outcome matches replay | same; B3 stricter (below) |
| `tools/mcp_smoke.py`, 22 tools ([smoke-live.txt](panel-rerun-2026-12-06/live/smoke-live.txt)) | Exit 0. Riser-door RFI: *"the records found don't answer it"* → `SITE_MANAGER` | replay said *"unavailable"* |
| **Site suite, 22 cases** ([md](panel-rerun-2026-12-06/live/20261206-182640-site.md)) | **22/22 ran, 22/22 correct.** S05–S09 and S11 pass. 0 confidently wrong, 0 false flags, $0.057, median 5.7 s | **was 16/16 with 6 needing a key** |
| **Capture eval, 30 cases** ([md](panel-rerun-2026-12-06/live/20261206-184026.md)) | **30/30.** Decision recall, precision, field accuracy, flag recall and handoff all 1.00; 0 false alarms, 0 confidently wrong, 0 invented; calibration 1.0 in every band; $0.0061 per case; median 10.5 s, p90 14.7 s | Dec 4 live: 28/30 |
| Search, `--suite rag` ([md](panel-rerun-2026-12-06/live/20261206-183736-rag.md)) | **58/60**; dev 35/35, **held-out 23/25**, hit@1 0.95. `lookup_spec` never confident when not in the spec: **11/11**. Full beats every single channel (McNemar p ≤ 0.039) | Dec 4: 45/50 (smaller set) |
| Rule extraction | **6/7, 0 invented** (misses the 480 V half of §2.3.C), 7/7 no-rule clauses clean | same as REPORT §11 |
| Grounding | **35/35**, code check and LettuceDetect both | same |
| Parallel reads, 3 × 201 | **603 × 200**, 0 × 500, 0 × 404 | same |
| Approvals | Agent approve → **403**; person approving the reversed ACT-0003 → **409**; flags unchanged | same |
| New note, live ([extra-live.txt](panel-rerun-2026-12-06/live/extra-live.txt)) | Read by the model (`processed`), nothing extracted: `no_decision_found`, confidence 0, `needs_human` (N12) | replay: `not_read` |
| Backend / map tests | 356 passed + 1 skipped / 76 passed (this morning, same commit; tests don't call a model) | — |

**Not run, and why:** voice (live on Dec 4, unchanged code path); the Android app and the dashboard in a browser
(checked on Dec 4 and in PR #9); Claude Desktop (needs a person).

---

## 3. Status of every item, on `2451044`, live

✅ verified live today · ⚠️ partly · ❌ open · 👤 needs a person · ➖ by design / Round 2

| Item | Status | Live evidence |
|---|---|---|
| **B1** parallel reads | ✅ | 603/603 × 200 |
| **B2** approval gate | ✅ | 403 / 409, flags unchanged |
| **B3** `lookup_spec` on gaps | ✅ | Warranty, refrigerant, spare breakers, ATS-1 all **0.3 `not_found`** live (warranty was 0.5 in replay); concrete 0.0. Answerable ones 0.95. Search eval: never confident on not-in-spec, 11/11 |
| **B4** public + licence | ✅ | Unchanged |
| **B5** headline story | ✅ live | S06–S08 pass live. Offline only after recording, which `main` now has (§5) |
| **B6** raw errors on site | ✅ | No raw error anywhere live; a new note is read, and an empty result goes to a person |
| **B7** numbers from older code | ✅ on `main` | Live numbers now exist for `2451044` (this file). `main`'s README quotes its own freeze run (§5) |
| **B8** plate reading | ❌ on `2451044` · ✅ on `main` | `main` ignores `license_plate` (`camera_worker.py:25`, PR #10) |
| **B9** CDNs | ✅ (code) | Nit: `app.js:927` error text still mentions CDNs |
| **B10** capture dates | ✅ | New note stamped **2027-02-03** (project calendar); brief: *"today on it is 2027-02-03"* |
| **B11** API edges | ✅ | `PO-1080` as item → PO; `flux capacitor` → `needs_info`; `marker` and `marker_id` both 200 |
| **B12** one flag list | ✅ | 18 open after seed (20 after the probe's RFIs) |
| **G1** late deliveries | ✅ | 4 `LATE_DELIVERY` flags; RFIs *"Is the SB-2 delivery late?"* and *"When does SB-2 arrive?"* answered by code, 0.9 |
| **G2** where goods are | ⚠️ | `check_inventory` gives the location; RFI form doesn't (N9) |
| **G3** generator | ✅ | GEN-1 received (1.0); S11 passes live |
| **G4** brief's words | ➖ deck | — |
| **G5** real photos | ❌ 👤 | Not done. Say so plainly |
| **G6** voice eval | ❌ 👤 | Voice works live (Dec 4); not measured. Round 2 |
| **G7, G8** | ➖ Round 2 | — |
| **N1–N3, N5–N7** | ✅ | R03 *"Why was DB-3C moved?"* answered by code live; envelopes carry the real live cost |
| **N4** voice `VAGUE_DECISION` | ➖ | Waits on G6 |
| **N8** port clash | ✅ (code) | Not re-tested |
| **N9** "where is X?" RFI | ❌ **confirmed live** | *"Where is GEN-1?"*, *"Where is the generator stored?"*, *"Where are the PDUs from PO-1080?"* → `open`, *"the records found don't answer it"*, 0.5. The model gets 4–5 sources and still can't place it. Only code knows the answer |
| **N10** generator with `qty` | ❌ P2 | Same live |
| **N11** replay jargon in `ask_why` | ✅ live | Live reason reads *"the records found don't answer it"*. Replay-only wording |
| **C17 / C30** flaky | ✅ this run | Both pass (30/30). Flaky before, so quote the run, not "fixed" |
| **PR #9** three wrong answers | ✅ | `ask_why DB-3C`: move *"waiting for review and not approved"*; ATS-1 `not_found` live |
| **U1–U3** | 👤 | Claude Desktop, real phone, tunnel |
| **U7** this review on a public branch | 👤 | PR #6 still open; close it without merging |

---

## 4. New finding

**N12 (P2, fails safe). A typed note that a unit was put in place records nothing.** *"CH-2 lifted into Mechanical
Plant 307 today, set on its plinth next to CH-1. Pipework not connected yet."* → `processed`, 0 decisions,
0 observations, `needs_human: no_decision_found`. The 307 brief still says *"Not seen here yet … CH-2 (Loading Bay
308)"* and doesn't mention the note.

It is safe: install status rightly needs a photo or an install check (*unchecked ≠ missing*), and a person is asked.
But a site engineer will expect the note to count for something. Fix later: extract it as an observation
(*"reported set in 307, not verified"*), and list unread or unextracted notes in the room brief. Round 2, not tonight.

---

## 5. Since this run: `main` at `e8f9a52`

After PR #9, Parv pushed the Judge Pack and the red-team fixes, **ran the freeze run with the key** (`5977bbc`, 187 new
recordings), merged PR #10 (site watch), put one set of numbers in `docs/NUMBERS.md`, and removed `AGENTS.md`,
`CLAUDE.md` and `.claude/`. I checked it **offline, with the key removed, $0**:

| Check on `e8f9a52`, replay | Result |
|---|---|
| Seed | 9/9 processed |
| Site suite | **22/22 ran, 22/22 correct**: S05–S09 and S11 now replay offline → **B5 closed** |
| Judge Pack | **8/8 ran, 8/8 correct** (at `a84f4e9`, before the freeze, it was 2/8) |
| README numbers | Capture 30/30, Judge 8/8, site 22/22, held-out 23/25, each linked to a Dec 6 result file → **B7 closed** |
| B8 | `license_plate` ignored → **closed** |

Merging PR #10 **after** the freeze didn't orphan the recordings (both suites replay cleanly). The capture, rag, rules
and grounding suites weren't re-run offline on `e8f9a52`. The README's no-key instructions (line 142–144) now carry
what AGENTS.md used to say about `AMBER_LLM_MODE=replay`.

---

## 6. What's left before 11:00 PM

| # | Do | Who | Time |
|---|---|---|---|
| 1 | **No more code on `main`.** N9 and N12 wait for Round 2: a code change now means the quoted numbers no longer match the submitted commit | both | — |
| 2 | Video, deck, Devpost form (not in the repo; I can't check them) | both | — |
| 3 | Close PR #6 without merging (U7) | Gurnoor | 1 min |
| 4 | Say plainly in the deck and REPORT §16: no real photos yet (G5), voice not measured (G6), all data synthetic | either | 10 min |
| 5 | Handbook / Round 2 docs: route *"where is X?"* through Inventory or `check_inventory` until N9 is fixed | either | 5 min |

---

## 7. Scores (panel's view, an estimate)

| Criterion | Weight | Dec 2 | Dec 6 a.m. (replay) | **Dec 6 p.m. live, `2451044`** | **`main` `e8f9a52`** | What still holds it back |
|---|---|---|---|---|---|---|
| Accuracy | 40% | 7.0 | 8.0 | **8.5** | **9.0** | No real photos (G5); voice unmeasured (G6) |
| Customer value | 30% | 7.5 | 8.5 | **8.5** | **8.5** | "Where is X?" RFI (N9); typed install notes (N12) |
| Trustworthiness | 20% | 7.0 | 8.5 | **8.5** | **9.0** | `license_plate` on `2451044` only |
| Build quality | 10% | 6.5 | 8.5 | **8.5** | **8.5** | No auth (by design); N10/N11 polish |
| **Weighted** | | **≈ 7.1** | **≈ 8.3** | **≈ 8.5** | **≈ 8.8** | |

**The proof gap is closed.** The headline story runs live and, on `main`, offline. The numbers come from the code
being submitted, and 0 confidently wrong answers hold in every live suite. What's left is product depth for
Round 2 (N9, N12, real photos, voice), not trust or accuracy.
