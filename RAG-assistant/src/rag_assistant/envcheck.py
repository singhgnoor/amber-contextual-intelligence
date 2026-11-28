"""Environment check used by scripts/check_env.py and `cli check-env`."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import PROJECT_ROOT, AppConfig, load_config

REQUIRED_IMPORTS = [
    "langchain_core",
    "langchain_community",
    "langchain_text_splitters",
    "langchain_ollama",
    "faiss",
    "pypdf",
    "rank_bm25",
    "lettucedetect",
    "streamlit",
    "pydantic",
    "yaml",
    "numpy",
]


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    fix: str = ""


def check_python() -> Check:
    ver_ok = sys.version_info[:2] == (3, 12)
    venv = Path(sys.prefix).resolve()
    in_venv = sys.prefix != sys.base_prefix and venv == (PROJECT_ROOT / ".venv").resolve()
    return Check(
        "python",
        ver_ok and in_venv,
        f"{sys.version.split()[0]} at {sys.executable}",
        "Run with .venv\\Scripts\\python.exe (Python 3.12 venv in the project root)",
    )


def check_imports() -> list[Check]:
    out = []
    for mod in REQUIRED_IMPORTS:
        try:
            m = importlib.import_module(mod)
            out.append(Check(f"import {mod}", True, getattr(m, "__version__", "")))
        except Exception as e:  # noqa: BLE001 - report any import failure
            out.append(Check(f"import {mod}", False, f"{type(e).__name__}: {e}",
                             '.venv\\Scripts\\python.exe -m pip install -e ".[dev]"'))
    return out


def ollama_tags(base_url: str, timeout: float = 3.0) -> list[str] | None:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=timeout) as r:
            data = json.load(r)
        return [m["name"] for m in data.get("models", [])]
    except Exception:  # noqa: BLE001
        return None


def model_present(name: str, tags: list[str]) -> bool:
    want = name if ":" in name else name + ":latest"
    return want in tags or name in tags


def check_ollama(cfg: AppConfig) -> list[Check]:
    tags = ollama_tags(cfg.llm.base_url)
    if tags is None:
        return [Check("ollama reachable", False, cfg.llm.base_url,
                      "Start Ollama (open the Ollama app or run `ollama serve`)")]
    out = [Check("ollama reachable", True, cfg.llm.base_url)]
    required = [p.model for p in cfg.llm.profiles.values()] + [cfg.embeddings.model]
    for m in dict.fromkeys(required):
        out.append(Check(f"ollama model {m}", model_present(m, tags), "", f"ollama pull {m}"))
    return out


def check_gpu() -> Check:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return Check("gpu visible", False, "nvidia-smi not found", "Install the NVIDIA driver (optional)")
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=10)
        return Check("gpu visible", r.returncode == 0, r.stdout.strip() or r.stderr.strip())
    except Exception as e:  # noqa: BLE001
        return Check("gpu visible", False, str(e))


def lettuce_cached(repo_id: str) -> bool:
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id, local_files_only=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def check_lettuce(cfg: AppConfig) -> Check:
    repo = cfg.grounding.lettuce_model
    return Check(f"lettucedetect model {repo}", lettuce_cached(repo), "",
                 ".venv\\Scripts\\python.exe scripts\\check_env.py --download")


def download_lettuce(cfg: AppConfig) -> str:
    from huggingface_hub import snapshot_download
    return snapshot_download(cfg.grounding.lettuce_model)


def run_checks(cfg: AppConfig | None = None) -> list[Check]:
    cfg = cfg or load_config()
    checks = [check_python(), *check_imports(), *check_ollama(cfg), check_gpu(), check_lettuce(cfg)]
    return checks


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Check the local environment")
    ap.add_argument("--download", action="store_true",
                    help="Download the LettuceDetect model from Hugging Face (one-time network access)")
    args = ap.parse_args(argv)
    cfg = load_config()
    if args.download:
        print(f"Downloading {cfg.grounding.lettuce_model} from Hugging Face ...")
        print("Saved to", download_lettuce(cfg))
    checks = run_checks(cfg)
    for c in checks:
        mark = "OK  " if c.ok else "FAIL"
        line = f"[{mark}] {c.name}"
        if c.detail:
            line += f"  ({c.detail})"
        print(line)
    missing = [c for c in checks if not c.ok]
    if missing:
        print("\nMissing / to fix:")
        for c in missing:
            print(f"  - {c.name}: {c.fix or 'see detail above'}")
        return 1
    print("\nAll checks passed.")
    return 0
