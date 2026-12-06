"""Label-aware hybrid search over prose (spec clauses, transcripts), plus exact SQL lookups for tables.

    query ─► labels (rag/labels.py, no model)
          ├─► SQL records: elements, order lines, deliveries, schedule tasks, rules that apply (exact, cited by key)
          └─► prose chunks, three channels
                1. labels   exact label overlap, weighted (clause number > tag > attribute > type ...)
                2. BM25     FTS5 over the chunk text, query words and attribute synonyms as quoted phrases
                3. dense    FAISS cosine over embeddings (OpenAI), when available
              scored as  label evidence ls/(ls+4)  +  0.5 × reciprocal-rank fusion of the BM25 and dense ranks,
              so a clause with exact label evidence (attribute + type + the rule itself) can't be outranked by one
              that only reads similar; keywords and meaning decide among equals and rescue label-less questions. Then
                - an exact clause number always ranks first
                - a clause about another element type, or a transcript about another tag, is pushed down
                - a hit with no label match, no keyword match and a weak embedding match is dropped
              → nothing left: abstain ("not found"), never a nearest guess.
Every hit carries `reasons` saying why it was returned, so a person (or Amber) can judge it.

Tables never enter the chunk index: the order book, deliveries, schedule and equipment list are answered
from SQL and cited by their own keys ("PO-1042 line 1").
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..db import loads, one, rows, tx
from ..llm import LLMUnavailable
from ..vocab import attributes
from ..normalize import words_to_numbers
from .labels import CLAUSE_FULL, CLAUSE_PARTIAL, Labels, extract_labels
from .vectors import EMBED_BATCH, IndexCache, VectorIndex, from_blob, index_key, text_hash, to_blob

log = logging.getLogger(__name__)

PROSE_KINDS = ("spec", "transcript")
RRF_K = 10
CHANNEL_WEIGHTS = {"bm25": 1.0, "dense": 1.0}  # text channels, fused by reciprocal rank
TEXT_WEIGHT = 0.5  # the fused text score adds at most this much
LABEL_HALF = 4.0  # label evidence ls contributes ls / (ls + LABEL_HALF): 4 -> 0.5, 9 -> 0.69, 2 -> 0.33
# query label kind -> {chunk label kind: weight}
LABEL_WEIGHTS: dict[str, dict[str, float]] = {
    "spec": {"spec": 10.0, "xref": 2.0},
    "article": {"article": 6.0},
    "clause": {"clause": 5.0},
    "section": {"section": 3.0, "xref": 1.0},
    "tag": {"tag": 5.0},
    "model": {"model": 4.0},
    "po": {"po": 4.0},
    "order_line": {"order_line": 4.0},
    "delivery": {"delivery": 4.0},
    "task": {"task": 4.0},
    "attribute": {"attribute": 3.0},
    "type": {"type": 2.0},
    "value": {"value": 1.5},
    "zone": {"zone": 1.5},
}
RULE_BONUS = 4.0  # the clause that holds a rule applying to what was asked
CONFLICT_FACTOR = 0.35
SUGGESTED_FACTOR = 0.5  # labels a model suggested count half as much as labels read from the text
STRONG_LABEL_SCORE = 3.0  # a hit with at least this much label evidence is kept regardless of the embedding
STOPWORDS = {"a", "an", "the", "of", "for", "to", "in", "on", "at", "is", "are", "was", "be", "it", "this", "that", "what",
             "which", "who", "why", "how", "does", "do", "did", "need", "needs", "should", "shall", "must", "with", "and",
             "or", "by", "from", "about", "there", "here", "we", "you", "i", "me", "my", "our", "say", "says", "said", "tell",
             "give", "show", "spec", "specs", "specification", "requirement", "required", "any", "can", "will", "when",
             "where", "much", "many", "each", "every", "have", "has", "get", "got", "per", "be", "been", "into"}

_CACHE = IndexCache()


@dataclass
class Hit:
    chunk_id: str
    kind: str
    ref_id: str
    locator: str
    text: str
    score: float = 0.0
    label_score: float = 0.0
    bm25_rank: int | None = None
    dense: float | None = None
    reasons: list[str] = field(default_factory=list)
    citation: dict[str, Any] | None = None
    other_type: bool = False  # a spec clause about another element type than the question names (pushed down)

    def as_dict(self) -> dict[str, Any]:
        return {"chunk_id": self.chunk_id, "kind": self.kind, "ref_id": self.ref_id, "locator": self.locator,
                "text": self.text, "score": round(self.score, 4), "reasons": self.reasons, "citation": self.citation,
                "channels": {"labels": round(self.label_score, 2), "bm25_rank": self.bm25_rank,
                             "dense": None if self.dense is None else round(self.dense, 3)}}


@dataclass
class SearchResult:
    query: str
    labels: Labels
    hits: list[Hit]
    records: dict[str, list[dict[str, Any]]]
    channels: dict[str, str]
    abstained: bool
    reason: str | None
    latency_ms: dict[str, float]

    def as_dict(self) -> dict[str, Any]:
        return {"query": self.query, "labels": self.labels.summary(), "hits": [h.as_dict() for h in self.hits],
                "records": self.records, "channels": self.channels, "abstained": self.abstained, "reason": self.reason,
                "latency_ms": {k: round(v, 1) for k, v in self.latency_ms.items()}}


@dataclass
class SearchConfig:
    k: int = 5
    kinds: tuple[str, ...] = PROSE_KINDS
    min_dense: float = 0.40  # a hit with only an embedding match must be at least this similar
    min_dense_with_keywords: float = 0.25  # ... or this, if it also matches a query keyword
    use_dense: bool = True
    use_bm25: bool = True
    use_labels: bool = True


# ------------------------------------------------------------------ index maintenance

def label_all_chunks(conn: sqlite3.Connection, project_id: str) -> int:
    """(Re)label every chunk of a project. Call after reference data changes (labels come from the codes table)."""
    from .labels import spec_chunk_labels, store_labels
    n = 0
    for c in rows(conn, "SELECT id, kind, ref_id, text FROM chunks WHERE project_id = ?", (project_id,)):
        if c["kind"] == "spec":
            clause = one(conn, "SELECT * FROM spec_clauses WHERE id = ?", (c["ref_id"],))
            if clause is None:
                continue
            lab = spec_chunk_labels(conn, project_id, clause, c["text"])
        else:
            lab = extract_labels(conn, project_id, c["text"], query=False)
        store_labels(conn, project_id, c["id"], lab)
        n += 1
    return n


def ensure_vectors(conn: sqlite3.Connection, llm: Any, project_id: str, kinds: tuple[str, ...] = PROSE_KINDS) -> VectorIndex:
    """Embed chunks that have no vector for the current model (or whose text changed), store the vectors in
    SQLite, and return the FAISS index over all of them. Raises LLMUnavailable if embeddings can't be made."""
    model = llm.models["embed"]
    marks = ",".join("?" * len(kinds))
    chunks = rows(conn, f"SELECT id, text, text_hash, embedding_model, embedding IS NOT NULL AS has_vec FROM chunks "
                        f"WHERE project_id = ? AND kind IN ({marks}) ORDER BY id", [project_id, *kinds])
    todo = [c for c in chunks if not c["has_vec"] or c["embedding_model"] != model or c["text_hash"] != text_hash(c["text"])]
    for i in range(0, len(todo), EMBED_BATCH):
        batch = todo[i:i + EMBED_BATCH]
        vecs = llm.embed([c["text"] for c in batch], purpose="embed_chunks")
        if len(vecs) != len(batch):
            raise LLMUnavailable(f"embedding returned {len(vecs)} vectors for {len(batch)} texts")
        with tx(conn):
            conn.executemany("UPDATE chunks SET embedding = ?, embedding_model = ?, text_hash = ? WHERE id = ?",
                             [(to_blob(v), model, text_hash(c["text"]), c["id"]) for c, v in zip(batch, vecs)])
    items = [(c["id"], text_hash(c["text"])) for c in chunks]
    key = index_key(model, items)

    def build() -> VectorIndex | None:
        got = conn.execute(f"SELECT id, embedding FROM chunks WHERE project_id = ? AND kind IN ({marks}) "
                           f"AND embedding_model = ? AND embedding IS NOT NULL ORDER BY id", [project_id, *kinds, model]).fetchall()
        if not got:
            return None
        return VectorIndex.build([g[0] for g in got], np.vstack([from_blob(g[1]) for g in got]), model, key)

    idx = _CACHE.get(f"{project_id}|{','.join(kinds)}", key, build)
    if idx is None:
        raise LLMUnavailable("no chunks to index")
    return idx


