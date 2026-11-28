# Latency — PROD / profile `default`

Generated 2026-10-10T18:52:12.979608+00:00 by `scripts/bench_latency.py` · split `dev` · 40 questions × 3 runs (warmup 2 excluded) · n = 120 recorded answers.

## Environment

| Item | Value |
|---|---|
| cpu | AMD Ryzen 7 7840HS w/ Radeon 780M Graphics |
| ram_bytes | 16415322112 |
| gpu | NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB, 443 MiB, 610.88 |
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
| embed | 120 | 35 | 50 | 37 | 74 |
| search | 120 | 0 | 1 | 0 | 7 |
| ttft | 96 | 690 | 887 | 661 | 1376 |
| generate | 96 | 4234 | 14172 | 4774 | 18548 |
| verify | 81 | 959 | 2097 | 991 | 3400 |
| check_heuristics | 81 | 5 | 420 | 108 | 578 |
| check_lettuce_cited | 81 | 376 | 765 | 410 | 1143 |
| check_lettuce_retrieved | 81 | 504 | 1111 | 471 | 2071 |
| total | 120 | 4362 | 14097 | 4525 | 21933 |
| end_to_end (no retry) | 116 | 4314 | 9385 | 4016 | 16278 |
| end_to_end (with retry) | 4 | 20585 | 21832 | 19275 | 21933 |
| end_to_end (LLM called, no retry) | 92 | 4878 | 9776 | 5054 | 16278 |
| retrieval (embed+search) | 120 | 36 | 50 | 37 | 75 |

Decode tokens/sec (tokens_out / (generation − TTFT)): p50 22, mean 22 (n=96).
Retry rate: 4/120 (3.3%).
Call B (retrieved-chunks check) skipped: 36/81 verified answers.
Pre-gate not-found without an LLM call: 24/120.
Cold start (first question after `ollama stop`): end-to-end 10949 ms, TTFT 7825 ms.

## Targets (hypotheses, PRD §9)

- TTFT p50 < 2 s: measured p50 = 690 ms (`ttft`) → **meets** target < 2000 ms
- retrieval p50 < 200 ms: measured p50 = 36 ms (`retrieval (embed+search)`) → **meets** target < 200 ms
- end-to-end p50 < 2 s (all answers, no retry): measured p50 = 4314 ms (`end_to_end (no retry)`) → **misses** target < 2000 ms
- end-to-end p50 < 2 s (LLM called, no retry): measured p50 = 4878 ms (`end_to_end (LLM called, no retry)`) → **misses** target < 2000 ms

These figures apply to profile `default` (llama3.1:8b, Q4_K_M) on the machine above, the dev split of the uv evaluation corpus, and the configuration listed. They are single-machine measurements, not general claims.
