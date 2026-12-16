# Site Foresight: progress and handoff

Branch: `site-foresight`, created from `main` at 1bb9e32. `main` is never touched.

## Start-of-session checks (2026-12-16)
- `main` = 1bb9e32 (remote default branch). Round2 branch read: its two docs commits (R1–R4 plan, the world-models
  note in `guide/round-2-guide.txt`) are the motivation for this feature; nothing of it is code.
- OpenAI check: `api.openai.com` was first blocked by this cloud session's network policy; the host was added to the
  environment's allow-list. The call then reached OpenAI and was refused: **HTTP 401 `invalid_api_key`** for the
  `OPENAI_API_KEY` set in this session (the key value was never printed). So no live call could be made here: every
  fixture in this build is hand-authored and labelled as such, and the live smoke test is left for Gurnoor to run
  locally with a working key (`docs/site-foresight/DEMO_SCRIPT.md`).

## Plan (build order)
1. rules + graph + coverage + gate (safety core), with tests
2. extraction (providers, fixtures, validators), with tests
3. simulator + features + model + train, with metrics
4. rollout + planner + report, with tests
5. demo site + CLI + door brief + API, with an end-to-end test
6. evaluation + EVALUATION.md
7. docs
8. panel review → fixes → re-test → clean-environment check
