# Site Foresight: design decisions

Each entry: **context → decision → why → alternatives rejected**. Written during the build (Dec 16, 2026) by the agent
that built it, because nobody was available to ask. Where the brief left a choice open, the reasoning is here. Numbers
quoted here come from [EVALUATION.md](EVALUATION.md).

---

## D1. A small learned transition model with RSSM-style ideas, not JEPA and not a neural RSSM (for this build)

**Context.** Site Foresight has to imagine a site's next weeks under each option, step by step, and explain each step
in site terms ("the conduit material arrives about 21 Dec, the conduit finishes about 26 Dec, the screed starts 24 Dec").
**Decision.** A transition model over a few decision-relevant variables per task (progress, material arrival, crew,
slip), conditioned on the action through the state it changes, with an ensemble for epistemic uncertainty and a
two-part residual (persistent per task, day-to-day) for aleatoric uncertainty. It is *inspired by* the RSSM in
DreamerV3 (Hafner et al.) and World Models (Ha & Schmidhuber): action-conditioned steps, a stochastic part sampled once
per imagined future (our persistent residual, like the latent *z*), planning by imagined rollouts.
**Why.**
- Every imagined step must be readable. RSSM-style models can decode each step to real fields; JEPA predicts an
  abstract embedding and needs a decoder bolted on to say "step 4: delivery late".
- JEPA's main gain (not wasting capacity on unpredictable pixel detail) doesn't apply to a few structured fields.
- We borrow one JEPA / TD-MPC2 lesson: model only what the decision needs, not every column of the site log.
- In the terms of *Agentic World Modeling* (one of the papers in the brief), the model is an **L1 predictor** (one-step transitions)
  composed into an **L2 simulator** (multi-step, action-conditioned rollouts that respect domain laws: the trade
  rules and the covers graph are code). **L3** (the model revising itself from new evidence) is roadmap.
**Rejected.** A full neural RSSM: no real logs to train it on, and it would not train reliably overnight. JEPA: see
above. An LLM as the world model: it can't be measured or calibrated the way a trained model can, and it breaks the
repo's rule that the LLM never decides (D9).

## D2. Gradient-boosted ensemble (scikit-learn HistGradientBoosting), not LightGBM

**Context.** The brief asked for LightGBM if it installs cleanly, else scikit-learn's HistGradientBoosting.
**Decision.** scikit-learn `HistGradientBoostingRegressor` / `Classifier`, 5 members each.
**Why.** scikit-learn was already in `uv.lock` (pulled in by an existing dependency), so the only change is declaring
it directly: no new wheel to download, nothing to compile. LightGBM on macOS needs `libomp` from Homebrew, a real
failure mode on a judge's laptop. The two algorithms are the same idea (histogram gradient boosting); on about
70,000 progress rows and 36,000 delivery rows there is no accuracy reason to prefer either. Training takes about
17 minutes on this build's 4-core machine while it was busy with other jobs (1,012 s measured); the retrain after D27 took 9 s on the same 4-core machine when idle (`results/train_metrics.json`).
**Rejected.** LightGBM (install risk), a small GRU (slower to train, harder to explain, no gain on these features).

## D3. Irreversibility is a cost, not yes/no

**Decision.** Every `covers` pair has a reversal cost in `rules/reversal_costs.yaml`: money, days, method, disruption
and the assumption behind it. A pair with no rate falls back to a deliberately *not small* default (₹1,00,000, 4 days)
and is labelled "default rate". The cost charged is the **outermost** layer that went on before the buried work was
finished: tiling over a screed that buried unfinished conduit costs the (conduit, tiling) rate.
**Why.** Tiling over missing conduit is not impossible: you can surface-run it, cut a chase or lift tiles. A sharp
judge would attack "impossible". The output says "≈ ₹85,000 and 4 days to put right", and a test checks the word
"impossible" never appears in any report.
**Rejected.** A binary "blocked" flag (overstated); one flat rework cost (hides that each layer makes it worse).
**Note.** All rates are placeholder planning assumptions in INR (currency set in the file). They must be replaced by
the client's own rates before real use.

## D4. Coverage, and "unknown → scan it, never clear"

