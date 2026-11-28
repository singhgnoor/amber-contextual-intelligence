"""Freeze the main product (PRD Phase 8): record version, config hash, code hash and models.

    .venv\\Scripts\\python.exe scripts\\freeze_product.py

Writes results/product_freeze.json. Run AFTER setting rag_assistant.__version__ = "1.0.0" and
BEFORE building the keyword assistant or touching the test split.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def tree_hash(root: Path) -> tuple[str, dict]:
    files = {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(root.rglob("*.py"))}
    h = hashlib.sha256("".join(f"{k}:{v}\n" for k, v in files.items()).encode()).hexdigest()
    return h, files


def main() -> int:
    import rag_assistant
    from rag_assistant.config import load_config

    cfg = load_config()
    tags = json.load(urllib.request.urlopen(cfg.llm.base_url + "/api/tags", timeout=10)).get("models", [])
    digests = {m["name"]: m["digest"] for m in tags}
    models = sorted({p.model for p in cfg.llm.profiles.values()} | {cfg.embeddings.model})
    code_hash, files = tree_hash(ROOT / "src" / "rag_assistant")
    git = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    out = {
        "frozen_at": datetime.now(timezone.utc).isoformat(),
        "product": "rag_assistant",
        "version": rag_assistant.__version__,
        "config_yaml_sha256": sha(ROOT / "config.yaml"),
        "streamlit_config_sha256": sha(ROOT / ".streamlit" / "config.toml"),
        "source_tree_sha256": code_hash,
        "source_files": files,
        "git_parent_commit": git,
        "models": {m: digests.get(m) or digests.get(m + ":latest") for m in models},
        "lettuce_model": cfg.grounding.lettuce_model,
        "calibration_sha256": sha(ROOT / "results" / "grounding_calibration.json"),
        "library_versions": {n: metadata.version(n) for n in
                             ("langchain-core", "langchain-community", "langchain-ollama", "faiss-cpu",
                              "lettucedetect", "torch", "transformers", "streamlit")},
    }
    if out["version"] != "1.0.0":
        raise SystemExit(f"__version__ is {out['version']}, expected 1.0.0")
    (ROOT / "results" / "product_freeze.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "source_files"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
