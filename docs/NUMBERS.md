# Numbers we quote

This is the one source for every figure in the README, AGENTS.md, the report, the decision log, the deck and the video.
Each figure names the file it comes from and how to reproduce it. If a figure isn't here, don't quote it.

**Code under test:** the Dec 6 freeze run (`5977bbc`, every suite live after the red-team fixes), then `main` after
PR #10 (site watch) was merged (`d0f8a55`), where the four headline suites were run live again with the same results
(below). **Models:** `gpt-6.1-terra` for extraction,
vision, answers and rules; `gpt-6-luna` for labels; `text-embedding-3-large`; LettuceDetect locally for grounding.
**Data:** the synthetic sample site `backend/projects/alpha-l3/`.

## Evaluations (live runs, 2026-12-06, after the red-team fixes)

| Suite | Result | Cost | Speed | File |
|---|---|---|---|---|
| Capture (30 labelled voice notes, notes, photos) | **30 / 30 fully correct** · decision recall 1.00, precision 1.00 · field accuracy 1.00 · flag recall 1.00, 0 false alarms · action recall 1.00, 0 false actions · handoff accuracy 1.00 · **0 confidently wrong** · **0 invented values** | $0.184 total, **$0.0062 per capture** | median **9.7 s**, p90 16.0 s | [20261206-175803.md](../backend/eval/results/20261206-175803.md) |
| Site (install checks and RFIs, 22 cases) | **22 / 22** · 0 confidently wrong · 0 false flags | $0.058 | median 7.2 s | [20261206-174603-site.md](../backend/eval/results/20261206-174603-site.md) |
| **Judge Pack** (8 inputs the demo never used, expected answers written first) | **8 / 8** · 0 confidently wrong · 0 false flags | $0.034 | median 9.8 s | [20261206-174329-judge.md](../backend/eval/results/20261206-174329-judge.md) |
| Spec search | development **35 / 35** · held-out **23 / 25** (hit@1 0.89, n = 18) · never confident when the spec doesn't cover it: **7 / 7** held-out | | | [20261206-180348-rag.md](../backend/eval/results/20261206-180348-rag.md) |
| Site watch (CCTV, 17 labelled sequences, 9 traps) | **17 / 17** in two live runs · 0 false flags · 0 confidently wrong | $0.0027 per keyframe | about 5 s per keyframe | live: [131618](../backend/eval/results/20261206-131618-watch.md), [131905](../backend/eval/results/20261206-131905-watch.md); offline: [132305](../backend/eval/results/20261206-132305-watch.md) |
| Grounding check (7 true + 28 corrupted answers) | **35 / 35** verdicts right | | | unchanged since Dec 4; [REPORT §11](REPORT.md#11-evaluation) |

16 capture cases were re-recorded live with fixed timestamps so they replay offline
([20261206-180854.md](../backend/eval/results/20261206-180854.md), 16/16, $0.098). **Every suite above replays offline
with the same result** (no key, $0):

```bash
cd backend
uv run python eval/run_eval.py --suite capture   # 30/30
uv run python eval/run_eval.py --suite site      # 22/22
uv run python eval/run_eval.py --suite judge     # 8/8
uv run python eval/run_eval.py --suite watch     # 17/17
```

**Re-run live on `main` after the site watch merge** (2026-12-06, `d0f8a55`, `gpt-6.1-terra`, not recorded: the
freeze-run recordings above stay the offline answer):

| Suite | Result | Cost | File |
|---|---|---|---|
| Capture | **30 / 30** · decision recall and precision 1.00 · handoff 1.00 · 0 confidently wrong · 0 invented | $0.192, median 10.0 s | [20261206-190756.md](../backend/eval/results/20261206-190756.md) |
| Site | **22 / 22** · 0 confidently wrong · 0 false flags | $0.059 | [20261206-185717-site.md](../backend/eval/results/20261206-185717-site.md) |
| Judge Pack | **8 / 8** · 0 confidently wrong · 0 false flags | $0.035 | [20261206-185227-judge.md](../backend/eval/results/20261206-185227-judge.md) |
| Site watch | **17 / 17** · 0 false flags · 0 confidently wrong | $0.073 (30 keyframes) | [20261206-185500-watch.md](../backend/eval/results/20261206-185500-watch.md) |

**Total live spend for the Dec 6 freeze run:** about $0.43 (capture $0.184 + $0.098 re-record, site $0.058, Judge Pack
$0.034 + $0.019 re-record, plus spec search embeddings).

**Re-run offline after the Dec 8 "where is it?" change** (2026-12-08, replay, $0; panel review N9–N11 in
[DECISIONS.md](DECISIONS.md)): capture **30/30**, site **22/22**, Judge Pack **8/8**, site watch **17/17**, the same as
above. The change adds a code answer for "where is X?" RFIs and rewords two messages; it calls no model, so the live
runs above were not repeated.

## Voice memos on a real phone (live, 2026-12-08)

Ten memos recorded in the Eyes of Amber app on a phone, read by Whisper, then the normal pipeline
([eval/voice_cases.yaml](../backend/eval/voice_cases.yaml), how-to in [eval/FIELD_TEST.md](../backend/eval/FIELD_TEST.md)).
Each memo is the spoken version of a labelled text case, with the same expected result, so this measures what speech
changes. Recorded by a team member in his own voice, with his consent. The audio stays off the repo; only the transcripts and
scores are committed. Room picked in the app is replayed as sent, and one memo was deliberately sent from the wrong room.

| Suite | Result | Cost | Speed | File |
|---|---|---|---|---|
| Voice (10 memos, 1 Hinglish, 1 wrong room picked) | **10 / 10 fully correct** · **0 confidently wrong** · **0 invented values** · handoff accuracy 1.00 · mean word error rate **0.07** · 0 equipment tags lost | $0.063 total, **$0.0063 per memo** | median 13.9 s | [20261208-023056-voice.md](../backend/eval/results/20261208-023056-voice.md) |

The first live run on the same recordings was 9/10 with **1 confidently wrong** (V10, a confirmation recorded as a
decision) and a wrong-room install that the eval didn't check yet (V09). Both were fixed, along with Whisper translating
Hinglish into English, before the run above (DECISIONS.md, "Voice memos"). Re-scoring needs a key and the recordings,
so this suite doesn't replay offline.

## Site Foresight (offline, 2026-12-17)

All synthetic data at placeholder rates. Held-out sites: 80 for accuracy and calibration, 40 of them for lead time and
decisions. Details and confidence intervals: [site-foresight/EVALUATION.md](site-foresight/EVALUATION.md).

| Figure | Value | Where it comes from |
|---|---|---|
| Demo, Room 204 | **HOLD** · decide by Wed 16 Dec 2026: expedite (expected **₹82,200**) vs do nothing (**₹1,49,200**, 4 days) · conflict if nothing is done **95%** (ensemble 90–98%) | `cd backend && uv run site-foresight run` / `explain --room 204` |
| Demo, other rooms | 101 **CLEAR** · 203 HOLD, re-check by Sun 03 Jan 2027 · 302 **UNVERIFIED**, dependencies known for 1 of 3 tasks | `uv run site-foresight run` |
| Next-day progress error | world model **0.0528** · trade average 0.0591 · plan 0.0643 | [results/train_metrics.json](site-foresight/results/train_metrics.json) |
| Conflict-probability Brier | world model **0.0924** · trade-average rollout 0.0957 · plan's yes/no 0.1972 | [results/evaluation.json](site-foresight/results/evaluation.json) |
| Conflicts flagged before they happened | **268 / 275** · steady warning median **11 days** · 82 of 418 covers without a conflict flagged anyway | same |
| Mean realised cost per decision (573 episodes) | planner **₹49,900** · always hold ₹62,261 · do nothing ₹70,791 · plan rule ₹72,049 · act now ₹80,217 | same |
| Where the programme already shows the conflict (167) | planner **₹1,29,350** · plan rule ₹1,66,244 | same |
| What the planner chose | do nothing 322 · hold 247 · add crew 4 · **expedite 0** | same |
| Site Foresight tests | **121 passed** | `cd backend && uv run pytest -q tests/test_foresight_*.py` |

## Red team (2026-12-06)

An agent whose only job was to make the system confidently wrong found **6 confidently wrong answers and 3
contradictions between tools**. **All 9 are fixed**, each with a regression test (`backend/tests/test_redteam_*.py`).

## The product

| Figure | Value | Where it comes from |
|---|---|---|
| MCP tools | **23** | `@mcp.tool` count in `backend/src/amber_site/mcp_server.py` |
| Backend tests | **635 passed, 1 skipped** (Dec 17, with the optional OpenCV extra; includes `tests/test_map_proxy.py`, 2 tests for the `/map/` proxy streaming the automatic build) | `cd backend && uv run pytest -q`. Earlier: 603 passed, 2 skipped (the skips: LettuceDetect model not cached, and `test_camera` without the optional OpenCV extra; with it, 604 passed and 1 skipped). 484 before Site Foresight (Dec 17, 120 tests in `tests/test_foresight_*.py`); 448 before the Dec 17 photo gate and phone notices (`tests/test_photo_quality.py`, `tests/test_notices.py`); 443 before the Dec 8 voice fixes; 420 before the Dec 8 "where is it?" RFI answer (`tests/test_rfi_where.py`, 23 tests) |
| Site map tests | **95 passed** (Dec 17: 76 + 19 for the automatic build) | `uv run pytest -q tests` at the repo root |
| Automatic build, sample CAD PDF | 11 / 11 rooms, 17 / 17 items at their drawn positions · scale 1:200 agrees with both dimension lines | `uv run sitemap build samples/auto-build/...` · `tests/test_autobuild.py` |
| Automatic build, sample scan read by gpt-6-luna (one live call, Dec 17) | 87 / 87 words · 11 / 11 rooms (corners within 0.41 m) · 16 / 17 items (median 0.28 m, worst 0.42 m off); CRAH-B1 flagged, not placed · 3,380 + 3,444 tokens | recording in `replay/sitemap/`, replayed offline by `test_recorded_gpt_6_luna_reading_of_the_scan` |
| Phone app unit tests | **4 passed** | `cd mobile && .\gradlew testDebugUnitTest` (`PhotoGateTest`) |
| Photo quality gate on the sample photos | refuses **1 of 10**: `np-crah-blurred.jpg` (sharpness 0.4; the other nine 352–1,037, threshold 12) | `tests/test_photo_quality.py`; the phone's `PhotoGateTest` gives the same verdicts |
| Photo quality gate on a real phone (Dec 17, 50 MP) | shaken photo, label unreadable: **5.0, refused** · steady photo: **128.6, accepted** · lens covered: refused | measured by hand on the phone's photos (not committed: personal photos); see DECISIONS S1 |
| Demo seed | 9 / 9 captures processed · 18 open flags, 6 critical · 11 drafts waiting for a person | `amber-site seed --reset --captures` |
| Demo seed with cameras | 16 / 16 items processed (+ 7 keyframes) · 21 open flags, 6 critical · 11 drafts | `amber-site seed --reset --captures --scenes` |
| Drill check on the sample site | **stop**, DN25 water feed **37 mm** away (confidence 0.90) · unrecorded wall: **unknown** (0.30) | `check_drill(18, 33, 1.15)` · `check_drill(46, 30, 1.0)` |
| Spec answer vs refusal | SB-2: `sccr_kA ≥ 50 kA` at **0.95** · ATS-1: not in the spec, **0.30**, a person decides | `lookup_spec` |
| Replay answers | 9–204 ms per call, **$0** | `tools/amber_story.py` |

## History (don't put these next to the figures above)

- Capture eval: 15/25 (Nov 29) → 20/30 → **28/30** (Nov 30, `20261130-155716.md`, reproduced Dec 4) → **30/30** (Dec 6).
- Spec search held-out: the set grew from 15 to 25 cases on Dec 5. 12/15 (Nov 30, old set) and 23/25 (Dec 5 and Dec 6,
  new set) measure different sets.
- Site suite: 8/8 runnable offline (Dec 2), 13/14 live (Dec 4, 14 cases then), **22/22** live (Dec 6, 22 cases).
