# Decision log: what we found, why it mattered, what we changed

_Site Memory for Amber · Kaya AI Grand Challenge, Track 02 (Contextual Intelligence) · Gurnoor Singh and Parv Singla, IIT Ropar._

This file covers every product decision we made, from the first commit (Nov 28, 2026) through the panel-review fixes,
the procurement-context gaps (Dec 5–6), and Amber's side, the red team, site watch and the freeze run (Dec 6).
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
- [Part 3: The panel review and the fixes (Dec 2–6)](#part-3-the-panel-review-and-the-fixes-dec-26)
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
(This boundary had a hole over REST, fixed in [B2](#b2-agents-could-approve-and-a-reversed-decision-could-be-approved--trust-73104ed).)

### F5. SQLite in WAL mode, one file · Build quality
**Decision.** Zero setup for judges, one file to inspect, transactional IDs. FAISS rebuilds in memory from stored
vectors in milliseconds at site scale.
**Rejected.** Postgres, a hosted vector DB.
(One process-wide connection turned out to be unsafe for parallel reads; fixed in [B1](#b1-parallel-reads-crashed-or-said-not-found--build-quality-accuracy-d978452).)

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
**0/2 held-out unanswerable questions abstained.** That weakness became [B3](#b3-lookup_spec-was-confident-about-things-the-spec-doesnt-say--trust-accuracy-3d48d90).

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

## Part 3: The panel review and the fixes (Dec 2–6)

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
**Update (Gurnoor, Dec 7).** KAYA published the Superdawn Hackathon IP terms: submitting assigns all rights, title and
interest to KAYA. `LICENSE` now names KAYA as copyright holder and the two of us as authors, and replaces the
evaluation-only terms. Everything in the repo, `RAG-assistant/` included, is part of the assignment. Third-party
components (dependencies, vendored three.js and PDF.js, the uv docs corpus) stay under their own licenses.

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
**Decided later (Dec 6): a role, never a person.** A role string is still self-declared: a person can type any role.
We record the approver's role and never the person, because of the no-tracking rule. A real site would get
access control per role (a signed-in role, or a PIN per role), not named approvers. See
[Approver identity](#approver-identity-a-role-never-a-person--trust-track-02-rules-dec-6).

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

### The procurement-context gaps (G1–G3), Dec 5

The bugs above were about trust. These three were about **what Amber can know**. Amber is Kaya's procurement agent, so
for Amber "contextual intelligence" means three things:
- a delivery that will miss the work it is for;
- where delivered goods actually are;
- matching a delivered unit to its order and its work.

On Dec 4 the panel found that our site knew most of this, but kept it where Amber couldn't reach it: on the map, or
not recorded at all. The fixes are on branch `gaps/procurement-context`, one commit per gap, each with tests.

- **Backend tests:** 241 → **298 passed**, 1 skipped.
- **Site-map tests:** 71, unchanged.
- **Offline site suite:** 8/8 → **14/14** runnable cases (21 cases in all; the other 7 need a key, see B5).

### G1 (with B12). A late delivery was visible on the map and nowhere else · Customer value, Accuracy (`f998296`)
**Gap.** SB-2's switchboard (PO-1042) is promised on 2027-02-24, but task A-310 needs it from 2027-02-01.
- `check_inventory(tag="SB-2")` already worked this out (`late_for_need: true`).
- The Ideal map showed it as a critical `LATE_DELIVERY`.
- Everything Amber actually calls said nothing: `list_open_flags`, `room_brief`, `check_spot` and the outbox.

B12 was the same problem from the other side. The map compiler raised two flags the backend didn't, so the map and the
dashboard disagreed on how many critical issues the site had.

**Why it was critical.** For a procurement agent, "this delivery will miss its work" is the single most useful thing
the site records can say. It was the one thing we computed and then didn't tell Amber. A tool Kaya plugs in on day 0
has to say it over MCP, with sources, without a person looking at a map first.

**Metric that forced it.** Dec 4 and Dec 5, on a fresh seed:
- `list_open_flags` returned **0** `LATE_DELIVERY` flags.
- The RFI *"Is the SB-2 delivery late?"* was raised to a person. That happened even **live**, where it spent $0.003 for
  a model to say it couldn't tell, although the answer was two rows away in the order lines.
- The map's critical count was higher than the dashboard's.

**Decision.**
1. **One lateness rule, in one place** (`record_checks.py`), used by the flag, `check_inventory`, RFI answers and room
   briefs. A line is late in one of two ways:
   - **Late for need:** promised after the earliest task that needs its tag starts. It is a warning up to 14 days and
     critical beyond. 14 days is the map compiler's own threshold, so the two maps now agree by construction.
   - **Overdue:** past its promised date on the project's clock. It is a warning until the work that needs it starts,
     then critical.
2. **Never make up an arrival date.** An overdue line says *"No new delivery date is on record"* and asks procurement
   for one. Guessing a date would be the confident-wrong answer this project exists to avoid.
3. **Flags, not just answers.** `LATE_DELIVERY` and `SCHEDULE_ZONE_MISMATCH` are real rows in the flags table, keyed
   per order line or per task and element.
   - They are raised to roles through `routing.yaml`: procurement lead (cc planner) and planner.
   - They are recomputed after every write (seed, each processed capture, each approval, server start), never on a read.
   - They resolve when a delivery arrives and reopen if it is lost.
4. **Planning issues never make a room "stop".** A late board doesn't make room 304 unsafe to enter. So these flags
   make a spot `check`, never `stop`, and never become the room's "most serious" site issue. They get their own
   *"Delivery: …"* line in the brief.
5. **RFIs about delivery status are answered by code** from the order line, the delivery notes and the task that needs
   it, with sources (confidence 0.9). *Why* and *who* questions are not in the records and still go to a person.
6. **A data correction, said plainly.** Units the story already shows on site (SB-1, CH-1/CH-2, DB-3C, ATS-1) had no
   recorded delivery. The new rule would have called them overdue. We added their delivery notes (DN-7705, DN-7712,
   DN-7718, DN-7719; `PROVENANCE.md`), so only the lines meant to be late are late.

**After.**
- **Fresh seed:** open flags go from 13 to **18**, critical from 5 to **6**. The new flags:
  - SB-2, late for need (23 days, critical);
  - UPS-1, UPS-2 and PDU-B1, overdue (warnings);
  - PDU-B1, schedule vs drawing (task A-350 plans it in Data Hall A, the drawing puts it in Data Hall B).
- **Raises:** the procurement lead gets queued raises for SB-2, UPS-1, UPS-2 and PDU-B1.
- **RFIs:** R06–R09 are answered from the records offline; *"Why is the SB-2 delivery late?"* still goes to the site
  manager.
- **B12:** a test checks that every flag the map raises is open in the backend with the same severity.
- **Tests:** 22 in `tests/test_record_checks.py`.

### G2. Nobody knew where delivered goods were · Customer value, Trust (`6b88853`)
**Gap.** A delivery line recorded what arrived and when, but not where it went. Three things followed:
- **The laydown read as a wrong room.** The CH-1 nameplate photographed in the Loading Bay (the laydown) came back as
  a **critical** `WRONG_ITEM_AT_LOCATION`, and an install check there said `wrong_room`. Every delivered unit waiting
  to be installed looked like a mistake.
- **DN-7734 had no point on the map.** Its photo was tied to a QR marker only, so its pin sat in the map's "Unplaced"
  tray.
- **Nothing answered "what do I move where, by when?"** That is the warehouse lead's first question.

**Why it was critical.** A false critical flag on every delivered unit teaches people to ignore critical flags, which
is the trust failure we fixed for B3. And knowing which received units still have to go where is the procurement half
of "contextual intelligence".

**Metric that forced it.** Replay, offline, Dec 5:
- CH-1 nameplate at 308 → critical `WRONG_ITEM_AT_LOCATION` ("is the unit drawn for CH-1, CH-2 in Mechanical Plant
  307").
- Install check at 308 → `wrong_room`.
- `map_state.unplaced` → `[DN-7734's observation]`.

**Decision.**
1. **A delivery records its room and how we know it**, strongest evidence first:
   - **the room the note was photographed in** (QR, tap or picked room): the worker is standing with the goods;
   - **the note's own "Deliver to:" line**, read by code and used only if the second photo reading has it too (F3);
   - **the project's receiving point** (`receiving_zone` in `project.yaml`), labelled *"not confirmed on site"*.

   When the photo's room and the note disagree, we keep the photo's room and open `DELIVERY_LOCATION_MISMATCH`, so a
   person confirms.
2. **Storage is not a wrong room.** Zones of kind laydown, store or storage are storage. A planned unit seen there is
   `in_storage`, meaning delivered and waiting. That is not a mismatch, not a ghost marker, and it doesn't change the
   unit's install status.
3. **"Last recorded at", never "is at".** `where_is` gives each unit's newest record, with its date and source:
   - an install check that saw it installed;
   - its own nameplate photographed, either at its spot (`seen`) or in storage;
   - the delivery that brought it.

   A nameplate that doesn't match is left out: the BL-CR120 photographed at CRAH-A1 is not CRAH-A1's unit. Nothing is assumed past the record. A
   unit that isn't installed and isn't where it is planned gets `move_to`: the room, the task that needs it there, and
   that task's start date.
4. **Said where people look:**
   - `check_inventory` lines carry `received_into` and `where`.
   - Room briefs say *"Not seen here yet, last recorded elsewhere: …"* and, in the Loading Bay, *"Last recorded here,
     not seen installed yet: …"*.
   - A pin with a room but no point is drawn at the room's centre, marked approximate.
5. **What we chose against:**
   - **Location from GPS.** It is stripped at intake for privacy (H4), and a floor plan isn't GPS anyway.
   - **Assuming a unit moved because its task started.** Unchecked is not moved, just as unchecked is not missing.
   - **A tool to record "moved from laydown to room".** It would be MCP tool #22, so it is proposed in Part 4, not
     built.

**After.**
- **New eval case S10:** a chiller nameplate photographed in Loading Bay 308 is now `in_storage`, with no flags.
- **Map:** `map_state.unplaced` is empty.
- **Fresh seed:** unchanged at 18 open flags, 6 critical.
- **Room 307's brief and CH-1's photo agree.** The seed photographs CH-1's nameplate in 307 after DN-7712 brought
  it into 308. Our first version counted only deliveries, storage photos and install checks, so the brief said
  *"last recorded in the Loading Bay"*. We found this reading the briefs before pushing, and fixed it in a separate
  commit. Room 307 now lists only CH-2 as not seen there.
- **Tests:** 16 in `tests/test_delivery_location.py`.

### G3. The organisers' own example couldn't be shown · Customer value, Accuracy (`86b28c2`)
**Gap.** One of Kaya's prompts for this track is *"a photo of a delivered generator matched to its order line, its
laydown area and the work that needs it"*. The site map's old `dc-alpha` fixture had a GEN-1, but the backend sample
had no generator, and `items.yaml` had no `generator` type.

**Why it was critical.** It is the judges' own scenario. With G2 in place, every piece it needs existed: delivery
location, order line, laydown, and the task that needs the unit. Only the generator was missing.

**Metric that forced it.** Dec 4–5: `check_inventory(item="generator")` →
*"'generator' isn't an item type we know"*, `needs_info`, confidence 0.7, with no rows (see B11).

**Decision.**
1. **GEN-1, a 2500 kVA standby generator.** It uses the same invented vendor and model as `dc-alpha` (Dynamo DG-2000),
   so we invent less.
   - **Placement:** the exterior terrace at the Hoist Landing (311). That avoids redrawing the plan, which is fully
     tiled.
   - **Records:** ordered on PO-1090, delivered on DN-7741 into Loading Bay 308, needed by task A-370 from 2027-02-15.
   - **Dates:** chosen so that GEN-1 adds **no flag**. It arrived before its promise and before its task, and its task
     names the room it is drawn in. The demo's flag count stays comparable, and we say here that this is arranged.
2. **A `generator` item type** with the words site staff use: genset, gen set, DG set, generating set, diesel
   generator, standby generator. It is rated in kVA, so *"a 500 kVA generator"* is **never** matched to the 2500 kVA
   unit.
3. **A collision found while writing the tests.** The item matcher used to let the longest word win, so *"generator
   cable"* would have become a generator. The same flaw already existed: *"socket outlet cable"* was read as a socket.
   Now two different item types named apart make the item unclear, and a person says which. The answer says why:
   *"'generator cable' names more than one kind of item (generator, cable)"*, not *"isn't an item type we know"*. A
   longer name still covers the words inside it (*"cable tray"* is not also *"cable"*).
4. **The answer in the organisers' words.** A unit seen in storage now names:
   - its order line;
   - the room it goes to;
   - the task that needs it there, and when.

   For example: *"GEN-1 is PO-1090 line 1; it goes to Hoist Landing 311, where A-370 Set standby generator … starts
   2027-02-15."* *"Has the generator arrived?"* is answered by code with the delivery note, where GEN-1 was last
   recorded, and A-370.
5. **A rendered GEN-1 nameplate** (`np-gen1-laydown.jpg`, marked SAMPLE RENDER) with eval case **S11**. Its photo
   reading needs a key the first time, like S05–S09, so it is part of the freeze run (B5).

**After.**
- **Generator lookups:** `check_inventory(item="genset")` → PO-1090, received on DN-7741 into Loading Bay 308,
  `move_to` A-370.
- **New eval case R10:** answered by code, offline.
- **Capture eval in replay:** identical before and after the matcher change. That is 14 of the 14 cases that have
  recordings fully correct, 0 confidently wrong, 0 invented. The other 16 of the 30 need a key in both runs, so this
  is not comparable with the live 28/30 in Part 5.
- **Fresh seed:** unchanged at 18 open flags, 6 critical.
- **Tests:** 19 in `tests/test_generator.py`.

### G2 follow-up. A unit moved after delivery: the 22nd MCP tool · Customer value, Trust (Dec 6)
**Gap.** G2 taught `where_is` three kinds of record: the delivery, a nameplate photo, an install check. It could not
know that a forklift took a unit from the laydown to its room. GEN-1 stayed *"received into Loading Bay 308 … It goes
to Hoist Landing 311"* until somebody happened to photograph it at 311.

**Why it was critical.** Amber's "where is it?" answer would go stale the moment goods move, which on a real site
happens every day. A stale answer that looks current is worse than no answer: the warehouse lead sends someone to the
laydown for a unit that is already upstairs. We had written "last recorded at", never "is at", so the answer was
honest, but it had no way to become current except by luck.

**Metric that forced it.** Dec 5, after G3: there was no call, over MCP or REST, that could change where GEN-1 was
last recorded. The only way was a nameplate photo, which needs a model to read it (and, offline, a recorded reading).

**Decision.** A small write tool, `record_unit_move` (MCP) and `POST /api/projects/{id}/unit-moves` (REST):
- **What it takes:** the unit's tag, the room it went to (code, name or QR marker), and `moved_by_role`. Optional:
  `moved_at` (default: now on the project's clock), a photo already uploaded, a note, and `client_move_id`, so a retry
  is safe.
- **By role, never by name.** `moved_by_role` must be a role label (`SITE_ENGINEER`). A personal name is refused, as
  everywhere else (H4).
- **It says the move out loud, with what was known before.** The reply names where the unit was last recorded and
  the record that put it there, then where it went:
  *"Recorded MOV-0001: GEN-1 moved from Loading Bay 308 (last recorded there 2027-01-29: delivery DN-7741, …) to Hoist
  Landing 311 on 2027-02-03, by site engineer. Not seen installed yet."* That earlier record is stored with the move,
  so a retry or a later read says the same thing. A unit with no record yet is said as *"from a place not on record"*.
  A move to a room that isn't the planned one still says where it has to go (*"It goes to Hoist Landing 311: A-370 …"*).
- **The newest record still wins.** `where_is` reads moves alongside deliveries, photos and install checks. A later
  photo or install check overrides a move, and the move's reply then says *"A newer record still decides where it last
  was: …"* (`current: false`). On the same day a move wins over the delivery, because a unit can only move after it
  arrives.
- **Every refusal says why, and what to do instead.** Nothing is saved, and the reason comes back in the usual
  envelope (`error`, `needs_human_reason: "request_error"`), starting with *"Not recorded:"*:
  - **Already installed (409):** *"Not recorded: GEN-1 was seen installed in Hoist Landing 311 on … (install check
    …). … Moving an installed unit changes the drawing, so say it as a site observation (log_site_observation) and a
    person approves it."*
  - **Dated before the newest record (409):** *"Not recorded: the move is dated 2027-01-20, before GEN-1's newest
    record (2027-01-29: delivery DN-7741 …, in Loading Bay 308). A move can only follow the newest record; check
    moved_at."* Storing it would have recorded a move from a room the unit hadn't reached yet.
  - **A name instead of a role, an unknown unit or room, an unreadable time, or a photo id that isn't a photo:** each
    is named in the message.
- **Chosen against:** inferring the move from the schedule ("A-370 started, so GEN-1 must be at 311"). That is the
  kind of guess the whole product refuses.

The tool count goes from 21 to 22 in README, REPORT and the Devpost text.

**After.**
- `record_unit_move(GEN-1 → 311)` → `where_is` says moved to Hoist Landing 311, with no `move_to`.
- The 308 brief no longer lists GEN-1 as stored there, and the 311 brief no longer lists it as waiting.
- `check_inventory` shows the move in the order line's `where`.
- All of this works offline, with no model call.
- **Tests:** 16 in `tests/test_unit_moves.py`, including the refusals over MCP. The MCP tool list test now
  expects 22 tools.

### Approver identity: a role, never a person · Trust, Track 02 rules (Dec 6)
**Gap.** B2 left a "future decision": approvals record a self-declared role (`SITE_MANAGER`), not which person
approved, and we had written that a real site would need signed-in, named approvers.

**Why we decided it now.** Track 02 asks that the product not track people, and our own rule since H4 is roles and
random device IDs, never names. Keeping a named-approver roadmap item contradicted that rule in our own documents.

**Decision.** **We record the approver's role, never the person.** Every approval, rejection and RFI answer carries
the role that made it and when, and the agent and superseded-decision refusals from B2 stay. Which person in that
role approved is the site's own business, in its own systems (the mail thread, the signed drawing), not ours to
store.
- **Chosen against:** named approver accounts. They would make Site Memory a record of who did what on site, which
  is the tracking we promised not to do.
- **What it costs, said plainly:** a role string is self-declared, so anyone can type any role. For a real site the
  fix is access control *per role* (a signed-in role, or a PIN per role on the dashboard), not per person. That stays
  in REPORT §16, roadmap item 6.

**After.** No code change. B2's future decision, REPORT §16 and the README now say "a signed-in role", not "signed-in
approvers".

### A flag that came back was never raised again · Customer value, Trust (Dec 6)
**Gap.** A raise is how a flag reaches Amber. `raises.create` made one raise per flag and role, ever. When the flag
resolved, its raise closed. If the flag then came back, it showed as open on the dashboard and in `list_open_flags`,
but no new raise was made, so Amber never heard about it a second time.

**Why a flag comes back.** Flags follow the records, so they reopen whenever a record that settled them goes away
or changes back:
- **A late delivery:** `LATE_DELIVERY` resolves when the delivery is recorded, or when a new promised date fits the
  work. It returns if that delivery record goes away (a corrected delivery file, or a delivery-note capture
  reprocessed that no longer reads as that order), or if the supplier's date slips again.
- **A schedule fix:** `SCHEDULE_ZONE_MISMATCH` resolves when the schedule and the drawing agree. It returns if an
  older schedule is loaded again, or the unit is moved on the drawing.

In each case the problem is back, and the person who handles it has to be told again.

**Why it was critical.** We are Amber's contextual intelligence. A problem that returns quietly is exactly the
context Amber exists to carry, and it is worse than a new one, because everyone believes it was settled.

**Metric that forced it.** Before: resolve UPS-1's `LATE_DELIVERY` (deliver PO-1050) and lose the delivery again →
the flag is open, and **0** open raises for it (1 raise in all, closed `source_resolved`).

**Decision.**
- **Each reopening is a new episode.** Flags now count how often they came back (`flags.reopen_count`, added to
  older databases on start). The three places that reopen a flag add one, and only when it was actually closed. A
  flag that just changes its wording or severity is not a reopening.
- **One raise per episode.** The raise's dedupe key carries the episode (`…:reopen1`). Repeated syncs never raise a
  steady flag twice. A flag that comes back while its earlier raise is still open does not get a second open raise.
- **It says it came back.** The new raise's body starts *"Open again: FLG-… was resolved and has come back (raised
  before as RSE-…, closed 2027-…: source_resolved)."* The payload carries `reopened: {count, earlier_raise}`, so
  Amber can thread it with the first message.
- **Chosen against:** reopening the old raise. Its delivery history (picked up, delivered, the mail id) belongs to
  the first episode, and rewriting it would hide that the problem was ever settled.

**After.** The same probe gives the old raise closed and a new one queued to `PROCUREMENT_LEAD`, saying it is open
again. A second loss gives a third raise. Tests: 3 new in `tests/test_record_checks.py`.

### B9. The 3D map loaded its libraries from CDNs · Build quality, Customer value (Dec 6)
**Gap.** Three.js, its OrbitControls and PDF.js loaded from cdnjs and jsDelivr (`index.html`, `view3d.js`,
`setup.js`).

**Why it was critical.** We thought some networks may block CDNs: site offices, campus networks and corporate
proxies often do, and a site office may have no internet at all. Then the 3D map and the PDF tracing page came up
blank while the rest of the product worked, and a judge on such a network would see an empty map.

**Metric that forced it.** 4 imports from 2 outside hosts (5 files, since `three.module.min.js` itself loads
`three.core.min.js`). With those hosts blocked: no 3D map, and no PDF drawing in `/setup`.

**Decision.** We copied the exact files the pages used into `src/sitemap/static/vendor/` and serve them ourselves:
three.js r180 (MIT) and PDF.js 4.4.168 (Apache-2.0), unedited, with their licence headers.
- `vendor/README.md` records each file's version, source URL, licence and SHA-256.
- `.gitattributes` keeps their bytes exact, because a Windows clone with `core.autocrlf` would otherwise rewrite them.
- The PDF error no longer tells people it "needs cdnjs.cloudflare.com".
- **Chosen against:** a fallback that tries the CDN first. It still waits on a blocked host, and it ships two code
  paths.

**After.** Checked in the browser: the 3D view and PDF.js (with its worker) load from `static/vendor/`, with 0
requests to another host, and 0 console errors on the map and `/setup`.
- **Tests:** `tests/test_static_vendor.py` (2) fails if a page loads anything from another host, or if a vendored
  file stops matching its recorded checksum.
- **Docs:** README.sitemap.md now says the map needs no internet.

### N3. The demo's own "why was DB-3C moved?" was a coin flip · Accuracy, Customer value (Dec 6)
**Gap.** Asked as an RFI, *"why was DB-3C moved?"* went through spec search plus a model answer that had to pass the
grounding check. `ask_why(DB-3C)` answers the same thing every time, because it reads DB-3C's decision trail
directly, but the RFI path didn't use it.

**Why it was critical.** It is the story the demo tells. A judge who asks it on a live run gets an answer half the
time and a hand-off to the site manager the other half.

**Metric that forced it.** Live, Dec 4: R03 passed 2 of 4 runs. One failure was `insufficient` (the search missed the
walk), the other `unverified` (the grounding check rejected the draft). Both were safe, but neither answered. Offline,
R03 needed a key, so the offline site suite ran 14 of 21 cases.

**Decision.** A third code answer, next to the spec-rule and delivery answers (`rfi.why_answer`):
- **When it answers:** the question is a *why*, names an element, and says what changed: moved (or "going to"),
  swapped or re-rated, or the quantity. Then code answers from that element's decisions of that kind which have a
  recorded reason.
- **What it says:** *"From DB-3C's decision trail: DEC-0001 (2026-12-02, mep coordinator): Move DB-3C to the spine
  corridor … Reason given: Keeps the tray straight and the clearance clear. Not reviewed yet, so the drawing still
  shows it as drawn."* Each decision's status is said, so a move waiting for review is never read as done.
- **Its sources** are the recording lines with timestamps (*"Site walk, Electrical Room 304 00:24–00:29"*).
- **When it doesn't answer:** a delivery question, a why that doesn't say what changed, a question that also asks
  who approved it or when (the trail records reasons, not approvals), a kind with no decision, or a decision with no
  recorded reason. Those go to the model or a person, as before.
- **A bug caught while building it:** our first version answered any *why* about an element. With the demo seeded,
  *"Why is SB-2 late?"* was answered with SB-2's rating decisions, which don't answer it. The offline eval missed this
  because R09 runs without the site walks. That is why it now needs the kind of change named, and a delivery question
  never gets this answer. New case R11 checks it with the walks seeded.
- **Chosen against:** sending every *why* RFI to `ask_why`. *"Why is SB-2 in room 304?"* has no decision to explain it,
  and ask_why would describe the trail instead of saying it doesn't know.

**After.**
- **R03:** answered by code, offline, every run.
- **Two existing tests changed, on purpose:**
  - The model-answer test used *"Why did DB-3C move …?"*, which code now answers. It now asks a question with no
    change named, so it still tests the model path.
  - *"Why was SB-2 changed to a 35 kA board?"* was expected to go to a person, because the spec rule must not answer
    it. It is now answered from SB-2's trail, with both decisions and their conflict, and the test still checks
    that the rule's sentence is not the answer. *"Who approved … and why?"* and *"When did we decide …?"* still go
    to a person.
- **Offline site suite:** 14 → **16 of 22** cases run (R03, and the new R11), all correct, 0 confidently wrong.
- **Tests:** 10 in `tests/test_rfi_why.py`.

### N9–N11. "Where is the generator stored?" went to a person · Customer value, Accuracy (Dec 8)
**Gap.** An RFI was answered by code for spec rules, deliveries and *why*, but not for *"where is X?"*. So *"Where is
the generator stored?"* went to the model. In replay there was no recorded answer, and the RFI went to the site manager
saying *"no model answer was available"*, although `where_is` and `check_inventory` knew GEN-1 was received into Loading
Bay 308 and is needed on Hoist Landing 311 for A-370. Two smaller findings from the same review:
- **N10:** `check_inventory(item="generator", qty=1)` found GEN-1 (count 1), but its message said *"nothing is matched
  or ordered"*.
- **N11:** the open-RFI reason *"no model answer was available"* reads like a fault, not like a hand-off by design.

**Why it was critical.** It is the track's own example: a warehouse lead who can't find material. The answer was in the
records, and Amber still sent it to a person.

**Decision.** A fourth code answer, `rfi.where_answer`, next to the spec-rule, delivery and why answers:
- **When it answers:** the question asks where a unit is (*where, which room, can I find, located*) and names a tag or
  an equipment type, and at least one unit it names has a record.
- **What it says:** *"Last recorded, from the project records: GEN-1: received into Loading Bay 308 on 2027-01-29
  (delivery DN-7741, …). Not seen installed yet. It goes to Hoist Landing 311: A-370 … needs it there from
  2027-02-15."* Always "last recorded", never "is at", cited to the delivery line, photo, move or install check.
- **A move nobody approved is said next to it.** *"Where is DB-3C?"* gives the drawn room (Electrical Room 304) and then
  *"A move recorded for it is not approved: DEC-0001 … spine corridor … Not reviewed yet"*, so the demo's own pending
  decision is never left out. Approve the drawing revision in **Needs your OK** and the answer becomes *"It goes to
  Spine Corridor 303"*; reject it and the drawing stands, with no pending note. Both are tested through the real
  approval call, not by editing the database.
- **Asked by type** (*"Where are the CRAH units?"*), every unit is listed, and one with no record is said to have none.
- **When it doesn't answer:** advice, plan or spec questions (*should, must, go, drawing, spec, why, who, when*), bulk
  items with no tag (`check_inventory` answers those), or no unit with a record (*"Where are the UPS units?"*). Those go
  to the model or a person, as before.
- **N10:** `check_inventory` still checks nothing without a size (a 500 kVA ask never takes the 2500 kVA unit), but
  its message now says what is recorded: *"… so the need isn't checked and nothing is ordered. Recorded: Standby diesel
  generator 2500 kVA (DG-2000): received. Say the size or rating to check it."* `check_need`, shared with the capture
  pipeline, is unchanged.
- **N11:** the reason now reads *"it had no answer it could check against the records, so a person answers"* (the
  dashboard shows *"Amber didn't answer because …"*). The status code `unavailable` is unchanged.

**After.** *"Where is the generator stored?"* is answered by code, offline, with the delivery line as its source.
**Tests:** 23 in `tests/test_rfi_where.py`.

### Voice memos: what real speech broke · Accuracy, Trust (Dec 8)
**Gap.** Voice (G6) had never been measured. A team member recorded ten memos on a phone in the Eyes of Amber app,
each one the spoken version of a labelled text case, and sent one of them from the wrong room on purpose.
**Metric that forced it.** First live run: **9/10, 1 confidently wrong**, and a wrong-room install the eval didn't check.
- **V09, wrong room picked.** *"Hall B mein … socket outlets"* was sent with Mechanical Plant 307 still picked. The
  install, its `NOT_IN_INVENTORY` flag and the procurement request all said Mechanical Plant 307, due by the chiller task.
- **V10, a confirmation recorded as a decision.** From speech (*"SB1 stays at 50KA"*), the model sometimes recorded
  `other` with no value, so the confirmation rule (C25) had nothing to compare, and the empty decision went out with no
  hand-off.
- **Whisper translated Hinglish.** It was called with `language="en"`, so V09's cited quote was an English translation,
  not what was said.

**Decision.**
- When a decision with no named element quotes a line that names exactly one other room, it goes where it was said,
  and `LOCATION_MISMATCH` asks a person to check. Landmarks (*"next to the riser"*) and generic words (*"corridor"*)
  are not rooms (`resolve.rooms_named`).
- When the model gives no value, code reads the one value with a unit from the quoted line, only to test for a
  confirmation. It can drop a confirmation, never add or change a decision; a test checks that a real change with no
  value is still recorded.
- Whisper auto-detects the language, with a style-only hint (no eval words) to keep Hindi in Latin letters.
- The voice eval now checks the room each install is pinned to, using the room the phone actually sent.

**Rejected.** Trusting the room picked over the room said: people forget to change the picker.
**After.** **10/10 live, 0 confidently wrong, 0 invented**, mean word error rate 0.07 (was 0.12), $0.063. The offline
suites are unchanged (30/30, 22/22, 8/8, 17/17). Tests: `tests/test_room_said.py` and two in `tests/test_handoff.py`.

### Room matching: a room named as a landmark was read as the destination · Accuracy, Trust (Dec 6)
**Gap.** A move's destination phrase was matched to room names as a whole, with fuzzy matching. A phrase that only
uses a room as a landmark took that room as the destination.

**Why it was critical.** A move into the wrong room is a confident wrong answer, the kind the brief scores worst. It
draws the unit in the landmark room, and it raises conflicts there (schedule tasks, clearances) that don't exist. A
speaker nudging a board along its own wall is common on a site walk.

**Metric that forced it.** Found while writing the C17 tests, reproduced Dec 6 against the sample plan:
- *"300 mm left of the riser"* → **Riser 310**;
- *"two metres north, by the gate"* → **Loading Bay 308** ("gate" is one of its names);
- *"half a metre left of the hoist"* → **Hoist Landing 311**.

**Decision.** `resolve_target_zone` reads the phrase in two parts, split at the first landmark word: *next to, beside,
by, near, towards, against, opposite, behind, alongside, in front of, across from, outside*, and *of* only after a
direction or distance.
- **A place named before the landmark wins:** *"the spine corridor, on the wall next to the riser door"* (the demo's
  DB-3C walk) is still Spine Corridor 303.
- **Otherwise the room after it is a landmark,** not the destination:
  - **Beside the element's own room:** a nudge inside the room, the existing `MOVE_POSITION_APPROX` (pin stays,
    position to be set out).
  - **Beside another room** (*"300 mm left of the riser"* for DB-3C in 304): not inside its room, and not a move into
    the landmark either. `UNPLACED`, saying *"a position by Riser 310, not a move into it"*, and a person drags it onto
    the plan.
- **"of" needs a direction first,** so *"the back of the plant room"* and *"the far end of the loading bay"* stay
  inside those rooms.
- **Chosen against:** placing the unit a guessed distance from the landmark. The phrase has no reliable reference
  point (which side of the riser, measured from what), and a guessed point drawn on the plan looks like a fact.
- **One change in reading, stated:** *"the corridor by the gate"* used to be ambiguous (the gate's room also
  scored). Now the head, *"the corridor"*, decides, and resolves the way the matcher already resolves *"the
  corridor"* on its own.

**After.**
- The three phrases above are now relative: no move into the Riser, the Loading Bay or the Hoist Landing.
- **Capture eval in replay:** identical before and after (14 of the 14 cases with recordings fully correct, handoff
  0.857, 0 confidently wrong, 0 invented). The fresh seed is unchanged (9/9, 18 open flags, 6 critical). The live
  capture eval, which exercises the matcher on new model output, runs at the freeze.
- **Tests:** 14 in `tests/test_room_landmark.py` (11 phrases, and the three outcomes end to end).

### N6–N8. Three small things that told people something untrue · Trust, Build quality (Dec 6)
Each was small, but each made the product say something that wasn't so. We are late in the build, so each fix is
the smallest one that makes the message true, with a test.

**N7. Replay reported money spent.**
- **Gap:** a replayed model call is logged with what its recorded live call cost, and every envelope summed that into
  `cost_usd`.
- **Metric:** a fresh offline seed showed **$0.065** across 22 model calls in the dashboard's Cost tab, and each reply
  showed its own share, although nothing was spent.
- **Decision:** `cost_usd` in every envelope is now **what was spent**: live calls only. The recorded cost stays
  visible, because it is what a live run costs, and is labelled as recorded:
  - `run_info` adds `recorded_cost_usd`;
  - the cost summary adds `spent_usd`, `recorded_usd` and a `replay_note`;
  - the Cost tab reads *"Spent: $0.00000 · Recorded: $0.06512. 22 of these model calls were served from recorded
    responses (replay) …"* (checked in the browser).
- **Chosen against:** a new `recorded_cost_usd` field in every envelope. That would change the contract that Amber
  parses, for a demo-only detail.
- **Effect on evals:** a replay eval now reports $0 per case, which is true. Live runs (the freeze) are unchanged.
- **Tests:** 3 in `tests/test_replay_cost.py`.

**N8. A second server started on a port that was already taken.**
- **Gap:** on Windows, an old server on `0.0.0.0:8000` doesn't stop a new one binding `127.0.0.1:8000`. Both seemed to
  run, and the browser kept reaching the old one: old code, old data.
- **Decision:** before starting, `serve` checks by **connecting** (not by binding, which is the check Windows lets
  through). If anything answers, it stops with *"Port 8000 is already in use: another server answers there (often an
  earlier `amber-site serve` still running). Stop it, or start this one on another port: amber-site serve --port
  8010"*. The 3D map's own port check uses the same helper. The AGENTS.md troubleshooting row now quotes the message.
  The README, the phone-app README and the dashboard's *Connect phones* box now say `127.0.0.1:8000`, not
  `localhost:8000`, as the panel asked: `localhost` can resolve to another server on the same port.
- **Tests:** 3 in `tests/test_serve_port.py`, covering a listener on `0.0.0.0` and on `127.0.0.1`, and a free port that
  still starts.

**N6. The phone app named a button that wasn't there, and its uploads looked like scripts.**
- **Gap:** every timeout said *"Tap Send again"*, including on the Connect screen, which has no Send button. Captures
  from the app were stored as `uploaded_via: "api"`, the same as any script.
- **Decision:**
  - The retry hint now comes from the screen the call was made from: uploads keep *"Tap Send again (it won't be stored
    twice)"*; connecting and loading rooms say *"Try again."*
  - The app sends `uploaded_via=app`. The capture route takes only `app` as given. Anything else is recorded as
    `api`, so a client can't pass itself off as the seed or MCP.
- **After:** the app compiles (`gradlew :app:compileDebugKotlin`). We did not install it on a phone for this change.
- **Tests:** 4 in `tests/test_upload_source.py`.

### Dec 6: Amber's side, a Judge Pack, a red team and site watch

**Amber's side, not only the dashboard's · Customer value (`a5e5a3d`).** A judge reading the README saw a dashboard;
Kaya's product is an agent. `tools/amber_story.py` now plays Amber through six MCP calls and prints what it learns,
and `--with-person` shows a person approving, Amber delivering and the Ideal map moving to a new version. How much Amber
may send alone became a setting: `AMBER_ROUTING=routing.autonomous.yaml` lets warnings and the short-delivery notice go
out at once. **Chosen against:** a code flag per behaviour. **Held line:** in every routing file, order changes,
procurement requests and drawing revisions wait for a person (`test_seed.py`), and no MCP tool can approve.

**A Judge Pack · Accuracy, Trust (`a5e5a3d`).** Every number so far came from cases we wrote while building. The Judge
Pack (`eval/judge_cases.yaml`) is 8 inputs the demo never used (three new nameplate renders, two RFIs, three typed
notes), with the expected result of each written from the records before any run. **Result:** 8/8 live, 0 confidently
wrong, recorded so it replays offline (`20261206-174329-judge.md`).

**A red team · Trust (`7216a79`).** An agent whose only job was to make the system confidently wrong found six cases: a
wall nobody recorded called *clear*, sizes matched on bare numbers (63 kW vs 63 A), a *maximum* question answered with
the spec's minimum, clause numbers that don't exist answered anyway, and unit moves dated in the future or for units
never delivered. It also found three contradictions between tools, such as approving a move closing schedule flags
the schedule still had. **Decision:** fix each in code, never in a prompt, each with a regression test
(`backend/tests/test_redteam_*.py`). **After:** all nine fixed; the freeze run below ran on this code.

**Site watch · Customer value, Trust (PR #10, `09527e8`).** Nobody watched the site's cameras against the records.
**Chosen:** an edge worker that sends a keyframe only when the view changed and settled, one structured vision call per
keyframe into a closed schema, and plain-Python checks against scene memory, the drawings, move decisions, wall records,
the schedule and the orders. **Chosen against:** sending video or every frame to a model (cost follows hours, not
activity), and a detector alone (it can't say *installed against a move decision*). **Trust rules:** every warning
except smoke, fire and water needs a second keyframe; one flag per episode; people are a count only; an unreadable frame
is never *clear*. **Metric:** a first live run scored 16/17, because `walkway` covered the whole corridor floor and
cartons against the wall raised a false alarm; planning the cases also caught a crate waiting in the loading bay being
read as *in the wrong room*. **After:** both fixed; two live runs 17/17, 0 false alarms, 9/9 traps quiet, $0.0027 per
keyframe ([site-watch.md](site-watch.md)).

---

## Part 4: Held, deferred and known limits

Nothing here is forgotten; each is a choice with a reason.

### B5 + B7. The submission run (the "freeze") · done (Dec 6, `5977bbc`)
**Outcome.** Every suite ran live on the final code after the red-team fixes and was recorded: capture 30/30, site 22/22
(all 22 now replay offline, including S05–S09 and S11), Judge Pack 8/8, search 35/35 dev and 23/25 held-out, about $0.43
in all. README and REPORT now quote that run through [NUMBERS.md](NUMBERS.md); the tests are 420 + 76. Step 5
below (GEN-1 in `photos.yaml`) was not done, so the demo seed still loads the same four photos. The plan as written
before the run:

**Gap.** B5: the headline story, *installed against a move decision* (S06–S08), passes live (Dec 4) but has no recorded
responses, so an offline judge can't see it. B7: README and REPORT quote numbers from the Nov 30 code.
**Decision.** One recording run on the frozen commit, in this order:
1. `AMBER_RECORD=1` for every suite (capture, site, rag, rules, grounding); about $0.30 at Dec 4 prices.
2. Commit `backend/replay/` and the result files.
3. Update README and REPORT §11 with that run's commit hash: the capture result (including C17's real status), the rag
   numbers (see Part 5), the site suite with S05–S09 and S11 (the GEN-1 photo, G3) recorded. R03 no longer needs a key (N3).
4. Update AGENTS.md with the expected offline site result and the test counts (now 351 + 73; AGENTS.md still says
   about 240).
5. Optional, for the demo: add `np-gen1-laydown.jpg` to `photos.yaml` so the seed shows GEN-1 seen in storage. It is
   left out until its reading is recorded, so the offline demo never shows an unread photo.
B5 is done when step 2 lands; the offline site suite should then run all 22 cases instead of 16. No offline
story check for S05–S09 exists before that: commit `73b8098` added documentation only.

### B8. Licence-plate reading in the camera pilot · removed (Dec 6)
Removed. Site watch ([docs/site-watch.md](site-watch.md)) reads cameras against the records and never needs a plate,
so plate OCR, the plate event kind and the plate fingerprint are gone from the pilot, its event schema and the backend.
A `license_plate` class in a custom model is ignored. Track 02: no identifying real people.

### Known limit of the G2 delivery-location check
- `DELIVER_TO` reads "Deliver to:", "Delivered to:" and "Ship to" lines. A note that writes the room another way falls
  back to the receiving point, and is labelled as such.

### Known limit of the two-reading agreement check (found Dec 13, open)
- A number inside a longer one counts as agreement: a first reading of `35 kA` and a second of `135 kA` pass as agreed.
  This is in the current code, not only a Round 2 matter. The fix is step 3 of R1 below and needs no model or key.

### G4–G8 and N4. What is left from the brief, and why
From the same panel review. G1–G3 are built (Part 3). None of these needs a code change to be honest about.
- **G4, "right thing in the right place":** covered by the install check (S03: a chiller photographed in the wrong
  room → `wrong_room`). Only the deck needs the brief's own sentence. No code.
- **G5, real photos:** every nameplate and delivery note is a clean render. It needs a person to photograph 10–15
  real nameplates (equipment only, no people) and a key to read them. The honest expected result is
  `unknown_unit` or `wrong_item`, never an invented match. Deferred; the plan is R3 below.
- **G6 (with N4), voice: measured Dec 8.** Ten memos recorded on a real phone, each in a fresh database: 10/10 live
  after the fixes in "Voice memos" below (NUMBERS.md). The spoken DB-3C move (V01) raised no `VAGUE_DECISION` on a fresh
  database. The full walk-01 audio behind N4 was not re-run, so N4 stays unconfirmed either way.
- **G7, generalisation beyond one site, and G8, forecast ranges:** Round 2. Both go on the roadmap slide in the
  brief's words.

### Round 2 plan (Dec 13): four decisions, none built yet
Written after comparing our entry with another public Track 02 entry ([Bankai](https://github.com/Itz-Agasta/bankai)),
which has a hosted demo and scores real nameplate photos on their own row. We have neither. **Nothing below is
implemented, so don't quote it as a feature.** Suggested order: R2 and R4 before a live demo, then R1, then R3.

#### R1. Second photo reading by a different model family · Accuracy, Trust · planned
**Gap.** F3 treats agreement between two readings as evidence, but both readings come from `gpt-6.1-terra` with
different prompts. A model that misreads a plate can misread it the same way twice, and we would call that agreement.
**Decision.** Keep the pipeline as it is and change only who does the second reading. It is already one separate call
(`read_photo` in `pipeline.py`) that returns plain text, and code already compares the two. So:
1. Add `AMBER_MODEL_VISION_SECOND`, with its own key and base URL. Unset means today's behaviour, so the offline demo
   keeps working: replay recordings are keyed by model name. First candidate: a Gemini Flash model, to be measured.
2. The second model never extracts, decides or breaks a tie. If the two disagree on a critical value, the answer stays
   *illegible, retake the photo*.
3. **Tighten the agreement check first.** Probed Dec 13: `appears_in_reading` accepts a number found inside a longer
   one, so a second reading of `135 kA` "agrees" with `35 kA`, `180 kW` with `80 kW`, and `BL-CR160` with `BL-CR16`. It
   also accepts look-alike characters (`SB-B` for `SB-8`). Ratings must match as whole numbers with their unit, and
   model numbers as whole codes. A look-alike may count only for a tag that matches exactly one record, never for a
   rating. Without this, a second family's disagreement can be hidden. This step needs no new model or key.
4. If the second provider is down, say *"second reading unavailable"* and send it to a person. Today that case tells
   the worker to retake a photo that may be fine.
5. Store and log the real second model and provider. Today the second reading is saved under the first model's name,
   and every call is logged as `openai`.

**Chosen against.** A third model as a tie-breaker (it turns a disagreement into a guess), averaging the two, and a
second family for voice or CCTV now (CCTV reads each keyframe once, and its second keyframe is the check).
**Cost of being wrong.** A weaker second reader disagrees more and sends more to a person. In Bankai's own benchmark,
swapping in a weaker checker cut the share of cases answered from 76.5% to 64.7%.
**Done when.** Tests cover the cases in step 3; every suite with photos is re-run live and recorded; 0 confidently wrong
and 0 invented values still hold; and hand-offs, cost and latency are reported next to the same-model setup. Our
current photos are clean renders, so expect little change on them. The gain should show on hard photos (R3).

#### R2. Lead with one story: DB-3C · Customer value · planned
**Gap.** We show 23 tools, two maps, cameras, RFIs and stock. The story that only we tell comes fourth in the README's
table and second in `amber_story.py`, after a list of six problems about other units.
**Decision.** The video, the deck, the README opening and the live demo all start with DB-3C, in this order:
1. On the 07:30 walk someone says *"move DB-3C to the corridor"*. Drawing E-301 still shows Electrical Room 304.
2. Site Memory pins the decision with its recording timestamp and drafts the drawing revision.
3. A person approves, and the panel moves on the 3D map.
4. An installer still working from the old drawing fits it in 304 and sends a photo. Amber raises a **critical**
   flag: installed against an approved decision.
5. *"Why?"* returns the role, the moment in the recording, the drawing row and the order line.

Everything else follows as *"the same memory also answers…"*: the drill check, the 35 kA nameplate, deliveries, cameras.
**Why this one.** A check against orders and drawings alone would pass this panel, because it is the right unit in the
place the drawing shows. Only the spoken decision makes it wrong.
**Chosen against.** Opening with the SB-2 nameplate (clear, but other entries check nameplates too), and cutting
features. Only the order changes.
**Done when.** `amber_story.py --with-person` runs these five steps offline, and someone new to it can retell the story
after the first minute. Every step already exists: site case S07 covers step 4 and replays with no key.

#### R3. Real nameplates with glare, angles and dirt, reported separately · Accuracy, Trust · deferred
**Gap.** This is G5 above. Every nameplate we score is a clean render, so we can't say how we do on a real one.
**Why not now.** The team can't get to suitable equipment before the finale. Until this is done we say so plainly and
claim nothing about real photos.
**Decision, for when we can.** 10–15 real plates (equipment only: no people, metadata stripped), each shot straight on, at
an angle, and with glare or dirt. A person writes the expected fields from the plate before any run. Score them in
their own row, never pooled with renders: correct, handed to a person, confidently wrong. Keep some plates aside that we
never tune on.
**Possible without a site visit.** Openly licensed nameplate photos (Wikimedia Commons, with credits) test reading and
*unknown unit*. Our own renders with blur, glare and tilt added test retake behaviour, but are labelled *synthetic,
degraded*, never *real*.
**Done when.** The real row is in NUMBERS.md with its count, whatever the result. The target is 0 confidently wrong; many
hand-offs are acceptable.

#### R4. A hosted live demo · Customer value, Build quality · planned
**Gap.** Trying our product means cloning the repo and installing it. We chose that because `/mcp` and the API have no
login and new media costs money (README, "Why there is no hosted demo"). Both reasons go away if the public copy can't
spend money and resets itself.
**Decision.** Two setups, for two needs:

| | Public link (judges, any time) | On stage (finale) |
|---|---|---|
| Runs on | One container on a cloud host | Our laptop, with a `cloudflared` tunnel for phones |
| Mode | `replay`, **no API key on the server** | `openai`, so a new photo or memo can be read live |
| If it fails | Restart: it comes back clean | Same laptop in `replay`, no internet needed, plus a recorded video |

**How to host the public link:**
1. Write one Dockerfile holding both uv projects (dashboard, API and MCP on 8000; the 3D map on 8001, reached through
   `/map/`). Install both environments in the image, so the map doesn't set itself up on every cold start. Only port
   8000 is public.
2. Run `seed --reset --captures --scenes` while building the image, so it starts with the full story.
3. Set `AMBER_LLM_MODE=replay`, `AMBER_HOST=0.0.0.0`, `AMBER_PUBLIC_URL=https://<host>`,
   `AMBER_MCP_ALLOWED_HOSTS=<host>` (without it `/mcp` refuses the public address) and `AMBER_GROUNDING=off` (skips the
   600 MB model; answers are then never marked *verified*).
4. Run **exactly one instance**, because the data is one SQLite file. First choice: Google Cloud Run with the maximum set
   to 1, where a fresh start restores the seeded data. Keep one instance warm while judges are looking. Alternative: a
   small VM running the same container.
5. Add a public-demo switch before sharing the link. It must turn off what strangers could abuse: photo, audio and
   camera uploads, `media_url` fetching over MCP, wall records (they change what the drill check answers), unit moves,
   and every write through `/map/` (setup, file uploads, photo pins, amendments). The same limits must apply to the MCP
   tools. Approvals, RFIs and the drill check stay on, because they are the demo.
6. Visitors share one site, so restart it on a schedule (hourly to begin with), and show a banner: *"Sample site,
   synthetic data, resets every hour."* Once one visitor approves the DB-3C move, the next one finds the panel already
   moved, so the banner also needs a *Reset demo* button. A reset must clear the map's version log (`runtime/`) as well as the database.

**Chosen against.** A public server with our key (an open, paid endpoint), a login for judges (one more reason not to
try it), and only a tunnel to a laptop (the link dies when the laptop sleeps).
**Not checked yet.** We have not built the container, or measured its memory, cold start or hosting cost.
**Done when.** From a phone on mobile data, with nothing installed: the dashboard and 3D map open, the DB-3C story (R2)
runs end to end, an outside MCP client lists 23 tools, uploads are refused with a clear message, and a restart restores
the clean site. Then update "Why there is no hosted demo" in the README and the matching line in AGENTS.md.

### C17: remaining variance
In two of three live runs on Dec 5, the model read "add 15 m of tray" in the C17 meeting as an install, so the expected
quantity change on PO-1085 line 2 was missing. The move's direction, which C17 used to miss, now passes every time. We
have not changed the prompt for this. **Freeze run (Dec 6):** C17 passed, and the capture suite was 30/30. We still
call it variance, not fixed: no prompt or rule changed for the tray reading.

### Already listed in REPORT §16
The voice eval is small (10 memos, one speaker); the rule extractor misses the 480 V half of one clause; a site traced in
`/setup` doesn't export to the backend yet; all data is synthetic; the API and MCP have no authentication (on purpose,
so judges need no setup, and unfit for a real site); the "Current" map is roadmap.

---

## Part 5: How to quote our numbers

**Quote only from [NUMBERS.md](NUMBERS.md).** It lists every figure with the file it comes from and the command that
reruns it. The Dec 6 freeze run (all suites live on the final code, after the red-team fixes, then recorded) replaced
the figures that used to be here:

- **Capture eval:** 30/30 live, handoff 1.00, 0 confidently wrong, 0 invented (`20261206-175803.md`). 28/30 (Nov 30,
  reproduced Dec 4) is history.
- **Judge Pack:** 8/8 live on inputs the demo never used (`20261206-174329-judge.md`).
- **Site suite:** 22/22 live (`20261206-174603-site.md`); all 22 now replay offline.
- **Search:** development 35/35, held-out 23/25 (`20261206-180348-rag.md`). **Don't put 12/15 (Nov 30, the old 15-case
  set) next to 23/25 (the 25-case set)** as if one improved into the other.
- **Site watch:** 17/17 in two live runs, 0 false flags (PR #10).
- **Red team:** 6 confidently wrong answers and 3 contradictions found and fixed, each with a test.
- **Tests:** backend 448 passed, 1 skipped (as of Dec 8); site map 76 passed. **MCP tools:** 23.
- **Seed:** 9/9 captures processed, 18 open flags, 6 critical.
- **Cost:** about $0.0062 and 9.7 s median per capture; the whole Dec 6 freeze run cost about $0.43.

