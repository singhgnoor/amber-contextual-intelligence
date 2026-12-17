# Site Foresight: evaluation

Every number in this file comes from one run of `uv run site-foresight evaluate` (in `backend/`). That run wrote
[results/evaluation.json](results/evaluation.json) on 2026-12-17 in 3,661 s (about 61 minutes, one CPU). The
one-step figures come from training, in [results/train_metrics.json](results/train_metrics.json). Seeds are fixed, so
the same code gives the same numbers. `uv run site-foresight evaluate --quick` runs the same checks on 8 sites in about
5 minutes, for a smoke check only. Its numbers are noisier and are not quoted here.

**Re-measured after the simulator fix (D27).** The first run (2026-12-16) used a simulator in which a shadowed
variable picked the wrong day's random draws for some tasks, so an action on one task could change the luck of tasks
in other rooms. After the fix the model was retrained and everything here re-run on 2026-12-17. The conclusions are
the same, with one change: on finish date the model is now slightly better than both baselines, where before it was a
tie (§2).

**Read this first.**
- **Everything here is synthetic.** The simulator is the ground truth, the sites are generated, and the costs are
  placeholder rates (`backend/src/amber_site/foresight/rules/*.yaml`). These results show that the pipeline learns,
  plans and is honest about uncertainty *when the data has this structure*. They do not show how it does on a real
  site (§8).
- **Test sites are held out.** Sites are split into train (360), validation (80) and test (80) by site, never by row
  (`train.py`, `SPLITS`). Every number below is on the 80 test sites, or on a stated subset of them.
- **"CI" means a 95% paired bootstrap interval** of the difference, over episodes (`evaluate.paired_ci`). Episodes from
  one site share that site's hidden causes, so the intervals are somewhat too narrow. Treat a difference whose interval
  only just excludes zero as weak.

## The baselines

| Baseline | What it is | Why it is there |
|---|---|---|
| **plan** | Every task works at its planned rate from its planned start, or from the day after its material is due | What the programme alone says. A site manager can do this with a spreadsheet. |
| **trade average** | Every task works at its trade's average observed daily rate, with the same Monte Carlo rollout and the same measured noise as the world model | The fair probabilistic baseline. It asks whether the *learned* model adds anything over a simple simulator with honest noise. |
| **plan says** / **plan rule** | A yes/no rule: some task under the cover, worked at the planned rate, ends after the cover starts. As a policy: if the plan shows a conflict, expedite missing material today, otherwise hold the cover; else do nothing | What a careful planner with only the programme would decide. |

## 1. One-step accuracy (next day)

Training metrics on the held-out test sites: 15,522 progress rows and 7,769 delivery rows.

| | World model | Plan | Trade average |
|---|---|---|---|
| Next-day progress, mean absolute error (fraction of the task) | **0.0528** | 0.0643 | 0.0591 |
| Next-day delivery, Brier score | **0.0352** | 0.0644 | 0.0369 |

The validation split gives the same ordering (0.0538 / 0.0642 / 0.0599 and 0.0336 / 0.0611 / 0.0351). The world model
is best on both. On delivery it is close to the trade average. `test_saved_model_metrics_beat_both_baselines_on_held_out_sites`
fails if a retrained model stops beating both baselines.

## 2. Rollout drift and finish date

Each of 320 working tasks on 40 test sites is snapshotted on a random day when it has its material and is under 40%
done. It is then rolled forward 1, 3, 7 and 14 days (world model: the mean of 100 futures) and compared with what
really happened.

Progress mean absolute error by horizon, **all tasks**:

| Days ahead | World model | Plan | Trade average |
|---|---|---|---|
| 1 | **0.0677** | 0.0736 | 0.0713 |
| 3 | **0.0857** | 0.0985 | 0.0890 |
| 7 | 0.0250 | 0.0239 | **0.0216** |
| 14 | 0.0023 | **0.0002** | **0.0002** |

**Only tasks still unfinished** at that horizon (the cases where a forecast matters):

| Days ahead | Tasks | World model | Plan | Trade average |
|---|---|---|---|---|
| 1 | 319 | **0.0664** | 0.0723 | 0.0698 |
| 3 | 221 | **0.0984** | 0.1334 | 0.1112 |
| 7 | 56 | **0.0785** | 0.1285 | 0.0943 |
| 14 | 3 | 0.0562 | **0.0162** | **0.0162** |

**Finish day**, mean absolute error in days: world model **0.977**, plan 1.137, trade average 1.075.
- World model minus plan: −0.161 days, CI −0.261 to −0.063.
- World model minus trade average: −0.098 days, CI −0.180 to −0.016.