**Context.** `schedule.csv` has no predecessor links. A missing dependency would make a naive model say "no
conflict", which is worse than saying nothing.
**Decision.** A task's dependencies are *known* only if the rule library recognises its trade, or the schedule or a
person gave it a link. Every room reports "Dependencies known for k of n tasks". A covering task is **CLEAR** only if
everything under it is verified done **and** its room's coverage is complete **and** something is recorded under it
**and** no unconfirmed suggested link points at it **and** any layer it normally sits on (`requires_any`, e.g. tile
on screed) is in the schedule. Otherwise it is UNVERIFIED (or HOLD if known work under it is unverified).
**Why.** It is the same rule as Amber's drill check (`walls.py`: a wall with no record is `unknown`, "scan it", never
`clear`). The room-level rule is deliberately conservative: an unrecognised task could be anything, including
something under the floor.
**Rejected.** Per-task coverage only (an unknown task next to the tiling could be the thing under it). Treating "nothing
recorded under it" as clear (absence of a record is not evidence).
**Tests.** `test_foresight_gate.py`: remove a dependency → UNVERIFIED; make each task in turn unrecognisable → no room
with an unknown task is ever CLEAR; a dependency loop → its tasks become unknown.

## D5. Self-reported 100% is not verified

**Decision.** Only a person's verification (`verified_by_role` in the state file, or `site-foresight verify-task`)
counts as done for the gate. A task reported at 100% but not verified keeps the HOLD; the forecast says "reported
finished but not verified: verify before the screed starts; no other action needed" (Room 202 in the demo).
**Why.** The cost of a wrong CLEAR is burying unfinished work; the cost of a wrong HOLD is a short inspection.
**Rejected.** Treating progress ≥ 100% as done (trusts the least reliable field in a site log).

## D6. Decide-by date and an option table, never just "act now"

**Decision.** For each covering task on HOLD the planner compares `do_nothing` (always a row), `expedite_material`,
`add_crew`, `hold_cover` and `resequence`, each on every day from today until the cover starts. It reports the
expected cost (10th–90th percentile), the chance of a conflict, the schedule impact and a **decide-by date**: the latest
day the best option is still within the tolerance of its best expected cost. When doing nothing is within that band of
the best, the planner recommends waiting and gives the slack ("you can wait until Tue 05 Jan 2027; deciding earlier
gains you nothing").
**Why.** Acting early isn't free (expediting costs money, an early decision can lock in the wrong choice) and waiting
buys information. Deferred actions in the rollouts are *conditional*, as a decide-by plan would be carried out: an
expedite planned for day 5 is only bought if the material still isn't there on day 5. That is where the value of
waiting comes from.
**Rejected.** A single recommended action (hides the cost of the alternative), a fixed "act N days before" rule.

## D7. Decide-by tolerance: 10%, with a ₹5,000 floor

**Decision.** "Near best" = within max(10% of the best expected cost, ₹5,000). If doing nothing is inside that band,
wait.
**Why.** Monte Carlo estimates of a few hundred futures have noise of a few percent; a 10% band keeps the decide-by
date stable from run to run. The absolute floor stops a 10% band of a tiny number (₹700 vs ₹617) from being read as a
real difference and recommending action for nothing. Both are constants in `planner.py`.
**Rejected.** A zero tolerance (decide-by date jumps between runs); a purely relative band (see the floor).

## D8. Where dependencies come from, and what a model suggestion may do

**Decision.** Edges come from (1) schedule predecessor columns (P6 / MS Project exports), (2) the trade rule library,
matched by code within a room, (3) model suggestions from documents, stored as `suggested` with the verbatim quote.
Provenance is kept on every edge (`schedule`, `rule:<id>`, `llm_suggested`, `human_confirmed`). A suggestion is
**never used to clear anything**: it counts only if a rule already has the same link (then the rule edge counts and
the suggestion is logged as corroborating) or a person confirms it (`site-foresight confirm-link`). An unconfirmed
suggestion can only make a task *more* cautious (UNVERIFIED), never less.
**Why.** The repo's architecture rule: the LLM extracts, code decides. "Covers" relations usually live in people's
heads; documents are where they leak out, so a model is useful for finding them, but not for trusting them.

## D9. The LLM's one job, and how its output is checked

**Decision.** The only model call extracts candidate links with a quote. Code rejects a proposal unless: it parses
against the schema; the relation is `depends_on` or `covers`; both task ids exist and differ; the quote appears
**verbatim** in that document after whitespace normalisation only; for `covers`, both tasks are in one room and that
room is named in the quote or its paragraph; it is not a duplicate; it does not close a dependency loop.
**Why verbatim, not fuzzy.** Amber's own grounding check is fuzzy for speech transcripts (ASR writes "35kA" for
"35 kA"). Documents are text: there is no reason to accept a paraphrase, and a fuzzy match is how a paraphrase
becomes "evidence". **Why the room check.** A real quote attached to the wrong room's tasks would otherwise pass; this
is what rejects the generic method-statement clause attached to Room 203 in the demo.
**Rejected.** Letting the model fill trade types or costs (it would then be deciding).