def reset_index_cache() -> None:
    _CACHE.clear()


# ------------------------------------------------------------------ SQL records (tables)

def _num(v: Any) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _requirement_rule(r: dict[str, Any]) -> str:
    sym = {"gte": "≥", "lte": "≤", "eq": "="}.get(r["op"], r["op"])
    unit = f" {r['unit']}" if r["unit"] else ""
    return f"{r['attribute']} {sym} {_num(loads(r['value']) if isinstance(r['value'], str) else r['value'])}{unit}"


def rules_for_labels(conn: sqlite3.Connection, project_id: str, lab: Labels) -> list[dict[str, Any]]:
    """Active rules that apply to the tags or types asked about (and to the attribute, if one was asked)."""
    tags = lab.get("tag")
    types = lab.get("type")
    attrs = lab.get("attribute")
    if not (tags or types) and not attrs:
        return []
    tag_rows = rows(conn, f"SELECT id, tag, type FROM elements WHERE id IN ({','.join('?' * len(tags))})", list(tags)) if tags else []
    out = []
    for r in rows(conn, "SELECT r.*, c.locator, c.citation AS clause_citation FROM requirements r "
                        "JOIN spec_clauses c ON c.id = r.clause_id WHERE r.project_id = ? AND r.status = 'active'",
                  (project_id,)):
        if attrs and r["attribute"] not in attrs:
            continue
        why = []
        for el in tag_rows:
            if el["type"] in r["applies_types"] or el["tag"] in r["applies_tags"]:
                why.append(f"{el['tag']} is a {el['type'].replace('_', ' ')}")
        if not why:
            why = [f"applies to {t.replace('_', ' ')}" for t in sorted(types & set(r["applies_types"]))]
        if not why and (tags or types):
            continue
        if not why:
            why = [f"rule on {r['attribute']}"]
        cite = r["clause_citation"] if isinstance(r["clause_citation"], dict) else loads(r["clause_citation"])
        out.append({"suggested_by_model": bool(lab.suggested), "requirement_id": r["id"], "clause_id": r["clause_id"],
                    "clause": f"Spec {r['locator']}",
                    "rule": _requirement_rule(r), "attribute": r["attribute"], "op": r["op"],
                    "value": loads(r["value"]) if isinstance(r["value"], str) else r["value"], "unit": r["unit"],
                    "scope": r["scope"], "quote": r["quote"], "applies_because": why, "citation": cite})
    return out


