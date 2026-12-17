# Site Foresight: panel review

Scope: the Site Foresight diff only (`git diff main...site-foresight`). Five reviewers, each a separate agent with a
fresh view and one role, told to find real problems, not style. Every finding below was checked by the builder before
acting on it: **verdict** says whether it was confirmed, and **fix** says what changed (with the regression test).

## 1. Construction project manager

Brief: would a site engineer trust this on a real fit-out?

| # | Finding | Verdict | Fix |
|---|---|---|---|
| P1 (high, false CLEAR) | Any role could verify, so the electrician could sign off their own conduit and clear the screed. | Confirmed. | Only inspecting roles (`trade_rules.yaml` `inspectors`) count; others are refused with the reason. `test_a_trade_cannot_sign_off_its_own_work` |
| P2 (high, false CLEAR) | Screed curing was never checked: tiling two days after the screed was verified came out CLEAR. | Confirmed. | Covers rules carry `min_gap_days` (screed → tiling 7 days, a placeholder; membrane → tiling 1 day for the 24 h flood test); the gate holds until then and says the date. The forecast does not model the wait and says so in its assumptions. `test_tiling_waits_for_the_screed_to_cure` |
| P3 (high) | Work verified finished but not linked to the cover still blocked CLEAR forever. | Confirmed. | Verified-finished work never counts as possibly unfinished work under it. `test_verified_unlinked_work_does_not_block_clear` |
| P4 (high) | "Ceiling tiles" and "Wall tiling" were classified as floor tiling. | Confirmed. | `exclude` words per trade; those names are unknown (UNVERIFIED), never guessed. `test_ceiling_and_wall_tiles_are_not_floor_tiling` |
| P5 (high) | HOLD on rooms where work is just in normal sequence weeks ahead; red that means "in progress" gets ignored. | Partly. A HOLD is still the right instruction for the door (it never fires CLEAR early). | Beyond 14 days the headline says "Normal sequence: N days away; only needs action if the forecast shows a risk". `test_a_far_off_hold_says_it_is_normal_sequence` |
| P6 (high) | Rules don't know floor / wall / ceiling, so screed is held on wall first fix. | Confirmed, not fixed. | Errs towards HOLD (never towards CLEAR). Listed in limitations; the fix is a `location` on trades and rules. |
| P7 (medium) | Adding a crew worked the same day; "you can wait until <cover day − 1>" left no time for any action. | Confirmed. | `mobilise_days: 2` for an added crew; the do-nothing advice is now "re-check by" a date early enough for the slowest action (expedite lead, crew mobilisation). |
| P8 (medium) | Placeholder rates decide the ranking. | Confirmed. | Every forecast re-ranks with acting ±50% and reversal ∓50% (`rate_sensitivity`) and says whether the choice depends on the rates. Room 204's does not. |
| P9 (medium) | "Do nothing" next to HOLD reads as a contradiction. | Confirmed. | Relabelled "Do nothing (ignore the risk; the covering crew starts as programmed)"; the demo script explains that "hold" is obeying the door. |
| P10 (medium) | A raised floor is designed to be lifted; the ₹1,00,000 default reversal will look wrong for Room 302 once confirmed. | Confirmed, not fixed. | A cheap pair rate needs the trades to be known, which would also make Room 302's coverage complete and change its demo role; deferred, stated in limitations. |
| P11 (medium) | An open RFI on a room doesn't suspend earlier sign-offs. | Confirmed, not fixed. | Limitation. |
| P12 (low) | Calendar days, not working days or holidays. | Confirmed, not fixed. | Limitation. |

## 2. ML engineer

Brief: is the model, the rollout and the evaluation sound; would the numbers survive a hostile reading?

