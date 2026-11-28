# Latency — PROD / profile `fast`

Generated 2026-10-10T19:13:44.909216+00:00 by `scripts/bench_latency.py` · split `dev` · 40 questions × 3 runs (warmup 2 excluded) · n = 120 recorded answers.

## Environment

| Item | Value |
|---|---|
| product_version | 1.0.0 |
| product_source_tree_sha256 | bb8f3f92012333101fe9bdbb7f07d1d7e3fc9db468a2830241392c035fac6417 |
| config_yaml_sha256 | d227191bb5659046d6ec2468b4db09bbf12f38b21f9372b9e8500117e2421e50 |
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
| embed | 120 | 32 | 71 | 36 | 77 |
| search | 120 | 0 | 1 | 0 | 1 |
| ttft | 96 | 330 | 419 | 326 | 510 |
| generate | 96 | 1193 | 3601 | 1472 | 8748 |
| verify | 84 | 844 | 2764 | 1005 | 3222 |
| check_heuristics | 84 | 5 | 396 | 102 | 586 |
| check_lettuce_cited | 84 | 288 | 662 | 312 | 1148 |
| check_lettuce_retrieved | 84 | 538 | 1799 | 591 | 2096 |
| total | 120 | 1710 | 5903 | 1917 | 11979 |
| end_to_end (no retry) | 106 | 1639 | 3009 | 1436 | 3545 |
| end_to_end (with retry) | 14 | 5818 | 9282 | 5556 | 11979 |
| end_to_end (LLM called, no retry) | 82 | 1967 | 3111 | 1848 | 3545 |
| retrieval (embed+search) | 120 | 33 | 72 | 36 | 78 |

Decode tokens/sec (tokens_out / (generation − TTFT)): p50 77, mean 76 (n=96).
Retry rate: 14/120 (11.7%).
Call B (retrieved-chunks check) skipped: 21/81 verified answers.
Pre-gate not-found without an LLM call: 24/120.
Cold start (first question after `ollama stop`): end-to-end 6654 ms, TTFT 4345 ms.

## Targets (hypotheses, PRD §9)

- TTFT p50 < 2 s: measured p50 = 330 ms (`ttft`) → **meets** target < 2000 ms
- retrieval p50 < 200 ms: measured p50 = 33 ms (`retrieval (embed+search)`) → **meets** target < 200 ms
- end-to-end p50 < 2 s (all answers, no retry): measured p50 = 1639 ms (`end_to_end (no retry)`) → **meets** target < 2000 ms
- end-to-end p50 < 2 s (LLM called, no retry): measured p50 = 1967 ms (`end_to_end (LLM called, no retry)`) → **meets** target < 2000 ms

These figures apply to profile `fast` (llama3.2:3b, Q4_K_M) on the machine above, the dev split of the uv evaluation corpus, and the configuration listed. They are single-machine measurements, not general claims.