## D10. Providers: fixture by default, live OpenAI only when asked

**Decision.** `AMBER_FORESIGHT_PROVIDER=fixture` (default) replays responses from `<site>/llm_fixtures/<document>.json`;
`=openai` calls the model through Amber's own `llm.py` (key from `OPENAI_API_KEY`, timeouts, retries with backoff,
cost log, the repo's `AMBER_MODEL_EXTRACT` model). A failed live call logs the reason and returns no proposals; the
engine carries on with schedule and rule links. Each fixture records whether it was hand-authored or recorded, and the
SHA-256 of the document it was written for; a fixture for an edited document is refused.
**Why fixture is the default even when a key is set.** AGENTS.md: a key that happens to be in the shell silently
switched Amber's demo to paid live calls (and a bad key made every capture fail). Site Foresight should never spend
money or change its answer because of a stray key. **Why not reuse `AMBER_LLM_MODE=replay`.** Replay files are keyed
by a hash of the exact request, so they can't be hand-authored readably, and a deliberately bad fixture must be
readable to be convincing. The live path still goes through `llm.py`, so there is one place that talks to OpenAI.
**What happened in this session.** The session's `OPENAI_API_KEY` was rejected by OpenAI (HTTP 401
`invalid_api_key`; see PROGRESS.md), so no live call could be recorded. All fixtures are hand-authored and labelled;
the deliberately bad one is `rfi_017_room_301.txt.json`. `backend/tools/site_foresight_live_smoke.py` is ready for
Gurnoor to run with a working key.

## D11. Split by site, not by row

**Decision.** Train, validation and test use different synthetic sites (seed ranges 10000+, 20000+, 30000+). Ensemble
members bootstrap whole sites.
**Why.** Each task has a hidden productivity and each site a hidden supplier reliability. A row split would put day 5
of a task in training and day 6 in test, so the model would be scored on tasks it has effectively seen: inflated
numbers. Splitting by site is the honest version of "held-out data".

## D12. A hand-written simulator as layer 1

**Decision.** `simulator.py` generates synthetic sites from the trade rules and simulates them day by day with hidden
causes (site productivity, per-task factor, autocorrelated disruption, supplier reliability, crew spells). The world
model only ever sees the observable log.
**Why.** There are no real logs. A simulator gives training data *and* a ground truth to score recommendations
against (counterfactual evaluation), which real logs never could (you can't replay a real site under another option).
**Honest limit.** Everything measured is measured against this simulator: the sim-to-real gap is the first limitation
in EVALUATION.md.

## D13. Shared accounting between ground truth and planner

**Decision.** The planner's rollouts and the simulator use the same rules for when the covering crew starts (on its
programmed day, unless held or moved), what counts as a conflict, and what it costs. The action effects (lead days,
rate multiplier, standby) come from one file, `action_costs.yaml`.
**Why.** If the planner believed an action works better than the "real" site lets it, the counterfactual evaluation
would flatter it. What the planner does not get is the simulator's hidden state: it has to learn that from data.

## D14. Resequence only to a CLEAR room; no delay charged for the swap

**Decision.** `resequence` is offered only if another room has a task of the same covering trade, planned later, not
started and whose gate is CLEAR. The swap moves this room's cover later by that task's duration, costs a
remobilisation fee, and charges no delay (the other room moves earlier by as much).
**Why.** A swap that moves the crew into another room with unverified work under it would just move the problem.
**Honest limit.** The "no delay" assumption is optimistic if the other room's follow-on trades can't move up. It is
listed in every report's assumptions. The counterfactual evaluation does not include resequence (the simulator has no
notion of a second room being ready), so no number in EVALUATION.md depends on it.

## D15. Where it plugs into Amber (minimal edits to existing files)