| # | Finding | Verdict | Fix |
|---|---|---|---|
| M1 (high) | A hold delayed the covering task, but layers above it (tiling over a held screed) still started on their programmed day in the simulator, so the hold's knock-on delay was free. | Confirmed. | The simulator holds every layer over held work (`_over_held_work`). `test_layers_over_held_work_wait_too` |
| M2 (high) | Rollouts charged an added crew from the day it was called, even before the task started. | Confirmed. | Charged from `max(arrival, task start)`; the crew also now arrives `mobilise_days` (2) after it is called, in both simulator and rollout (from the construction review). |
| M3 (high) | Ground truth futures drew random numbers from one stream, so applying an action shifted every later draw: two policies weren't compared on the same future. | Confirmed. | The simulator pre-draws its noise per (day, task); `fork()` redraws only from today. Policies now face identical futures. `test_forked_futures_share_the_past_and_differ_after` |
| M4 (medium) | Finish-day baselines used fractional days while the simulator counts whole days, which biased them against the baselines. | Confirmed. | Baselines round up as the simulator does; the comparison carries a paired bootstrap CI and uses all 40 test sites. |
| M5 (medium) | The `plan_says` calibration baseline added the ETA and the remaining work of every task under the cover instead of taking the latest, and is a yes/no rule, so its Brier score is just its error rate. | Confirmed. | Uses the latest finish (`plan_says_conflict`), and a fair probabilistic baseline was added: the same rollout and noise with trade-average rates (`TradeAverageModel`). |
| M6 (medium) | Lead time and counterfactual results were overstated: no false-alarm rate, leads capped by the window, no confidence intervals, act-now is a strawman. | Confirmed. | Precision, false-alarm rate, steady-flag lead and the number of leads at the window cap are reported; paired bootstrap CIs; a `plan_rule` policy (expedite or hold when the programme alone shows a conflict); results on the subsets where the planner acts and where the plan shows a conflict. |
| M7 (medium) | Rollouts drew a new ensemble member every day, which averages the members' disagreement away; residuals were measured against the ensemble mean, so noise and spread were counted twice. | Confirmed. | One member per imagined future (as in PETS, TS-∞); residuals measured per member in `train.py`. |
| M8 (low) | `days_to_cover` was a feature, but it is a schedule fact the progress of a task doesn't depend on in the simulator: a spurious input. | Confirmed. | Dropped; model retrained. |

The model was retrained after M1–M8 (`docs/site-foresight/results/train_metrics.json`).

## 3. Safety / hallucination reviewer

Brief: find any path where missing data or an unconfirmed model link produces CLEAR; crash the engine or the page with
bad input; leak a secret. Method: throwaway site folders in a temp dir, through `load_site → links → gate_room`.

| # | Finding | Verdict | Fix (test in `backend/tests/test_foresight_gate.py`) |
|---|---|---|---|
| S1 (high) | A document's `covers(B,A)` was dropped as "corroborated" when the schedule had only `depends_on(A,B)`; with two unrecognised tasks the room came out **CLEAR** while A was 40% done. | Confirmed (reproduced). | Corroboration only when the kinds match (or the known edge is already `covers`). Otherwise the `covers` stays a suggestion beside the order edge; a person's confirmation upgrades the edge. `test_a_suggested_covers_on_a_schedule_order_link_is_kept_and_not_cleared` |
| S2 (high) | `verified_by_role` accepted `NONE`, `PENDING`, `no`, `TBD` as a role → CLEAR over 0% conduit. | Confirmed. | Those words (and similar) are refused; a task marked verified must be 100% done, or the file is refused with the line. `test_words_meaning_not_verified_are_refused`, `test_verified_but_not_finished_is_refused` |
| S3 (high) | A covering task that *reports* 100% (not verified) dropped out of the room's gate → room CLEAR although its own gate said HOLD. | Confirmed. | The room is never better than its worst gate; only covering work a person verified drops out, and only if nothing under it is unverified. The headline says "already started: stop and inspect". `test_a_cover_reported_finished_over_unverified_work_keeps_the_room_on_hold` |
| S4 (medium) | A recognised trade with no rule to the covering trade (chilled water pipework vs screed) counted as known → CLEAR. | Confirmed. | A task in the room that starts before the covering task and that no confirmed link places before or after it is a reason for UNVERIFIED ("not linked to this work, so we can't tell whether it is under it"). `test_a_recognised_but_unlinked_task_before_the_cover_blocks_clear` |
| S5 (medium) | Saved suggestions were reused after the schedule changed → `KeyError` in `run`/`explain`; the door brief silently lost its card. | Confirmed. | Saved links are keyed by the schedule's hash too, and links naming a missing task are dropped with a stated data problem. If Foresight can't read its data, the door brief shows **UNVERIFIED — scan before covering** with the error instead of nothing; the API answers 500 with the same advice. `test_saved_links_for_tasks_no_longer_in_the_schedule_are_dropped` |
| S6 (low) | A fixture that is valid JSON but not an object (or `"response": 5`) crashed the engine. | Confirmed. | Rejected with a reason. `test_malformed_fixture_is_rejected_not_a_crash` |

Checked and found sound by the reviewer: path traversal (rooms are checked against the schedule, var folder names are
slugified), HTML injection (all names and quotes escaped), self-referencing predecessors (a loop → unknown), unknown
`trade` column (unknown), cross-room `covers` (rejected), confirmations for edges that no longer exist (ignored → not
CLEAR), BOM / empty schedule / nan / inf, and secrets (`scrub()` hides the key in OpenAI's 401 text; nothing else logs
it).

