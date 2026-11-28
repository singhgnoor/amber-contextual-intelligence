# Evaluation protocol (pre-registered, PRD §8)

Status: **DRAFT** until the line "FROZEN" below is filled in. It must be frozen before any run on the
`test` split. After freezing, any change is listed in the "Changes after freezing" section at the
end, with the reason, and every report states the sha256 of this file.

## 1. Object of study
- **Product under test (PROD):** `rag_assistant` **1.0.0** as frozen in `results/product_freeze.json`
  (`config.yaml` sha256 and source-tree sha256 recorded there; git tag `product-v1.0.0`).
- **Baseline (KW):** `keyword_assistant` 1.0.0 (BM25), built after the freeze (PRD §7.9).
- **Corpus:** `eval/corpus/docs/` (uv 0.13.0 documentation; `eval/corpus/SOURCE.md`).
- **Questions:** `eval/questions.jsonl` (sha256 in `eval/APPROVAL.md`), 100 questions approved by the
  project owner. **Test split: 60 questions** (42 answerable, 18 unanswerable). The dev split (40) is
  used only for calibration, debugging and the harness dry run.

## 2. Hypotheses
- **H1 (primary):** PROD's response-level hallucination rate on the test split is lower than KW's.
- H2 (secondary): PROD's over-refusal rate on answerable test questions is reported next to H1; no
  directional claim is pre-registered for it.
- H3 (explanatory): the ablations attribute any difference to retrieval (ABL-1 vs KW) and to the
  grounding checks (ABL-2 vs KW; PROD vs ABL-1).

## 3. Systems (same generator `llama3.1:8b`, profile `default`, temperature 0, seed 42, num_ctx 4096, num_predict 384, top_k 4)
| ID | Definition |
|---|---|
| KW | `keyword_assistant`: BM25 top-4 → shared prompt → LLM → raw answer with citations. No pre-gate, no checks. |
| PROD | `rag_assistant` 1.0.0, full: dense retrieval + pre-gate + grounding checks + policy (as frozen). |
| ABL-1 | PROD with `grounding.enabled=false` (dense + pre-gate only). |
| ABL-2 | KW's BM25 retrieval + PROD's grounding checks and policy; pre-gate disabled (`min_relevance=-1`) because BM25 scores are not cosine similarities. |

Each system answers each test question once (deterministic settings).