What this shows:
- Over 1–3 days the world model is the most accurate.
- On tasks that are still running, it stays ahead at 7 days too. (At 14 days only 3 tasks are still running: too few
  to read anything into.)
- Over all tasks at 7 and 14 days it is *worse*. By then most tasks have finished. The baselines then say exactly
  100%, while the model's mean over 100 futures still keeps a few futures short of finishing. The unfinished-only table
  shows this difference comes from the finished tasks.
- **On finish date it is slightly better**, by about a tenth of a day against the trade average and a sixth against
  the plan. Both intervals exclude zero, but the trade-average one only just: treat that as weak. (In the run before
  the D27 fix this was a tie.) A tenth of a day is not why anyone would use it.

Its value is in the next two sections: the *probability* of a conflict, and the decision.

## 3. Calibration: "P(conflict if nothing is done)"

There are 3,235 episodes: every covering task with unfinished work under it, 2, 5 and 9 days before the cover starts,
on the 80 test sites. For each one we compare the forecast's probability with one true do-nothing future. The observed
conflict rate is 49.2%.

| Forecast | Brier score (lower is better) |
|---|---|
| **World model** (200 futures) | **0.0924** |
| Trade-average rollout (same rollout, same noise, no learned model) | 0.0957 |
| Plan says (yes/no, so this is its error rate) | 0.1972 |
| Base rate (always say 49.2%) | 0.2499 |

- World model minus trade-average rollout: −0.0033, CI −0.0060 to −0.0007. Small but consistent. The learned model
  adds a little over a good simple simulator, and most of the gain over the plan comes from *rolling out with honest
  noise*.
- World model minus plan says: −0.1049, CI −0.1165 to −0.0934. The plan's yes/no answer is wrong about 1 time in 5.

Reliability (are the probabilities honest?):

| Predicted | Episodes | Mean predicted | Observed |
|---|---|---|---|
| 0.0–0.1 | 1,027 | 0.021 | 0.020 |
| 0.1–0.3 | 417 | 0.175 | 0.254 |
| 0.3–0.5 | 337 | 0.428 | 0.499 |
| 0.5–0.7 | 328 | 0.585 | 0.671 |
| 0.7–0.9 | 243 | 0.803 | 0.852 |
| 0.9–1.0 | 883 | 0.984 | 0.984 |

At the ends, where most decisions are made, it is well calibrated. **In the middle (0.1–0.7) it under-predicts by 7
to 9 points** (5 points at 0.7–0.9). A room shown at 58% really ended in a conflict about 67% of the time. That leans the wrong way for a
safety tool, which is one reason the gate does not depend on the forecast (§6).

## 4. Lead time: how early is the risk flagged?

On one true do-nothing future per site (40 test sites), the forecast is re-run every day for up to 21 days before each
cover starts, as a daily run would be. A risk is "flagged" when P(conflict) ≥ 50%.

| | |
|---|---|
| Covers that ended in a conflict | 275 |
| … flagged before the cover | **268** (7 missed) |
| Covers with no conflict | 418 |
| … flagged anyway (false alarms) | **82** (19.6%) |
| Precision of a flag | 0.77 |
| Median lead (first flag → cover) | 18 days |
| Median steady lead (flag stayed on every day until the cover) | **11 days** |

The 18-day median is capped by the window: 106 of the 268 leads equal 21, which means the risk was already flagged on
the first day checked. The steady lead, 11 days, is the number to quote. It is the warning a team actually gets from a
flag that doesn't flicker. **About one flag in four turns out to be a false alarm** (precision 0.77). That is the price
of 268 out of 275.

## 5. Counterfactual value: is the recommendation worth following?

The simulator is ground truth, so each policy can be applied in it. There are 573 episodes: every covering task with
unfinished work under it, 5 days before the cover, on 40 test sites. Each policy runs on the **same 5 true futures**
per episode, and we compare the realised cost (action money, hold standby, the cost of undoing covered work, and delay, at the placeholder rates; `simulator.unit_cost`).

| Policy | What it does | Mean realised cost |
|---|---|---|
| **Planner** (Site Foresight) | Its recommended option, on its recommended day | **₹49,900** |
| Always hold | Hold every cover until the work under it is done | ₹62,261 |
| Do nothing | The covering crew starts as programmed | ₹70,791 |
| Plan rule | Act only if the programme shows a conflict (expedite missing material today, else hold) | ₹72,049 |
| Act now | The cheapest action, taken today | ₹80,217 |

Planner minus each policy, per episode:

