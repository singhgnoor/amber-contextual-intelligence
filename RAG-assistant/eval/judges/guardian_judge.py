"""J3 — Granite Guardian groundedness (PROTOCOL §5).

Prompt format from the installed model's own chat template (`ollama show granite4.1-guardian:8b
--modelfile`): the first `system` message selects the criterion (`groundedness`), retrieved text
goes in `document` messages, the question is the `user` turn and the answer the `assistant` turn,
which is scored. The model answers `<score> yes </score>` when the text is UNGROUNDED (meets the
risk criterion) and `<score> no </score>` otherwise. P(ungrounded) = p(yes) / (p(yes) + p(no)) at
the score token, from Ollama's token log-probabilities.
"""

from __future__ import annotations

import json
import math
import re
import urllib.request

from eval.judges import abstention_label

NAME = "J3_guardian"
MODEL = "granite4.1-guardian:8b"
RISK = "groundedness"
THRESHOLD = 0.5
_SCORE_RE = re.compile(r"<score>\s*(yes|no)\s*</score>", re.I)


def build_messages(item: dict) -> list[dict]:
    msgs = [{"role": "system", "content": RISK}]
    for c in item["context"]:
        msgs.append({"role": "document", "content": c["text"]})
    msgs.append({"role": "user", "content": item["question"]})
    msgs.append({"role": "assistant", "content": item["answer"]})
    return msgs


def parse_response(content: str, logprobs: list | None) -> dict:
    """-> {"verdict": "yes"|"no"|None, "p_ungrounded": float|None, "parse": str}"""
    text = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S)
    m = _SCORE_RE.search(text)
    verdict = m.group(1).lower() if m else None
    p = None
    for tok in logprobs or []:
        t = (tok.get("token") or "").strip().lower()
        if t in ("yes", "no"):
            probs = {"yes": 0.0, "no": 0.0}
            for alt in tok.get("top_logprobs") or [{"token": tok.get("token"), "logprob": tok.get("logprob")}]:
                a = (alt.get("token") or "").strip().lower()
                if a in probs and alt.get("logprob") is not None:
                    probs[a] += math.exp(alt["logprob"])
            if probs["yes"] + probs["no"] > 0:
                p = probs["yes"] / (probs["yes"] + probs["no"])
            break
    if p is None and verdict is not None:
        p = 1.0 if verdict == "yes" else 0.0
        how = "verdict-only"
    else:
        how = "logprobs" if p is not None else "unparsed"
    return {"verdict": verdict, "p_ungrounded": p, "parse": how}


def call(item: dict, base_url: str, timeout: int = 600) -> dict:
    body = {"model": MODEL, "stream": False, "think": False, "messages": build_messages(item),
            "options": {"temperature": 0, "seed": 1234, "num_ctx": 8192},
            "logprobs": True, "top_logprobs": 5}
    req = urllib.request.Request(base_url.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def judge_item(item: dict, base_url: str) -> dict:
    abst = abstention_label(item)
    if abst:
        return {"judge": NAME, "blind_id": item["blind_id"], "label": abst, "scores": {"p_ungrounded": None}}
    resp = call(item, base_url)
    parsed = parse_response(resp.get("message", {}).get("content", ""), resp.get("logprobs"))
    p = parsed["p_ungrounded"]
    label = "judge_error" if p is None else ("hallucinated" if p > THRESHOLD else "faithful")
    return {"judge": NAME, "blind_id": item["blind_id"], "label": label,
            "scores": {"p_ungrounded": p}, "raw": {"content": resp.get("message", {}).get("content"), **parsed}}