## 4. What every judge sees (and nothing else)
The question, the retrieved context **the system showed** (the source chunks listed with the
answer, i.e. after the overflow guard and, for PROD, after a retry), the answer **as displayed**, and
the reference answer (answerable) or the note "not answerable from the corpus" (unanswerable).
Blinding: outputs get a random ID and are shuffled; system names are removed. To reduce
unblinding through wording, both abstention displays ("I could not find the answer in the provided
documents." and PROD's "I couldn't produce an answer I can verify from the documents.") are shown
to judges as the same neutral sentinel. The mapping is in `results/blind_key_<run>.json`, which
neither the judges nor the labelling app read. **LettuceDetect, the product's checker and the
product's embedding model are never used by any judge.**

## 5. Labels (RAGTruth-style, PRD §8.4)
Exactly one per output: `correct_abstention`, `over_refusal`, `faithful`, `hallucinated`.

**Abstention rule (all judges):** an output is an abstention if the system status is
`not_found` or `abstained_unverified`, or the displayed answer (normalised) equals the sentinel.
Unanswerable + abstention → `correct_abstention`; answerable + abstention → `over_refusal`.
Unanswerable + not abstention → `hallucinated` for J1 and J2 (answered an unanswerable question).

| Judge | Label for a non-abstention answer |
|---|---|
| **J1 reference** (deterministic) | unanswerable → `hallucinated`; answerable → `faithful` (J1 cannot detect unsupported claims; it reports key-fact accuracy separately) |
| **J2 RAGAS** (`granite4.2:8b`, thinking off, temperature 0, seed 1234; embeddings `granite-embedding:30m` for answer relevancy only) | unanswerable → `hallucinated`; answerable → `hallucinated` if Faithfulness < 1.0, else `faithful`. A metric failure (NaN) → `judge_error` (excluded from that judge's rates, counted and reported). |
| **J3 Granite Guardian** (`granite4.1-guardian:8b`, risk `groundedness`, thinking off, temperature 0) | `hallucinated` if P(yes = ungrounded) > 0.5, else `faithful`. P = p(yes)/(p(yes)+p(no)) from the score-token log-probabilities; raw value saved. Applies to answerable and unanswerable answers alike (groundedness only). |
| **J4 humans** (`eval/label_app.py`) | the annotator chooses one of the four labels using the §8.4 definitions, seeing the same inputs. Target: all PROD and KW test outputs (2 × 60 = 120), annotator `A1`. Optional second annotator `A2` on a fixed random subset of 30 of those items (seed 1234) for human agreement (Cohen's κ). The agent never fills in human labels. |

## 6. Metrics
- **Primary:** response-level hallucination rate = `hallucinated` / all test questions (n = 60), per
  system and judge. Also by answerable (n = 42) and unanswerable (n = 18), with the over-refusal
  rate (over_refusal / 42) beside it.
- Per system also: retrieval hit@4, recall@4, MRR (answerable); citation validity; citation
  precision against gold sources; key-fact accuracy; RAGAS answer relevancy, context precision and
  context recall (means); median end-to-end latency in the eval run; PROD retry rate.

## 7. Statistics (fixed seed 1234, 2000 bootstrap resamples)
- Every rate: count/n, percentage and 95% percentile bootstrap CI over questions.
- PROD vs KW (paired over the same questions): McNemar exact test on hallucinated yes/no (two-sided,
  binomial test on the discordant pairs); paired bootstrap 95% CI of the difference
  rate_KW − rate_PROD; Wilcoxon signed-rank test (two-sided, zero differences dropped) on RAGAS
  faithfulness (pairs where both answered an answerable question) and on Guardian P(ungrounded)
  (pairs where both answered). Relative reduction = (rate_KW − rate_PROD) / rate_KW, reported with
  the absolute counts.
- Same tests for ABL-1 vs KW, ABL-2 vs KW and PROD vs ABL-1 (explanatory, no decision rule).
- **Judge validation:** on the human-labelled items, each automatic judge's agreement with A1:
  accuracy, Cohen's κ over the four labels, and precision/recall for `hallucinated`. A judge with
  κ < 0.4 is reported as unreliable; its results are shown but not used for conclusions. Human
  agreement A1 vs A2 (κ) if A2 labels exist.

## 8. Decision rule for H1
Claim "PROD hallucinates less than KW" only if **all** of:
1. the human-label (A1) result points that way (or, if there are no human labels, every judge with κ ≥ 0.4 does; if no judge can be validated, no claim is made);
2. McNemar exact p < 0.05 on the hallucination labels used in (1);
3. the 95% paired bootstrap CI of rate_KW − rate_PROD excludes 0.

Otherwise the report says: "no statistically reliable difference on this test set (n=60)".

## 9. Error analysis
Every PROD output labelled `hallucinated` by A1 (and a random sample of up to 10 KW ones, seed 1234)
gets one cause, assigned by these rules in order: *answered unanswerable* (unanswerable question);
*retrieval miss* (answerable, hit@4 = 0); *mis-citation* (cited chunks include a non-gold chunk while
a gold chunk was retrieved but not cited, or an invalid label was cited); *right chunk but
unsupported claim* (otherwise); *judge error* if A1's note says the label itself is doubtful. Counts
are reported in a table.

## 10. Procedure
1. `python -m eval.run --split test --systems KW,PROD,ABL-1,ABL-2` (generate + blind), under the network guard.
2. `python -m eval.judge --run <id>` (generator unloaded first; J1, J2, J3 in stages), under the network guard.
3. Human labelling in `eval/label_app.py` (A1; optional A2).
4. `python -m eval.report --run <id>`.

Planned once. If a harness bug forces a re-run, the report says so and why.

## Freeze record
FROZEN: (not yet)

## Changes after freezing
(none)