## 4. Skeptical judge

Brief: what would a sharp judge attack first?

| # | Finding | Verdict | Fix |
|---|---|---|---|
| J1 (critical) | The evaluation never tested the hero case: in the counterfactual the planner almost always chose do-nothing, so "cheaper than the alternatives" rested on a few holds; act-now is a strawman. | Confirmed. | A `plan_rule` policy (what a careful planner does from the programme alone), results on the episodes where the plan shows a conflict and where the planner acts, with paired CIs. EVALUATION.md §5 reports what this shows: the planner beats the plan rule overall and where the plan shows a conflict, but on the episodes where it acts, always-hold is as good (+₹669, CI ₹0 to ₹1,555), and it never chose to expedite, so Room 204's expedite has no held-out result behind it. |
| J2 | "Beats the plan and the trade average" was overstated: over 3–7 days the plan was as good. | Confirmed. | Claims now quote EVALUATION.md as measured, horizon by horizon: the model is best over 1–3 days and on unfinished tasks; over all tasks at 7–14 days the baselines are better, and finish day is a tie (§2). |
| J3 | Room 204 doesn't need a model: plan arithmetic gives the same warning. | Confirmed. | Said openly in LEARN.md and the demo script; the evaluation measures where the model adds over plan arithmetic. |
| J4 | The door's HOLD and the planner's "do nothing" read as contradictory. | Confirmed. | As P9. |
| J5 | Linked documents (EVALUATION, SUMMARY, results) were missing. | Confirmed (the build wasn't finished at review time). | Written from the evaluation run. |
| J6 | Numbers nobody can see on screen ("expediting tomorrow ₹1.29 lakh"), "a few hundred thousand rows", median lead capped by the window. | Confirmed. | Removed or corrected; lead time is quoted with false alarms and the window cap. |
| J7 | "RSSM-inspired" oversells 5 boosted regressors with no latent state. | Confirmed. | ARCHITECTURE and LEARN say "a learned one-step transition model (gradient-boosted ensemble), rolled out Monte Carlo"; actions enter through hand-coded changes to its inputs. |
| J8 | "The language model found that link" when the fixture is hand-authored and no live call worked. | Confirmed. | The demo script says it is a hand-written recorded extraction in the shape a model returns. |
| J9 | "Confidence high" means only that the members agree. | Confirmed. | Said in README and LEARN. |
| J10 | `run` was very slow under load. | Confirmed (also C3). | Fixed by C3: `run` takes about 8 s. |

## 5. Senior code reviewer

| # | Finding | Verdict | Fix |
|---|---|---|---|
| C1 (high) | `/room/{room}` added the stand-alone demo site's card to Amber's real data halls 301 and 302 (same room numbers). | Confirmed. | The card is added only when the Foresight site's `site.yaml` names the Amber project (`project:`); the demo names none. `test_door_brief_and_api` now checks `QR-L3-301` and `QR-L3-302`. |
| C2 (high) | Linked docs didn't exist. | As J5. | |
| C3 (medium) | HistGradientBoosting's OpenMP threads on tiny daily batches made rollouts tens of times slower on a busy machine. | Confirmed (26 CPU-minutes vs 7 s). | `simulate()` runs under `threadpool_limits(1)`. |
| C4 (medium) | Broken Foresight data silently hid the card; the in-progress fix showed an error card on every Amber room. | Confirmed. | Error card only on Foresight rooms of the matching project; the foresight-only door page shows the error. |
| C5 (medium) | Any `ServiceError` (e.g. an unknown project) fell through to the Foresight page. | Confirmed. | Only a 404 for the room, without an explicit project. Tested. |
| C6 (medium) | A model that can't load retrained over the committed files in `src/`; timings in docs disagreed. | Confirmed. | Retrains into `backend/var/foresight/models`; docs say up to about 17 minutes (measured). |
| C7 (medium) | Tests that didn't test their name (`hold_days >= 0`; "beats baselines" only reads stored metrics). | Confirmed. | `hold_days > 0` with the standby charged (the test case now needs a hold); the metrics test is renamed to say what it checks. |
| C8 (medium) | DEMO_SCRIPT quoted a per-day cost nothing displays. | As J6. | |
| C9 (low) | Garbled key line for unknown trades, "1 days", mean outside the 10–90% range unexplained, unused code, CLI tracebacks on YAML/KeyError/OSError. | Confirmed. | Fixed; the table explains the mean; the CLI exits 2 with the error. |