def sql_records(conn: sqlite3.Connection, project_id: str, lab: Labels) -> dict[str, list[dict[str, Any]]]:
    """Exact rows for the codes in the query. Cited by business key, never searched as text."""
    out: dict[str, list[dict[str, Any]]] = {"elements": [], "order_lines": [], "deliveries": [], "schedule_tasks": [],
                                             "rules": rules_for_labels(conn, project_id, lab)}
    tags = sorted(lab.get("tag"))
    for eid in tags:
        el = one(conn, "SELECT * FROM elements WHERE id = ?", (eid,))
        if el:
            out["elements"].append({"id": el["id"], "tag": el["tag"], "type": el["type"], "model_no": el["model_no"],
                                    "design": el["design"], "drawing_ref": el["drawing_ref"], "said": lab.said("tag", eid),
                                    "citation": el["citation"]})
    ol_ids = set(lab.get("order_line"))
    for el in out["elements"]:
        from ..normalize import norm_code
        for ol in rows(conn, "SELECT id, tag FROM order_lines WHERE project_id = ? AND tag IS NOT NULL", (project_id,)):
            if norm_code(ol["tag"]) == norm_code(el["tag"]):
                ol_ids.add(ol["id"])
    for oid in sorted(ol_ids):
        ol = one(conn, "SELECT * FROM order_lines WHERE id = ?", (oid,))
        if ol:
            out["order_lines"].append({k: ol[k] for k in ("id", "po_number", "line_no", "tag", "vendor", "model_no",
                                                          "description", "qty", "unit", "promised_date", "attributes",
                                                          "citation")})
    for note in sorted(lab.get("delivery")):
        for d in rows(conn, "SELECT * FROM delivery_lines WHERE project_id = ? ORDER BY note_no, line_no", (project_id,)):
            from ..normalize import norm_code
            if norm_code(d["note_no"]) == note:
                out["deliveries"].append({k: d[k] for k in ("id", "note_no", "po_number", "line_no", "model_no", "description",
                                                             "qty_received", "unit", "received_at", "citation")})
    task_ids = set(lab.get("task"))
    for t in rows(conn, "SELECT * FROM schedule_tasks WHERE project_id = ?", (project_id,)):
        if any(el["tag"] in t["tags"] for el in out["elements"]):
            task_ids.add(t["id"])
    for tid in sorted(task_ids):
        t = one(conn, "SELECT * FROM schedule_tasks WHERE id = ?", (tid,))
        if t:
            out["schedule_tasks"].append({k: t[k] for k in ("id", "code", "name", "tags", "start", "finish", "citation")})
    return out