| File | Change | Why |
|---|---|---|
| `backend/pyproject.toml`, `uv.lock` | `scikit-learn>=1.5` declared (already locked at 1.9.1); `site-foresight` script | the model; the CLI the brief asked for |
| `backend/src/amber_site/pages.py` | `room_page()` takes an optional `foresight_html` and prints it under the summary | the gate on the existing QR door brief |
| `backend/src/amber_site/api.py` | `/room/{room}` adds the Foresight card when the Foresight site belongs to that Amber project (`site.yaml` `project`) and has that room, and serves the Foresight door brief for a room the project doesn't have; new `GET /api/foresight/rooms/{room}` and `GET /foresight/room/{room}` | the door brief and an API for Amber |

Everything else is new code under `backend/src/amber_site/foresight/`, new data under `backend/demo/site_foresight/`,
new tests `backend/tests/test_foresight_*.py`, and these docs. Any failure on the Foresight side is logged and the
room brief renders without it.
**Not done (and why).** No new MCP tool: the README, NUMBERS.md and tests all say "23 tools", and adding a 24th would
ripple through docs and figures the team owns. Amber reaches Site Foresight through the REST endpoint; an MCP tool is a
small follow-up. No change to Amber's `room_brief` service result or verdict, so nothing existing changes meaning.

## D16. The demo site is separate from Amber's sample project

**Decision.** The demo lives in `backend/demo/site_foresight/` (a 3-floor block, rooms 101–302), not in
`backend/projects/alpha-l3/`.
**Why.** `alpha-l3` is Level 3 of a data centre whose schedule has no covering work, and its README, numbers and tests
depend on it staying as it is. The brief asked for a Room 204 story. The demo uses Amber's `schedule.csv` format
unchanged and adds `site_state.csv` for progress, material and verification. `AMBER_FORESIGHT_SITE` points the API and
CLI at any other site folder.

## D17. Small deviations from the brief

- The live smoke script is `backend/tools/site_foresight_live_smoke.py`, not `scripts/…`: the repo keeps scripts in
  `backend/tools/`.
- Code lives in `backend/src/amber_site/foresight/` (next to `rag/`), named `foresight` inside the package, and the
  console command is `site-foresight` as asked. The brief's `rules/` folder is a package with the three YAML files.
- Verification records a **role** (`SITE_ENGINEER`), never a name: the repo's rule for approvals applies here too.
- Dates are calendar days; working calendars (Sundays, holidays) are not modelled.
- `site-foresight reset` was added so a demo can be run twice from clean.

## D18. Only inspecting roles verify (panel review P1)

**Decision.** `trade_rules.yaml` lists `inspectors` (SITE_ENGINEER, CLERK_OF_WORKS, MEP_ENGINEER, …). A verification by
any other role is refused, in the state file and in `verify-task`.
**Why.** D5 exists so that "the electrician says it's finished" isn't enough; letting `ELECTRICIAN` verify reopened
exactly that hole (the reviewer produced a CLEAR that way). A list is explicit and a project can extend it.
**Rejected.** Refusing only the trade's own role: role names are free text, so mapping trade → role would be a guess.

## D19. Cure and test waits are gate rules, not forecasts (panel review P2)

