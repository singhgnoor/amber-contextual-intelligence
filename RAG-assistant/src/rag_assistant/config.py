"""Load and validate config.yaml (pydantic)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


class PathsCfg(BaseModel):
    docs_dir: str = "data/docs"
    index_dir: str = "data/index"


class IngestCfg(BaseModel):
    extensions: list[str] = Field(default_factory=lambda: [".pdf", ".txt", ".md"])
    max_file_mb: float = 50

    @field_validator("extensions")
    @classmethod
    def _lower(cls, v: list[str]) -> list[str]:
        return [e.lower() if e.startswith(".") else "." + e.lower() for e in v]


class SplitterCfg(BaseModel):
    mode: Literal["auto", "recursive", "markdown_aware", "code_aware"] = "auto"
    chunk_size: int = Field(800, gt=0)
    chunk_overlap: int = Field(120, ge=0)

    @model_validator(mode="after")
    def _overlap_lt_size(self) -> "SplitterCfg":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("splitter.chunk_overlap must be smaller than chunk_size")
        return self


def _loopback(what: str):
    """Field validator: every model endpoint must be on the loopback interface (FR-6)."""
    def check(v: str) -> str:
        from .privacy import require_loopback

        require_loopback(v, what)
        return v
    return check


class EmbeddingsCfg(BaseModel):
    provider: Literal["ollama", "fake"] = "ollama"
    model: str = "nomic-embed-text"
    base_url: str = "http://127.0.0.1:11434"
    task_prefixes: bool = False  # nomic "search_document: " / "search_query: " prefixes

    _v_url = field_validator("base_url")(_loopback("embeddings"))


class LLMProfile(BaseModel):
    model: str
    num_ctx: int = Field(4096, gt=0, le=4096)


class LLMCfg(BaseModel):
    profile: str = "default"
    profiles: dict[str, LLMProfile]
    temperature: float = 0.0
    seed: int = 42
    num_predict: int = 384
    keep_alive: str = "30m"
    base_url: str = "http://127.0.0.1:11434"

    _v_url = field_validator("base_url")(_loopback("llm"))

    @model_validator(mode="after")
    def _profile_exists(self) -> "LLMCfg":
        if self.profile not in self.profiles:
            raise ValueError(f"llm.profile '{self.profile}' not in llm.profiles")
        return self

    @property
    def active(self) -> LLMProfile:
        return self.profiles[self.profile]


class RetrievalCfg(BaseModel):
    top_k: int = Field(4, gt=0)
    min_relevance: float = 0.35


class ThresholdsCfg(BaseModel):
    flag: float = 0.30
    reject: float = 0.60


class GroundingCfg(BaseModel):
    enabled: bool = True
    lettuce_model: str = "KRLabsOrg/lettucedect-base-modernbert-en-v1"
    device: str = "cpu"
    span_min_confidence: float = 0.5
    sim_threshold: float = 0.55
    skip_retrieved_check_if_cited_clean: bool = True
    thresholds: ThresholdsCfg = Field(default_factory=ThresholdsCfg)
    max_retries: int = Field(1, ge=0)


class UICfg(BaseModel):
    stream: bool = True


class EvalCfg(BaseModel):
    judge_model: str = "granite4.2:8b"
    guardian_model: str = "<verify tag>"
    bootstrap_resamples: int = 2000
    seed: int = 1234
    base_url: str = "http://127.0.0.1:11434"  # Ollama endpoint for the evaluation judges

    _v_url = field_validator("base_url")(_loopback("eval judge"))


class AppConfig(BaseModel):
    paths: PathsCfg = Field(default_factory=PathsCfg)
    ingest: IngestCfg = Field(default_factory=IngestCfg)
    splitter: SplitterCfg = Field(default_factory=SplitterCfg)
    embeddings: EmbeddingsCfg = Field(default_factory=EmbeddingsCfg)
    llm: LLMCfg
    retrieval: RetrievalCfg = Field(default_factory=RetrievalCfg)
    grounding: GroundingCfg = Field(default_factory=GroundingCfg)
    ui: UICfg = Field(default_factory=UICfg)
    eval: EvalCfg = Field(default_factory=EvalCfg)

    def resolve(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else PROJECT_ROOT / p


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> AppConfig:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if overrides:
        data = _deep_merge(data, overrides)
    return AppConfig.model_validate(data)


def _deep_merge(base: dict, upd: dict) -> dict:
    out = dict(base)
    for k, v in upd.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out