# ------------------------------------------------------------------ channels

def _label_channel(conn: sqlite3.Connection, project_id: str, lab: Labels, kinds: tuple[str, ...],
                   rule_clauses: dict[str, str]) -> dict[str, tuple[float, list[str], dict[str, set[str]]]]:
    """chunk id -> (score, reasons, the chunk's tag/type labels)."""
    marks = ",".join("?" * len(kinds))
    wanted: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for qkind, vals in lab.found.items():
        for ckind, w in LABEL_WEIGHTS.get(qkind, {}).items():
            for v in vals:
                wanted.setdefault((ckind, v), []).append((qkind, w * (SUGGESTED_FACTOR if (qkind, v) in lab.suggested else 1.0)))
    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}
    if wanted:
        pairs = list(wanted)
        cond = " OR ".join("(l.kind = ? AND l.value = ?)" for _ in pairs)
        params: list[Any] = [project_id, *kinds]
        for k, v in pairs:
            params += [k, v]
        for r in rows(conn, f"SELECT l.chunk_id, l.kind, l.value FROM chunk_labels l JOIN chunks c ON c.id = l.chunk_id "
                            f"WHERE l.project_id = ? AND c.kind IN ({marks}) AND ({cond})", params):
            for qkind, w in wanted[(r["kind"], r["value"])]:
                scores[r["chunk_id"]] = scores.get(r["chunk_id"], 0.0) + w
                why = _reason(qkind, r["kind"], r["value"], lab.said(qkind, r["value"]))
                reasons.setdefault(r["chunk_id"], []).append(("suggested: " if (qkind, r["value"]) in lab.suggested else "") + why)
    for c in rows(conn, "SELECT id, ref_id FROM chunks WHERE project_id = ? AND kind = 'spec'", (project_id,)):
        if c["ref_id"] in rule_clauses:
            scores[c["id"]] = scores.get(c["id"], 0.0) + RULE_BONUS
            reasons.setdefault(c["id"], []).append(f"holds the rule {rule_clauses[c['ref_id']]}")
    # tag/type labels of every scored chunk, for the conflict rule
    ident: dict[str, dict[str, set[str]]] = {}
    if scores:
        ids = list(scores)
        for r in rows(conn, f"SELECT chunk_id, kind, value FROM chunk_labels WHERE chunk_id IN ({','.join('?' * len(ids))}) "
                            f"AND kind IN ('tag', 'type')", ids):
            ident.setdefault(r["chunk_id"], {}).setdefault(r["kind"], set()).add(r["value"])
    return {cid: (s, reasons.get(cid, []), ident.get(cid, {})) for cid, s in scores.items()}


_WHAT = {"spec": "exact clause number", "article": "same article", "clause": "same clause number",
         "section": "same spec section", "tag": "names", "model": "names model", "po": "names", "order_line": "names",
         "delivery": "names", "task": "names", "attribute": "attribute", "type": "element type", "value": "value",
         "zone": "room"}


def _show(kind: str, value: str) -> str:
    if kind in {"spec", "tag", "task", "order_line", "zone"}:
        return value.split(":", 1)[-1]
    if kind == "value":
        unit, num = value.split(":", 1)
        return f"{num} {unit}"
    return value