| vs | Mean difference | 95% CI | Planner no worse in |
|---|---|---|---|
| Do nothing | −₹20,890 | −₹24,159 to −₹17,735 | 98.6% of episodes |
| Always hold | −₹12,361 | −₹16,767 to −₹8,385 | 88.1% |
| Plan rule | −₹22,148 | −₹25,630 to −₹18,755 | 96.3% |
| Act now | −₹30,317 | −₹33,351 to −₹27,522 | 95.5% |

**Where the programme already shows the conflict** (167 episodes, the "doesn't the plan already show this?" case):

| | Planner | Do nothing | Plan rule | Always hold | Act now |
|---|---|---|---|---|---|
| Mean realised cost | **₹1,29,350** | ₹1,61,928 | ₹1,66,244 | ₹1,73,966 | ₹1,86,757 |

Planner minus plan rule: −₹36,895, CI −₹45,984 to −₹27,970. Knowing there is a conflict is not enough. The plan rule
does worse than doing nothing here, because it acts on every flagged room. The saving comes from pricing each option
against its probability and choosing *when* to act.

**Where the planner did something other than "do nothing"** (251 episodes):

| | Planner | Always hold | Plan rule | Act now | Do nothing |
|---|---|---|---|---|---|
| Mean realised cost | ₹55,254 | **₹54,719** | ₹89,699 | ₹97,032 | ₹1,02,944 |

Planner minus always hold: +₹535, CI +₹36 to +₹1,251. **On these episodes, holding the cover is slightly better than
the planner's choice** (about ₹500 an episode). Its advantage over always-hold overall comes from the other 322
episodes, where it rightly did *not* hold.

**What the planner chose:**

| Choice | Episodes |
|---|---|
| Do nothing | 322 |
| Hold the cover | 247 |
| Add a crew | 4 |
| **Expedite material** | **0** |

It waited (did nothing, or acted on a later day) in 570 episodes. Waiting was no worse than acting today in 544 of
them (95.4%). **In this evaluation the planner never expedited**, and added a crew 4 times. At these placeholder rates
and lead times, holding the cover is usually cheaper. Room 204's expedite recommendation is therefore one the
evaluation did not exercise. Its numbers come from the same rollout and cost code, but no held-out result backs that
specific choice. The "act now" policy above is close to a strawman. The fair comparisons are plan rule and always
hold.

## 6. Safety: the gate

The gate is plain code and does not use the forecast. Its guarantees are tested, not measured statistically. All
these tests run offline in `backend/tests/test_foresight_gate.py`, `test_foresight_extraction.py` and
`test_foresight_e2e.py`.

| Guarantee | Tests |
|---|---|
| Unknown is never CLEAR: a missing dependency, an unrecognised task, or incomplete coverage gives UNVERIFIED | `test_removing_a_dependency_gives_unverified_never_clear`, `test_unrecognised_task_makes_room_unverified_not_clear`, `test_every_covering_task_without_complete_coverage_is_never_clear`, `test_a_recognised_but_unlinked_task_before_the_cover_blocks_clear` |
| "Reported 100%" is not "verified" | `test_reported_100_percent_is_not_verified`, `test_words_meaning_not_verified_are_refused`, `test_verified_but_not_finished_is_refused` |
| Only an inspecting role can verify, never the trade itself | `test_a_trade_cannot_sign_off_its_own_work`, `test_roles_not_names` |
| A model suggestion never clears anything until a rule or a person confirms it | `test_suggested_link_is_never_used_to_clear`, `test_suggested_link_on_an_otherwise_clear_task_blocks_clear`, `test_accepted_links_are_only_suggestions_with_their_quote` |
| Invented quotes, unknown tasks, wrong relations, self-links and loops are rejected line by line | `test_bad_fixture_is_rejected_line_by_line`, `test_a_real_quote_that_doesnt_name_the_room_is_rejected`, `test_duplicate_is_rejected`, `test_covers_across_rooms_is_rejected`, `test_a_dependency_loop_is_reported_and_its_tasks_are_unknown` |
| A failing live provider returns nothing and never crashes; the key never appears in an error | `test_live_provider_failure_returns_nothing_and_never_crashes`, `test_error_messages_never_carry_the_key`, `test_live_failure_reason_is_scrubbed` |
| Cure waits hold the next layer, with or without a `predecessors` column; a HOLD that is only a cure wait renders on the door | `test_tiling_waits_for_the_screed_to_cure`, `test_the_cure_wait_holds_whether_or_not_the_schedule_has_predecessors`, `test_the_flood_test_wait_holds_with_predecessors_too`, `test_a_hold_that_is_only_a_cure_wait_renders_the_report_and_the_door`, `test_verifying_the_screed_too_leaves_the_tiling_on_its_cure_wait` |
| A room with unverified buried work and nothing over it in its own zone (floor-level, unzoned, misspelled or unscheduled covering work) is never CLEAR (final review, DECISIONS D25) | `test_unverified_work_with_nothing_over_it_in_its_room_is_never_clear`, `test_dropping_any_covering_task_never_leaves_unverified_work_under_a_clear_room`, `test_zone_problems_are_reported`, `test_room_clear_cases_that_must_stay_clear` |
| An order-only link (`depends_on`, from the schedule, a rule or a confirmed suggestion) never clears work that may be laid over it (found by the live check, §7) | `test_confirming_the_order_link_the_live_model_proposes_never_clears_302`, `test_a_schedule_order_between_two_unrecognised_tasks_never_clears`, `test_an_unverified_order_only_predecessor_blocks_clear_on_a_recognised_cover`, `test_a_verified_order_only_predecessor_and_other_rooms_do_not_block`, `test_an_unrecognised_task_linked_only_to_another_room_is_still_gated` |

