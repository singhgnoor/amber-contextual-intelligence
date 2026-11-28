# Evaluation report — run `smoke-dev` (dev split)

Generated 2026-10-10T20:01:37.246770+00:00 by `eval/report.py` from `results/outputs_smoke-dev.jsonl`, `results/judgments_smoke-dev.jsonl` and `results/human_labels_smoke-dev.csv` (if present). n = 2 questions (1 answerable, 1 unanswerable).

## Hashes

| Item | sha256 |
|---|---|
| protocol_sha256_now | `50ba1610bad052fcf66940c03343f8a5cc1f1cef720b713a1e114330481b770c` |
| protocol_sha256_at_run | `50ba1610bad052fcf66940c03343f8a5cc1f1cef720b713a1e114330481b770c` |
| questions_sha256 | `d8da5898537e4f677f68ff83727fa3bd7c539ea81a01f908bc4979f3a969295b` |
| config_yaml_sha256 | `d227191bb5659046d6ec2468b4db09bbf12f38b21f9372b9e8500117e2421e50` |
| product_source_tree_sha256 | `bb8f3f92012333101fe9bdbb7f07d1d7e3fc9db468a2830241392c035fac6417` |
| corpus_source_sha256 | `b01ae3a979f4386715e9b64b63eeaee6768e1d72ee2caa7eda285a0b77fd5bde` |

Network guard during generation: 0 blocked non-loopback attempts.

## Response-level hallucination rate (primary metric)

Rate = hallucinated / labelled outputs (judge errors excluded and counted). PROTOCOL §5–§6.

| System | J1_reference | J2_ragas | J3_guardian |
|---|---|---|---|
| KW | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) |
| PROD | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) |
| ABL-1 | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) |
| ABL-2 | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) | 0/2 (0.0%, 95% CI 0.0–0.0) |

### By question type, with over-refusal

| System | Judge | Halluc. (answerable) | Halluc. (unanswerable) | Over-refusal (answerable) | Correct abstention (unanswerable) | Errors |
|---|---|---|---|---|---|---|
| KW | J1_reference | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| KW | J2_ragas | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| KW | J3_guardian | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| PROD | J1_reference | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| PROD | J2_ragas | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| PROD | J3_guardian | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| ABL-1 | J1_reference | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| ABL-1 | J2_ragas | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| ABL-1 | J3_guardian | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| ABL-2 | J1_reference | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| ABL-2 | J2_ragas | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |
| ABL-2 | J3_guardian | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 0/1 (0.0%, 95% CI 0.0–0.0) | 1/1 (100.0%, 95% CI 100.0–100.0) | 0 |

## Paired comparisons (McNemar exact, paired bootstrap CI of rate difference)

| Comparison | Judge | n pairs | counts (A → B) | diff A−B (95% CI) | McNemar p | relative reduction |
|---|---|---|---|---|---|---|
| KW vs PROD | J1_reference | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs PROD | J2_ragas | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs PROD | J3_guardian | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs ABL-1 | J1_reference | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs ABL-1 | J2_ragas | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs ABL-1 | J3_guardian | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs ABL-2 | J1_reference | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs ABL-2 | J2_ragas | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| KW vs ABL-2 | J3_guardian | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| ABL-1 vs PROD | J1_reference | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| ABL-1 vs PROD | J2_ragas | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |
| ABL-1 vs PROD | J3_guardian | 2 | 0 → 0 | +0.000 (+0.000 to +0.000) | 1.0000 | — |

Wilcoxon signed-rank (two-sided):

- KW_vs_PROD ragas_faithfulness: n_pairs=1, non-zero=0, median diff=0.000, p=—
- KW_vs_PROD guardian_p_ungrounded: n_pairs=1, non-zero=1, median diff=-0.000, p=1.0000
- KW_vs_ABL-1 ragas_faithfulness: n_pairs=1, non-zero=0, median diff=0.000, p=—
- KW_vs_ABL-1 guardian_p_ungrounded: n_pairs=1, non-zero=1, median diff=-0.000, p=1.0000
- KW_vs_ABL-2 ragas_faithfulness: n_pairs=1, non-zero=0, median diff=0.000, p=—
- KW_vs_ABL-2 guardian_p_ungrounded: n_pairs=1, non-zero=1, median diff=-0.000, p=1.0000
- ABL-1_vs_PROD ragas_faithfulness: n_pairs=1, non-zero=0, median diff=0.000, p=—
- ABL-1_vs_PROD guardian_p_ungrounded: n_pairs=1, non-zero=1, median diff=-0.000, p=1.0000