def _reason(qkind: str, ckind: str, value: str, said: str) -> str:
    what = "mentions" if ckind == "xref" else _WHAT.get(qkind, qkind)
    shown = _show(qkind, value)
    note = f" ('{said}')" if said and said not in (value, shown) else ""
    return f"{what} {shown}{note}"


def query_words(query: str) -> list[str]:
    """Content words of a query: stopwords and spec/clause numbers removed (those are matched as labels)."""
    q = CLAUSE_PARTIAL.sub(" ", CLAUSE_FULL.sub(" ", words_to_numbers(query)))
    return list(dict.fromkeys(w for w in re.findall(r"[A-Za-z0-9]+", q) if len(w) > 1 and w.lower() not in STOPWORDS))


def _stem(w: str) -> str:
    """Light stem so word forms meet: cables/cable -> cabl, energised/energise -> energis, batteries -> battery.
    One suffix is removed, and only if at least four letters remain."""
    w = w.lower()
    if len(w) > 5 and w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ing", "ed", "es", "s", "e"):
        if w.endswith(suf) and len(w) - len(suf) >= 4 and not w.endswith("ss"):
            return w[: -len(suf)]
    return w


def coverage(words: list[str], text: str) -> int:
    """How many distinct query words occur in the text (plural-insensitive)."""
    have = {_stem(t) for t in re.findall(r"[A-Za-z0-9]+", text)}
    return sum(1 for w in {_stem(x) for x in words} if w in have)


# Words that frame a spec question without naming what it is about ('minimum clearance', 'is 35 kA ok', 'clause 3.4.D').
QUESTION_FRAME = {"minimum", "maximum", "min", "max", "least", "most", "allowed", "permitted", "use", "used", "using",
                  "value", "ok", "okay", "enough", "right", "correct", "mean", "means", "like", "kind", "type", "sort",
                  "should", "would", "could", "may", "might", "make", "allow", "permit", "acceptable", "accepted", "go",
                  "put", "needed", "requirements", "rule", "rules", "apply", "applies", "standard", "our", "their", "its",
                  "if", "not", "no", "yes", "than", "less", "more", "over", "under", "all", "some", "one", "two", "only",
                  "section", "clause", "article", "paragraph", "part", "page", "document", "doc"}


def _said(word: str, tokens: set[str]) -> bool:
    """A question word is in a text if a token shares its stem or starts with it ('pad' / 'pads', 'test' / 'tested')."""
    w = _stem(word)
    return w in tokens or (len(w) >= 3 and any(t.startswith(w) for t in tokens))


def unanswered_words(question: str, lab: Labels, texts: list[str]) -> list[str]:
    """The question's topic words that the returned clauses don't speak to (panel review B3).

    Search finds the nearest clauses, and a label hit ('UPS', 'chiller') ranks them high, but that's how a clause
    was found, not whether it answers. So: drop stopwords, framing words and every word a label already accounts for
    (tags, types, attributes, units). What's left is what the question is really about ('warranty', 'refrigerant',
    'spare breakers'). The best single clause must contain more than half of those words, or the only one; if not,
    they're returned. Words can't tell 'warranty' (absent) from 'maker' (the spec says 'manufacturer'), so callers
    treat a gap as "not sure, read it" and never as a confident answer; only reading the clauses can say "not in
    the spec". Code only, no model: it works the same with or without a key."""
    explained = {_stem(w) for vals in lab.found.values() for said in vals.values()
                 for w in re.findall(r"[A-Za-z0-9]+", words_to_numbers(said))}
    topic = [w for w in query_words(question)
             if w.lower() not in QUESTION_FRAME and _stem(w) not in explained and not w.isdigit()]
    if not topic:
        return []
    token_sets = [{_stem(t) for t in re.findall(r"[A-Za-z0-9]+", text)} for text in texts]
    best = max((sum(_said(w, ts) for w in topic) for ts in token_sets), default=0)
    if best * 2 > len(topic) or (len(topic) == 1 and best == 1):
        return []
    every = set().union(*token_sets) if token_sets else set()
    return [w for w in topic if not _said(w, every)] or topic


