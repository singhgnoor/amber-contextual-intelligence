# Decision log: what we found, why it mattered, what we changed

_Site Memory for Amber · Kaya AI Grand Challenge, Track 02 (Contextual Intelligence) · Gurnoor Singh and Parv Singla, IIT Ropar._

This file covers every product decision we made, from the first commit (Nov 28, 2026) to the panel-review fixes (Dec 5).
For each one it gives the gap we saw, why we treated it as critical, **the number that forced it**, what we chose
(and what we chose against), and what the number was afterwards. Where we deliberately left something undone, it is
listed in [Part 4](#part-4-held-deferred-and-known-limits), so no decision goes unrecorded.

**How to read it.**

- Each entry is tagged with the judging criterion it protects. Track 02 weights them as **Accuracy 40%**,
  **Customer value 30%**, **Trustworthiness 20%** and **Build quality 10%**.
- **Before / after** numbers come from our eval suites (`backend/eval/`), the tests, or a reproduced probe. The source is
  named each time. "Live" means real model calls on our key; "replay" means the recorded responses in `backend/replay/`.
- Commit hashes point to the code. Panel item IDs (B1–B12, G1–G8, N1–N8) are from our mock judging review of Dec 2
  and its re-run on Dec 4 (`guide/panel-review-2026-12-02.md` on branch `claude/upbeat-darwin-ekmy54`).
- One rule runs through all of it: **the LLM extracts, code decides, and anything uncertain goes to a person.** Most
  entries below are that rule applied to a place where we had broken it.

## Contents

- [Part 1: Foundations (Nov 28–29)](#part-1-foundations-nov-2829)
- [Part 2: Making the numbers honest (Nov 29–Dec 2)](#part-2-making-the-numbers-honest-nov-29dec-2)
- [Part 3: The panel review and the fixes (Dec 2–5)](#part-3-the-panel-review-and-the-fixes-dec-25)
- [Part 4: Held, deferred and known limits](#part-4-held-deferred-and-known-limits)
- [Part 5: How to quote our numbers](#part-5-how-to-quote-our-numbers)

---

## Part 1: Foundations (Nov 28–29)

These decisions were made before most of the code existed (`64a1ef7`, "Lock architecture and data model decisions").
REPORT §15 has the full table of alternatives; the story behind each is here.

### F1. Code decides verdicts, the model only reads · Accuracy, Trust
**Gap.** A site check like "SB-2 at 35 kA against a spec that says ≥ 50 kA" has to be right every time and has to be
explainable to a site manager. A model asked "does this comply?" can't promise either.
**Decision.** Models are used only where language is the problem: transcribing, extracting what was said, reading a
nameplate, writing a cited answer. Every comparison, flag and verdict is plain Python (`checks.py`, `confidence.py`).
**Rejected.** Asking the LLM for a compliance verdict.
**Result.** Spec comparisons are recorded as `{attribute, from, to, rule{op, value, unit, source}, result}` on every
decision, so each verdict can be re-checked by hand.

### F2. Grounding by quote + re-parse, not self-reported confidence · Accuracy, Trust (`8bb3dd2`, `49ee4f2`)
**Gap.** Structured output guarantees the shape of an answer, not its truth.
**Metric that forced it.** In early testing, fuzzy quote matching accepted **35 kA** when the recording said **25 kA**.
**Decision.** Every extracted value carries a verbatim quote. Code re-finds the quote in the source and re-parses the
number from the *source* text, not from the model's quote. Codes (DB-3C, model numbers) must appear literally.
**Result.** **0 invented values** in every capture eval since (25 cases on Nov 29, 30 cases on Nov 30 and Dec 4).

### F3. Two independent extraction passes and two photo readings · Accuracy, Trust
**Decision.** Agreement between two independent readings is evidence. A model scoring itself is not. Confidence is
computed from that evidence (`confidence.py`), never asked for.
**Rejected.** One pass plus self-rated confidence.

### F4. Drafted actions and a plain approve endpoint, not paused graphs · Trust, Build quality
**Gap.** Approvals come days later, from another device, from a person.
**Decision.** The pipeline drafts actions; a person approves them through an idempotent endpoint. **There is no
approve tool over MCP**, so an agent can never commit anything.
**Rejected.** LangGraph `interrupt()`: one paused graph per decision is fragile across restarts.
(This boundary had a hole over REST, fixed in [B2](#b2-agents-could-approve-and-a-reversed-decision-could-be-approved).)

### F5. SQLite in WAL mode, one file · Build quality
**Decision.** Zero setup for judges, one file to inspect, transactional IDs. FAISS rebuilds in memory from stored
vectors in milliseconds at site scale.
**Rejected.** Postgres, a hosted vector DB.
(One process-wide connection turned out to be unsafe for parallel reads; fixed in [B1](#b1-parallel-reads-crashed-or-said-not-found).)

### F6. Label-first hybrid search; tables through SQL · Accuracy (`bf1cb8b`, `2217dfe`)
**Gap.** Site questions hinge on exact codes ("SB-2", "§2.3.C", "PO-1042") that embeddings blur, and table rows must
never be split across chunks.
**Metric.** Live, Nov 29, 35 questions: **labels + BM25 + dense = 33/35**, against labels only 28, BM25 only 23, dense
only 25.
**Decision.** Specs are split by clause and cited by clause; orders, deliveries and the schedule are queried as rows
and cited by their own keys ("PO-1042 line 1").

### F7. The LLM extracts spec rules, code checks them · Accuracy (`4f57a2e`)
**Decision.** A rule is used only if its quote, value, unit, comparison and scope are proven in the clause text.
A clause the model can't read cleanly is flagged `SPEC_RULE_UNCLEAR` rather than guessed.
**Metric.** 6 of 7 expected rules found, **0 invented**, 7/7 clauses with no rule left clean (live; the miss is the
480 V half of a compound clause, listed in REPORT §16).

### F8. Literal checks on model-written answers, not only LettuceDetect · Accuracy (`ffe3788`)
**Metric that forced it.** On our grounding suite, LettuceDetect alone caught **1 of 21** non-number corruptions
(flipped comparisons, wrong equipment, wrong units) in one-line site claims.
**Decision.** Code also checks value + unit (with conversion), comparison words and equipment types in every cited
answer.
**Result.** **35/35** grounding verdicts right, live.

### F9. Raise to roles; Amber delivers · Customer value, Trust (`4669cc0`)
**Decision.** We never send mail ourselves. Issues go to an outbox routed by role (`routing.yaml`); Amber's agents
deliver them. Anything that commits (an order change, a drawing revision) is held until a person approves.
**Rejected.** Sending email directly: Amber owns the channels.

---

## Part 2: Making the numbers honest (Nov 29–Dec 2)

### H1. Measure first, and let the misses pick the fixes · Accuracy, Trust
**Metric that forced it.** First live capture eval, Nov 29 (25 cases): **15/25 fully correct, handoff accuracy 0.67,
1 confidently wrong** (`c201eb1`). Handoff was wrong both ways: three cases went to a person needlessly and three
mismatches did not.
**Decisions, each a rule, none a prompt tweak:**
- Any item carrying a mismatch flag always goes to a person, however clear the reading (`a7ff3b7`; C05, C15, C22).
- A move whose destination is restated as a "value" is no longer capped at 0.5 (`a7ff3b7`; the demo's own DB-3C move
  had come out at 0.5).
- A confirmation that changes nothing ("SB-1 stays at 50 kA") is not recorded as a decision (`2d1b77c`; C25, the one
  confidently wrong case).
- Tags spelt letter by letter ("D B three C") resolve; the unit heard ("1600 kilowatt") names a missing attribute when
  only one attribute uses it.
**Result.** 20/30 (handoff 0.76) → 27/30 → **28/30, handoff 1.00, 0 confidently wrong, 0 invented** (live,
`19bf011`, eval file `20261130-155716.md`). Reproduced live on Dec 4 on unchanged code: 28/30 with the same two misses.

### H2. A held-out search set, reported apart · Accuracy, Trust (`0a264b0`)
**Gap.** The 35 search questions were written while building the search, so 33/35 was a development number.
**Decision.** 15 new questions written afterwards from the spec text in new wording, never tuned on, reported
separately. New cases are added; search is never changed to pass existing held-out cases.
**Metric.** Held-out 12/15, hit@1 0.92: finding the right clause carried over. Saying "not in the spec" did not:
**0/2 held-out unanswerable questions abstained.** That weakness became [B3](#b3-lookup_spec-was-confident-about-things-the-spec-doesnt-say).

### H3. "Not found" capped at 0.3 when no clause answers · Trust (`7bcaf08`)
**Decision.** When the answer model declines, `lookup_spec` says `not_found` at confidence ≤ 0.3. This fixed the
`answer=true` path only; the default path stayed confident (see B3).

### H4. Device IDs, never names · Trust, Track 02 rules (`a86d2fa`)
**Gap.** The phone app asked for "Your name" and sent it as the device ID, against the Track 02 rule of tracking
devices and roles, not people.
**Decision.** A random per-install ID (`EOA-XXXXXXXX`), the name field removed, and an old saved name deleted. Photo and
audio uploads lose GPS, device and owner metadata at intake (`ac74ab7`).

### H5. Verified prices · Accuracy of the cost claims (`ef03a58`)
Every default model's price was checked against OpenAI's published page before we quoted any cost.

### H6. Safe answers in the on-site tools (Dec 1–2) · Trust, Customer value (`dffc8d4`, `84f8bb0`, `6806881`)
- `check_drill`: a wall with no record is **`unknown`, never `clear`**.
- Install checks: **unchecked ≠ missing**, and `not_processed` ≠ not installed. A unit photographed at its drawn spot
  while an open decision moves it elsewhere is `INSTALLED_AGAINST_DECISION`: a warning while the move waits, critical
  once it is approved.
- RFIs: answered by code from a spec rule when one applies, by the model only with verified sources, otherwise raised
  to a person (`open`).
- Every MCP failure comes back in the same envelope (`request_error` / `internal_error`), never a bare exception.
**Metric.** Site suite, offline: 8/8 runnable cases correct, 0 confidently wrong, 0 false flags. Live on Dec 4: 13/14,
including the headline S06–S08.

---

## Part 3: The panel review and the fixes (Dec 2–5)

On Dec 2 we ran a mock judging panel against the merged code (`a799526`): five judge lenses, a fresh clone, no key, and
about 40 calls the team had never scripted. On Dec 4 we re-ran every finding on Gurnoor's machine **with** the key and
LettuceDetect. It confirmed the strengths (28/30 capture, 13/14 site, 35/35 grounding, all live) and confirmed **every
trust bug live**. The panel's own estimate was about **7.1 / 10 weighted now, 8.6 after the fixes**. That is an
estimate, not a measurement.

The fixes below are on branch `fix/panel-review-bugs`, one commit per fix, each with tests. Backend tests went from
**191 passed** (Dec 4) to **241 passed, 1 skipped** (Dec 5). The site-map tests are unchanged at 71.

### B4. The repo was private and had no licence · Build quality (blocker)
**Gap.** A Devpost link that opens on a 404 scores nothing.
**Decision (Gurnoor, on `main`, Dec 3).** The repo is public under evaluation-only terms (`LICENSE`): organisers and
judges may download, build and run it to evaluate it; anything else needs written permission. Before going public,
the whole history was scanned: no key in any commit, and `.env` was never tracked.

### C17 / C30. Two capture misses: the model dropped a word the code needed · Accuracy (`bc8998f`, `af49520`)
**Gap.** The two remaining live misses were flaky, not fixed. On Dec 4 each failed once and passed once.
- C17: the model sometimes wrote a move's target as just `"1 m"` and dropped "north", so the bare-direction rule never
  fired and no `MOVE_POSITION_APPROX` flag was raised.
- C30, a Hinglish install request ("2 socket outlets … 16 amp wale"): the model sometimes left the item out, so
  nothing matched inventory and no procurement request was drafted.
**Why critical.** Accuracy is 40%, and a judge's own examples will include mixed-language speech and vague directions.
**Decision.** When the model leaves a field out, **code reads it from the quoted line, under strict conditions**.
- An install's item is taken from the line only if **exactly one** known item type is in it. A rating is kept only if
  exactly one is said **and its digits appear in the words as spoken**, so "one thirty two amp" is never read as 33 A.
  Where the item came from (`material_from: quoted_line`) is stored on the decision.
- A move target that only says *where within the room* ("1 m north", "300 mm to the left") is a relative move, not an
  unknown room. A three-digit number followed by a distance unit ("300 mm") is not read as room 300.
**Rejected.** Re-prompting the model. It would change every recorded response and hide the variance, not remove it.
**After.** Live, three runs of both cases (Dec 5): **C30 3/3**. **C17's direction part passed 3/3**; C17 as a whole passed
1/3, because in two runs the model read "add 15 m of tray" as an install instead of a quantity change. That is a
different model variance, documented in [Part 4](#c17-remaining-variance), not hidden.

### B1. Parallel reads crashed or said "not found" · Build quality, Accuracy (`d978452`)
**Gap.** One SQLite connection was shared by every worker thread, and only writes took the lock.
**Metric that forced it.** Dec 2: 8 threads, 200 reads → **41 × HTTP 500**; the dashboard could open on "Can't reach the
API". Dec 4: per 201 parallel reads, **26–51 × 500 and up to 7 × 404** on valid URLs. The 404s were the worse part:
the project lookup came back empty on the shared cursor, so the API said *"not found"* about a project that exists.
That is a silently wrong answer, not just an error.
**Decision.** Each worker thread gets its own connection (`threading.local`), opened on first use. SQLite in WAL mode
lets many readers run beside one writer.
**Rejected.** Taking the lock for reads too. The camera and capture paths hold the write lock for a whole capture,
including model calls, so every read would wait seconds behind them.
**After.** Live: **603 / 603 parallel reads return 200**, 0 × 500, 0 × 404. A test runs 150 reads on 8 threads
(`tests/test_concurrency.py`).

### B2. Agents could approve, and a reversed decision could be approved · Trust (`73104ed`)
**Gap.** Our core claim is *"nothing commits until a person approves, and agents can't approve."* Over REST, any role
string worked.
**Metric that forced it (reproduced Dec 2 and live Dec 4).** `POST /api/actions/ACT-0003/approve {"role":"AMBER_AGENT"}`
approved the 35 kA deviation that the consultant had **already reversed**. The critical spec flag closed (1 → 0),
`ask_why SB-2` then said the deviation was approved, and **the Ideal map moved to v2 with the spec-breaking board**.
**Decision.** Two refusals, both in plain words:
- **403** when the approver's role names an agent or a system (`AMBER`, `AGENT`, `MCP`, `BOT`, `SYSTEM`, `AI`, `LLM`,
  `GPT`, `CLAUDE`, `ASSISTANT`, `AUTO`). It applies to approve, reject and answering an RFI.
- **409** when the decision behind the action is superseded or rejected, or has an open contradiction waiting to be
  settled. The message names the other decision, who made it and when, and the action that settles it. For example:
  *"DEC-0004 (CONSULTANT_ELEC, 2026-12-14) contradicts DEC-0003 … Settle that first with ACT-0005."*
  A person may always reject, settle the contradiction, or hold an installation; those are never blocked by it.
**Deliberately left open.** **Escalating** (raising an issue to a person) stays open to agents. Asking a human for help
is exactly what we want an agent to do, and it commits nothing.
**After.** Live: the agent approval → 403, the reversed-decision approval → 409. Nothing is applied: the flag stays
open and the map isn't revised. Tests in `tests/test_approvals.py`. Matching is by whole words of the role, and
every role used in the project data, the routing file, the eval cases and the dashboard was checked against the
refusal: none is refused.
**Future decision (documented, not built).** A role string is still self-declared: a person can type any role. For a
real site, approvals need **signed-in staff identities and a per-decision approver** (who may approve a deviation on
SB-2), optionally with a short approver PIN on the dashboard. This does not conflict with Track 02's no-tracking rule:
approvers are named staff acting in their job, which is different from tracking workers on site. It sits with
production access control in REPORT §16 (roadmap item 6) and is out of scope for Round 1.

### B3. `lookup_spec` was confident about things the spec doesn't say · Trust, Accuracy (`3d48d90`)
**Gap.** The brief says a *"not sure, check with a human"* scores better than a confident wrong answer.
**Metric that forced it.** By default (`answer=false`), *"What is the warranty period for the UPS batteries?"* came back
at **0.95, `needs_human: false`**, and so did *"what refrigerant must the chillers use?"* and *"how many spare breakers per
distribution board?"*. None of those is in the spec. In our own search eval, *abstains when it should* was **2/6**
(held-out **0/2**).
**First attempt, rejected.** A word-coverage gate on its own: it flagged **11 answerable questions** as unanswered.
Wording alone can't tell "not in the spec" from "said differently".
**Decision: two layers.**
1. **Code is never confident on gaps.** Question words not explained by labels or by the question's frame
   (`what`, `section`, `clause`…) must be covered by the best clause, more than half of them. If not, the result is
   capped at 0.5 with `low_confidence` and the uncovered words are listed. No clauses and no rule for the attribute asked → `not_found` at 0.3.
2. **A model read decides** (when a model is available): it gets the clauses and answers only from them. *Insufficient* →
   `not_found` at 0.3. *Verified* answer despite gaps → answer found, confidence from the search, capped at 0.85.
   *Unverified* → capped at 0.6. Offline, the cap from layer 1 stands.
**Eval change, stated openly.** We added 10 held-out cases (H16–H25): five unanswerable, including the panel's three
questions, and five answerable ones as a control, so the gate can't win by refusing everything. For a "not in the spec"
case, *fully correct* now means "not confident". The held-out set went from 15 to 25.
**After (live, Dec 5).** **Never confident when it's not in the spec: 11/11** (dev 4/4, held-out 7/7; was 2/6). Dev
**35/35**, held-out **23/25** (H04 and H21 missed), full config 58/60. End to end over the service, all 11 come back
`not_found` at ≤ 0.3. Tests in `tests/test_answers.py`.
**Cost of the choice.** Seven answerable questions are now marked *unsure* by layer 1 and need the model read to become
confident (dev 1, held-out 6). Offline, those stay at ≤ 0.5. We accept that: an unsure right answer is safe; a
confident wrong one is not.

### B6. Raw errors reached the people on site · Trust, Customer value (`991f03e`; `check_spot` part in `3221b58`)
**Gap.** In replay mode, which is how Kaya's automated eval runs (AGENTS.md), a capture with no recorded response showed
`PROCESSING_FAILED … LLMUnavailable…` as **the room's "Most serious" issue** on the door-QR brief, and sat in the
Unplaced tray.
**Decision: name what happened, in words a site worker understands.** The user asked us to pick the names; the rule is
that a flag's code must say what it means.
- **`NOT_READ`** (info): the capture is stored, but no model read it: replay has no answer for it, no model is set up,
  or the model service didn't answer. Message: *"Stored, not read: <reason>. Nothing was guessed from it."* Capture
  status `not_read`.
- **`PROCESSING_FAILED`** (warning): a real error. The message gives the run ID; the exception text is kept in
  `runs.error` for engineers and never shown on site.
- An unread capture is a to-do, not a hazard. The room brief no longer lists it as "Most serious"; it adds *"N capture(s)
  from here not read yet; a person should look (CAP-…)"*. `check_spot` follows the same rule. Both flags close when a
  later run succeeds, and reopen if it fails again.
**After.** Replay brief for room 307: no exception text; the not-read capture is listed as a to-do; the dashboard Feed
shows a "Not read" chip. Tests in `tests/test_raises_inventory.py`.

### B10. Live captures sorted before the sample story · Customer value, Accuracy (`ec13b3e`; `check_change_impact` part in `3221b58`)
**Gap.** The sample project's story runs Jan–Feb 2027, but anything captured live was stamped with the real date
(Dec 2026).
**Metric that forced it.** After a live note and a live CH-1 install check, room 307's brief still said *"Latest change
(2027-01-26)"* and didn't mention the unit had been seen installed.
**Decision.** Each project can set its own calendar (`demo_today` in `project.yaml`; the sample uses **2027-02-03**).
Live input takes the project's time, and the device's own clock is kept in `meta.device_captured_at`. Scripted input
(seed, eval, camera) keeps its scripted time, so recorded responses and eval results don't change. The room brief says
*"Dates follow the project's own calendar; today on it is 2027-02-03"* and lists *"Seen installed: CH-1 (date,
check ID)"*. Upcoming work, wall closing dates and `check_change_impact` use the same calendar.
**After.** A fresh seed gives the same 9/9 captures and the same 13 flags (5 critical) as Dec 4; the offline site suite is
still 8/8. Tests in `tests/test_project_clock.py`.

### B11. Empty answers read as "we have none" · Trust, Accuracy (`3221b58` and the follow-up after it)
**Gap.** `check_inventory` returned `{"items": [], "count": 0}` at **confidence 1.0** for an unknown tag, an unknown
PO, a misspelt item, an unknown item type, or a PO written in the item field. An agent reads that as "we have none" and
may order, or tell a foreman it isn't coming. `check_spot` said *"No room found at that spot"* for an unknown QR
marker, for no arguments at all, and for the REST name `marker_id`.
**Metric that forced it.** Dec 4: `check_inventory(item="PO-1080")` → empty at 1.0; `check_inventory(item="generator")`
without `qty` → empty at 1.0 with no handoff (with `qty=1` the same item correctly asked a person: the answer depended on
an unrelated argument). Our probe on Dec 5 added `tag="DB-9Z"`, `po="PO-99999"`, `item="flux capacitor"` and
`item="Siemens 3VA 32 amp isolator"`: all empty at 1.0. `qty=-2` was checked as a real need.
**Principle.** An empty result is never confidence 1.0 on its own; it says *why* it is empty. Every answer carries a
one-line `message`.

`check_inventory`, case by case:

| Case | What happens now | Confidence | Why |
|---|---|---|---|
| No filter | The whole ledger | 1.0 (0.7 if something is late) | A listing is a fact |
| `qty` without `item`; `qty` ≤ 0; `unit` without `qty` | Request error (400), with an example of a correct call | — | Nothing meaningful to answer; guessing the intent would be worse |
| A PO or tag given as `item` ("PO-1041", "DB-3C") | Looked up as that code; `read_as` says so | as found | The code is unambiguous; refusing would be pedantic |
| Unknown tag or PO | `not_found`, a person checks; `did_you_mean` lists close codes | 0.0 | "DB3D" is probably DB-3C, but we never answer for a code nobody said. The hint is for the person |
| Known tag or PO with no rows | Empty, with *"known, but no order line or store row is recorded against it"* | 0.8 | True as far as the records go; the records may simply not link it |
| Tag not on that PO | *"DB-3C is on order, but not on PO-1080"* | 0.8 | Tells the caller which half of the question failed |
| Item type we don't know | `needs_info`, the same with or without `qty` | 0.7 | Was 1.0 without `qty`; now consistent |
| Known type, nothing at all | *"No isolator recorded, on orders or in the store"* | 0.9 | A real "none" for a type we track |
| Known type, size said, no row at that size | Empty, naming the sizes that are recorded | 0.9 | A 32 A ask is **never** matched to the 63 A isolator on wording alone (it used to be possible by fuzzy match). A length or count said with the item ("20 m of 25 mm conduit") is how much, not which size, so it is left out of this check |
| Match found, but some words can't be checked (a brand, a series) | Rows returned; `unchecked_words` lists them (`['siemens']`) | 0.6 | The records don't say who made it; we say so instead of dropping the word |
| Item + `qty` | `need.status` as before (in_stock / insufficient / not_in_inventory / needs_size / needs_quantity / unclear_item), added to the message | as before | Unchanged behaviour, now said in words |

`check_spot`, case by case:

| Case | What happens now | Why |
|---|---|---|
| No arguments, or `x` without `y` | Request error (400) | Was "No room found at that spot", which sounds like a fact about the site |
| Unknown QR marker or room name | 404, *"No QR marker 'QR-XX' on this project. Not guessing which room was meant."* | An unknown code is a caller error, not an empty room |
| A point outside every room | `unplaced`, confidence 0, *"The point (x, y) is outside every room on the plan"* | A map tap off the plan is a real answer, so it stays an answer, not an error |
| A room or element found | Verdict plus one line: *"stop: 7 open issue(s) at Electrical Room (304), 4 of them mismatches. Most serious: …"* | An agent can relay it without parsing the lists |
| REST `marker_id=` | Accepted as well as `marker=` | It is the MCP tool's name; a caller copying MCP arguments shouldn't be refused |

**After.** All the probe cases above now answer as in the tables; 24 tests in `tests/test_edge_answers.py`. The
dashboard's calls (the full ledger, item + qty, a map tap) are unchanged.

---

## Part 4: Held, deferred and known limits

Nothing here is forgotten; each is a choice with a reason.

### B5 + B7. The submission run (the "freeze"), to do after the fixes
**Gap.** B5: the headline story, *installed against a move decision* (S06–S08), passes live (Dec 4) but has no recorded
responses, so an offline judge can't see it. B7: README and REPORT quote numbers from the Nov 30 code.
**Decision.** One recording run on the frozen commit, in this order:
1. `AMBER_RECORD=1` for every suite (capture, site, rag, rules, grounding); about $0.30 at Dec 4 prices.
2. Commit `backend/replay/` and the result files.
3. Update README and REPORT §11 with that run's commit hash: the capture result (including C17's real status), the rag
   numbers (see Part 5), the site suite with S05–S09 and R03 recorded.
4. Update AGENTS.md with the expected offline site result (the test count, about 240 + 71, is already updated).
B5 is done when step 2 lands; the offline site suite should then run 13 or 14 of 14 cases instead of 8. No offline
story check for S05–S09 exists before that: commit `73b8098` added documentation only.

### B8. Licence-plate reading in the camera pilot · removed (Dec 6)
Removed. Site watch ([docs/site-watch.md](site-watch.md)) reads cameras against the records and never needs a plate,
so plate OCR, the plate event kind and the plate fingerprint are gone from the pilot, its event schema and the backend.
A `license_plate` class in a custom model is ignored. Track 02: no identifying real people.

### B9. The 3D map loads its libraries from CDNs · deferred, about 30 minutes
Three.js, OrbitControls and pdf.js load from cdnjs/jsDelivr (`src/sitemap/static/index.html:10`, `view3d.js:2`,
`setup.js:5-6`). On a site or campus network that blocks CDNs, or offline, the 3D map and the PDF tracing page come up
blank, while the rest of the product works. The fix is to copy the three files into `src/sitemap/static/vendor/` and
point the imports there.

### B12. Two maps, two flag lists · on hold
The map compiler raises `LATE_DELIVERY` and `SCHEDULE_ZONE_MISMATCH`; the backend doesn't. Held until G1 decides where
late deliveries are flagged, so the two lists are made one in a single change.

### G1–G3. Decided Dec 4, to build next
- **G1, late deliveries reach Amber.** `check_inventory(tag="SB-2")` already shows PO-1042 promised after its install
  task (`late_for_need: true`), but no flag is raised and the RFI *"Is the SB-2 delivery late?"* goes to a person. It
  must become a flag in `list_open_flags` and `room_brief`, and RFIs about delivery dates must be answered from the
  ledger.
- **G2, where delivered goods are.** Delivery DN-7734 has no location and sits in the Unplaced tray.
- **G3, generators.** "generator" isn't an item type we know, so it is asked about, never matched.
Each must reach Amber over MCP as flags and answers, not only on the map.

### N3. The demo's own "why was DB-3C moved?" RFI is flaky live
Two passes in four live runs on Dec 4. Both failures were safe (raised to the site manager), but it is the story we tell.
`ask_why(element="DB-3C")` itself answers reliably; the RFI path could reuse it for *why* questions about a known
element. Not changed in this branch.

### N6–N8. Small items
- N6: the Android app's connect-timeout message says *"Tap Send again"* on a screen with no Send button; app uploads are
  stored as `uploaded_via: "api"`.
- N7: in replay, envelopes report the *recorded* cost although nothing was spent. It should be labelled as recorded.
- N8: `serve` doesn't notice another server on `0.0.0.0:8000`; use `127.0.0.1` in docs.

### C17: remaining variance
In two of three live runs on Dec 5, the model read "add 15 m of tray" in the C17 meeting as an install, so the expected
quantity change on PO-1085 line 2 was missing. The move's direction, which C17 used to miss, now passes every time. We
have not changed the prompt for this. We will report C17's real result from the freeze run (above) rather than call it
fixed.

### Room matching: a phrase with a room's alias word
A relative phrase that contains a room's alias word ("… of the riser", "… by the gate") can still be matched to that
room by the fuzzy room matcher, so it is read as a move *into* that room rather than a nudge inside the current one. We
found this while writing the C17 tests. It is not changed here, because the matcher runs on every capture and a change
would need its own eval run.

### Approver identity
See the future decision under [B2](#b2-agents-could-approve-and-a-reversed-decision-could-be-approved).

### Already listed in REPORT §16
The live voice path is not in the eval; the rule extractor misses the 480 V half of one clause; a site traced in
`/setup` doesn't export to the backend yet; all data is synthetic; the API and MCP have no authentication (on purpose,
so judges need no setup, and unfit for a real site); the "Current" map is roadmap.

---

## Part 5: How to quote our numbers

- **Capture eval:** 28/30 live, handoff 1.00, 0 confidently wrong, 0 invented (Nov 30, reproduced Dec 4). After the
  freeze run, quote that run instead, with its commit hash.
- **Search:** the held-out set changed on Dec 5 from 15 to 25 cases, and for "not in the spec" cases *fully correct* now
  means "not confident". **Don't put 12/15 (old set) next to 23/25 (new set)** as if one improved into the other. Quote
  either the Nov 30 result on its own terms, or the Dec 5 result: dev 35/35, held-out 23/25, never confident when it's
  not in the spec 11/11. **These Dec 5 figures are live.** H16–H25 have no recorded embeddings or answers yet, so a
  replay run of `--suite rag` shows lower numbers until the freeze run records them.
- **Site suite:** offline 8/8 runnable; live 13/14 (Dec 4, before these fixes). Re-quote from the freeze run.
- **Grounding** 35/35 and **rules** 6/7 with 0 invented: unchanged by these fixes.
- **Tests:** backend 241 passed, 1 skipped; site map 71 passed (Dec 5).
- **Cost:** live spend for the whole Dec 4 re-run was about $0.40; the fixes added a few cents of live checks.
