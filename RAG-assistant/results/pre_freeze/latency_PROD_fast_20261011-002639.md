# Latency — PROD / profile `fast`

Generated 2026-10-10T18:56:39.418105+00:00 by `scripts/bench_latency.py` · split `dev` · 40 questions × 3 runs (warmup 2 excluded) · n = 120 recorded answers.

## Environment

| Item | Value |
|---|---|
| cpu | AMD Ryzen 7 7840HS w/ Radeon 780M Graphics |
| ram_bytes | 16415322112 |
| gpu | NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB, 443 MiB, 610.88 |
| os | Windows-11-10.0.26200-SP0 |
| python | 3.12.10 |
| ollama_version | 0.32.3 |
| model | llama3.2:3b |
| model_digest | a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72 |
| model_quantization | Q4_K_M |
| model_parameters | 3.2B |
| embedding_model | nomic-embed-text |
| num_ctx | 4096 |
| num_predict | 384 |
| top_k | 4 |
| temperature | 0.0 |
| lettuce_device | cpu |
| grounding_enabled | True |

`ollama ps` after warm-up:

```
NAME                       ID              SIZE      PROCESSOR    CONTEXT    UNTIL               
llama3.2:3b                a80c4f17acd5    2.6 GB    100% GPU     4096       29 minutes from now    
nomic-embed-text:latest    0a109f422b47    323 MB    100% GPU     2048       4 minutes from now
```

## Stage latency (ms)

| Stage | n | p50 | p95 | mean | max |
|---|---|---|---|---|---|
| embed | 120 | 33 | 66 | 36 | 69 |
| search | 120 | 0 | 0 | 0 | 1 |
| ttft | 96 | 338 | 420 | 334 | 508 |
| generate | 96 | 1204 | 3565 | 1467 | 8654 |
| verify | 84 | 858 | 2838 | 1012 | 3231 |
| check_heuristics | 84 | 5 | 401 | 104 | 593 |
| check_lettuce_cited | 84 | 296 | 667 | 309 | 1156 |
| check_lettuce_retrieved | 84 | 539 | 1886 | 599 | 2139 |
| total | 120 | 1730 | 5915 | 1918 | 11949 |
| end_to_end (no retry) | 106 | 1623 | 3002 | 1439 | 3590 |
| end_to_end (with retry) | 14 | 5842 | 9048 | 5548 | 11949 |
| end_to_end (LLM called, no retry) | 82 | 1966 | 3089 | 1850 | 3590 |
| retrieval (embed+search) | 120 | 33 | 67 | 36 | 69 |

Decode tokens/sec (tokens_out / (generation − TTFT)): p50 78, mean 76 (n=96).
Retry rate: 14/120 (11.7%).
Call B (retrieved-chunks check) skipped: 21/81 verified answers.
Pre-gate not-found without an LLM call: 24/120.
Cold start (first question after `ollama stop`): end-to-end 6385 ms, TTFT 4259 ms.

## Targets (hypotheses, PRD §9)

- TTFT p50 < 2 s: measured p50 = 338 ms (`ttft`) → **meets** target < 2000 ms
- retrieval p50 < 200 ms: measured p50 = 33 ms (`retrieval (embed+search)`) → **meets** target < 200 ms
- end-to-end p50 < 2 s (all answers, no retry): measured p50 = 1623 ms (`end_to_end (no retry)`) → **meets** target < 2000 ms
- end-to-end p50 < 2 s (LLM called, no retry): measured p50 = 1966 ms (`end_to_end (LLM called, no retry)`) → **meets** target < 2000 ms

These figures apply to profile `fast` (llama3.2:3b, Q4_K_M) on the machine above, the dev split of the uv evaluation corpus, and the configuration listed. They are single-machine measurements, not general claims.
