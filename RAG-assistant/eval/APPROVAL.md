# Question-set approval (PRD §8.2)

| Field | Value |
|---|---|
| File | `eval/questions.jsonl` |
| sha256 | `d8da5898537e4f677f68ff83727fa3bd7c539ea81a01f908bc4979f3a969295b` |
| Questions | 100: dev 40 (28 answerable, 12 unanswerable), test 60 (42 answerable, 18 unanswerable) |
| Categories | exact_keyword, paraphrase, multi_chunk, code_api, numeric_version (14 answerable each), out_of_scope (30 unanswerable) |
| Corpus | `eval/corpus/docs/` (uv 0.13.0, see `eval/corpus/SOURCE.md`, sha256 `b01ae3a979f4386715e9b64b63eeaee6768e1d72ee2caa7eda285a0b77fd5bde`) |
| Drafted by | the implementing agent, from the corpus text (`eval/build_questions.py`; split: stratified by category, `random.Random(1234)`) |
| Review file | `eval/QUESTIONS_REVIEW.md` |
| Approved by | the project owner (user), in the chat session, option "Approve as drafted" |
| Approved on | 2026-10-10 |

From this point the question set is **frozen**. The test split is not used for any development, calibration or debugging until the final evaluation run (Phase 11). Any change would need a new approval and a new hash, and would be reported.
