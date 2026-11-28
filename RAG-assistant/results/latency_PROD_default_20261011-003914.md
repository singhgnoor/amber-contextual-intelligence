# Latency — PROD / profile `default`

Generated 2026-10-10T19:09:14.272114+00:00 by `scripts/bench_latency.py` · split `dev` · 40 questions × 3 runs (warmup 2 excluded) · n = 120 recorded answers.

## Environment

| Item | Value |
|---|---|
| product_version | 1.0.0 |
| product_source_tree_sha256 | bb8f3f92012333101fe9bdbb7f07d1d7e3fc9db468a2830241392c035fac6417 |
| config_yaml_sha256 | d227191bb5659046d6ec2468b4db09bbf12f38b21f9372b9e8500117e2421e50 |
| cpu | AMD Ryzen 7 7840HS w/ Radeon 780M Graphics |
| ram_bytes | 16415322112 |
| gpu | NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB, 407 MiB, 610.88 |
| os | Windows-11-10.0.26200-SP0 |
| python | 3.12.10 |
| ollama_version | 0.32.3 |
| model | llama3.1:8b |
| model_digest | 46e0c10c039e019119339687c3c1757cc81b9da49709a3b3924863ba87ca666e |
| model_quantization | Q4_K_M |
| model_parameters | 8.0B |
| embedding_model | nomic-embed-text |
| num_ctx | 4096 |
| num_predict | 384 |
| top_k | 4 |
| temperature | 0.0 |
| lettuce_device | cpu |
| grounding_enabled | True |

`ollama ps` after warm-up:

```
NAME                       ID              SIZE      PROCESSOR          CONTEXT    UNTIL               
llama3.1:8b                46e0c10c039e    5.6 GB    25%/75% CPU/GPU    4096       29 minutes from now    
nomic-embed-text:latest    0a109f422b47    323 MB    100% GPU           2048       4 minutes from now
```

## Stage latency (ms)

| Stage | n | p50 | p95 | mean | max |
|---|---|---|---|---|---|
| embed | 120 | 34 | 43 | 35 | 71 |
| search | 120 | 0 | 1 | 0 | 2 |
| ttft | 96 | 589 | 811 | 557 | 934 |
| generate | 96 | 3927 | 13113 | 4558 | 18313 |
| verify | 81 | 953 | 2163 | 979 | 3435 |
| check_heuristics | 81 | 4 | 441 | 104 | 617 |
| check_lettuce_cited | 81 | 364 | 719 | 401 | 1243 |
| check_lettuce_retrieved | 81 | 523 | 1051 | 474 | 1954 |
| total | 120 | 4046 | 13586 | 4343 | 21601 |
| end_to_end (no retry) | 116 | 4013 | 9169 | 3847 | 15610 |
| end_to_end (with retry) | 4 | 19895 | 21421 | 18729 | 21601 |
| end_to_end (LLM called, no retry) | 92 | 4684 | 9564 | 4842 | 15610 |
| retrieval (embed+search) | 120 | 35 | 44 | 36 | 72 |

Decode tokens/sec (tokens_out / (generation − TTFT)): p50 23, mean 23 (n=96).
Retry rate: 4/120 (3.3%).
Call B (retrieved-chunks check) skipped: 36/81 verified answers.
Pre-gate not-found without an LLM call: 24/120.
Cold start (first question after `ollama stop`): end-to-end 9847 ms, TTFT 6878 ms.

## Targets (hypotheses, PRD §9)

- TTFT p50 < 2 s: measured p50 = 589 ms (`ttft`) → **meets** target < 2000 ms
- retrieval p50 < 200 ms: measured p50 = 35 ms (`retrieval (embed+search)`) → **meets** target < 200 ms
- end-to-end p50 < 2 s (all answers, no retry): measured p50 = 4013 ms (`end_to_end (no retry)`) → **misses** target < 2000 ms
- end-to-end p50 < 2 s (LLM called, no retry): measured p50 = 4684 ms (`end_to_end (LLM called, no retry)`) → **misses** target < 2000 ms

These figures apply to profile `default` (llama3.1:8b, Q4_K_M) on the machine above, the dev split of the uv evaluation corpus, and the configuration listed. They are single-machine measurements, not general claims.