def _fts_terms(query: str, lab: Labels) -> list[str]:
    terms = query_words(query)
    for attr in lab.get("attribute"):  # bridge 'fault rating' to the words a spec uses
        spec = attributes().get(attr, {})
        for name in [spec.get("label", ""), *spec.get("synonyms", [])]:
            if name and len(name) > 3:
                terms.append(name)
    return terms


def _bm25_channel(conn: sqlite3.Connection, project_id: str, query: str, lab: Labels, kinds: tuple[str, ...],
                  limit: int = 30) -> list[str]:
    terms = _fts_terms(query, lab)
    if not terms:
        return []
    fts_q = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
    marks = ",".join("?" * len(kinds))
    try:
        hits = rows(conn, f"SELECT f.chunk_id FROM chunks_fts f JOIN chunks c ON c.id = f.chunk_id WHERE chunks_fts MATCH ? "
                          f"AND f.project_id = ? AND c.kind IN ({marks}) ORDER BY bm25(chunks_fts) LIMIT ?",
                    [fts_q, project_id, *kinds, limit])
    except sqlite3.OperationalError as exc:  # a malformed MATCH expression must not break search
        log.warning("FTS query failed (%s): %s", fts_q, exc)
        return []
    return [h["chunk_id"] for h in hits]


# ------------------------------------------------------------------ search

_CLAUSE_WORD = re.compile(r"§|\b(section|sec|clause|para(graph)?|article|art)\b", re.I)


def missing_clause_refs(conn: sqlite3.Connection, project_id: str, query: str) -> list[str]:
    """Clause numbers the query asks for that the spec doesn't have: '26 99 99 §2.3.C' (no such section),
    '26 24 13 §2.3.D' (no such clause), '§7.7.Q' (no clause with that number in any section). Labels keep what can
    be matched of such a reference (the section, or '2.3.C' alone), so search finds near clauses; this says the one
    asked for isn't among them (red-team review: those near clauses came back at 0.8 as if they were it)."""
    from ..normalize import norm_code
    from .labels import _norm_clause_ref
    known: set[str] = set()  # every section, section+article, section+clause, normalised
    refs: set[str] = set()  # article / clause numbers without a section ('2.3', '2.3.C')
    for r in rows(conn, "SELECT locator, section FROM spec_clauses WHERE project_id = ?", (project_id,)):
        sec, _, ref = (r["locator"] or "").partition("§")
        known.add(norm_code(r["section"] or sec))
        parts = ref.strip().split(".")
        for i in range(2, len(parts) + 1):
            refs.add(".".join(parts[:i]).upper())
            known.add(norm_code(f"{sec} {'.'.join(parts[:i])}"))
    digits = words_to_numbers(query)
    missing: list[str] = []
    consumed: list[tuple[int, int]] = []
    for m in CLAUSE_FULL.finditer(digits):
        sec, ref = f"{m.group(1)} {m.group(2)} {m.group(3)}", m.group(4)
        sec_known = norm_code(sec) in known
        if not ref or (not sec_known and not _CLAUSE_WORD.search(m.group(0))):
            continue  # a bare six-digit number, or one not written as a clause reference: not ours to judge
        consumed.append(m.span())
        ref = _norm_clause_ref(ref)
        if not sec_known or norm_code(f"{sec} {ref}") not in known:
            missing.append(f"{sec} §{ref}")
    for m in CLAUSE_PARTIAL.finditer(digits):
        if any(a <= m.start() < b for a, b in consumed):
            continue
        ref = _norm_clause_ref(m.group(1))
        if ref.upper() not in refs:
            missing.append(f"§{ref}")
    return list(dict.fromkeys(missing))