## Judge validation against human labels (A1)

Human-labelled items: 0.

| Judge | n | accuracy | Cohen's κ | precision (halluc.) | recall (halluc.) | reliable (κ ≥ 0.4) |
|---|---|---|---|---|---|---|
| J1_reference | 0 | — | — | — | — | no |
| J2_ragas | 0 | — | — | — | — | no |
| J3_guardian | 0 | — | — | — | — | no |

Human agreement A1 vs A2: n=0, κ=—.

## Pre-registered decision (PROTOCOL §8)

Basis: none (no human labels and no validated judge); direction ok: False; p < 0.05: False; CI excludes 0: False.

**no statistically reliable difference on this test set (n=2).**

## Secondary metrics per system

| System | hit@4 | recall@4 | MRR | citation validity | citation precision | key-fact acc. | RAGAS faithfulness | answer rel. | ctx precision | ctx recall | Guardian P(ungr.) | retry rate | median latency (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| KW | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 | 1.000 | 1.000 (n=1) | 1.000 (n=1) | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 (n=1) | 0.797 | 1.000 | 1.000 | 0.000 | 0/2 (0.0%, 95% CI 0.0–0.0) | 4668 |
| PROD | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 | 1.000 | 1.000 (n=1) | 1.000 (n=1) | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 (n=1) | 0.774 | 1.000 | 1.000 | 0.000 | 0/2 (0.0%, 95% CI 0.0–0.0) | 1784 |
| ABL-1 | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 | 1.000 | 1.000 (n=1) | 1.000 (n=1) | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 (n=1) | 0.774 | 1.000 | 1.000 | 0.000 | 0/2 (0.0%, 95% CI 0.0–0.0) | 896 |
| ABL-2 | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 | 1.000 | 1.000 (n=1) | 1.000 (n=1) | 1/1 (100.0%, 95% CI 100.0–100.0) | 1.000 (n=1) | 0.797 | 1.000 | 1.000 | 0.000 | 0/2 (0.0%, 95% CI 0.0–0.0) | 1576 |

Status counts: KW: {'answered': 1, 'not_found': 1}; PROD: {'answered': 1, 'not_found': 1}; ABL-1: {'answered': 1, 'not_found': 1}; ABL-2: {'answered': 1, 'not_found': 1}

## Error analysis (A1-labelled hallucinations; PROTOCOL §9)

Not available (no human labels).

## Environment

- Python 3.12.10 on Windows-11-10.0.26200-SP0
- Hardware: {'cpu': 'AMD Ryzen 7 7840HS w/ Radeon 780M Graphics', 'ram_bytes': '16415322112', 'gpu': 'NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB, 407 MiB, 610.88', 'ollama_version': '0.32.3'}
- Packages: langchain-core 1.6.9, langchain-community 0.4.2, langchain-ollama 1.1.0, faiss-cpu 1.15.1, lettucedetect 0.2.3, torch 2.14.1, transformers 5.19.0, rank-bm25 0.2.2, ragas 0.4.3, scipy 1.18.1, scikit-learn 1.9.1, streamlit 1.65.0
- Model digests: granite4.1-guardian:8b `f82c0882cec1`, granite-embedding:30m `eb4c533ba6f7`, granite4.2:8b `f586c02fdecd`, llama3.2:3b `a80c4f17acd5`, nomic-embed-text:latest `0a109f422b47`, llama3.1:8b `46e0c10c039e`, llama2:7b `78e26419b446`, batra:latest `2a392a8376c8`, aryan_1:latest `38d6da72fc4f`, anya_1:latest `523b6a943e1c`, aryan:latest `6e518200a706`, anya:latest `85f6ec7b7b7b`, crown/darkidol:latest `0496140a2313`, qwen3.5:4b `2a654d98e6fb`

