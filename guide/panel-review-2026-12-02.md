# Judge panel review (Dec 2, 2026, evening)

_Mock judging of Site Memory for Amber, Track 02 Contextual Intelligence, Student division._
_Reviewed at commit `a799526` (`main` = `claude/upbeat-darwin-ekmy54`, PR #5 merged; every feature branch is already in it)._
_Written by Claude at Gurnoor's request, for Gurnoor and Parv. Round 1 closes **Sun Dec 6, 11:45 PM IST** (our own cut-off 11:00 PM)._

> **How to read this file.**
> - Every finding marked 🔍 was **reproduced** on a fresh clone of the repo during this review. The command and
>   the output are given, so anyone can check it.
> - Scores are **our estimate** of how a panel would score us, not a measurement.
> - The fix list in [§6](#6-fix-plan-dec-2--dec-6) is a **recommendation**. Nothing in the code was changed by this review.
> - No earlier panel review is committed in the repo, so this one stands on its own. If an earlier review exists only
>   in a chat, its conclusions are not recorded here.

---

## Contents

- **Newest: [live re-run on the PR #9 code, Dec 6 evening](panel-review-2026-12-06-live.md)** ← start here
- [Dec 6 re-run on `main` after PR #9 (replay, morning)](#00-dec-6-re-run-on-main-after-pr-9-whats-done-whats-left)

0. [Dec 4 re-run on Gurnoor's machine, with a key](#0-dec-4-re-run-on-gurnoors-machine-with-a-key)
1. [Verdict on one screen](#1-verdict-on-one-screen)
2. [What we tested, and how](#2-what-we-tested-and-how)
3. [The panel: five judges, what each would love and attack](#3-the-panel-five-judges-what-each-would-love-and-attack)
4. [Verified bugs and loopholes](#4-verified-bugs-and-loopholes)
5. [Gaps against the brief](#5-gaps-against-the-brief)
6. [Fix plan, Dec 2 → Dec 6](#6-fix-plan-dec-2--dec-6)
7. [Demo video (≤ 5 min)](#7-demo-video--5-min)
8. [Pitch deck (10 slides)](#8-pitch-deck-10-slides)
9. [Hard questions and honest answers](#9-hard-questions-and-honest-answers)
10. [What not to do this week](#10-what-not-to-do-this-week)
11. [What we got right (keep it front and centre)](#11-what-we-got-right-keep-it-front-and-centre)
- [Appendix A: reproduce every finding](#appendix-a-reproduce-every-finding)
- [Appendix B: the Track 02 brief, as given](#appendix-b-the-track-02-brief-as-given)

---

## 00. Dec 6 re-run on `main` after PR #9: what's done, what's left

_Run by Claude on Sun Dec 6, about 14:00–15:00 IST, while Gurnoor was away. Code under test: `main` at **`2451044`**
(PR #9 merged; PRs #7 and #8 before it), checked out as a separate worktree. **Nothing was merged into or out of this
branch, and no product code was changed.** Everything ran in **replay mode with no key**, the way Kaya's automated
eval runs (AGENTS.md), so **$0 was spent**. Live re-checks were left out on purpose: AGENTS.md says to ask before spending
on the key, and you weren't here to ask. Raw outputs: [panel-rerun-2026-12-06/](panel-rerun-2026-12-06/)._

### 00.0 Live re-run with the key (Dec 6, 18:10–18:55 IST): the gaps above are closed

_Gurnoor asked for the whole Dec 6 check to be repeated **live**, budget $0.30–0.40. Same code: `main` at `2451044`
(fresh worktree, `AMBER_LLM_MODE=openai`, `AMBER_RECORD` off, so `backend/replay/` is unchanged and nothing was
committed to `main`). Spend about **$0.36**: seed $0.070, probe and smoke $0.025 (server cost log), site $0.057,
capture $0.184, and about $0.02 for rag, rules and grounding, which don't log a cost (Dec 4 figure). Raw outputs:
[panel-rerun-2026-12-06/live/](panel-rerun-2026-12-06/live/)._

| Check | Replay (this morning) | **Live (this evening)** |
|---|---|---|
| `seed --reset --captures` | 9/9 | **9/9 processed**, 22 live model calls, none cached |
| Judge probe (~45 calls) + `mcp_smoke.py` | Pass | **Pass, same outcomes.** B3 is a little stricter live (warranty question 0.3 `not_found`). Riser-door RFI: *"the records found don't answer it"* → `SITE_MANAGER`, instead of replay's *"unavailable"*. N9 holds live (*"Where is the generator stored?"* still `open`) |
| **Site suite** | 16/16 runnable; S05–S09, S11 need a key | **22/22 ran, 22/22 correct**: S05–S09 (headline *installed against a move decision*) and S11 (GEN-1) pass. 0 confidently wrong, 0 false flags, $0.057 |
| **Capture eval, 30 cases** | — | **30/30** (Dec 4: 28/30). C17 and C30 pass this run; they were flaky before, so quote the run, not "fixed". Recall, precision, field accuracy and handoff all 1.0; 0 confidently wrong, 0 invented; $0.0061 per case; median 10.5 s |
| Search (`--suite rag`) | — | **58/60**; dev 35/35, **held-out 23/25**, hit@1 0.95. `lookup_spec` never confident when the answer isn't in the spec: **11/11**. Full beats every single channel (p ≤ 0.039) |
| Rules | — | **6/7, 0 invented** (misses the 480 V half of §2.3.C, as before), 7/7 no-rule clauses clean |
| Grounding | — | **35/35**, with both the code check and LettuceDetect |

**What this changes.** For the PR #9 code, **nothing in the panel review is left untested for lack of a key**.
B5 is no longer "can't be shown": it passes live. It still can't be shown **offline** until those cases are
recorded (freeze run). B7 is halfway done: we now have live numbers on `2451044`, but the README still quotes Nov 30.

**Not covered by this run:** `main` moved on to **`a84f4e9`** at 17:22–17:58 (Judge Pack, red-team fixes). On that
code, offline: seed 9/9, site 16/16 runnable (same six need a key), and the **Judge Pack runs only 2/8** (J1–J3,
J6–J8 have no recordings committed), although the README says it needs no key. Fix it by committing the recordings (if
Parv has them) or recording them with the key, and quote numbers from whatever commit is submitted.

### 00.1 Bottom line

**The trust bugs that could sink us are all fixed and hold up under a judge-style probe.** B1, B2, B3, B6, B9, B10, B11,
B12, G1, G2, G3, N1–N3 and N5–N7 pass on `main` (B9 and N8 were checked in the code only, not in a browser or by
a port clash), mostly with exactly the numbers the decision log claims
(`docs/DECISIONS.md`). Three things are still open, and only one needs a key:

| # | What's left | Why it matters | Effort | Key? |
|---|---|---|---|---|
| **1** | **B5 + B7: the freeze run.** The headline *installed against a move decision* story (S06–S08) and the GEN-1 photo (S11) still say **"needs a key"** offline. The README still quotes *"Live run on the final code, 2026-11-30"* | An offline judge **cannot see our best feature**, and our headline numbers are three code versions old. This is the biggest Accuracy risk left | 1–2 h | **Yes**, about $0.30 |
| **2** | **B8: `license_plate` is still on `main`** (`camera_worker.py:26`). PR #10 removes it, but PR #10 won't be merged today | One `grep` by a judge = a Track 02 rule breach in our own repo | 30 min | No |
| **3** | **Stale counts in AGENTS.md** (says ~240 backend / 71 map tests; actual **356 / 76**) and DECISIONS Part 5 (351 / 73) | AGENTS.md is what a judging *agent* reads first. A wrong expected output reads as "broken" | 10 min | No |

Everything else is either done, a P2, or something only a person can do (§00.5).

**Panel estimate now: ≈ 8.3 / 10 weighted** (Dec 2: 7.1). With the three items above: **≈ 8.6.** Breakdown in §00.7.

### 00.2 What ran today (all replay, no key)

| Check | Result | Matches docs? |
|---|---|---|
| `seed --reset --captures` (fresh worktree) | **9/9 processed**, `LLM mode: replay (available: True)`. 18 open flags, 6 critical | ✅ DECISIONS Part 5 |
| Backend tests | **356 passed, 1 skipped** (155 s) | ⚠️ AGENTS.md says ~240 |
| Site map tests (root) | **76 passed** | ⚠️ AGENTS.md says 71, DECISIONS says 73 |
| `tools/mcp_smoke.py` | Exit 0, **22 tools**, every line as AGENTS.md describes ([smoke-replay.txt](panel-rerun-2026-12-06/probes/smoke-replay.txt)) | ✅ |
| Site suite (`--suite site`) | **16/16 runnable correct** of 22; 0 confidently wrong, 0 false flags, $0. **Needs a key: S05–S09, S11** ([result](panel-rerun-2026-12-06/eval-results/20261206-144922-site.md)) | ✅ (and that is B5) |
| Dec 6 judge probe: ~45 MCP + REST calls covering every B/G/N item ([probe.py](panel-rerun-2026-12-06/probes/probe.py), [output](panel-rerun-2026-12-06/probes/probe-replay.txt)) | All old findings pass; 3 small new ones (§00.4) | — |
| 3 × 201 parallel reads | **603 × 200**, 0 × 500, 0 × 404 | ✅ |
| Ideal map flags vs backend flags | **22 = 22**, the same codes (the backend's 22 = the 20 read just before + the 3rd open RFI + the not-read note sent during the probe) | ✅ (B12 closed) |
| APK release `v0.1-round1` | Public, anonymous download works (`eyes-of-amber-debug.apk`, 12.7 MB) | ✅ |
| Port 8000 | The old `0.0.0.0` `http.server` is gone; only `127.0.0.1` listeners | ✅ U6 |

**Not run today, and why:** live suites (need the key; see item 1); the dashboard and 3D map in a browser (PR #9 says
it checked every tab with no console errors; I didn't re-screenshot to save battery); the Android app; Claude Desktop.

### 00.3 Status of every earlier item

✅ fixed and verified today · ⚠️ partly · ❌ open · 👤 needs a person · ➖ by design / Round 2

| Item | Status | Evidence today |
|---|---|---|
| **B1** parallel reads → 500 / 404 | ✅ | 603/603 × 200 |
| **B2** agents approve; reversed decision approvable | ✅ | `AMBER_AGENT` approve → **403**; `PROJECT_MANAGER` approving the reversed ACT-0003 → **409**; flags unchanged afterwards |
| **B3** `lookup_spec` confident on gaps | ✅ | warranty **0.5 `low_confidence`**; refrigerant, spare breakers **0.3 `not_found`**; concrete 0.0; ATS-1 fault rating 0.3 `not_found` (PR #9). Answerable ones still 0.95 (switchboard clearance, SB-2 rating). All `needs_human` correct |
| **B4** public + licence | ✅ | Unchanged since Dec 4 |
| **B5** headline story offline | ❌ | S05–S09, S11 still "needs a key". **Item 1** |
| **B6** raw errors on site | ✅ | New unrecorded note → `not_read`, confidence 0, *"Stored, not read: …"*; room 307 brief says *"1 capture from here not read yet; a person should look"*, and "No open flags" |
| **B7** numbers from older code | ❌ | README line 226 still says *"final code, 2026-11-30"*. **Item 1** |
| **B8** plate reading | ❌ (on hold by your Dec 4 call) | Still on `main`. PR #10 removes it. **Item 2** |
| **B9** CDNs | ✅ | `view3d.js`, `setup.js` import from `./vendor/`. Nit: the 3D error text in `app.js:927` still says *"…connection to the script CDNs"* |
| **B10** live captures sort first | ✅ | New capture stamped **2027-02-03** (project calendar); brief shows *"Seen installed: CH-1 (2027-02-03)"* and *"today on it is 2027-02-03"* |
| **B11** API sharp edges | ✅ | `item="PO-1080"` → treated as the PO (0.7, `overdue`); unknown item with no qty → `needs_info`; `check_spot` has a message; REST accepts `marker` **and** `marker_id` |
| **B12** two maps, two flag lists | ✅ | 22 = 22 |
| **G1** late deliveries | ✅ | 4 `LATE_DELIVERY` flags (SB-2 critical, 23 days; UPS-1/2, PDU-B1 warnings, overdue). RFIs *"Is the SB-2 delivery late?"* and *"When does SB-2 arrive?"* answered **by AMBER from the ledger**, 0.9 |
| **G2** where delivered goods are | ✅ (one gap, N9) | `check_inventory` gives `received_into` + `where.sentence` with the delivery line cited; the room 308 brief lists everything stored there and where it goes next |
| **G3** generator | ✅ | GEN-1, PO-1090, DN-7741, task A-370. *"GEN-1: received into Loading Bay 308 on 2027-01-29 … goes to Hoist Landing 311: A-370 … from 2027-02-15."* RFI *"Has the generator arrived?"* answered by code |
| **G4** brief's words | ➖ deck | No code |
| **G5** real photos | ❌ 👤 | Not done. Say it plainly in the deck and REPORT §16 (it is already in Part 4) |
| **G6** voice eval | ❌ 👤 | Not done; the voice path works live (Dec 4). Round 2 proposal item |
| **G7, G8** | ➖ Round 2 | Proposal items |
| **N1** 404 on valid URLs | ✅ | 0 × 404 |
| **N2** third uncovered question | ✅ | Spare breakers → `not_found` |
| **N3** *why was DB-3C moved?* coin flip | ✅ | Answered **by code** from the decision trail, 0.9 (R03 passes offline now). *"Who approved … and when?"* correctly stays with a person |
| **N4** voice `VAGUE_DECISION` | ➖ | Waits on G6 |
| **N5** unknown type, no qty | ✅ | `flux capacitor` → `needs_info`, 0.7 |
| **N6** app wording | ✅ | `Portal.kt` picks the retry hint by screen; uploads marked `app` |
| **N7** cost on free runs | ✅ | Every envelope today `cost_usd: 0`; site suite $0.0 |
| **N8** port clash | ✅ (code says so; not re-tested) | Commit `9001569` |
| **C17 / C30** flaky | ⚠️ | C30 3/3 live after the fix; C17 1/3 (different variance). Report the freeze-run result, as DECISIONS Part 4 already says |
| **PR #9** three wrong answers | ✅ | `ask_why DB-3C` now says the move **"is waiting for review and not approved; until a person approves it, the drawing stands"**; ATS-1 `not_found` (both re-probed today). The 32 A isolator fix (no chiller vibration-isolator clause) is taken from PR #9 and its tests (356 pass), not re-probed |
| **U1** Claude Desktop | 👤 | Not verifiable from here |
| **U2** real phone, camera, mic | 👤 | Not verifiable from here |
| **U3** tunnel | 👤 | Only if you demo live; keep `AMBER_LLM_MODE=replay` |
| **U5** B8 + `RAG-assistant/` disclosure | 👤 | B8 still open (item 2) |
| **U6** old `http.server` | ✅ | Gone |
| **U7** where this review lives | 👤 | Still public on this branch, and **PR #6 (this branch → `main`) is still open**. Close PR #6 *without merging* so nobody merges the review into `main` by accident; the branch stays |

### 00.4 New findings today

None is a P0. All three fail safe (a person is asked, or the answer is incomplete but true).

- **N9 (P1, 1 h, no key). "Where is X stored?" as an RFI goes to a person, though we know the answer.** *"Where is GEN-1?"*,
  *"Where is the generator stored?"* and *"Where are the PDUs from PO-1080?"* all come back `open` (`rfi_open`, 0.5). Yet
  `check_inventory(tag="GEN-1")` already builds the exact sentence (*"GEN-1: received into Loading Bay 308 on 2027-01-29
  …"*), and *"Has the generator arrived?"* is answered by code. This is **the track's own third example** (*"can't find
  where it is stored"*). Fix: a fourth code answer in the RFI router for *where is / where are / stored* questions about a
  known tag or PO, returning `where.sentence` with its delivery-line citation. If there's no time, it's safe as it is,
  and Amber can call `check_inventory` directly. Say that in the handbook.
- **N10 (P2). `check_inventory(item="generator")` and `(item="generator", qty=1)` disagree.** Without `qty` it says GEN-1 is
  received (1.0). With `qty=1` it says *"No size or rating was said for the generator, so nothing is matched or ordered"*.
  That is right for an *order* (never guess a 2500 kVA unit), but it reads as "we have none". Fix later: add *"GEN-1
  (2500 kVA) is on site; say a rating to check against it."*
- **N11 (P2, wording). Replay jargon inside `ask_why`.** After an RFI is left open in replay, `ask_why DB-3C` lists *"RFI-0006 …
  (no model answer was available)"* under **Open issues**. True, but it reads like a fault. *"Waiting for a person to
  answer"* says the same thing in site words. Live, the reason reads better.
- **Nits:** `app.js:927` mentions CDNs (B9); `check_inventory("Siemens 3VA breaker")` still drops the make without saying
  so (B11 bullet 4; the answer *"No circuit breaker recorded"* is true).

### 00.5 What to do before 11:00 PM, in order

| # | Do | Who | Time | Cut if short? |
|---|---|---|---|---|
| 1 | **B8**: port PR #10's plate removal to `main` (only `camera_worker.py` + `camera_events.py` + their tests; PR #10's diff shows `PLATE_LABEL` → `IGNORED = {"person", "license_plate"}` and the `plate` event kind removed). Then `uv run pytest -q`. Update DECISIONS Part 4 (B8 → done) | either | 30 min | **No** |
| 2 | **B5 + B7 freeze run**, exactly as DECISIONS Part 4 lists it: `AMBER_RECORD=1` for capture, site, rag, rules, grounding on the frozen commit; commit `backend/replay/` + results; update README line 7 and line 226, REPORT §11 with **that** commit hash. After it, the offline site suite must say **22/22 runnable** | Gurnoor (key) | 1–2 h, ~$0.30 | **No.** If it really must shrink: site suite only (`--suite site`, ~$0.10, 30 min) to unlock S06–S08 offline |
| 3 | AGENTS.md: 356 / 76 tests, the expected offline site result (22 or 16 runnable, whichever is true after 2); DECISIONS Part 5 counts | either | 10 min | No |
| 4 | Close PR #6 without merging (U7) | Gurnoor | 1 min | — |
| 5 | Video, deck, Devpost form: not in the repo, so I couldn't check them. They're the gate now | both | — | Never |

**Order around the freeze.** Every **code** change (B8; N9 if you do it, about 1 h) goes **before** the freeze run, or
waits for Round 2. Otherwise the commit hash we quote isn't the code we submit. **My call: skip N9 today.** It fails
safe, and Amber can call `check_inventory`. **Doc-only changes are safe after the freeze**: the README Round 2
ideation, the proposal, the handbooks, AGENTS.md counts. They don't touch prompts or schemas, so the recordings stay
valid. **Don't** merge PR #10 today, and **don't** re-record replays after the freeze. Any prompt or schema change orphans the
recordings (PR #10's own note says so).

### 00.6 PR #10 and the Round 2 documents: how to write them so they score

**PR #10 (site watch) is a strong Round 2 opener, so holding it is the right call.** Round 2 is judged *"with extra
weight on how much the agent improved"*, and a ready, measured improvement (17/17 labelled CCTV sequences, 9/9 traps
quiet, $0.0026 per keyframe, 480 frames → 3 keyframes) is exactly that story. Merging it today would change the tool
count (22 → 23), the docs, the replays and the tests on deadline day.

**README "Round 2: site watch" ideation section (what to write):**
- One line on what it is: *fixed site cameras read against the project records; the model reads a keyframe into a
  fixed vocabulary, code decides.*
- The trust rules, word for word from PR #10: second keyframe before any warning (except smoke, fire, water); one flag
  per episode; every flag cites the keyframe and the record; unreadable ≠ clear; *not seen ≠ gone*; **people as a count
  only, no plates or faces, ever.**
- The checks it adds, mapped to the brief: *installed against the move decision* (our headline, now from CCTV),
  wrong room, keep-clear routes, deliveries with no open order, smoke, fire or water.
- **Label the numbers honestly:** *"Prototype on branch `claude/video-processing-optimization-923654` (PR #10): 17/17
  on 17 synthetic sequences in two live runs; not part of the Round 1 submission; real CCTV untested."* Don't put
  17/17 in the headline badges or next to the Round 1 results.
- Don't describe it in the present tense anywhere a judge could read it as shipped (README top, REPORT §§1–11, deck
  slides 3–8).

**Round 2 proposal (what it needs to win the "improvement" weight):**
1. **Baselines frozen now** from the freeze run (capture x/30, site x/22, held-out 23/25, not-in-spec 11/11, grounding
   35/35, rules 6/7, cost per capture), so Round 2 improvement is measurable against them.
2. Items in the brief's own words, each with the metric that will prove it:
   site watch (PR #10) · **lead-time ranges** (*"honest ranges, not single guesses"*, G8) · real photos (G5:
   *"N read, 0 invented"*) · voice eval (G6, settles N4) · second site written by the teammate who didn't write the
   code (G7) · `/setup` export so a traced site goes live on phones · Current vs Ideal map · access control per role
   (*a signed-in role, never a named person*).
3. What we will **not** do, to show judgment: no face or plate reading; no auto-approval; no sending mail ourselves.

**Handbooks (site manager, site workers): rules so they don't contradict the product.**
- Every action named must exist on `main` today, with its real label from PR #9's plain-English UI (*Today* tab,
  *Needs a person*, *Decision breaks the spec*, approvals by role). If it's PR #10, it isn't in the handbook.
- Roles, never names. Worker handbook: *the app sends a random device ID; never photograph people, faces or number
  plates; photograph the nameplate or tag, not the room.*
- Explain the honest answers in one line each, because they're what a new user will think is a bug: **"Unknown" on a
  wall = scan it, not safe** · **"Not seen installed" = nobody photographed it, not missing** · **"Not read yet" = the
  server had no model; a person will look** · **"Needs a person"** = Amber wasn't sure, so it asked instead of guessing.
- Manager handbook: why an agent's approval is refused (403) and why a reversed decision can't be approved (409), in
  site words. *"Settle which decision stands first."*
- Worker flow on one page: scan the door QR → see the room brief → send a photo, memo or note → what happens next.
  Add *"Before you drill: check the wall"* (STOP / check / clear / unknown).
- Point to N9: until it's fixed, *"where is X?"* goes through **Inventory** (or Amber's `check_inventory`), not an RFI.

### 00.7 Scores (panel's view, an estimate, not a measurement)

| Criterion | Weight | Dec 2 | **Dec 6, now** | After items 1–3 | What still holds it back |
|---|---|---|---|---|---|
| Accuracy | 40% | 7.0 | **8.0** | 8.5 | Headline story not runnable offline; numbers not from the final code; no real photos (G5) |
| Customer value | 30% | 7.5 | **8.5** | 8.5 | "Where is X?" RFI (N9) |
| Trustworthiness | 20% | 7.0 | **8.5** | 9.0 | `license_plate` on `main` (B8) |
| Build quality | 10% | 6.5 | **8.5** | 8.5 | Stale expected outputs in AGENTS.md |
| **Weighted** | | **≈ 7.1** | **≈ 8.3** | **≈ 8.6** | |

The jump since Dec 2 is real and it's on the criteria that weigh most: every trust bug a judge would hit in five minutes
is gone, and the procurement link (late deliveries, where things are, the generator) now reaches Amber over MCP. **What
remains is mostly about proof, not code: let an offline judge see the headline story, and quote numbers from the code
we submit.**

---

## 0. Dec 4 re-run on Gurnoor's machine, with a key

_Run by Claude on Fri Dec 4, 11:00–11:40 IST, on Windows 11 with uv 0.13.7, at merge commit `e9fcc00` (this branch +
`main` up to `73b8098`: LICENSE, AGENTS.md). **No product code changed between the Dec 2 review and this run**, so every
Dec 2 finding was re-tested on the same code, this time **with the OpenAI key and the LettuceDetect model** that the
cloud session didn't have. Raw outputs are in [panel-rerun-2026-12-04/](panel-rerun-2026-12-04/)._

> **The live numbers below are a check, not the submission run.** The README and the deck should still quote **one**
> run on the frozen code after the P0 fixes (B7). Nothing was recorded (`AMBER_RECORD` off), so `backend/replay/` is
> unchanged. Total spend on the key: **about $0.40** (live seed and probes $0.11 by the server's cost log, eval suites
> about $0.25, plus `models-check` and one TTS clip).

### 0.1 Bottom line

**Everything that could be tested from this machine has now been tested.** What's left is (a) the bugs and gaps below,
which are all still open, and (b) [seven things only a person can do](#04-only-you-can-do-these).

The live run is **good news for Accuracy**. Every number the README and REPORT quote reproduces on today's code. That
includes the headline feature, which the cloud review couldn't run at all: **S06–S08 "installed against a move
decision" pass live.** The code changes since Nov 30 didn't break anything (B7 risk ↓). The trust bugs are just as real
live as offline. **B3 is a little worse live** (the MCP default answers 0.95 to all three uncovered questions).

### 0.2 What ran, and what came out

| Check | Mode | Result | Same as the README / REPORT? |
|---|---|---|---|
| `models-check` | live | All 7 models reachable on the key (`gpt-6.1-terra`, `gpt-6-luna`, `text-embedding-3-large`, Whisper); LettuceDetect loads from the local cache | — |
| Backend tests | replay | **191 passed, 1 skipped** (77 s). Only `test_camera` skips (no OpenCV). **`test_lettuce_integration` now runs and passes**, unlike in the cloud | ✅ |
| Site map tests (root) | — | **71 passed** | ✅ |
| `seed --reset --captures` | replay | 9/9 processed, 3 s | ✅ |
| `seed --reset --captures` | **live** | **9/9 processed**, 140 s | ✅ (first live seed on record) |
| Fresh `git clone` over anonymous HTTPS (no credentials) + AGENTS.md one-command seed | replay | Clone works (repo is public), 9/9 processed in 49 s on a warm uv cache | ✅ |
| `mcp_smoke.py` over HTTP | replay + live | Exit 0 both ways. Live: the riser-door RFI stays open with *"the records found don't answer it"* (better than replay's *"unavailable"*) | ✅ |
| MCP over **stdio** (`amber-site mcp`, the transport Claude Desktop uses) | replay | 21 tools, every probe answers as over HTTP | ✅ |
| **Capture eval, 30 cases** | **live** | **28/30**, the **same two misses as Nov 30** (C17 `MOVE_POSITION_APPROX`, C30 Hinglish socket). Recall 0.955 / precision 0.962, field accuracy 1.0, handoff 1.0, **0 confidently wrong, 0 invented**, $0.189 total, $0.0063 per case, median 11.1 s, p90 19.7 s | ✅ identical |
| **Site suite, 14 cases** | replay | 8/8 runnable correct; S05–S09, R03 need a key | ✅ |
| **Site suite, 14 cases** | **live** | **13/14**: **S05–S09 all pass**, including S06–S08 *installed against a move decision*. R03 missed (see N3). 0 confidently wrong, 0 false flags, $0.045 | new |
| Search eval (`--suite rag`) | live | Full: **45/50**; dev 33/35, **held-out 12/15, hit@1 0.92**; full beats every single channel (McNemar p ≤ 0.012). *Abstains when it should*: **2/6** (held-out **0/2**), which is B3 showing up in our own metrics | ✅ (abstention not quoted anywhere) |
| Rule extraction (`--suite rules`) | live | 6/7 rules (misses the 480 V half of §2.3.C), **0 invented**, 7/7 no-rule clauses clean | ✅ same as REPORT §11 |
| Grounding (`--suite grounding`) | live | **35/35**, with both the code check and LettuceDetect | ✅ |
| **Voice** (Whisper → pipeline), 1 synthetic walk (`make_audio.py --only 01`, 39 s, 2 TTS voices) | live | Processed in 29 s for $0.015 (`whisper-1` + `gpt-6.1-terra`): DB-3C → Spine Corridor, `MOVE_TARGET_CONFLICT` (A-315 fire-stopping), `SCHEDULE_ZONE_STALE`, plus a `VAGUE_DECISION` (see N4) | first live voice run on record |
| **Android app** (`mobile/dist/eyes-of-amber.apk`) on the local emulator (API 37) | replay | Installs, launches, connects by typed link, **sends a note**; the server stores it with device ID `EOA-FD9BACA3` and no name. Screens: [connected](panel-rerun-2026-12-04/screens/android-connected.png), [sent](panel-rerun-2026-12-04/screens/android-note-sent.png) | ✅ (camera and mic not tested, see §0.4) |
| Dashboard and `/map/` in a browser | replay | Both load; the 3D map compiles from the backend. Dashboard first load was fine this time, but B1 still fails under load | ✅ / ❌ B1 |
| Door-QR brief, phone width | replay | Raw `LLMUnavailable` text is the *"Most serious"* issue ([screenshot](panel-rerun-2026-12-04/screens/room-307-brief-raw-error.jpg)) | ❌ B6 |
| Secret scan of the whole history (all refs) for `sk-…`; `.env` tracked? | — | **No key in any commit; `.env` was never tracked.** Safe to stay public | ✅ |

### 0.3 Status of every Dec 2 item

✅ done · ❌ still open (re-confirmed today) · 🆕 new today · 👤 needs a person

| Item | Status | What today's run showed |
|---|---|---|
| **B1** concurrent reads → 500 | ❌ | 3 × 201 parallel reads: **26–31 × 500 in replay, 42–51 × 500 live (~23%)**. 🆕 It also returns **404 on valid URLs** (5–7 per run): the project lookup comes back empty on the shared cursor, so the API says *"not found"* about a project that exists. That's a silent wrong answer as well as an error. Server log: `TypeError: 'NoneType' object is not subscriptable` (46), `InterfaceError` (33), `IndexError` (9) |
| **B2** anyone approves anything | ❌ | `POST /api/actions/ACT-0003/approve {"role":"AMBER_AGENT"}` → approved; the critical `DECISION_CONFLICTS_SPEC` flag closed (1 → 0); `ask_why SB-2` says *"DEC-0003 was approved"*; **Ideal map moved to v2 "ACT-0003: set_requirement on SB-2"** |
| **B3** `lookup_spec` confident on uncovered questions | ❌, and wider | MCP default (`answer=false`): warranty **0.95**, refrigerant **0.90 replay / 0.95 live**, 🆕 *"how many spare breakers per distribution board?"* (not in the spec either) **0.90 / 0.95**, all with `needs_human: false`. With `answer=true` (live) all three correctly give **0.3, `not_found`**. So the model path is right and the default is wrong. The fix can be as small as making the gate run on the no-answer path too, or defaulting `answer=true` over MCP. Search eval *abstains when it should* is 2/6 for the same reason |
| **B4** private repo, no licence | ✅ | `gh api` → `"private": false`. LICENSE added on `main` (evaluation-only terms; GitHub shows it as **"Other" / NOASSERTION**, which is expected for a custom licence). History is clean of keys. The **APK release `v0.1-round1` downloads anonymously** (HTTP 200, 12.7 MB, the same build tested on the emulator). ⚠️ All branches are public too, **this review included** (see U7) |
| **B5** headline story can't run offline | ❌, **now proven live** | S06–S08 pass live. Still no recordings, so offline judges can't see it. Fix as planned: `AMBER_RECORD=1` on the frozen commit |
| **B6** raw errors on site | ❌ (replay only) | Replay: `PROCESSING_FAILED … LLMUnavailable…` is the *Most serious* line on the 307 brief and sits in the Unplaced tray. Live: the same note becomes an honest `UNLINKED` flag ("'307 isolator' matches nothing"). **Kaya's automated eval runs in replay (AGENTS.md), so this is what they'll see** |
| **B7** numbers from older code | ❌ (risk ↓) | Live today = 28/30 with the same misses, 12/15 held-out, 35/35 grounding, 6/7 rules. Nothing regressed, but the README still says "final code, 2026-11-30". Re-run once after the P0 fixes and quote that run |
| **B8** licence-plate reading | ❌ 👤 | `camera_worker.py:26 PLATE_LABEL = "license_plate"` still on the branch. Q7 is a team call (Parv) |
| **B9** CDNs | ❌ | `index.html:10`, `view3d.js:2`, `setup.js:5-6` still load Three.js, OrbitControls and pdf.js from cdnjs/jsDelivr |
| **B10** live captures sort before the seeded story | ❌ | After a live note and a live CH-1 install check, the 307 brief still says *"Latest change (2027-01-26)"* and doesn't mention *seen installed* |
| **B11** API sharp edges | ❌, and wider | `check_inventory(item="PO-1080")` → empty at **1.0**; `check_spot` has no `message`; REST `marker_id=` (the MCP name) → *"No room found at that spot"*. 🆕 `check_inventory(item="generator")` with **no `qty`** → empty, **confidence 1.0, no handoff**; with `qty=1` it correctly says *"isn't an item type we know"* (0.7, `needs_info`) |
| **B12** two maps, two flag lists | ❌ | Unchanged code (compiler still raises `LATE_DELIVERY`/`SCHEDULE_ZONE_MISMATCH`, backend doesn't) |
| **G1** late deliveries invisible to Amber | ❌ | `check_inventory(tag="SB-2")` → PO-1042, promised 2027-02-24, `late_for_need: true`. But there's no flag, and the RFI *"Is the SB-2 delivery late?"* is **raised to a person even with the model on** (live, $0.003) |
| **G2** delivered goods have no location | ❌ | DN-7734 still in the dashboard's **Unplaced** tray |
| **G3** no generator | ❌ | See B11: *"'generator' isn't an item type we know"* |
| **G4** say "right thing, right place" in the brief's words | ⏳ deck | No code needed; S03 wrong-room passes live |
| **G5** real photos | ❌ 👤 | Needs someone to photograph 10–15 real nameplates |
| **G6** voice not measured | ❌ (unblocked) | 🆕 The voice path **works live** (one walk, above). The 5-case audio eval is still to do: `make_audio.py` (≈ 2,000 TTS characters) + a small eval loop |
| **G7, G8** generalisation, forecast ranges | P2 | Unchanged; roadmap slide |

**New findings today (not in the Dec 2 list):**

- **N1 (P0, part of B1).** Concurrent reads also return **404 for a project that exists**, as above. The B1 test should
  assert *no 404s and no 500s*.
- **N2 (P0, part of B3).** A third uncovered question is confident, and live the default path scores all three at 0.95.
  Add *"spare breakers per DB"* to the held-out "not in spec" set with the other two.
- **N3 (P1). R03, *"why was DB-3C moved?"*, is flaky live: 2 passes in 4 runs.** The failures came back as
  `open (insufficient)` once and `open (unverified)` once: retrieval missed the walk, then LettuceDetect rejected the
  answer. Both fail safe (raised to the site manager, never wrong), but this is the **demo's own story question**, so
  in a live demo or a judge's run it's a coin flip. Look at which sources the RFI path pulls for a *why* question about
  an element with a recorded decision. `ask_why(element="DB-3C")` itself answers reliably, so the RFI path could reuse it
  for *why* questions about a known element. Runs: [112033](panel-rerun-2026-12-04/eval-results/20261204-112033-site.md) ✗,
  [112842](panel-rerun-2026-12-04/eval-results/20261204-112842-site.md) ✓,
  [113037](panel-rerun-2026-12-04/eval-results/20261204-113037-site.md) ✗,
  [113259](panel-rerun-2026-12-04/eval-results/20261204-113259-site.md) ✓.
- **N4 (P1, part of G6).** The voice version of walk 01 raised a **`VAGUE_DECISION`** on top of the move and its
  conflicts (*"doesn't say which element or what exactly changes"*). The text version of the same walk (eval C01) doesn't.
  **Not like for like, though:** the audio went into a database where the live seed had *already* processed the text
  of walk 01, so the extra flag may come from the duplicate context rather than the transcript. The G6 audio eval
  (fresh database per case, like C01) settles it. Don't read this as a voice-path bug yet.
- **N5 (P1, part of B11).** `check_inventory(item=<unknown type>)` without `qty` is confidently empty (1.0). An unknown
  item type should hand off whether or not `qty` is given.
- **N6 (P2). Android app wording.** A connect timeout on the *Connect* screen says *"Tap Send again (it won't be stored
  twice)"*. There's no Send button on that screen; it should say *"Tap Connect again"*. The server also records app
  uploads as `uploaded_via: "api"`, so the Feed can't tell app captures from scripts.
- **N7 (P2). Cost shown on free runs.** In replay, envelopes and the offline site suite report the **recorded** cost
  (`lookup_spec` $0.000269, site suite $0.0196) although nothing was spent. (Checked: the Dec 2 cloud run, with no key
  at all, reports the same $0.01961, so replay makes no hidden live calls when a key is present.) A judge comparing *"cost per run"* will be
  confused. Label it `recorded_cost_usd` in replay, or report 0 plus a note.
- **N8 (P2, docs). `serve` doesn't notice another server on `0.0.0.0:8000`.** On this machine an old `python -m
  http.server` held `0.0.0.0:8000`. `serve` still bound `127.0.0.1:8000` without a warning, and `localhost:8000` then
  reached the *other* server (the Appendix A `curl localhost…` commands got `501 Unsupported method`). Add a row to
  AGENTS.md's troubleshooting table, and use `127.0.0.1` rather than `localhost` in Appendix A and the README.

### 0.4 Only you can do these

None of these can be done from a terminal, or they need your OK because they change something outside the repo.

| # | What | Why it's yours | How (about 10 min each) |
|---|---|---|---|
| U1 | **Claude Desktop end to end** | It means editing your Claude Desktop config. The stdio server itself is verified above | Copy [docs/claude_desktop_config.example.json](../docs/claude_desktop_config.example.json) into Claude Desktop's config, with `AMBER_LLM_MODE=replay` in its `env`. Restart, then ask *"what's behind the wall at 18, 33, 1.15 m?"* and *"why is DB-3C where it is?"* Screen-record it for the video (§7, 3:35) |
| U2 | **Real phone**: install the APK from `/app.apk`, scan a **door QR** with the phone camera, **Take photo** and **Record voice** in the app | The emulator has no real camera or mic, and the QR scanner needs Google Play services | Do it during the dry run (§6 item 17) over the tunnel (U3) |
| U3 | **cloudflared quick tunnel** | It publishes an **unauthenticated** server on the internet. In live mode, strangers could spend your key | Installed at `C:\Program Files (x86)\cloudflared`. Run it **with `AMBER_LLM_MODE=replay`** unless you're actively demoing, and stop it afterwards: `cloudflared tunnel --protocol http2 --url localhost:8000` (or `127.0.0.1:8000` given N8) |
| U4 | **G5: photograph 10–15 real nameplates** (equipment only, no people, no faces) | Needs a person on campus | Then Claude can run them as live install checks and write the *"N read, 0 invented, M sent to a person"* line |
| U5 | **Decide B8/Q7** (drop plate reading, move the camera pilot to a branch) and **confirm `RAG-assistant/` disclosure** with the organizers (repo-state §6 item 3) | Team and organizer calls | Discord |
| U6 | **Stop the old `python -m http.server`** on port 8000 (PID 33272, started 1:54 AM today). **Do it now:** it listens on `0.0.0.0`, so it serves the folder it was started in to everyone on your network | It's your process, so I didn't touch it | `Stop-Process -Id 33272` |
| U7 | **Decide where this review lives.** The repo is public, so judges can browse this branch, including this list of P0 trust bugs | Your call; nothing was moved | Options: leave it (it shows rigour, and the bugs will be fixed), or after the fixes land move `guide/panel-review-*` and `guide/panel-rerun-*` to a private fork or out of the repo |

### 0.4b Decisions (Gurnoor, Dec 4)

- **B8 (plate reading): on hold.** Keep it in the code for now; Gurnoor will decide with Parv.
- **G1 (late deliveries), G2 (where delivered goods are), G3 (generator): decided, we build them.** Each must reach
  Amber over MCP as flags and answers (`list_open_flags`, `room_brief`, `check_inventory`, RFIs answered from the
  ledger), not only on the map.
- **C17 and C30 are flaky, not fixed misses.** Re-run live twice on Dec 4: each failed once and passed once
  ([133711](panel-rerun-2026-12-04/eval-results/20261204-133711.md) ✗✗, [133800](panel-rerun-2026-12-04/eval-results/20261204-133800.md) ✓✓).
  C17: the model sometimes drops "north" (`to_value: "1 m"`), so the bare-direction rule never fires. C30: the model
  sometimes leaves out the material ("socket outlets") from the Hinglish line, so nothing matches inventory. REPORT §11
  says C17 "passes live on its own", which is only half true; correct it after the fix.

### 0.5 What this changes in the fix plan (§6)

The order in §6 still holds. Three adjustments:

1. **B3 is cheaper than planned.** The `answer=true` path already gets `not_found` right live, so the gate mainly has to
   cover the default path. Add the three questions from §0.3 to the held-out set.
2. **Add N3 to Thursday's P0 list (1 h).** The *why was DB-3C moved* RFI is the story we tell on stage.
3. **B5 + B7 are one command away** and known to pass (13/14 site, 28/30 capture today). After the P0 fixes, run
   `AMBER_RECORD=1` once for all suites (about $0.30 at today's prices), commit `backend/replay/` and the results, and
   update the README with that run's commit hash.

---

## 1. Verdict on one screen

**The product is strong and unusually honest. What can still sink it is a handful of bugs a judge will hit in
their first five minutes, not missing features.** Four of them are severe:

1. 🔍 **The dashboard can open on "Can't reach the API: Internal Server Error".** One SQLite connection is shared by
   every thread, and only writes take the lock. Eight parallel reads gave **41 of 200 requests failing with 500**
   ([B1](#b1-concurrent-reads-crash-with-500-errors-p0)).
2. 🔍 **Anyone can approve anything over REST, with any role string, including `AMBER_AGENT`.** Approving the
   35 kA deviation that the consultant had already reversed went through silently. It resolved the critical spec
   flag and **rewrote the Ideal map to the spec-breaking 35 kA board**
   ([B2](#b2-the-approval-gate-has-two-holes-p0)). This undercuts our core claim: "nothing commits until a person
   approves, and agents can't approve".
3. 🔍 **`lookup_spec` is confidently wrong about what the spec doesn't cover.** *"What is the warranty period for
   the UPS batteries?"* returns **confidence 0.95, `needs_human: false`**, and *"what refrigerant must the chillers
   use?"* returns **0.90**. Neither word appears anywhere in the specs
   ([B3](#b3-lookup_spec-is-confident-about-things-the-spec-doesnt-say-p0)). The brief says: *"not sure, check with a
   human" scores better than a confident wrong answer.*
4. 🔍 **The repo is private and has no LICENSE.** If the Devpost link opens to a 404 for the judges, nothing else
   counts ([B4](#b4-the-repo-is-private-and-has-no-licence-p0-blocker)).

Two more are cheap and visible: the **headline "installed against a move decision" story can't run without a key**
([B5](#b5-the-headline-install-against-decision-story-cant-run-offline-p0)), and **raw exception text appears on the
door-QR room brief** as the room's "most serious" issue ([B6](#b6-raw-errors-reach-the-people-on-site-p0)).

### Estimated scores (panel's view, out of 10)

| Criterion | Weight | Now | After the P0 + P1 fixes | What moves it |
|---|---|---|---|---|
| Accuracy | 40% | 7.0 | 8.5 | B1 race gone, B3 relevance gate, live re-run on frozen code, real-photo test |
| Customer value | 30% | 7.5 | 8.5 | Late deliveries and "where is it?" reach Amber (G1, G2); less noise on the dashboard |
| Trustworthiness | 20% | 7.0 | 9.0 | B2 approval guard, B3, no raw errors, plate reading removed |
| Build quality | 10% | 6.5 | 8.5 | Public repo, race fixed, CDN libraries vendored, one clean eval run |
| **Weighted** | | **≈ 7.1** | **≈ 8.6** | |

The P0 list fits in **one day (Dec 3)**. P1 fits in Dec 4. That leaves Dec 5 for the video and the deck, which
haven't been started ([guide/repo-state.md](repo-state.md) §1). **That schedule is the biggest risk of all.**

---

## 2. What we tested, and how

On a **fresh clone** of `a799526`, with **no OpenAI key** (replay mode), exactly as a judge would start:

| Check | Result | Matches the README? |
|---|---|---|
| Backend tests | **190 passed, 2 skipped** (25 s) | ✅ |
| Site map tests (repo root) | **71 passed** | ✅ |
| `amber-site seed --captures` with no key | All 5 captures + 4 photos processed in **1.4 s** | ✅ |
| `eval/run_eval.py --suite site` with no key | **8/8 runnable correct**, 0 confidently wrong, 0 false flags; S05–S09 and R03 need a key | ✅ |
| `amber-site serve` | Dashboard on 8000, 3D map on 8001 and at `/map/` | ✅ |
| `tools/mcp_smoke.py` | **21 tools**, every call as described | ✅ |
| ~40 judge-style MCP and REST calls the team never scripted | Most answers correct and honest; the failures are listed in §4 | — |
| Parallel load (8 threads, 200 reads) | **41 × HTTP 500** | ❌ (B1) |
| Screenshots: dashboard, Ideal map, door-QR room brief on a phone | Dashboard first load showed the API error page; brief shows raw errors | ❌ (B1, B6) |

**Not verified here (and why):** live model runs (no key in this environment); LettuceDetect (the reviewer's sandbox
couldn't download the CPU torch wheel from `download-r2.pytorch.org`, so tests ran with `AMBER_GROUNDING=off`;
that's this sandbox's network, not a project bug); the Android app; `cloudflared`; Claude Desktop over stdio.

**Things that were wrong in the reviewer's first pass and are corrected here**, so nobody repeats them:
- `check_spot` over REST takes `marker`, not `marker_id` (MCP takes `marker_id`). With the wrong name it answers
  "No room found at that spot" rather than an error, which is a small issue of its own ([B11](#b11-small-api-sharp-edges-p1)).
- `check_inventory` takes a PO as `po=`, not as `item=`. With `po=` it works. Given as `item="PO-1080"`, it returns nothing
  at confidence 1.0 ([B11](#b11-small-api-sharp-edges-p1)).
- Stock rows **do** report where they are (`stock[].where` = "Loading Bay 308"), and order lines **do** carry
  `late_for_need`. The gaps are that received deliveries have no location and lateness never becomes a flag
  ([G1](#g1-late-deliveries-are-invisible-to-amber-except-through-check_inventory), [G2](#g2-where-is-it-delivered-goods-have-no-location)).

---

## 3. The panel: five judges, what each would love and attack

Round 1 judges are the Kaya team plus Edition 1's winning teams, trying each agent on *their own* realistic examples.
The finale adds Kaya's CEO and a panel. The five lenses below are **composites we made up** to cover those seats,
not real people.

### J1 · Founder / CEO lens (customer value, the story, "is this Amber?")

**Would love:** *"Every site decision is pinned to the spot where it was made"* is a crisp product. The drill check
(*"stop: DN25 water feed 37 mm away"*), the door QR and the install check are things a superintendent understands in
five seconds. "No approve tool, by design" shows we understand how Amber has to behave.

**Would attack:**
- *"Amber is a procurement agent first. Where does this make procurement better?"* Today the strongest procurement
  signal on the site, **SB-2 arriving 23 days after its install task needs it**, is a critical flag on the Ideal map
  but **not** a flag Amber sees over MCP ([G1](#g1-late-deliveries-are-invisible-to-amber-except-through-check_inventory)).
- *"Why two maps?"* The dashboard (Leaflet 2D) and the Ideal map (2D/3D) show the same plan in two styles on two ports,
  with **different flag lists**: the map shows `LATE_DELIVERY` and `SCHEDULE_ZONE_MISMATCH`, which the dashboard
  never shows. Pitch one product: the **3D site twin** for people, **MCP** for Amber, and the dashboard as the
  approvals console.
- *"Would a superintendent use it tomorrow?"* The dashboard opens with **15 open flags, 10 awaiting approval and 8
  queued**. Show *"3 things to act on today"* first.

### J2 · Superintendent / procurement manager lens (would I use this on Monday?)

**Would love:** room brief on a phone with no app; "unchecked, not missing"; flags raised to a **role**; vendor
notice drafted for DN-7734; never ordering a guess (*"that AC thing"* → a question).

**Would attack:**
- The delivery note says **"Deliver to: Loading Bay"**, yet DN-7734 sits in the **Unplaced** tray. The track's own
  example is *"a warehouse lead can't find where material is stored"* ([G2](#g2-where-is-it-delivered-goods-have-no-location)).
- *"Is SB-2 late?"* as an RFI goes to a person (offline) although the answer is in our own tables
  ([G1](#g1-late-deliveries-are-invisible-to-amber-except-through-check_inventory)).
- **Organizers' prompt:** *"a photo of a delivered **generator** matched to its order line, its laydown area and the work
  that needs it"*. Our sample site has **no generator**, and `check_inventory("generator")` answers
  *"'generator' isn't an item type we know"* ([G3](#g3-no-generator-the-organizers-own-example)).
- Where does "what's behind this wall" data come from? A foreman **types it in** (`record_wall_contents`). Say so, and
  pitch "pre-close photos → model proposes the record → person confirms" as Round 2.

### J3 · AI / ML lens (accuracy and honesty of the numbers)

**Would love:** LLM extracts, code decides; quote + re-parse grounding; two independent readings; held-out retrieval
questions reported next to development ones; 28 corrupted answers in the grounding suite; misses explained.

**Would attack:**
- 🔍 **B3**: high confidence for questions the spec doesn't answer. The documented *"`not_found` 4/4 live"* holds only
  with `answer=true`, but MCP defaults to `answer=false`.
- **Generalisation.** All 30 + 14 cases are written by us, on one 16-element synthetic site, with **clean rendered
  nameplates** ("SAMPLE RENDER – NOT A REAL PRODUCT"). A judge's own phone photo (glare, angle, dirt, handwriting)
  tests something we have never measured ([G5](#g5-photo-reading-is-untested-on-real-photos)).
- **The 28/30 is from Nov 30.** `pipeline.py`, `confidence.py`, `checks.py` and `schemas.py` changed after that run
  (camera branch, bare-direction rule, two new mismatch codes). Mostly additive, but *"live run on the final code"* is no
  longer literally true ([B7](#b7-the-headline-numbers-are-from-older-code-p0)).
- **Voice is not measured.** The eval feeds transcript segments, so Whisper is never tested (G7 in the sprint plan).
- The spec corpus is **235 lines across 7 short markdown sections**. *"Document understanding beyond basic OCR"* is
  hard to claim without one real-looking PDF spec or drawing.

### J4 · Platform / integration lens (can Amber plug in tomorrow?)

**Would love:** one JSON envelope everywhere, including errors; 21 well-described MCP tools; idempotency keys;
guarded `media_url` fetch; HTTP + stdio; signed webhook for raises; cost and latency per run.

**Would attack:**
- 🔍 **B1**: 20% of reads fail under light concurrency. Amber polling `list_raises` while a person uses the dashboard
  is exactly this load.
- 🔍 **B2**: the trust boundary only exists over MCP. The REST approve endpoint takes any role string.
- **Install weight.** `torch` + `lettucedetect` are hard dependencies even with `AMBER_GROUNDING=off`, and the model
  downloads about 600 MB on the first "why?" answer. Make them an optional extra.
- The 3D view and the setup page load **Three.js and pdf.js from CDNs**. On venue Wi-Fi in Mumbai, 3D can go blank
  ([B9](#b9-3d-and-setup-depend-on-cdns-p1)).
- `RAG-assistant/` (an older project, with the **uv documentation** as its corpus) sits at the top of the repo and
  makes the repo look bigger and less focused than it is.

### J5 · Edition 1 winner lens (is it deeper than a wrapper? is it new?)

**Would love:** the "installed against a move decision" check, which only works because we store the decision. A
photo-on-a-plan tool can't do it. Drill check with *unknown ≠ clear*. RFIs that Amber answers only when it can cite
a source. LangGraph checkpoints, a record-and-replay mode, and eval suites with an honest "needs a key" bucket.

**Would attack:**
- *"Edition 1 was physical signals; this edition is hardware plus software."* The fixed-camera pilot reads
  **licence plates** ([B8](#b8-licence-plate-reading-is-on-main-p0)). The track rule says no tracking of real people
  and *use synthetic driver IDs*. A judge who greps for `license_plate` will mark it down, however well it is masked.
- *"Show it working on something you didn't build."* Every demo input is ours ([G5](#g5-photo-reading-is-untested-on-real-photos)).
- *"Forecasting: honest ranges."* We give single dates (`LATE_DELIVERY` is a single comparison). Fine to leave for
  Round 2, but say it before they do.

---

## 4. Verified bugs and loopholes

Severity: **P0** = fix before submitting (judges will hit it or it breaks a stated claim) · **P1** = fix if at all
possible · **P2** = Round 2 or a note in the README.

### B1. Concurrent reads crash with 500 errors (P0)

🔍 **Repro:** with `serve` running, 8 threads × 200 GETs on `/flags`, `/map`, `/actions` gave
`{200: 155, 500: 41, 404: 4}` (the 404s were a wrong URL in the test). The first dashboard screenshot showed only
**"Can't reach the API: Internal Server Error"**. Server log: `IndexError: tuple index out of range` in `row_dict`
and `sqlite3.InterfaceError: bad parameter or other API misuse`, both from `_project()` → `one(app.conn, …)`.

**Cause:** [db.py:181](../backend/src/amber_site/db.py#L181) opens one connection with `check_same_thread=False`.
[api.py:62](../backend/src/amber_site/api.py#L62) (`_t`) and `mcp_server._in_thread` run every service in a worker
thread on that same connection. `app.lock` ([services.py:53](../backend/src/amber_site/services.py#L53)) is only taken
around writes, so reads share cursors across threads.

**Fix:** one connection per thread for reads (`threading.local()` behind `app.conn`); WAL already allows concurrent
readers. Keep writes under `app.lock`. **Don't** just wrap every service in `app.lock`: services that call a model
(capture, RFI, "why?") would then freeze the dashboard for 10–20 s. Add a test: 8 threads × 50 reads, expect no
errors. **Effort: 1–2 h.**

### B2. The approval gate has two holes (P0)

🔍 **Repro:**
```bash
curl -X POST localhost:8000/api/actions/ACT-0003/approve -H 'content-type: application/json' -d '{"role":"AMBER_AGENT"}'
```
returned `approved`, confidence 1.0, no warning. ACT-0003 is the **35 kA deviation request**. The consultant had
already reversed that decision (DEC-0004, open `CONTRADICTORY_DECISIONS`). After the approval:
- `ask_why SB-2` says *"DEC-0003 was approved"*;
- the critical `DECISION_CONFLICTS_SPEC` flag was resolved;
- **the Ideal map moved to v2: "ACT-0003: set_requirement on SB-2 (Use the in-stock 35 kA switchboard…)"**.

**Cause:** [services.py:1300](../backend/src/amber_site/services.py#L1300) only checks that the role *looks like* a
role label. [services.py:1327](../backend/src/amber_site/services.py#L1327) (`_apply_decision`) approves the decision
and resolves its flags without checking for a newer contradicting decision.

**Fix:**
1. Refuse (409) to approve an action whose decision has an **open contradiction** or a **newer decision on the same
   element and attribute**: *"DEC-0004 (consultant, Dec 14) reverses this. Resolve the contradiction first."* The
   `resolve_contradiction` action stays the one way through.
2. Refuse agent-like roles (`AMBER*`, `*AGENT*`, `MCP*`, `SYSTEM`, `BOT*`) on approve, reject, RFI answer and escalate.
3. Optional, 30 min: `AMBER_APPROVER_PIN` in `.env`. When set, the dashboard asks for it once per session and REST
   approvals need it. State in the README that production would use signed-in approvers (report §10.1).

Add tests for both refusals. **Effort: 2 h.** This is our most-quoted trust claim, so it must hold over REST too.

### B3. `lookup_spec` is confident about things the spec doesn't say (P0)

🔍 **Repro (MCP, no key):**

| Question | Spec covers it? | Confidence | needs_human |
|---|---|---|---|
| "What is the warranty period for the UPS batteries?" | **No** (no "warrant" anywhere) | **0.95** | **false** |
| "What refrigerant must the chillers use?" | **No** | **0.90** | **false** |
| "What concrete grade for the slab?" | No | 0.0 | true, `not_found` ✅ |
| "Minimum clearance in front of a switchboard?" | Yes, 26 05 00 §3.4.D | 0.95 | false ✅ |

**Cause:** [services.py:1439](../backend/src/amber_site/services.py#L1439) (`_search_confidence_raw`) scores *how*
something was found, not *whether it answers the question*. A label hit ("UPS", "chiller") gives 0.95, and an abstained
search with any rule for the type gives 0.9. The `not_found` path only runs when `answer=true`
([services.py:1491](../backend/src/amber_site/services.py#L1491)), but the MCP tool defaults to `answer=False`
([mcp_server.py:222](../backend/src/amber_site/mcp_server.py#L222)).

**Fix (code, no model):** a **coverage gate**. Take the question's content words, drop stop words and the words the
labels already explain (tags, types, attributes). If any remaining word ("warranty", "refrigerant") appears in **none**
of the returned clauses, set `abstained`, `answer_found: false`, confidence ≤ 0.3, `needs_human_reason: not_found`.
Keep the clauses as *"closest, not an answer"*, the way RFIs already do. Add both questions (plus 3–4 more like them)
to the **held-out** set in `rag_cases.yaml` and report them separately. **Effort: 2 h.**

### B4. The repo is private and has no licence (P0, blocker)

🔍 `gh api repos/singhgnoor/amber-contextual-intelligence` → `"private": true`, `"license": null`.

**Fix:** make it public (or add the judges as collaborators if the organizers allow it; ask on Discord) and add a
`LICENSE` (MIT or Apache-2.0). Check that no secrets are in the history first: `.env` is ignored; search the history
for `sk-`. The APK release is attached to the private repo too. **Effort: 15 min.**

### B5. The headline "install against decision" story can't run offline (P0)

🔍 With no key, `--suite site` lists **S05–S09 and R03 as "needs a key"**. S06–S08 are the `against_decision` cases,
the feature that sets us apart. `np-db3c-correct.jpg` exists but has **no recorded response** in `backend/replay/`.
The README's offline install-check demo uses only the CH-1 photo.

**Fix:** with a key, on the frozen commit, run `AMBER_RECORD=1 uv run python eval/run_eval.py --suite site` and
**commit the new `backend/replay/*.json`**. Then add the DB-3C commands to the README's *"Install checks and RFIs (try
them offline)"* block. **Effort: 30 min + about $0.10.**

### B6. Raw errors reach the people on site (P0)

🔍 A note sent with no key becomes a `PROCESSING_FAILED` flag whose message is *"This capture couldn't be processed:
LLMUnavailable: no recorded response for this extract_decisions call (replay mode)"*. It shows in the dashboard's
Unplaced tray, adds to "15 open flags", and on the **Room 307 door-QR brief** it is the *"Most serious"* issue.

**Cause:** [pipeline.py:904–915](../backend/src/amber_site/pipeline.py#L904) turns every failure, including
"no model available", into a warning flag that carries the exception text.

**Fix:** `LLMUnavailable` in replay or off mode → capture status `not_read`, no flag, message *"Stored. Not read: no
model key on this server. A person will review it."* Keep `PROCESSING_FAILED` for real crashes, with a short message
and the exception kept in the run log only. Exclude `PROCESSING_FAILED` from the room brief's "most serious".
**Effort: 1 h.**

### B7. The headline numbers are from older code (P0)

The README says *"Live run on the final code, 2026-11-30"*. Since that run, `pipeline.py` (+58 lines),
`confidence.py`, `checks.py` and `schemas.py` changed (`7f889ef`, `84f8bb0`, `6806881`), plus `5adf330` (bare
directions), which the report says came after the run.

**Fix:** after the P0 code fixes, **freeze**, then run all live suites once on that commit (`run_eval.py`,
`--suite site`, `--suite rag`, `--suite rules`, `--suite grounding`) and quote only that run, with its commit hash, in
the README, the report and the deck. **Effort: 1 h + about $1.**

### B8. Licence-plate reading is on `main` (P0)

[camera_worker.py:26](../backend/src/amber_site/camera_worker.py#L26) (`PLATE_LABEL = "license_plate"`) and
[camera_events.py:28](../backend/src/amber_site/camera_events.py#L28) accept and store plate events. It's masked
and fingerprinted, but the Track 02 rule is explicit: *no tracking or recording of real people; use synthetic driver
IDs.* Q7 in the sprint plan is still open.

**Recommendation (settles Q7 unless Parv objects):** remove plate reading from `main` before submission, and move the
whole camera pilot to a `camera-pilot` branch for Round 2. If the pilot stays, give it an MCP read
(`camera_sightings`) so it obeys D4, and keep the anonymous people count only. **Effort: 30 min.**

### B9. 3D and setup depend on CDNs (P1)

`src/sitemap/static/index.html:10` and `view3d.js:2` load Three.js and OrbitControls from cdnjs and jsDelivr, and
`setup.js:5-6` loads pdf.js. Offline, or on Wi-Fi that blocks them, 3D is blank. **Fix:** vendor the three files into
`src/sitemap/static/vendor/`. **Effort: 30 min.** Essential for the live finale.

### B10. Live captures sort before the seeded story (P1)

The sample timeline runs Dec 2026 → Feb 2027 (photos dated 2027-01-12 to 2027-02-02), but live captures are stamped
with the real clock. 🔍 After a live CH-1 install check, the Room 307 brief still says *"Latest change (2027-01-26)"*
and doesn't mention *Seen installed*. Anything captured on stage on Dec 17 sorts as older than the seeded history.

**Fix:** a project clock, `demo_today: 2027-02-03` in `project.yaml`, used as the default `captured_at` and for "next
work here". Also add install-check results to the room brief. **Effort: 1 h.**

### B11. Small API sharp edges (P1)

- `check_inventory(item="PO-1080")` → nothing, **confidence 1.0, `needs_human: false`**. An empty match should never
  be fully confident. Recognise a PO or tag in `item`, or answer `request_error` / `not_found`.
- `check_spot` has no one-line `message`, unlike `check_drill` and `room_brief` (the smoke test prints `stop: ` and
  nothing after it).
- REST says `marker`, MCP says `marker_id`. An unknown query parameter is ignored and the reply is "No room found" rather
  than "give x,y, zone or marker".
- `check_inventory("Siemens 3VA breaker")` keeps only the type and drops the make. Fine, but say it in the answer.

### B12. Two maps, two flag lists (P1)

The Ideal map compiler raises `LATE_DELIVERY` and `SCHEDULE_ZONE_MISMATCH` ([compiler.py:387](../src/sitemap/compiler.py#L387),
[compiler.py:297](../src/sitemap/compiler.py#L297)). The backend never does. The Ideal map's panel says *"1 critical"*
while the dashboard says *"4 critical"* for the same site. Fixing G1 solves most of this.

---

## 5. Gaps against the brief

### Every-entry requirements, re-checked

| Requirement | Status | Note |
|---|---|---|
| Structured output (JSON) | ✅ | One envelope everywhere, errors included |
| Callable as an MCP server | ✅ | 21 tools, HTTP + stdio |
| Sources for every answer | ✅, with one caveat | "Drawing" sources are **rows of `elements.csv`** (*"DB-3C on E-301 rev B"*), not a drawing file. Call it the *equipment schedule from E-301* in the UI, or add a PDF of E-301 |
| Confidence + handoff | ⚠️ | B3, B11 |
| Never make things up | ✅ | 0 invented in every suite; keep it that way on real photos (G5) |
| Easy to run, README | ✅ / ⚠️ | Excellent README. Private repo (B4), torch weight, CDNs (B9) |
| Models, cost, time per run | ✅ | Re-quote after B7 |
| Track 02: no tracking of real people | ⚠️ | Metadata stripping ✅, device IDs ✅, **plates** ❌ (B8) |
| Track 02: show where every answer came from | ✅ | |
| Track 02: flag, don't guess, when it can't match | ✅ | `UNLINKED`, `AMBIGUOUS_REFERENCE`, unknown ≠ clear |

### G1. Late deliveries are invisible to Amber, except through `check_inventory`

`late_for_need` is computed ([inventory.py:163](../backend/src/amber_site/inventory.py#L163)) and
`check_inventory(tag="SB-2")` returns it (🔍 PO-1042, promised 2027-02-24, `late_for_need: true`). But it is never a
**flag**, so it doesn't reach `list_open_flags`, `room_brief`, `check_spot`, `ask_why`, the outbox, or RFIs. 🔍 The RFI
*"Is the SB-2 delivery late?"* was raised to a person.

**Fix (P1, 3 h):** a backend `LATE_DELIVERY` check (warning ≤ 14 days, critical > 14, the same rule as the compiler),
raised to `PROCUREMENT_LEAD`, citing the order line and the schedule task. RFIs about delivery or PO status ("is X
late?", "when does X arrive?", "how many PDUs have we received?") answered **by code** from the ledger, like spec-rule
RFIs. This is the strongest single link to Amber's procurement core.

### G2. "Where is it?": delivered goods have no location

Track 02's third example is *"a warehouse lead … can't find where it is stored"*. Stock rows have a room, but
`deliveries.csv` has no location column, and 🔍 DN-7734, whose photo reads **"Deliver to: … Loading Bay"**, lands in
the **Unplaced** tray.

**Fix (P1, 2–3 h):** read the "deliver to" line from delivery-note photos (and take the room the worker tapped) as
**received into room X**. Show it in `check_inventory` and the room brief ("2 × PDU 300 kVA received into Loading Bay
308 on 27 Jan"). Pin the delivery note to that room. Put the room in the one-line summaries too (today they say
"site store 2 ea free", not *where*).

### G3. No generator: the organizers' own example

One of Kaya's prompts is *"a photo of a delivered generator matched to its order line, its laydown area and the work
that needs it"*. The site map's old `dc-alpha` copy had a GEN-1; the backend sample has none, and `items.yaml` has no
`generator` type.

**Fix (P1, 1–2 h, needs a key to record):** add GEN-1 (synthetic vendor and model), its PO line, a schedule task, a
rendered delivery-note photo and one eval case. With G2, this answers the prompt word for word in the video.

### G4. "Is this the right thing in the right place?": covered, say it in the brief's own words

The brief's chiller example (*"right model, meant for the fourth floor, bolted in on the third"*) is our install check.
🔍 S03 shows a chiller photographed in Data Hall B → `wrong_room`, one flag. Use the brief's own sentence on the deck
slide that introduces it. **No code needed.**

### G5. Photo reading is untested on real photos

Every nameplate and delivery note is a clean render. **Fix (P1, 2 h + a key):** photograph **10–15 real nameplates**
on campus (AC units, distribution boards, pumps, UPS, transformers; equipment, never people) and run them as install
checks against the sample site. The honest expected result is `unknown_unit` or `wrong_item`, **never an invented
match**. Report *"15 real photos: N read correctly, 0 invented, M sent to a person as unreadable."* That one line
answers J3 and J5.

### G6. Voice is not measured

`tools/make_audio.py` already makes synthetic-voice audio for the scripted captures. **Fix (P1, 1 h + a key):** run 5
cases from audio (Whisper → pipeline) and report them as a separate row with Whisper's cost and latency. It closes G7
from the sprint plan cheaply, and synthetic voices are what the rules ask for.

### G7. Generalisation beyond one site (P2)

Everything is tuned on one 16-element site. For the deck, either (a) a small second project (`house-g1` already exists
in the site map) with 5 cases **written by the teammate who didn't write the code**, or (b) say it plainly as the first
Round 2 item, next to setup export (G3 in the sprint plan).

### G8. Forecast ranges (P2)

*"Honest ranges, not single guesses"* is in the brief. Leave it for Round 2, but put it on the roadmap slide in those
words, so the judges see we know.

---

## 6. Fix plan, Dec 2 → Dec 6

Owners follow the sprint plan's two tracks: **A** = backend + eval, **B** = 3D, product and submission.

### Wed Dec 2 (tonight)

| # | Do | Track | Effort |
|---|---|---|---|
| 1 | **B4**: make the repo public + LICENSE (after a history check for keys) | either | 15 min |
| 2 | **Decide Q7 / B8**: drop plate reading, move the camera pilot to a branch | team | 10 min to decide |

### Thu Dec 3: all P0 code, then freeze

| # | Do | Track | Effort |
|---|---|---|---|
| 3 | **B1**: per-thread read connections + concurrency test | A | 1–2 h |
| 4 | **B2**: approval guard (contradiction, agent roles) + tests; optional approver PIN | A | 2 h |
| 5 | **B3**: coverage gate in `lookup_spec` + 5 held-out "not in spec" questions | A | 2 h |
| 6 | **B6**: `not_read` instead of failure flags; no raw errors in UI or brief | A | 1 h |
| 7 | **B8**: remove plate reading (or move the pilot to its branch) | A | 30 min |
| 8 | **B9**: vendor Three.js, OrbitControls, pdf.js | B | 30 min |
| 9 | Start the deck outline (§8) and the video script (§7) | B | 2 h |

### Fri Dec 4: P1, then the one live run

| # | Do | Track | Effort |
|---|---|---|---|
| 10 | **G1**: backend `LATE_DELIVERY` + code-answered delivery/PO RFIs | A | 3 h |
| 11 | **G2**: delivery location ("received into"), room in summaries, DN-7734 placed | A | 2–3 h |
| 12 | **G3**: GEN-1 + delivery note + eval case | A | 1–2 h |
| 13 | **B10, B11**: project clock, install results in the brief, small API fixes | A | 2 h |
| 14 | **G5**: shoot 10–15 real nameplates; **G6**: 5 audio cases | B | 2 h |
| 15 | **B5 + B7**: freeze, then `AMBER_RECORD=1` on **every** suite once; commit replays and results; update README, REPORT, repo-state with **one** run and its commit hash | A | 1–2 h, ~$1–2 |
| 16 | Dashboard: a "Today" strip (top 3 things to act on) above the counters | B | 1–2 h |

### Sat Dec 5: video and deck

| # | Do |
|---|---|
| 17 | Fresh-clone dry run **with no key and with a key**, on another machine, Windows included |
| 18 | Record the video (§7). Finish the deck (§8). |
| 19 | README: link the video, deck and APK; re-check every number against the Dec 4 run |

### Sun Dec 6: submit by 11:00 PM IST

Only fixes that block the demo. Submit on Devpost: track + chosen problem, division (Students), repo link, video,
deck, names and colleges.

**If time runs short, cut in this order:** 16 → G6 → 12 → 13 → 11. **Never cut** 1, 3, 4, 5, 6, 15.

---

## 7. Demo video (≤ 5 min)

The brief asks for *"a realistic example from start to finish"*. Tell **one** story on **one** site, and show Amber
calling us over MCP at least twice. Suggested cut (times are targets):

| Time | Scene | What the viewer must see |
|---|---|---|
| 0:00–0:25 | The problem | The brief's own sentence about the chiller on the wrong floor; then ours: decisions are spoken, drawings don't change |
| 0:25–1:05 | **Site walk** (phone voice memo) | DB-3C move pinned in 3D; `MOVE_TARGET_CONFLICT` with the fire-stopping task; drawing revision drafted, **waiting for a person** |
| 1:05–1:40 | **Nameplate photo** at SB-2 | 35 kA vs **≥ 50 kA, §2.3.C**, worked out in code; engineer of record raised; the cited photo line and clause |
| 1:40–2:30 | **Install check, against the decision** | DB-3C photographed at its old drawn spot → **⚠ installed against a move decision**, ghost + line to the corridor, raised to the MEP coordinator, citing the walk's timestamp. *Needs B5 first.* |
| 2:30–3:05 | **Before drilling** | Click the wall at 1.15 m → **STOP, DN25 water feed 37 mm away**; then a wall nobody recorded → **unknown, scan it**, never "clear" |
| 3:05–3:35 | **Door QR** | Phone camera scans the Electrical Room sign → room brief, no app |
| 3:35–4:20 | **Amber over MCP** | In Claude Desktop (or the smoke script): `check_spot` → `stop`; `raise_rfi("Can we use 35 kA for SB-2?")` → answered by code with the clause; `list_raises` → the queued notices; and **"is SB-2 late?" answered from the PO line** (after G1). Show the JSON envelope: sources, confidence, cost |
| 4:20–4:45 | **Trust** | A vague note → a question, not an order; approval stays with a person (after B2, show the refusal of an agent role) |
| 4:45–5:00 | Numbers + close | One-run results table, cost per capture, *"Every site decision, pinned to the spot."* |

Production notes: cut the 10–20 s model waits (say *"two independent reads, then code checks"* over a jump cut);
synthetic voices only; device IDs only; record the phone screen rather than relying on a live tunnel; keep the demo
"today" consistent (B10).

---

## 8. Pitch deck (10 slides)

1. **Site Memory for Amber**: *Every site decision is pinned to the spot, linked to the drawing and the order it
   changes, and checked when the work is installed.* Track 02 · Students · team.
2. **The problem**: the brief's three examples (wrong-floor chiller, short delivery signed at the gate, material nobody
   can find) + our story (DB-3C moved on a walk, drawing never updated).
3. **What it is**: Amber's eyes and memory on site. Capture → understand → link → pin → ask / act. Two users, one
   source of truth: people (3D map, door QR, phone) and Amber (MCP).
4. **Is it the right thing in the right place?** Install check: ✓ seen installed, ✗ wrong unit, ghost in the wrong
   room, ⚠ installed against a move decision. Why only we can do the last one.
5. **What's behind this wall?** Drill check (stop / check / clear / **unknown**) + door QR room brief.
6. **Built for Amber**: MCP, 21 tools, the JSON envelope (show one real response), the raise outbox by role, signed
   webhook, **no approve tool**. Procurement hooks: late for need, short delivery, not in inventory → bid leveler.
7. **Why you can trust it**: the LLM extracts, code decides; quotes re-parsed; two readings; flag, don't guess;
   metadata stripped; synthetic data with provenance.
8. **Results**: one frozen run. Captures, site suite, held-out retrieval, grounding, **real-photo test (G5)**, voice
   cases (G6), 0 confidently wrong, 0 invented, cost and latency per run. Include the misses.
9. **Cost and running it**: models named, about $0.006 per capture, runs offline on recorded responses, three commands.
10. **Round 2**: Current vs Ideal with a time slider; setup export so a traced site goes live on phones; lead-time
    **ranges**; wall records from pre-close photos; IFC/DXF import; production auth. Team.

---

## 9. Hard questions and honest answers

| Question a judge may ask | Answer we can defend |
|---|---|
| "Isn't this OpenSpace or Procore photos?" | Those pin images to a plan. We store the **decision**, who made it and why, link it to the drawing row, PO line and schedule, and check installs against it. A photo alone can't say a unit is *installed against a decision*. |
| "How does it do on data you didn't write?" | Point to G5 (real photos) and G7, and the held-out retrieval set. Don't claim more than we measured. |
| "Your photos are renders." | Yes, synthetic by rule; G5 adds real nameplates; unreadable → `unreadable`, never a guess. |
| "Who can approve?" | A person in the dashboard. No MCP approve tool. After B2, REST refuses agent roles and refuses approvals that a newer decision contradicts. Production: signed-in approvers (report §10.1). |
| "What happens without a model?" | Everything built by code still works (drill check, briefs, inventory, spec rules); new media is stored and marked *not read*, never guessed. |
| "Why SQLite?" | Zero setup for judges, one file to inspect, transactional IDs; site-scale data. Postgres is a swap at the `db.py` layer. |
| "Why OpenAI and not X?" | Models are set in `.env`; we measured these. The checks don't depend on a model's judgement, so swapping is a config change plus a re-run of the eval. |
| "How long will SB-2 really take to arrive?" | Today: promised date vs need date, flagged when late (after G1). Ranges from delivery history are Round 2. |
| "Where does behind-the-wall data come from?" | A foreman's close-up record today (`record_wall_contents`); Round 2: pre-close photos → proposed record → person confirms. Unrecorded walls are **unknown**, never clear. |
| "Plates? People?" | No plate reading (after B8); people only as anonymous counts or not at all; GPS stripped from every file at intake. |
| "What did you build before the hackathon?" | `RAG-assistant/` (Oct 2026) is disclosed; parts were ported into `rag/`. Confirm with the organizers (repo-state §6 item 3 is still open). |
| "Cost at scale?" | About $0.006 and 13.5 s per capture; code-only tools are $0. 200 captures a day ≈ $1.20. |

---

## 10. What not to do this week

- **No new headline features.** Every item in §6 is a fix or a link to the brief's own examples.
- Don't quote numbers from different runs side by side. One frozen run (B7).
- Don't show the camera pilot in the video.
- Don't claim "agents can't approve" until B2 is fixed and tested.
- Don't demo on a live tunnel unless the recorded backup is ready.
- Don't change prompts to pass held-out cases. Add cases; fix rules.

---

## 11. What we got right (keep it front and centre)

- **The LLM extracts, code decides**, with quotes re-parsed. This is the strongest trust story we have.
- **Flag, don't guess**, everywhere: `UNLINKED`, `AMBIGUOUS_REFERENCE`, `VAGUE_DECISION`, *unknown ≠ clear*,
  *unchecked ≠ missing*, *not processed ≠ not installed*.
- **Built for an agent:** one envelope with sources, confidence and cost; idempotency keys; guarded media fetch;
  role-addressed outbox; no approve tool.
- **Honest evaluation:** held-out sets, a "needs a key" bucket that is never counted as a pass, misses explained,
  the progression from 15/25 to 28/30 recorded.
- **Privacy work most teams won't do:** lossless metadata stripping, HEIC refused rather than stored unclean.
- **Documentation:** README, a 14-page report, architecture and data model. Judges notice.

---

## Appendix A: reproduce every finding

In `backend/`, with no key, on a fresh seed (`uv run amber-site seed --captures --reset`), then `uv run amber-site serve`:

```bash
# B1: concurrent reads (expect some 500s before the fix, none after)
python3 - <<'EOF'
import concurrent.futures as cf, urllib.request, urllib.error, collections
urls = [f"http://127.0.0.1:8000/api/projects/alpha-l3/{p}" for p in ("flags", "map", "actions")]
def get(u):
    try: return urllib.request.urlopen(u, timeout=30).status
    except urllib.error.HTTPError as e: return e.code
with cf.ThreadPoolExecutor(8) as ex: print(collections.Counter(ex.map(get, urls * 60)))
EOF
```

```bash
# B2: an "agent" approves the reversed 35 kA deviation (run on a throwaway seed)
curl -s -X POST localhost:8000/api/actions/ACT-0003/approve -H 'content-type: application/json' -d '{"role":"AMBER_AGENT"}'
```

```bash
# B3: confident answers to questions the spec doesn't cover (REST mirror of lookup_spec; use MCP for the exact tool)
curl -s "localhost:8000/api/projects/alpha-l3/search?q=what%20is%20the%20warranty%20period%20for%20the%20UPS%20batteries"
```

```bash
# B4
gh api repos/singhgnoor/amber-contextual-intelligence --jq '{private, license: .license.spdx_id}'
```

```bash
# B5: the site suite with no key lists S05–S09 and R03 as needing a key
uv run python eval/run_eval.py --suite site
```

B3, G1 and B11 over MCP, with the same client as `tools/mcp_smoke.py`: `lookup_spec(question=…)`,
`raise_rfi("Is the SB-2 delivery late?")`, `check_inventory(tag="SB-2")`, `check_inventory(item="PO-1080")`.
B6: send any text note with no key, then open `/room/QR-L3-307`.

The reviewer's scripts and screenshots were kept in the session scratchpad and aren't part of the repo.

---

## Appendix B: the Track 02 brief, as given

_Pasted by Gurnoor on Dec 2 and kept verbatim so the team works from the same text.
[hackathon_info.md](hackathon_info.md) has the full Devpost compilation from Nov 28._

**Introduction.** Kaya AI is built around Amber, Kaya's procurement agent. Amber learns project context and works
across supply chain, procurement and last-mile delivery in construction. Amber coordinates the work: each specialist
agent does one job very well, and Amber hands work to it. Every Grand Challenge entry is built so Amber could rely on it.

**Tools and Technologies.** Round 1: use your own tools, any model, and public or self-prepared data. Kaya mentors
hold office hours: [schedule]. Round 2: details are shared with the top 10 teams when they are announced. Discord, for
announcements, team formation and questions: https://discord.gg/U7sXWeS4

**Inspiration.**
- How could one agent take a job it has never seen, work out the steps, and know exactly when to stop and ask?
- How could Amber split a big job across specialist agents, and catch it when two of them disagree?
- How could an agent keep a plan on track when a vendor slips a date, a price changes, or a tool call fails?
- How could a site walk recording turn into updated delivery dates and action items, with nobody typing?
- How could a photo of a delivered generator be matched to its order line, its laydown area and the work that needs it?
- How could a worker on site point a phone at a piece of equipment and know straight away whether it belongs in that room?
- How could an agent compare eight bids with different scopes and exclusions, and cite every number?
- How long will a transformer really take to arrive, and how sure can you be?

**A Note on Judging.** The Grand Challenge has two rounds. Both divisions are scored the same way and ranked separately.

Round 1 (Build, 30 days): The Kaya team, together with Edition 1's winning teams, tries each agent on realistic
examples for its challenge. The top 10 teams go to Round 2.

| Criterion | Weight | What judges look for |
|---|---|---|
| Accuracy | 40% | Does it get the job right on realistic examples? |
| Customer value | 30% | Would a procurement manager or superintendent use it tomorrow, as a product? |
| Trustworthiness | 20% | Sources cited, sensible confidence scores, nothing made up |
| Build quality | 10% | Easy to run, cost and speed per run, code quality |

An agent that says "not sure, check with a human" scores better than one that confidently gives a wrong answer.

Round 2 (Finals): The top 10 teams take their agents further, working closer to how Amber works. At the finale in
Mumbai on December 17, each team demos its agent live before Kaya's CEO, Ojonimi Bako, and our panel of judges (to be
announced). Finalists are judged on the same criteria, with extra weight on how much the agent improved during Round 2.

**📍 Track 02: Contextual Intelligence.** Amber already knows a great deal about a project: every purchase order,
every delivery, every schedule and every submittal. What it can't do is see the job site. The people on site can see
everything, but they rarely have time to stop, look things up across half a dozen systems and connect the dots before
they make a call.

A crew is about to install a chiller in a third-floor plant room. It is the right model, but it was meant for the
fourth floor, and nobody notices until it is bolted in. A delivery is unloaded at the gate and signed for, and only
later does someone find two items short against the order. A warehouse lead has to send material to site and can't
find where it is stored. None of these are big decisions. They are hundreds of small checks a day, made from memory and
phone calls, and every one that slips costs rework, delay or money.

There is no fixed problem statement for this track. The situations above are a starting point, not a list to pick
from. Find out how a job site really runs, find the moments where people make calls without the context they need, and
decide which one your team will solve and how. The best entries will probably be ideas we haven't thought of.

Some directions to explore:
- Is this the right thing, in the right place? Matching what is in front of you with what was ordered, specified and drawn for that spot
- What was decided? Decisions made out loud on site walks, calls and meetings that never reach the system
- Where is it, and what is around it? Materials, deliveries, crews and equipment, and what is planned for a given spot
- What should happen next? Turning what the site shows into an action someone can take right away

This is the successor to Edition 1's Physical AI track. Last time the focus was the physical signals. This time it is
hardware plus software: joining what the site shows with what the systems know.

What you work with: a phone camera is enough. Smart glasses or other devices are welcome but not required. Use a
sample project you put together yourselves (orders, delivery records, a schedule, drawings or a site plan, photos,
recordings) or public datasets.

Extra rules for this track:
- No tracking or recording of real people. Use synthetic voices, device IDs and driver IDs, and don't collect or infer the location or identity of real individuals
- Show where every answer came from: the order line, drawing, record or moment in a recording
- When the agent can't match something, it flags it rather than guessing

What would Amber know if it could see the site the way the people on it do?

**What Every Entry Must Do.** Every entry, in every track, has to be something Amber could rely on. Judges look for
this in both rounds.
- Return structured output (for example JSON), not only free text, so another agent can use it
- Be callable by another agent: run as an MCP server, so Amber can connect to it directly
- Show its sources for every answer: the document, page, row, photo, recording or website it came from
- Give a confidence score with each answer, and hand off to a human when it isn't sure instead of guessing
- Never make things up. Invented vendors, products, model numbers or sources are heavily penalized
- Be easy to run, with a README and simple setup steps
- Name the AI models used, with a rough cost and response time per run

**Go Deeper Than an API Call.** The winning teams won't just wrap a chatbot around a prompt. The models are already the
smartest in the room. What wins is how well you drive them:
- Long-running plans and memory: agents that keep track across days, recover from failures and pick up after a restart
- Tool use: agents that act through real tool interfaces, with every step logged
- Multimodal understanding: speech, photos and video from the job site, turned into structured records
- Document understanding: reading specs, drawings, bids, schedules and data sheets, beyond basic OCR
- Forecasting: honest ranges, not single guesses, for lead times and arrival times
- Linking records: matching the same item across systems that were never designed to talk to each other

Tip: read recent research papers and explore open-source models. The biggest advantage often comes from a technique
nobody else thought to apply.

**What to Submit** (end of Round 1, by Sunday, December 6, 2026):
- Your track and challenge (for Track 02, the problem your team chose), and your division (Student or Professional)
- Code repository link, with a README explaining setup and how to run the agent
- Demo video of up to 5 minutes showing the agent solving a realistic example from start to finish
- Pitch deck of 8 to 10 slides
- Names and affiliations (college or company) of all team members
