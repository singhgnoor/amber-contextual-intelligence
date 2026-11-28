"""Shared test fixtures. Everything here is hermetic: no Ollama, no model downloads."""

from __future__ import annotations

from pathlib import Path

import pytest

from rag_assistant.config import load_config

PDF_SENTINELS = ["zebrapageone", "giraffepagetwo", "okapipagethree"]

INSTALL_MD = """# Foo CLI

Foo CLI is a command line tool for managing widget pipelines.

## Installation

### Windows

Foo CLI requires Python 3.11 or newer on Windows.
Install it with `pip install foo-cli` from an activated virtual environment.
After installation, run `foo --version` to confirm that the CLI is on your PATH.

### Linux

On Linux, install the package with `pipx install foo-cli`.
The default configuration file lives at `~/.config/foo/config.toml`.

## Configuration

The `--workers` flag sets the number of parallel workers; the default is 4.
Set `FOO_HOME` to change the data directory.
Logs are rotated every 7 days and kept for 30 days.

## Troubleshooting

If `foo sync` fails with error E102, delete the cache folder and retry.
Proxy settings are read from the `HTTPS_PROXY` environment variable.
"""

NOTES_TXT = "\n".join(
    [
        "Release notes for Foo CLI.",
        "",
        "Version 2.3.0 added the export command.",
        "Version 2.3.1 fixed a crash when the config file was missing.",
        "Version 2.4.0 dropped support for Python 3.9.",
        "",
        "The export command writes CSV files to the output directory.",
        "Use --format json to export JSON instead of CSV.",
    ]
) + "\n"

APP_PY = '''"""Widget pipeline helpers."""


def build_pipeline(name, workers=4):
    """Create a pipeline called name with the given number of workers."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    return {"name": name, "workers": workers}


def run_pipeline(pipeline, retries=3):
    """Run the pipeline, retrying failed stages up to retries times."""
    for attempt in range(retries):
        print("running", pipeline["name"], "attempt", attempt)
    return True
'''


def make_pdf(path: Path, pages: list[str]) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    for text in pages:
        pdf.add_page()
        if text:
            pdf.multi_cell(0, 8, text)
        else:
            pdf.rect(20, 20, 50, 30)  # a drawing but no text, like a scanned page
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


def pdf_page_texts() -> list[str]:
    return [
        f"Page one of the manual. The marker word is {PDF_SENTINELS[0]}. "
        "The manual describes how to configure Foo CLI for a team.",
        f"Page two of the manual. The marker word is {PDF_SENTINELS[1]}. "
        "Backups are stored in the vault directory and encrypted with AES-256.",
        f"Page three of the manual. The marker word is {PDF_SENTINELS[2]}. "
        "Support requests are answered within two business days.",
    ]


def write_good_docs(root: Path) -> Path:
    """The four valid fixture files: PDF, MD, TXT, PY."""
    root.mkdir(parents=True, exist_ok=True)
    make_pdf(root / "manual.pdf", pdf_page_texts())
    (root / "guides").mkdir(exist_ok=True)
    (root / "guides" / "install.md").write_text(INSTALL_MD, encoding="utf-8", newline="\n")
    (root / "notes.txt").write_text(NOTES_TXT, encoding="utf-8", newline="\n")
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text(APP_PY, encoding="utf-8", newline="\n")
    return root


def write_bad_docs(root: Path) -> dict[str, str]:
    """Files that must be skipped or warned about. Returns {source: expected reason substring}."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "empty.txt").write_bytes(b"")
    (root / "binary.txt").write_bytes(b"\x00\x01\x02 binary \x00 data")
    (root / "undecodable.txt").write_bytes(b"abc \x81\x8d\x8f\x90\x9d def \xff\xfe")
    (root / "tool.exe").write_bytes(b"MZ\x90\x00")
    (root / "big.txt").write_text("x" * 5000, encoding="utf-8")
    make_pdf(root / "scanned.pdf", ["", ""])
    return {
        "empty.txt": "empty",
        "binary.txt": "binary",
        "undecodable.txt": "decode",
        "tool.exe": "unsupported",
        "big.txt": "too large",
        "scanned.pdf": "scanned",
    }


# The calibrated values in config.yaml are tuned on real models; unit tests use fakes, so they pin
# the policy/gate parameters to fixed values and test the mechanism, not the calibration.
TEST_OVERRIDES = {
    "embeddings": {"provider": "fake"},
    "retrieval": {"min_relevance": 0.35},
    "grounding": {"sim_threshold": 0.55, "thresholds": {"flag": 0.30, "reject": 0.60}},
}


def make_test_config():
    return load_config(overrides=TEST_OVERRIDES)


def ollama_models_or_skip(models: list[str]) -> None:
    """Skip (not fail) an integration test when Ollama or a required model is unavailable."""
    from rag_assistant.envcheck import model_present, ollama_tags

    tags = ollama_tags(load_config().llm.base_url, timeout=2.0)
    if tags is None:
        pytest.skip("Ollama is not reachable at 127.0.0.1:11434")
    missing = [m for m in models if not model_present(m, tags)]
    if missing:
        pytest.skip(f"Ollama model(s) not installed: {', '.join(missing)}")


@pytest.fixture
def cfg():
    """Project config with the fake embedding provider (no Ollama needed) and FIXED test values
    for the calibrated parameters, so unit tests don't change when config.yaml is re-calibrated."""
    return load_config(overrides=TEST_OVERRIDES)


@pytest.fixture
def good_docs(tmp_path) -> Path:
    return write_good_docs(tmp_path / "docs")


@pytest.fixture
def mixed_docs(tmp_path) -> tuple[Path, dict[str, str]]:
    root = write_good_docs(tmp_path / "docs")
    bad = write_bad_docs(root)
    return root, bad
