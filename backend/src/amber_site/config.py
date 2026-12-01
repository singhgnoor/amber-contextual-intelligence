"""Settings from environment variables. Nothing here needs editing for the demo."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from backend/.env without overriding variables already set."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv(BACKEND_DIR / ".env")


def _path(env: str, default: Path) -> Path:
    return Path(os.environ.get(env, default)).expanduser().resolve()


@dataclass(frozen=True)
class Settings:
    var_dir: Path = field(default_factory=lambda: _path("AMBER_VAR_DIR", BACKEND_DIR / "var"))
    projects_dir: Path = field(default_factory=lambda: _path("AMBER_PROJECTS_DIR", BACKEND_DIR / "projects"))
    db_path: Path | None = field(default_factory=lambda: _path("DB_PATH", BACKEND_DIR / "var" / "app.db") if os.environ.get("DB_PATH") else None)
    # LLM provider: "openai" (live), "replay" (recorded responses only, no key needed), "off" (no model calls).
    llm_mode: str = field(default_factory=lambda: os.environ.get("AMBER_LLM_MODE", "openai" if os.environ.get("OPENAI_API_KEY") else "replay"))
    # Models (OpenAI). GPT-6.1 Terra where accuracy matters (extraction, photo readings, rules, grounded answers);
    # GPT-6 Luna for the cheap closed-list job (suggesting labels when a question names nothing exactly).
    model_extract: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_EXTRACT", "gpt-6.1-terra"))
    model_vision: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_VISION", "gpt-6.1-terra"))
    model_answer: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_ANSWER", "gpt-6.1-terra"))
    model_rules: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_RULES", "gpt-6.1-terra"))
    model_labels: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_LABELS", "gpt-6-luna"))
    model_transcribe: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_TRANSCRIBE", "whisper-1"))
    model_embed: str = field(default_factory=lambda: os.environ.get("AMBER_MODEL_EMBED", "text-embedding-3-large"))
    # Grounding check on model-written answers: "lettucedetect" (default) or "off" (literal checks only, never "verified")
    grounding: str = field(default_factory=lambda: os.environ.get("AMBER_GROUNDING", "lettucedetect"))
    lettuce_model: str = field(default_factory=lambda: os.environ.get("AMBER_LETTUCE_MODEL", "KRLabsOrg/lettucedect-base-modernbert-en-v1"))
    default_project: str = field(default_factory=lambda: os.environ.get("AMBER_PROJECT", "alpha-l3"))
    # search: a hit found only by meaning must be at least this similar (cosine); with a keyword match, the lower bar.
    # Calibrate with `uv run python eval/run_eval.py --suite rag --calibrate` once embeddings are on.
    rag_min_dense: float = field(default_factory=lambda: float(os.environ.get("AMBER_RAG_MIN_DENSE", "0.40")))
    rag_min_dense_with_keywords: float = field(default_factory=lambda: float(os.environ.get("AMBER_RAG_MIN_DENSE_KW", "0.25")))
    # The address phones use to reach this server (e.g. the cloudflared https URL). The dashboard turns it into a
    # QR code for the Eyes of Amber app; when unset it uses the address the dashboard was opened at.
    public_url: str = field(default_factory=lambda: os.environ.get("AMBER_PUBLIC_URL", "").strip().rstrip("/"))
    # Built Eyes of Amber APK, offered to workers at /app.apk (see mobile/README.md)
    apk_path: Path = field(default_factory=lambda: _path("AMBER_APK_PATH", BACKEND_DIR.parent / "mobile" / "dist" / "eyes-of-amber.apk"))
    # Optional push of queued raises to Amber (polling list_raises over MCP is the default). The secret signs each
    # POST body with HMAC-SHA256 (header X-Amber-Signature: sha256=<hex>).
    raise_webhook_url: str = field(default_factory=lambda: os.environ.get("AMBER_RAISE_WEBHOOK_URL", "").strip())
    raise_webhook_secret: str = field(default_factory=lambda: os.environ.get("AMBER_RAISE_WEBHOOK_SECRET", "").strip())
    camera_token: str = field(default_factory=lambda: os.environ.get("AMBER_CAMERA_TOKEN", "").strip())
    camera_obstruction_zones: frozenset[str] = field(default_factory=lambda: frozenset(
        zone.strip() for zone in os.environ.get("AMBER_CAMERA_OBSTRUCTION_ZONES", "").split(",") if zone.strip()
    ))
    confirm_threshold: float = 0.85
    review_threshold: float = 0.60

    @property
    def app_db(self) -> Path:
        return self.db_path or self.var_dir / "app.db"

    @property
    def checkpoint_db(self) -> Path:
        return self.var_dir / "checkpoints.db"

    @property
    def media_dir(self) -> Path:
        return self.var_dir / "media"

    @property
    def replay_dir(self) -> Path:
        return _path("AMBER_REPLAY_DIR", BACKEND_DIR / "replay")


def get_settings() -> Settings:
    return Settings()