The panel review's safety findings (S1–S6) and their fixes are in [REVIEW.md](REVIEW.md).

## 7. Live language-model check

`backend/tools/site_foresight_live_smoke.py` makes real OpenAI extraction calls through the same validators. The
cloud build session could not run it (HTTP 401 `invalid_api_key`). **Run on Gurnoor's machine on 2026-12-17, model
`gpt-6.1-terra`.**

- **First run: FAIL (exit 1), 3 runs of 3.** The model proposed `depends_on(T-302-DAT,T-302-RAF)` ("the raised access
  floor panels must not be laid until the underfloor data cabling … is complete and tested"), where the test expects
  `covers(T-302-RAF,T-302-DAT)`. That reading is true, and it exposed a gate bug. When a person confirmed it, Room 302
  went from UNVERIFIED to **CLEAR** ("no covering work") while the cabling was 60% done and unverified. A schedule
  predecessor between two unrecognised tasks did the same with no model involved. Fixed in the gate
  ([DECISIONS.md](DECISIONS.md) D24): an order-only link never clears work that may be laid over it. The fix has
  regression tests (§6) that fail on the old gate.
- **After the fix and a prompt change** (use `covers` when the later work is laid over the earlier one, even if the
  text words it as an order): **PASS, exit 0**, in both the one-call run (twice) and `--all` (3 calls).
  - **Accepted (as suggestions):**
    - `covers(T-302-RAF,T-302-DAT)` (the site note).
    - `covers(T-101-TIL,T-101-SCR)` and `depends_on(T-101-WPF,T-101-TIL)` (the method statement). Both agree with
      links the rule library already has.
  - **Rejected:** 3 proposals of `covers(TIL,SCR)` for rooms 202, 203 and 204. The quote is real, but its paragraph
    names only Room 101.
  - **Not tested live:** the model invented no quote, so rejection of an invented quote is covered only by the offline
    tests.
- The smoke test now also confirms every accepted link in memory and requires Room 302 not to be CLEAR. The result
  was HOLD. With all live links confirmed, no demo room changes status except 302 (UNVERIFIED → HOLD, correct).

## 8. Limitations

- **Sim-to-real.** The world model is trained and tested on a simulator we wrote. Its hidden causes (site productivity,
  supplier reliability, autocorrelated disruption) are guesses at the structure of real sites. Nothing here measures
  performance on a real site. With real site logs, the same code trains on them instead.
- **Placeholder costs.** All rates are placeholders in YAML. The planner's choices and §5's savings move with them.
  `rate_sensitivity` reports when ±50% on the rates would change a recommendation, but the evaluation itself uses one
  set of rates.
- **Expedite is unexercised** in the held-out counterfactual (§5). So is adding a crew, chosen 4 times in 573.
- **Middle probabilities are too low** by 7–9 points (§3).
- **Finish dates are only slightly better than the plan** (about a sixth of a day, §2).
- **About one flag in four is a false alarm** (§4).
- **Cure and test waits** (screed curing, a flood test) hold the room through the gate but are not in the forecast.
  The report says so in its assumptions (DECISIONS D19).
- **The trade rule library is small.** Unknown trades (the raised floor and data cabling in Room 302) give UNVERIFIED,
  as designed, but a real site needs a much larger library. Floor tiling excludes wall and ceiling tiles by keyword.
- **An open RFI does not suspend a verification**, and days are calendar days (no working calendar).
- **Episodes from one site overlap**, so the bootstrap intervals are optimistic (see the top of this file).
