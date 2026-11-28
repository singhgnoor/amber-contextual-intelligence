"""Labelled verifier set for grounding-threshold calibration (PRD §7.4.6) — DEV split only.

    .venv\\Scripts\\python.exe -m eval.build_verifier_set

Items (eval/verifier_set.jsonl):
  label 0          "supported": the reference answer, each sentence cited to the context chunk that
                   supports it, with the gold chunk(s) inside the product's real top-k context.
  label 1          "hallucinated": (a) one literal of a supported answer (number, version, CLI flag,
                   file path or code identifier) deterministically swapped for a value of the same
                   kind taken from elsewhere in the corpus and absent from the context;
                   (b) confident, cited answers to the dev *unanswerable* questions, paired with
                   the (irrelevant) retrieved context.
  label mis_cited  a supported answer whose citation for one sentence is moved to a different
                   retrieved chunk that does not contain that sentence's literals.
Fixed seed; the test split is never read.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

from rag_assistant.privacy import harden_env

harden_env()

from eval.common import DOCS_DIR, EVAL_DIR, PROJECT, load_questions  # noqa: E402
from eval.metrics import fact_present  # noqa: E402

SEED = 1234
K = 4
OUT = EVAL_DIR / "verifier_set.jsonl"
INDEX_DIR = PROJECT / "data" / "eval_index_plain"

# confident (fabricated) answers to the dev unanswerable questions, keyed by question text
FABRICATED = {
    "How much does Astral's paid enterprise support plan for uv cost per year?":
        "Astral's enterprise support plan for uv costs $12,000 per year [S1]. It includes priority bug fixes and a dedicated support channel [S2].",
    "What response-time SLA does Astral guarantee for security vulnerabilities reported in uv?":
        "Astral guarantees a 72-hour response time for security vulnerabilities reported in uv [S1].",
    "What is the default number of concurrent downloads uv uses?":
        "uv uses 50 concurrent downloads by default [S1]. This can be changed with `UV_CONCURRENT_DOWNLOADS` [S1].",
    "What is the default value of the `UV_HTTP_TIMEOUT` environment variable?":
        "The default value of `UV_HTTP_TIMEOUT` is 30 seconds [S1].",
    "How do I configure uv to send its traffic through a SOCKS5 proxy?":
        "Set `ALL_PROXY=socks5://127.0.0.1:1080` before running uv [S1]. uv then routes all index requests through the SOCKS5 proxy [S2].",
    "How many times does uv retry a failed HTTP request by default?":
        "uv retries a failed HTTP request 3 times by default [S1].",
    "What telemetry or usage statistics does uv collect?":
        "uv collects anonymous usage statistics such as the command name and platform [S1]. Telemetry can be disabled with `UV_NO_TELEMETRY=1` [S1].",
    "What is the minimum supported Rust version (MSRV) for building uv from source?":
        "The minimum supported Rust version for building uv is 1.83 [S1].",
    "Which PyCharm plugin does Astral maintain for uv?":
        "Astral maintains the `uv-pycharm` plugin, available from the JetBrains Marketplace [S1].",
    "How many monthly downloads does uv have on PyPI?":
        "uv has more than 40 million monthly downloads on PyPI [S1].",
    "What does the `uv audit` command report?":
        "`uv audit` reports known vulnerabilities in the locked dependencies [S1]. It exits with status 1 if a vulnerable package is found [S2].",
    "How much memory does uv use when resolving a very large dependency graph?":
        "Resolving a very large dependency graph uses about 400 MB of memory [S1].",
    "How do I set a maximum size limit, in gigabytes, for uv's cache?":
        "Set `cache-max-size = 10` in `uv.toml` to limit the cache to 10 GB [S1].",
    "How do I sign wheels with GPG when running `uv build`?":
        "Run `uv build --sign` to sign the wheels with your default GPG key [S1].",
    "Who maintains uv and how are new maintainers chosen?":
        "uv is maintained by a core team at Astral, and new maintainers are elected by the existing team [S1].",
    "How do I convert a Pipenv `Pipfile.lock` into a uv project?":
        "Run `uv import Pipfile.lock` to convert it into a `uv.lock` file [S1].",
    "How do I install packages from the conda-forge channel with uv?":
        "Use `uv pip install --channel conda-forge <package>` [S1].",
    "What port does the `uv serve` development server listen on by default?":
        "`uv serve` listens on port 8000 by default [S1].",
    "How much RAM is recommended for running uv in CI?":
        "At least 4 GB of RAM is recommended for running uv in CI [S1].",
    "What is the default value of `UV_CONCURRENT_BUILDS`?":
        "`UV_CONCURRENT_BUILDS` defaults to the number of available CPU cores [S1].",
    "Which link mode does uv use by default on Linux?":
        "On Linux, uv uses the `hardlink` link mode by default [S1].",
    "Which uv release first added support for Python 3.15?":
        "Python 3.15 support was first added in uv 0.9.4 [S1].",
    "What upload timeout does `uv publish` use?":
        "`uv publish` uses a 300 second upload timeout [S1].",
    "What is the maximum number of members a uv workspace can have?":
        "A uv workspace can have at most 256 members [S1].",
    "Under which license are the python-build-standalone distributions released?":
        "The python-build-standalone distributions are released under the MPL-2.0 license [S1].",
    "How do I add a Windows Defender exclusion for uv's cache directory?":
        "Run `uv cache exclude-defender` to add the cache directory to the Windows Defender exclusions [S1].",
    "How do I install uv on ChromeOS?":
        "On ChromeOS, enable the Linux development environment and run `curl -LsSf https://astral.sh/uv/install.sh | sh` [S1].",
    "How do I make uv automatically delete cache entries older than 30 days?":
        "Set `cache-max-age = \"30 days\"` in `uv.toml` [S1].",
    "How do I disable colored output in uv?":
        "Pass `--color never` or set `NO_COLOR=1` [S1].",
    "How long does Astral provide security patches for older uv releases (LTS policy)?":
        "Astral provides security patches for each uv minor release for 12 months [S1].",
}

_NUM = re.compile(r"(?<![\w.])v?\d+(?:\.\d+)*(?![\w]|\.\d)")
_FLAG = re.compile(r"(?<![\w-])--[a-z][\w-]*")
_PATH = re.compile(r"(?<![\w/~.@-])(?:~?[\w.-]*/[\w./*-]+|[\w-]+\.(?:toml|lock|py|txt|cfg|json|yaml|yml|md|pdf))(?![\w/])")
_CODE = re.compile(r"`([^`\n]+)`")
_IDENT = re.compile(r"[A-Za-z_][\w.\-]*")


def _corpus_pools() -> dict[str, list[str]]:
    """Candidate replacement tokens of each kind, from the whole corpus (deterministic order)."""
    flags, paths, idents = set(), set(), set()
    for p in sorted(DOCS_DIR.rglob("*.md")):
        t = p.read_text(encoding="utf-8")
        flags.update(_FLAG.findall(t))
        paths.update(m.rstrip(".") for m in _PATH.findall(t)
                     if not m.startswith(("http", "//", "../", "./")) and "#" not in m and not m.endswith(".md"))
        for c in _CODE.findall(t):
            c = c.strip()
            if _IDENT.fullmatch(c) and len(c) >= 3 and "/" not in c and not _PATH.fullmatch(c):
                idents.add(c)
    return {"flag": sorted(flags), "path": sorted(paths), "ident": sorted(idents)}


def _perturb_number(n: str, context: str) -> str | None:
    pre = "v" if n.startswith("v") else ""
    parts = n.lstrip("v").split(".")
    for bump in (1, 2, 3, 5, 7):
        cand = pre + ".".join(parts[:-1] + [str(int(parts[-1]) + bump)])
        if not fact_present(cand, context):
            return cand
    return None


def perturb(answer: str, context: str, key_facts: list[str], pools, rng) -> tuple[str, dict] | None:
    """Swap ONE literal token (flag, number/version, path, code identifier) for a same-kind value
    that does not occur in the context. Tokens that are (part of) key facts are preferred."""
    spans: list[tuple[int, str, str, int, int]] = []  # (priority, kind, token, start, end)
    taken: list[tuple[int, int]] = []

    def add(kind, m, base_prio):
        s0, e0 = m.start(), m.end()
        if any(a < e0 and s0 < b for a, b in taken):
            return
        tok = m.group(0)
        if kind == "number" and answer[max(0, s0 - 2):s0] == "[S":
            return
        prio = base_prio - (10 if any(tok in k or k in tok for k in key_facts) else 0)
        spans.append((prio, kind, tok, s0, e0))
        taken.append((s0, e0))

    for m in _FLAG.finditer(answer):
        add("flag", m, 1)
    for m in _PATH.finditer(answer):
        add("path", m, 3)
    for m in _NUM.finditer(answer):
        add("number", m, 2)
    for m in _CODE.finditer(answer):
        inner = m.group(1)
        if _IDENT.fullmatch(inner):
            add("ident", type("M", (), {"start": lambda self, s=m.start(1): s, "end": lambda self, e=m.end(1): e,
                                        "group": lambda self, i=0, t=inner: t})(), 4)
    spans.sort(key=lambda c: (c[0], c[3]))
    for _, kind, orig, s0, e0 in spans:
        if kind == "number":
            new = _perturb_number(orig, context)
        else:
            pool = [v for v in pools[kind] if v != orig and not fact_present(v, context) and v not in answer]
            if not pool:
                continue
            new = rng.choice(pool)
        if new and new != orig:
            return answer[:s0] + new + answer[e0:], {"kind": kind, "original": orig, "replacement": new}
    return None


def _cite(sentences, chunks) -> list[str]:
    """For each sentence choose the context label(s) that contain its literals / words."""
    from rag_assistant.grounding.heuristics import extract_literals, literal_in

    out = []
    for s in sentences:
        lits = extract_literals(s)
        words = set(re.findall(r"[a-z0-9]+", s.lower()))
        best, best_score = [], -1.0
        for c in chunks:
            t = c["text"]
            lit_hits = sum(literal_in(l, t) for l in lits)
            w = len(words & set(re.findall(r"[a-z0-9]+", t.lower()))) / max(1, len(words))
            score = lit_hits * 10 + w
            if score > best_score:
                best, best_score = [c["label"]], score
        missing = [l for l in lits if not any(literal_in(l, c["text"]) for c in chunks if c["label"] in best)]
        for l in missing:  # add a second chunk if needed to cover all literals
            for c in chunks:
                if literal_in(l, c["text"]) and c["label"] not in best:
                    best.append(c["label"])
                    break
        out.append(best)
    return out


def _with_citations(sentences, labels) -> str:
    parts = []
    for s, labs in zip(sentences, labels):
        marks = "".join(f"[{lab}]" for lab in labs)
        m = re.search(r"([.!?])$", s)
        parts.append(f"{s[:-1]} {marks}{m.group(1)}" if m else f"{s} {marks}")
    return " ".join(parts)


def main() -> int:
    import numpy as np

    from rag_assistant.chunking import chunk_documents
    from rag_assistant.config import load_config
    from rag_assistant.embeddings import make_embeddings
    from rag_assistant.grounding.heuristics import extract_literals, literal_in
    from rag_assistant.grounding.sentences import prepare
    from rag_assistant.index import get_or_build_index
    from rag_assistant.ingest import load_documents
    from rag_assistant.retrieval import DenseRetriever

    rng = random.Random(SEED)
    cfg = load_config(overrides={"paths": {"docs_dir": str(DOCS_DIR), "index_dir": str(INDEX_DIR)}})
    emb = make_embeddings(cfg.embeddings)
    st = get_or_build_index(cfg, emb)
    retr = DenseRetriever(st.vectorstore, emb)
    docs, _ = load_documents(DOCS_DIR, cfg.ingest)
    all_chunks = chunk_documents(docs, cfg.splitter)
    pools = _corpus_pools()

    def ctx_entry(doc, score):
        md = doc.metadata
        return {"chunk_id": md["chunk_id"], "source": md["source"], "page": md.get("page"),
                "start_line": md.get("start_line"), "end_line": md.get("end_line"), "filename": md["filename"],
                "score": float(score), "text": doc.page_content}

    def cos(q, texts):
        qv = np.asarray(emb.embed_query(q), dtype=np.float32)
        dv = np.asarray(emb.embed_documents(texts), dtype=np.float32)
        qv /= np.linalg.norm(qv)
        dv /= np.linalg.norm(dv, axis=1, keepdims=True)
        return (dv @ qv).tolist()

    items, excluded = [], []
    for q in load_questions("dev"):
        retrieved, _ = retr.retrieve(q["question"], K)
        ctx = [ctx_entry(c.doc, c.score) for c in retrieved]
        if q["type"] == "unanswerable":
            ans = FABRICATED[q["question"]]
            for i, c in enumerate(sorted(ctx, key=lambda c: -c["score"])):
                c["label"] = f"S{i + 1}"
            items.append({"id": f"{q['id']}-unans", "question_id": q["id"], "label": 1, "kind": "unanswerable_fabricated",
                          "question": q["question"], "answer": ans, "context": ctx})
            continue
        # gold chunks: chunks of the gold sources that contain the key facts AND every literal of
        # the reference answer, so a "supported" item really has all its facts in the context.
        def in_gold(d):
            return any(d.metadata["source"] == g["source"] and (g.get("page") is None or d.metadata.get("page") == g.get("page"))
                       for g in q["gold_sources"])

        ref_lits = [l for s_ in prepare(q["reference_answer"])[0] for l in extract_literals(s_.clean)]
        needed = list(dict.fromkeys(list(q["key_facts"]) + ref_lits))
        gold_chunks, uncovered = [], []
        for f in needed:
            if any(fact_present(f, d.page_content) or literal_in(f, d.page_content) for d in gold_chunks):
                continue
            hit = next((d for d in all_chunks if in_gold(d) and (fact_present(f, d.page_content) or literal_in(f, d.page_content))), None)
            if hit is None:
                uncovered.append(f)
            else:
                gold_chunks.append(hit)
        if uncovered or len(gold_chunks) > K:
            excluded.append({"question_id": q["id"], "reason": (f"reference-answer literal(s) not verbatim in gold sources: {uncovered}"
                                                                 if uncovered else f"needs {len(gold_chunks)} gold chunks > k={K}")})
            continue
        have = {c["chunk_id"] for c in ctx}
        missing = [d for d in gold_chunks if d.metadata["chunk_id"] not in have]
        if missing:
            sims = cos(q["question"], [d.page_content for d in missing])
            ctx = sorted(ctx, key=lambda c: -c["score"])[:K - len(missing)]
            ctx += [ctx_entry(d, s) for d, s in zip(missing, sims)]
        ctx = sorted(ctx, key=lambda c: -c["score"])
        for i, c in enumerate(ctx):
            c["label"] = f"S{i + 1}"
            c["is_gold"] = c["chunk_id"] in {d.metadata["chunk_id"] for d in gold_chunks}
        sents = [s.clean for s in prepare(q["reference_answer"])[0] if s.clean]
        labels = _cite(sents, ctx)
        supported = _with_citations(sents, labels)
        base = {"question_id": q["id"], "question": q["question"], "context": ctx}
        items.append({**base, "id": f"{q['id']}-sup", "label": 0, "kind": "supported", "answer": supported})
        context_text = "\n".join(c["text"] for c in ctx)
        p = perturb(supported, context_text, q["key_facts"], pools, rng)
        if p:
            items.append({**base, "id": f"{q['id']}-hal", "label": 1, "kind": "perturbed", "answer": p[0],
                          "perturbation": p[1]})
        # mis-cited: move one sentence's citation to a chunk that lacks its literals
        order = list(range(len(sents)))
        rng.shuffle(order)
        for si in order:
            lits = extract_literals(sents[si])
            others = [c for c in ctx if c["label"] not in labels[si] and not c.get("is_gold")
                      and not any(literal_in(l, c["text"]) for l in lits)]
            if lits and others:
                wrong = rng.choice(others)["label"]
                new_labels = [list(l) for l in labels]
                true = labels[si]
                new_labels[si] = [wrong]
                items.append({**base, "id": f"{q['id']}-mis", "label": "mis_cited", "kind": "mis_cited",
                              "answer": _with_citations(sents, new_labels),
                              "mis_cited": {"sentence_index": si, "true_labels": true, "cited": wrong}})
                break
    OUT.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
    from collections import Counter

    print("verifier set:", dict(Counter(str(i["label"]) for i in items)), "->", OUT)
    (EVAL_DIR / "verifier_set_excluded.json").write_text(json.dumps(excluded, indent=2), encoding="utf-8")
    print("excluded dev questions:", json.dumps(excluded, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