def search(conn: sqlite3.Connection, llm: Any, project_id: str, query: str, cfg: SearchConfig | None = None,
           suggest: Callable[[str], Labels] | None = None) -> SearchResult:
    """`suggest` (optional) is asked for labels only when the query names nothing exactly; what it returns is
    marked as suggested, weighs half, and the caller must treat the result as unconfirmed."""
    cfg = cfg or SearchConfig()
    lat: dict[str, float] = {}
    channels: dict[str, str] = {}
    t = time.perf_counter()
    lab = extract_labels(conn, project_id, query, query=True)
    lat["labels"] = (time.perf_counter() - t) * 1000
    if suggest is not None and not lab.anchored():
        t = time.perf_counter()
        try:
            sug = suggest(query)
        except LLMUnavailable as exc:
            channels["suggest"] = f"unavailable: {exc}"
        else:
            for k, vals in sug.found.items():
                for v, said in vals.items():
                    if v not in lab.get(k):
                        lab.add(k, v, said)
                        lab.suggested.add((k, v))
            channels["suggest"] = f"used {len(sug.rows())} suggested label(s)" if sug else "nothing fits"
        lat["suggest"] = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    records = sql_records(conn, project_id, lab)
    lat["sql"] = (time.perf_counter() - t) * 1000
    # the "holds the rule" boost only when the question asks about that rule's attribute
    rule_clauses = {r["clause_id"]: r["rule"] for r in records["rules"] if r["attribute"] in lab.get("attribute")}

    t = time.perf_counter()
    lab_hits = _label_channel(conn, project_id, lab, cfg.kinds, rule_clauses) if cfg.use_labels else {}
    channels["labels"] = "on" if cfg.use_labels else "off"
    lat["label_channel"] = (time.perf_counter() - t) * 1000

    t = time.perf_counter()
    bm25 = _bm25_channel(conn, project_id, query, lab, cfg.kinds) if cfg.use_bm25 else []
    if bm25:
        # keyword credit only for chunks that cover enough of the question's words (two, or the only one),
        # and more of them ranks first: a clause that repeats one word is not a keyword match for the question
        words_ = query_words(query)
        need_ = min(2, len(words_))
        texts = {c["id"]: c["text"] for c in rows(conn, f"SELECT id, text FROM chunks WHERE id IN ({','.join('?' * len(bm25))})", bm25)}
        cov_ = {cid: coverage(words_, texts.get(cid, "")) for cid in bm25}
        bm25 = sorted((cid for cid in bm25 if need_ and cov_[cid] >= need_), key=lambda cid: (-cov_[cid], bm25.index(cid)))
    channels["bm25"] = "on" if cfg.use_bm25 else "off"
    lat["bm25"] = (time.perf_counter() - t) * 1000

    dense: list[tuple[str, float]] = []
    if cfg.use_dense:
        t = time.perf_counter()
        try:
            idx = ensure_vectors(conn, llm, project_id, cfg.kinds)
            qv = llm.embed([query], purpose="embed_query")[0]
            dense = idx.search(qv, k=30)
            channels["dense"] = f"on ({idx.model}, {len(idx)} chunks)"
        except LLMUnavailable as exc:
            channels["dense"] = f"unavailable: {exc}"
        lat["dense"] = (time.perf_counter() - t) * 1000
    else:
        channels["dense"] = "off"

    # candidates from any channel; text channels fused by reciprocal rank
    text_rrf: dict[str, float] = {}
    for name, ranked in (("bm25", bm25), ("dense", [d[0] for d in dense])):
        for r, cid in enumerate(ranked, start=1):
            text_rrf[cid] = text_rrf.get(cid, 0.0) + CHANNEL_WEIGHTS[name] / (RRF_K + r)
    fused = {cid: 0.0 for cid in [*lab_hits, *text_rrf]}
    missing = missing_clause_refs(conn, project_id, query) if "spec" in cfg.kinds else []
    not_in_spec = (f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not in the spec (no such clause)"
                   if missing else "")
    if not fused:
        return SearchResult(query, lab, [], records, channels, True,
                            not_in_spec or "no clause or transcript matches the labels, keywords or meaning of the question",
                            lat)
    dense_of = dict(dense)
    dense_on = channels.get("dense", "").startswith("on")
    bm25_rank = {cid: r for r, cid in enumerate(bm25, start=1)}
    q_tags, q_types, q_specs = lab.get("tag"), lab.get("type"), lab.get("spec")
    max_rrf = sum(CHANNEL_WEIGHTS.values()) / (RRF_K + 1)
    meta = {c["id"]: c for c in rows(conn, f"SELECT id, kind, ref_id, locator, text FROM chunks WHERE id IN "
                                           f"({','.join('?' * len(fused))})", list(fused))}
    words = query_words(query)
    need = min(2, len(words))  # a keyword match counts only if it covers two query words (or the only one)
    hits: list[Hit] = []
    dropped = 0
    for cid in fused:
        c = meta.get(cid)
        if c is None:
            continue
        ls, reasons, ident = lab_hits.get(cid, (0.0, [], {}))
        d = dense_of.get(cid)
        cov = coverage(words, c["text"]) if cid in bm25_rank else 0
        in_bm25 = need > 0 and cov >= need
        full_cover = len(words) >= 2 and cov == len(set(map(_stem, words)))  # every content word of the question is there
        if q_specs and ls == 0:  # a clause was asked for by number: unrelated keyword hits are noise
            dropped += 1
            continue
        if dense_on:
            # an equipment type alone (ls < STRONG) is weak: it doesn't lower the bar for a meaning match
            keep = (ls >= STRONG_LABEL_SCORE or full_cover or (d is not None and d >= cfg.min_dense)
                    or (in_bm25 and d is not None and d >= cfg.min_dense_with_keywords)
                    or (in_bm25 and ls > 0))
        else:  # no embeddings (offline): labels, or keywords that also match a label; keyword-only is kept but marked
            keep = ls >= STRONG_LABEL_SCORE or in_bm25
        if not keep:
            dropped += 1
            continue
        reasons = list(reasons)
        if in_bm25:
            reasons.append(f"keyword match (rank {bm25_rank[cid]})")
        if not dense_on and ls == 0:
            reasons.append("keywords only: no label match and no embeddings to confirm the meaning")
        if d is not None:
            reasons.append(f"meaning similarity {d:.2f}")
        factor = 1.0
        if c["kind"] == "spec" and q_types and ident.get("type") and not (ident["type"] & q_types):
            factor = CONFLICT_FACTOR
            reasons.append(f"pushed down: about {', '.join(sorted(ident['type']))}, not {', '.join(sorted(q_types))}")
        elif c["kind"] == "transcript" and q_tags and ident.get("tag") and not (ident["tag"] & q_tags):
            factor = CONFLICT_FACTOR
            reasons.append("pushed down: about " + ", ".join(sorted(t.split(":")[-1] for t in ident["tag"])))
        final = (ls / (ls + LABEL_HALF) + TEXT_WEIGHT * text_rrf.get(cid, 0.0) / max_rrf) * factor
        if c["kind"] == "spec" and c["ref_id"] in q_specs:
            final += 1.0  # the clause asked for by number always comes first
        hits.append(Hit(cid, c["kind"], c["ref_id"], c["locator"], c["text"], final, ls, bm25_rank.get(cid), d, reasons,
                        other_type=c["kind"] == "spec" and factor != 1.0))
    hits.sort(key=lambda h: (-h.score, h.chunk_id))
    hits = hits[:cfg.k]
    for h in hits:
        h.citation = citation_for(conn, h)
    if not hits:
        return SearchResult(query, lab, [], records, channels, True,
                            not_in_spec or f"{dropped} weak match(es) dropped: none had a label or keyword match or a "
                                           f"strong enough meaning match", lat)
    if missing:
        # a clause number that doesn't exist: never stand a near clause in for it. The near ones stay listed, labelled,
        # and the search abstains, so the caller says "not found" and a person reads them (red-team review)
        for h in hits:
            if not (h.kind == "spec" and h.ref_id in q_specs):
                h.reasons.insert(0, f"not the clause asked for: {', '.join(missing)} is not in the spec; this is a "
                                    f"nearby clause")
        return SearchResult(query, lab, hits, records, channels, True,
                            f"{not_in_spec}; the clauses listed are the closest, not the one asked for", lat)
    return SearchResult(query, lab, hits, records, channels, False, None, lat)


def citation_for(conn: sqlite3.Connection, h: Hit) -> dict[str, Any] | None:
    if h.kind == "spec":
        c = one(conn, "SELECT citation FROM spec_clauses WHERE id = ?", (h.ref_id,))
        return c["citation"] if c else None
    if h.kind == "transcript":
        span = one(conn, "SELECT * FROM spans WHERE id = ?", (h.ref_id,))
        if span is None:
            return None
        cap = one(conn, "SELECT * FROM captures WHERE id = ?", (span["capture_id"],))
        from ..pipeline import span_citation
        return span_citation(span, cap) if cap else None
    return None