**Decision.** A covers rule may carry `min_gap_days` (screed → tiling 7, a placeholder for "a day per mm or a moisture
test"; membrane → tiling 1, the 24 h flood test). The gate holds the covering task until the work under it has been
verified for that long and says the ready date. The forecast does not model the wait; its assumptions say so.
**Why.** Tiling two days after the screed was verified came out CLEAR: a false CLEAR. The gate is where safety lives
(plain code, no model). Adding the wait to the simulator would change the ground truth and need a retrain and a new
evaluation for a demo-day change; it is the next step.

## D20. A far-off HOLD says "normal sequence" (panel review P5)

**Decision.** HOLD stays HOLD (the door must never say CLEAR early), but more than 14 days ahead the headline adds
"Normal sequence: N days away; only needs action if the forecast shows a risk".
**Why.** A room full of red that only means "work in progress" teaches people to ignore red. A separate status would
have been cleaner but changes the three-status contract the brief set.

## D21. The demo site never decorates Amber's own rooms (panel review C1)

**Decision.** `site.yaml` may name the Amber project the Foresight site belongs to (`project:`). The card is added to
Amber's room brief only for that project. The stand-alone demo names none.
**Why.** The demo's rooms 301 and 302 have the same numbers as alpha-l3's data halls, and the card appeared on Amber's
real door briefs. Matching by room number alone mixes two sites.

## D22. Rollouts run single-threaded

**Decision.** `simulate()` runs under `threadpool_limits(1)`.
**Why.** Each simulated day predicts on small batches; OpenMP spreading those across every core made `run` take more
than 26 CPU-minutes on a busy 4-core machine instead of about 8 seconds.

## D23. Re-check date, crew mobilisation and rate sensitivity (panel review P7, P8)

**Decision.** An added crew arrives `mobilise_days` (2) after it is called, in both the simulator and the rollouts.
When doing nothing is best, the advice is "re-check by" the last day on which the slowest action (expedite lead, crew
mobilisation) could still help, not "you can wait until the day before the cover". Every forecast re-ranks the options
with the costs of acting 50% higher and reversal 50% lower, and the reverse, and says if the choice changes.
**Why.** In the rollouts an action that turns out unneeded costs nothing, so the near-best band runs right up to the
cover day; a date with no time left to act is not useful advice. The rates are placeholders, so the reader needs to
know whether the ranking depends on them.

## D24. An order-only link never clears what may be laid over it (live check, 2026-12-17)

**Decision.**
- An unrecognised task that comes after other work in its room is gated as possible covering work. "After" means
  linked after it, or planned to start no earlier. A link to another room says nothing about this one.
- Any unverified work in the same room that must finish before a covering task, but is not known to be under it,
  blocks CLEAR (UNVERIFIED, with that work named).
- The extraction prompt asks for `covers` when the later work is laid over the earlier one. The validator trims stray
  spaces in task ids and ignores the letter case of the relation. The quote is still matched verbatim.

**Why.** The first live run read "the raised floor must not be laid until the data cabling is complete" as
`depends_on`, which is true. Confirmed by a person, it made Room 302 CLEAR while the cabling was 60% done:
- `known()` counted the link, so coverage was complete;
- only `covers` edges or a recognised covering trade made a task covering work;
- so the room had "no covering work".

A schedule predecessor between two unrecognised tasks did the same, and so did an unrecognised task whose only link
was to another room (common in P6 exports). "After" never means "not over". Evaluation figures
are unaffected: the evaluation does not use the gate, and resequencing (the planner's one use of it) only becomes more
careful.

## D25. Three gate fixes from the final review (2026-12-16)

**Decision.**
- **Cure and test waits are looked up by the two trades** (`rules.gap_rule`), not from the edge's provenance. Before,
  a schedule with a `predecessors` column (every P6 / MS Project export) merged the schedule edge and the rule edge
  into `schedule+rule:R-SCREED-TILE`; the gate only recognised `rule:...`, skipped the 7-day wait, and showed tiling
  **CLEAR** the day after the screed was verified (panel finding P2, back through another door).
- **A HOLD that is only a cure or test wait renders.** The door's key line named the unverified work under the cover;
  with everything under it verified there is none, and `run`, `explain`, the door brief and the API crashed
  (`IndexError`) one step after the demo (verify the conduit, then the screed, in Room 204). The key line now gives
  the gate's own headline ("HOLD — not yet … ready from …"), and no forecast is made for such a HOLD (nothing is
  unfinished).
- **A room is CLEAR only if no unverified work that can be buried is left with nothing in that room over it.** Before,
  a room with no covering task in its own zone was CLEAR ("no covering work is waiting") with its conduit 10–40%
  done: when the screed was booked for the whole floor, had no zone, was spelled "Room 204" against "204", or was not
  scheduled yet. Such a room is now UNVERIFIED and names the work to scan. Tasks with no zone, and zone names that
  differ only in spelling, are reported as data problems. An unconfirmed suggested link in the room also blocks a room
  CLEAR when the room has covering work (it already did when it had none).

**Why.** Each one is a CLEAR (or a crash on the door) that a site would hit with ordinary data. CLEAR on a door must
mean what it says.

**What stays CLEAR.** A screed still to come over verified conduit, with no tiling scheduled, is CLEAR for the screed
gang (its own gate speaks for it); once the screed reports itself finished and nobody has verified it, the room asks
for a scan. A room whose buried work is all verified is CLEAR. The demo's statuses and forecasts are unchanged.

**Tests.** `test_the_cure_wait_holds_whether_or_not_the_schedule_has_predecessors`,
`test_the_flood_test_wait_holds_with_predecessors_too`, `test_a_hold_that_is_only_a_cure_wait_renders_the_report_and_the_door`,
`test_unverified_work_with_nothing_over_it_in_its_room_is_never_clear` (5 cases), `test_zone_problems_are_reported`,
`test_room_clear_cases_that_must_stay_clear`, `test_an_unconfirmed_suggestion_blocks_room_clear_even_with_a_clear_gate`,
`test_dropping_any_covering_task_never_leaves_unverified_work_under_a_clear_room` (a sweep over the demo) and
`test_verifying_the_screed_too_leaves_the_tiling_on_its_cure_wait` (end to end: CLI, door brief, API). 13 of the 14
fail on the code before the fix; the 14th (no predecessors column) is the control case.

**Not changed.** A floor-level screed now makes its rooms UNVERIFIED rather than HOLD: a zone hierarchy (room → floor)
would let a floor-wide covering task gate the rooms under it. That is the next step, not this fix.

## D26. Seven fixes from the final scenario walkthrough (2026-12-16)

The walkthrough drove 40+ scenarios through the pipeline, the CLI, the API and the door brief. None crashed; these
deviated.

| | What was wrong | Fix | Test |
|---|---|---|---|
| N1 | For a cover already overdue, the hold was charged standby and delay for the days before today (`k_planned` negative in `rollout.py`). Every overdue room was told to bury the work: holding cost ₹2,89,155 five days overdue against ₹67,155 when due tomorrow | Held days count from the later of today and the planned start | `test_a_hold_on_an_overdue_cover_is_charged_from_today_not_from_its_planned_day`, `test_an_overdue_cover_over_unfinished_work_is_not_advised_to_go_ahead` |
| N2 | Work under a cover that was due but has no row in `site_state.csv` ran on defaults (0% done), and the door still said "no action is needed now" | The recommendation becomes "No advice yet: … Check the work on site and record its progress before …" (`advised: false`); the options stay, low confidence | `test_no_advice_on_work_nobody_reported`, `test_advice_on_reported_work_is_marked_advised` |
| N3 | Amber's "Room not found" page put the room name from the link into the HTML unescaped (reflected XSS). Amber code, also on `main` | `html.escape` | `test_room_not_found_page_escapes_the_name` |
| N4 | A finished room with a trade the library doesn't know (Room 302) stayed UNVERIFIED for ever | Every task verified done → CLEAR, unless a cover was verified before the cure or test wait under it had passed: then "UNVERIFIED — check …" | `test_a_finished_room_is_clear_even_with_unknown_trades`, `test_a_finished_room_where_a_cover_beat_its_cure_asks_for_a_check` |
| N5 | A `verified_on` later than the site's date was accepted; checks were stamped in UTC, so one made between midnight and 05:30 in India was dated the day before (a cure wait ending a day early); a check recorded after a fixed `as_of` was silent | Future dates in `site_state.csv` are refused; checks are stamped in local time with the offset; a check after a fixed `as_of` is reported as a data problem, and its wait still counts from its real date (never moved earlier) | `test_a_verification_dated_after_the_site_date_is_refused`, `test_a_check_recorded_after_a_fixed_site_date_is_reported_and_its_wait_is_not_shortened`, `test_checks_are_recorded_in_local_time_with_the_offset` |
| N6 | An empty schedule gave no rooms and no message | Refused: "no tasks" | `test_an_empty_schedule_is_refused` |
| N7 | "3 live calls" was printed when no key was set and nothing was sent | Answered and failed calls are counted apart ("0 live calls answered, 3 failed") | `test_live_calls_count_only_answers`, `test_live_provider_failure_returns_nothing_and_never_crashes` |

13 of the 14 new tests fail on the code before the fix. The 14th (local time) passes on a machine whose clock is UTC,
as the build machine's is: it guards machines in India. The demo's statuses, forecasts and figures are unchanged, and
so is the evaluation: its covers are always in the future, where N1 changes nothing.

**Still open, by decision.** An unfinished task in another room that the schedule makes a cover wait for does not stop
the cover's room from showing CLEAR (`test_a_verified_order_only_predecessor_and_other_rooms_do_not_block`): the door
is about what gets buried in this room. A cover held for a long time can still cost more than reworking at the
placeholder standby rate, so "do nothing" can be the cheapest option while the gate says HOLD (the final review, §1 and §6).

## D27. Five fixes from the final review (2026-12-17)

| | What was wrong | Fix | Test (`tests/test_foresight_final_fixes.py`) |
|---|---|---|---|
| F1 | `amber-site seed --reset` deleted all of `backend/var/`, Site Foresight's saved forecast included. Following the demo script (`site-foresight run`, then `seed --reset`) left the Room 204 door with no options table and no decide-by date, and said nothing about it | `seed --reset` keeps `var/foresight/` (`site-foresight reset` clears it). A door on HOLD with no saved forecast says "No forecast saved yet … run `site-foresight run`" | `test_seed_reset_keeps_site_foresight_state`, `test_door_says_when_no_forecast_is_saved` |
| F2 | When the model suggested both `depends_on(A,B)` and `covers(B,A)` and a person confirmed one, the edge took the confirmed kind but stayed `suggested`, so the confirmation never counted and the room stayed UNVERIFIED for good | The edge becomes `confirmed`, provenance `human_confirmed` | `test_confirming_one_of_two_suggestions_for_the_same_pair_counts` |
| F3 | In `simulator.step()` the delivery check reused the name `d`, overwriting the day index of every later task's random draws. An action on one task changed the futures of tasks in other rooms, against the common-random-numbers fix (panel review M3) | Renamed, then the model retrained and the evaluation re-run on the fixed simulator (2026-12-17; EVALUATION.md, top). Same conclusions; finish-date error moved from a tie to slightly better than both baselines. Room 204's figures moved (expedite ₹82,200 vs do nothing ₹1,49,200), its recommendation and decide-by date did not | `test_an_action_on_one_task_never_changes_another_rooms_luck` |
| F4 | When doing nothing was the cheapest single option but the cover was likely to go on over unfinished work (material not ordered, a cover already due), the door said "The forecast says no action is needed now" next to an expected cost of ₹1,45,000 | With P(conflict) ≥ 50%, the line says "Likely to be covered unfinished … None of the single options priced here costs less at these rates. That is a money comparison only: the HOLD stays until the work is verified." | `test_likely_conflict_is_never_called_no_action_needed` |
| F5 | Work under a cover with a trade the world model was not trained on (electrical second fix, or a trade a site adds to `trade_rules.yaml`) crashed the forecast and `run` (`ValueError` in `trade_index`) | "No forecast: … the world model was not trained on …", as for unrecognised work | `test_a_trade_the_model_was_not_trained_on_gives_no_forecast_not_a_crash` |

All six tests fail on the code before the fix. The fixes themselves left the demo's `run` output identical; the retrain on the fixed simulator then moved Room 204's figures and Room 201's (₹1,600 → ₹2,600), with every status, recommendation and date unchanged.

**Not changed.** The planner prices single options only. "Expedite and hold" together, which is what a site would do
in Room 204, is not an option yet; adding it changes the demo's recommendation and needs the evaluation re-run.

## D28. Pre-merge review (2026-12-17)

| | What was wrong | Fix | Test (`tests/test_foresight_final_fixes.py`) |
|---|---|---|---|
| G1 | A finished room whose tiling was verified done before the screed's cure wait had passed asked for a check only while today was still inside the wait (D26). Checked weeks later it was CLEAR | Judged by the dates of the two checks, not today's date: "UNVERIFIED — check Floor tiling … verified done before the 7-day wait for screed curing … had passed" | `test_a_finished_room_whose_tiling_went_on_before_the_screed_cured_asks_for_a_check_weeks_later`, control `test_a_finished_room_whose_tiling_waited_for_the_cure_is_clear` |
| G2 | A person's confirmation counted only while the documents still suggested the link. A live re-run that phrased it differently, or an edited note, silently undid it (the room went back to UNVERIFIED) | The confirmation keeps its quote and document, and counts until `site-foresight reset`; a confirmation naming a task no longer scheduled is dropped and reported | `test_a_confirmation_survives_the_documents_no_longer_suggesting_the_link`, `test_a_kept_confirmation_naming_a_task_no_longer_scheduled_is_dropped_and_said` |
| G3 | `verify-task` on a task not due to start yet (usually a typo for the right code) was recorded silently as finished | Still recorded (walking the frozen demo date forward needs it), with a note naming the planned start and how to undo it | `test_verifying_a_task_not_due_yet_is_recorded_with_a_note` |
| G4 | The door card printed "Dependencies known for 1 of 3 tasks" twice on Room 302 | Printed once | `test_the_door_card_does_not_print_the_coverage_line_twice` |

Five of the six tests fail on the code before the fix; the sixth is the control case. The demo's `run` output is
unchanged. `/room/302` showing Amber's own data hall is by design (D21): the top-level README and AGENTS now point to
`/foresight/room/302`.
