# Site Foresight: panel review

Scope: the Site Foresight diff only (`git diff main...site-foresight`). Five reviewers, each a separate agent with a
fresh view and one role, told to find real problems, not style. Every finding below was checked by the builder before
acting on it: **verdict** says whether it was confirmed, and **fix** says what changed (with the regression test).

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
