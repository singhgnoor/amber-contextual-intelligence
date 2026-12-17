"""SQLite access. One file, WAL mode, busy_timeout, short write transactions.

Rules: every connection sets the same pragmas; writes go through `tx()` so they are short and atomic;
IDs are readable prefixes (DEC-0007) allocated inside the same transaction as the row they name.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = r"""
CREATE TABLE IF NOT EXISTS counters (prefix TEXT PRIMARY KEY, n INTEGER NOT NULL);

-- reference data ---------------------------------------------------------------
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, synthetic INTEGER NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}', source_hash TEXT);
CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, sheet TEXT, revision TEXT,
    level TEXT, width_m REAL NOT NULL, height_m REAL NOT NULL);
CREATE TABLE IF NOT EXISTS zones (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, plan_id TEXT NOT NULL,
    code TEXT NOT NULL, name TEXT NOT NULL, kind TEXT, polygon TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '[]',
    marker_id TEXT, citation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS elements (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, plan_id TEXT NOT NULL,
    zone_id TEXT, tag TEXT NOT NULL, type TEXT NOT NULL, x REAL, y REAL, manufacturer TEXT, model_no TEXT,
    design TEXT NOT NULL DEFAULT '{}', drawing_ref TEXT, aliases TEXT NOT NULL DEFAULT '[]', citation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS spec_clauses (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, locator TEXT NOT NULL,
    title TEXT, text TEXT NOT NULL, citation TEXT NOT NULL, section TEXT, section_title TEXT, article TEXT,
    article_title TEXT, label TEXT, level TEXT, parent_locator TEXT, lead_in TEXT, doc TEXT, start_line INTEGER,
    end_line INTEGER, clause_sha TEXT, rule_status TEXT);
-- requirements.status: active (checked against its clause, used) | rejected (failed the check) | stale (clause changed)
CREATE TABLE IF NOT EXISTS requirements (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, clause_id TEXT NOT NULL,
    applies_tags TEXT NOT NULL DEFAULT '[]', applies_types TEXT NOT NULL DEFAULT '[]', attribute TEXT NOT NULL,
    op TEXT NOT NULL, value TEXT NOT NULL, unit TEXT, scope TEXT NOT NULL DEFAULT 'product',
    status TEXT NOT NULL DEFAULT 'active', quote TEXT, problems TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS order_lines (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, po_number TEXT NOT NULL,
    line_no INTEGER NOT NULL, tag TEXT, vendor TEXT, manufacturer TEXT, model_no TEXT, description TEXT,
    qty REAL, unit TEXT, promised_date TEXT, attributes TEXT NOT NULL DEFAULT '{}', citation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS delivery_lines (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, note_no TEXT NOT NULL,
    po_number TEXT, line_no INTEGER, model_no TEXT, description TEXT, qty_received REAL, unit TEXT,
    received_at TEXT, capture_id TEXT, citation TEXT NOT NULL, zone_id TEXT, located_by TEXT);
CREATE TABLE IF NOT EXISTS schedule_tasks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, code TEXT NOT NULL,
    name TEXT, zone_id TEXT, tags TEXT NOT NULL DEFAULT '[]', start TEXT, finish TEXT, citation TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS codes (project_id TEXT NOT NULL, code_norm TEXT NOT NULL, kind TEXT NOT NULL,
    ref_id TEXT NOT NULL, raw TEXT NOT NULL, PRIMARY KEY (project_id, code_norm, kind, ref_id));
CREATE INDEX IF NOT EXISTS codes_lookup ON codes(project_id, code_norm);
-- chunks: searchable prose only (spec clauses, transcripts). Tables (orders, deliveries, schedule, equipment)
-- never go here; they are looked up with SQL. `embedding` is float32 bytes of `embedding_model` over the exact
-- text whose hash is `text_hash`.
CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
    ref_id TEXT NOT NULL, locator TEXT, text TEXT NOT NULL, embedding BLOB, embedding_model TEXT, text_hash TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, chunk_id UNINDEXED, project_id UNINDEXED,
    tokenize='porter unicode61');
-- labels found in each chunk by the same extractor that reads queries (rag/labels.py)
CREATE TABLE IF NOT EXISTS chunk_labels (chunk_id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL,
    value TEXT NOT NULL, PRIMARY KEY (chunk_id, kind, value));
CREATE INDEX IF NOT EXISTS chunk_labels_lookup ON chunk_labels(project_id, kind, value);

-- evidence ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS captures (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, client_capture_id TEXT NOT NULL,
    kind TEXT NOT NULL, title TEXT, media_path TEXT, media_sha256 TEXT, mime TEXT, text TEXT, device_id TEXT,
    captured_at TEXT NOT NULL, received_at TEXT NOT NULL, uploaded_via TEXT NOT NULL,
    captured_zone_id TEXT, captured_x REAL, captured_y REAL, captured_marker TEXT, captured_loc_source TEXT,
    status TEXT NOT NULL DEFAULT 'received', run_id TEXT, error TEXT, meta TEXT NOT NULL DEFAULT '{}',
    UNIQUE (project_id, client_capture_id));
CREATE TABLE IF NOT EXISTS spans (id TEXT PRIMARY KEY, capture_id TEXT NOT NULL, kind TEXT NOT NULL,
    seq INTEGER NOT NULL, text TEXT NOT NULL, t_start_ms INTEGER, t_end_ms INTEGER, speaker_role TEXT,
    source TEXT);
CREATE INDEX IF NOT EXISTS spans_capture ON spans(capture_id, seq);

-- derived ------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS decisions (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, capture_id TEXT NOT NULL,
    element_id TEXT, element_ref TEXT, change_kind TEXT NOT NULL, attribute TEXT, from_value TEXT, to_value TEXT,
    unit TEXT, target_zone_id TEXT, reason TEXT, decided_by_role TEXT, observed_at TEXT NOT NULL,
    status TEXT NOT NULL, verdict TEXT, supersedes_id TEXT, summary TEXT,
    subject_zone_id TEXT, subject_x REAL, subject_y REAL, subject_loc_source TEXT,
    confidence REAL NOT NULL, confidence_breakdown TEXT NOT NULL, needs_human INTEGER NOT NULL,
    needs_human_reason TEXT, citations TEXT NOT NULL, run_id TEXT, created_at TEXT NOT NULL,
    dedupe_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, capture_id TEXT NOT NULL,
    kind TEXT NOT NULL, element_id TEXT, claims TEXT NOT NULL, summary TEXT,
    subject_zone_id TEXT, subject_x REAL, subject_y REAL, subject_loc_source TEXT,
    confidence REAL NOT NULL, confidence_breakdown TEXT NOT NULL, needs_human INTEGER NOT NULL,
    needs_human_reason TEXT, citations TEXT NOT NULL, run_id TEXT, created_at TEXT NOT NULL,
    dedupe_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS flags (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, code TEXT NOT NULL,
    severity TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', subject_type TEXT, subject_id TEXT,
    element_id TEXT, message TEXT NOT NULL, suggested_action TEXT,
    subject_zone_id TEXT, subject_x REAL, subject_y REAL,
    confidence REAL NOT NULL, needs_human INTEGER NOT NULL, needs_human_reason TEXT,
    citations TEXT NOT NULL, run_id TEXT, created_at TEXT NOT NULL, dedupe_key TEXT UNIQUE,
    reopen_count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, idem_key TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL, title TEXT NOT NULL, decision_id TEXT, flag_id TEXT, element_id TEXT,
    payload TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'draft', decided_by_role TEXT,
    decided_at TEXT, note TEXT, citations TEXT NOT NULL DEFAULT '[]', run_id TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS links (project_id TEXT NOT NULL, from_type TEXT NOT NULL, from_id TEXT NOT NULL,
    to_type TEXT NOT NULL, to_id TEXT NOT NULL, relation TEXT NOT NULL, method TEXT, score REAL,
    PRIMARY KEY (from_type, from_id, to_type, to_id, relation));
CREATE INDEX IF NOT EXISTS links_to ON links(to_type, to_id);

-- Test Data Centre: drawing revisions a person approved or rejected (centre.py). A role, never a name.
CREATE TABLE IF NOT EXISTS centre_approvals (revision_id TEXT PRIMARY KEY, decision TEXT NOT NULL, role TEXT NOT NULL,
    note TEXT, decided_at TEXT NOT NULL);

-- site store: free stock on site that isn't tied to an order line (reference data, stock.csv)
CREATE TABLE IF NOT EXISTS stock_items (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, model_no TEXT,
    description TEXT NOT NULL, item_type TEXT, qty REAL NOT NULL, unit TEXT, zone_id TEXT,
    attributes TEXT NOT NULL DEFAULT '{}', note TEXT, citation TEXT NOT NULL);

-- outbox: what contextual intelligence raises to a role, for Amber (its mail agent, bid leveler, Client Connect)
-- to deliver. One source per raise (a flag or an action); its lifecycle follows the source.
-- status: held (waiting for a person to approve the source action) | queued (Amber may pick it up)
--         | picked_up (Amber acknowledged it) | closed
-- dispatch: on_create (heads-up or a request for a decision: out at once) | on_approve (commits: only after approval)
CREATE TABLE IF NOT EXISTS raises (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
    source_type TEXT NOT NULL, source_id TEXT NOT NULL, source_code TEXT, decision_id TEXT, element_id TEXT,
    to_role TEXT NOT NULL, to_address TEXT, cc_roles TEXT NOT NULL DEFAULT '[]', cc_addresses TEXT NOT NULL DEFAULT '[]',
    channel_hint TEXT NOT NULL DEFAULT 'mail', urgency TEXT NOT NULL, dispatch TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL, raised_by TEXT NOT NULL DEFAULT 'SYSTEM', picked_up_by TEXT, picked_up_at TEXT,
    external_ref TEXT, closed_reason TEXT, closed_at TEXT, close_note TEXT,
    webhook_state TEXT NOT NULL DEFAULT 'off', webhook_attempts INTEGER NOT NULL DEFAULT 0,
    subject_zone_id TEXT, confidence REAL NOT NULL, confidence_breakdown TEXT NOT NULL DEFAULT '{}',
    needs_human INTEGER NOT NULL, needs_human_reason TEXT, citations TEXT NOT NULL, run_id TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS raises_status ON raises(project_id, status);
CREATE INDEX IF NOT EXISTS raises_source ON raises(source_type, source_id);
CREATE TABLE IF NOT EXISTS raise_events (id INTEGER PRIMARY KEY AUTOINCREMENT, raise_id TEXT NOT NULL, at TEXT NOT NULL,
    event TEXT NOT NULL, actor TEXT NOT NULL, note TEXT);
CREATE INDEX IF NOT EXISTS raise_events_raise ON raise_events(raise_id, id);

-- notices: what the site tells the workers' phones (Eyes of Amber): a decision made, a stop in a room, a retake, a
-- message from the dashboard. Addressed to a random device ID, to rooms (notice_zones) or to every phone; never to a
-- name. The room a phone is in comes with each poll and is not stored. notice_reads: a phone tapped "Got it".
-- kind: decision | stop | retake | message    urgency: critical | normal
CREATE TABLE IF NOT EXISTS notices (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
    project_id TEXT NOT NULL, kind TEXT NOT NULL, urgency TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
    source_type TEXT, source_id TEXT, device_id TEXT, all_phones INTEGER NOT NULL DEFAULT 0,
    sent_by TEXT NOT NULL DEFAULT 'SYSTEM', created_at TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS notices_device ON notices(project_id, device_id, seq);
CREATE TABLE IF NOT EXISTS notice_zones (notice_id TEXT NOT NULL, zone_id TEXT NOT NULL, PRIMARY KEY (notice_id, zone_id));
CREATE INDEX IF NOT EXISTS notice_zones_zone ON notice_zones(zone_id, notice_id);
CREATE TABLE IF NOT EXISTS notice_reads (notice_id TEXT NOT NULL, device_id TEXT NOT NULL, read_at TEXT NOT NULL,
    PRIMARY KEY (notice_id, device_id));

-- what is behind the walls: a close-up record of a room's walls before boarding, and each service it found.
-- origin: reference (wall_records.csv / hidden_services.csv, replaced on re-seed) | site (recorded over MCP/REST, kept)
-- hidden_services.path: [[x, y, z], ...] in plan metres; z is height above the finished floor
CREATE TABLE IF NOT EXISTS wall_records (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, zone_id TEXT, closed_on TEXT,
    recorded_by_role TEXT, method TEXT, capture_id TEXT, note TEXT, origin TEXT NOT NULL, citation TEXT NOT NULL,
    created_at TEXT NOT NULL, dedupe_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS hidden_services (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, record_id TEXT, kind TEXT NOT NULL,
    label TEXT NOT NULL, path TEXT NOT NULL, diameter_mm REAL, material TEXT, carries TEXT, criticality TEXT NOT NULL,
    note TEXT, origin TEXT NOT NULL, citation TEXT NOT NULL, created_at TEXT NOT NULL, dedupe_key TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS hidden_services_project ON hidden_services(project_id);

-- install checks: a worker finishes a job, picks the room and sends 1-3 photos (or a short pan). Each photo is a normal
-- photo capture (capture_ids); what was seen installed is worked out from those captures on every read (installs.py),
-- never stored, so a resolved flag or a later check changes the answer at once.
CREATE TABLE IF NOT EXISTS install_checks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, client_check_id TEXT NOT NULL,
    zone_id TEXT NOT NULL, element_id TEXT, x REAL, y REAL, reported_by_role TEXT, device_id TEXT, captured_at TEXT NOT NULL,
    note TEXT, capture_ids TEXT NOT NULL DEFAULT '[]', uploaded_via TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (project_id, client_check_id));

-- unit moves: someone on site says a delivered unit was taken from one room to another (the laydown to its room).
-- Recorded by role, never by name. from_zone_id / from_note: where the unit was last recorded when the move came in,
-- and that record ("2027-01-29: delivery DN-7741, …"), so the move is said with its context. where_is reads these with
-- deliveries, nameplate photos and install checks: the newest record says where it last was.
CREATE TABLE IF NOT EXISTS unit_moves (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, element_id TEXT NOT NULL,
    from_zone_id TEXT, from_note TEXT, to_zone_id TEXT NOT NULL, moved_at TEXT NOT NULL, moved_by_role TEXT NOT NULL,
    capture_id TEXT, note TEXT, client_move_id TEXT, uploaded_via TEXT NOT NULL, citation TEXT NOT NULL,
    created_at TEXT NOT NULL, UNIQUE (project_id, client_move_id));
CREATE INDEX IF NOT EXISTS unit_moves_element ON unit_moves(project_id, element_id);

-- requests for information: Amber answers from the records when it can (with sources); otherwise the RFI goes to a
-- person through an RFI_OPEN flag and the outbox. status: answered | open. answered_by: AMBER or a role label.
CREATE TABLE IF NOT EXISTS rfis (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, client_rfi_id TEXT NOT NULL,
    question TEXT NOT NULL, element_id TEXT, zone_id TEXT, subject_x REAL, subject_y REAL, raised_by_role TEXT NOT NULL,
    needed_by TEXT, status TEXT NOT NULL, answered_by TEXT, amber_answer TEXT, amber_answer_by TEXT, amber_status TEXT,
    amber_reason TEXT, amber_confidence REAL NOT NULL DEFAULT 0, amber_sources TEXT NOT NULL DEFAULT '[]',
    answer TEXT, answered_by_role TEXT, answered_at TEXT, answer_note TEXT, flag_id TEXT, run_id TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (project_id, client_rfi_id));
CREATE INDEX IF NOT EXISTS rfis_status ON rfis(project_id, status);

-- site watch: what each fixed camera currently sees (scene memory). One row per thing per camera, keyed by a stable
-- item_key (object category + placement, an activity, a condition or a printed tag). first_seen starts an episode;
-- status 'not_seen' means the latest readable keyframe didn't show it (not that it is gone). Evidence only: these rows
-- never change a design, stock or delivery record.
CREATE TABLE IF NOT EXISTS scene_items (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, camera_id TEXT NOT NULL,
    zone_id TEXT, item_key TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}',
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, first_capture_id TEXT NOT NULL, last_capture_id TEXT NOT NULL,
    sightings INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'present', updated_at TEXT NOT NULL,
    UNIQUE (project_id, camera_id, item_key));
CREATE INDEX IF NOT EXISTS scene_items_camera ON scene_items(project_id, camera_id, status);

-- run log --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, project_id TEXT, capture_id TEXT, trigger TEXT NOT NULL,
    status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS run_steps (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, node TEXT NOT NULL,
    status TEXT NOT NULL, started_at TEXT NOT NULL, latency_ms INTEGER, output TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS model_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, node TEXT,
    provider TEXT NOT NULL, model TEXT NOT NULL, purpose TEXT NOT NULL, input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0, audio_seconds REAL DEFAULT 0, cost_usd REAL DEFAULT 0,
    latency_ms INTEGER DEFAULT 0, cached INTEGER DEFAULT 0, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS model_calls_run ON model_calls(run_id);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def project_today(conn: sqlite3.Connection, project_id: str) -> str | None:
    """The project's clock date (`demo_today` in project.yaml), or None to use the real date. A sample project's
    story runs on its own calendar; without this, something captured live sorts before its scripted history."""
    row = conn.execute("SELECT meta FROM projects WHERE id = ?", (project_id,)).fetchone()
    day = loads(row[0]).get("demo_today") if row and row[0] else None
    return str(day) if day else None


def project_now(conn: sqlite3.Connection, project_id: str) -> str:
    """Now on the project's clock: its date with the real time of day (so captures keep their order), or real now."""
    day = project_today(conn, project_id)
    return f"{day}T{datetime.now(UTC).strftime('%H:%M:%S')}+00:00" if day else now_iso()


def connect(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# Columns added after the first release; ALTER TABLE brings older databases up to date.
MIGRATIONS: dict[str, list[tuple[str, str]]] = {
    "spec_clauses": [("section", "TEXT"), ("section_title", "TEXT"), ("article", "TEXT"), ("article_title", "TEXT"),
                     ("label", "TEXT"), ("level", "TEXT"), ("parent_locator", "TEXT"), ("lead_in", "TEXT"),
                     ("doc", "TEXT"), ("start_line", "INTEGER"), ("end_line", "INTEGER"), ("clause_sha", "TEXT"),
                     ("rule_status", "TEXT")],
    "requirements": [("status", "TEXT NOT NULL DEFAULT 'active'"), ("quote", "TEXT"),
                     ("problems", "TEXT NOT NULL DEFAULT '[]'")],
    "chunks": [("embedding_model", "TEXT"), ("text_hash", "TEXT")],
    # where a delivery was received, and how we know: photo_location | delivery_note | recorded | order (intended only)
    "delivery_lines": [("zone_id", "TEXT"), ("located_by", "TEXT")],
    # how many times a resolved flag came back: each time is a new episode, raised again (raises.create)
    "flags": [("reopen_count", "INTEGER NOT NULL DEFAULT 0")],
    "unit_moves": [("from_note", "TEXT")],  # added after the table first shipped (83d9ded)
}


def migrate(conn: sqlite3.Connection) -> None:
    fts = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'chunks_fts'").fetchone()
    if fts and "porter" not in fts[0]:  # older databases: rebuild the full-text index with stemming
        conn.executescript("DROP TABLE chunks_fts; CREATE VIRTUAL TABLE chunks_fts USING fts5(text, chunk_id UNINDEXED, "
                           "project_id UNINDEXED, tokenize='porter unicode61');")
        conn.execute("INSERT INTO chunks_fts(text, chunk_id, project_id) SELECT text, id, project_id FROM chunks")
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def init_schema(conn: sqlite3.Connection) -> None:
    # tables first (new databases get every column), then the indexes/columns older databases lack
    conn.executescript(SCHEMA)
    migrate(conn)


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """A short write transaction. BEGIN IMMEDIATE takes the write lock up front, so two writers
    queue on busy_timeout instead of failing halfway with 'database is locked'."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def next_id(conn: sqlite3.Connection, prefix: str) -> str:
    """Readable IDs (DEC-0007). Call inside tx() so the number and the row commit together."""
    conn.execute("INSERT INTO counters(prefix, n) VALUES (?, 1) ON CONFLICT(prefix) DO UPDATE SET n = n + 1", (prefix,))
    n = conn.execute("SELECT n FROM counters WHERE prefix = ?", (prefix,)).fetchone()[0]
    return f"{prefix}-{n:04d}"


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def loads(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    return json.loads(value)


JSON_COLUMNS = {"meta", "polygon", "aliases", "design", "applies_tags", "applies_types", "value", "attributes",
                "tags", "meta", "claims", "confidence_breakdown", "citations", "citation", "payload", "output", "problems",
                "lead_in", "cc_roles", "cc_addresses", "path", "capture_ids", "amber_sources", "detail"}


def row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Row → dict with JSON columns decoded and 0/1 flags turned into booleans."""
    if row is None:
        return None
    out: dict[str, Any] = {}
    for key in row.keys():
        val = row[key]
        if key in JSON_COLUMNS and isinstance(val, str):
            try:
                val = json.loads(val)
            except json.JSONDecodeError:
                pass
        if key in {"needs_human", "synthetic", "cached"} and val is not None:
            val = bool(val)
        if key == "embedding":
            continue
        out[key] = val
    return out


def rows(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    return [row_dict(r) for r in conn.execute(sql, params).fetchall()]


def one(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    return row_dict(conn.execute(sql, params).fetchone())
