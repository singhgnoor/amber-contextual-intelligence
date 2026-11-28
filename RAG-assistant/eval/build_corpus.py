"""Build the fixed evaluation corpus (eval/corpus/) from a pinned uv checkout.

    .venv\\Scripts\\python.exe -I eval\\build_corpus.py <path-to-uv-checkout>

Deterministic rules (recorded in eval/corpus/SOURCE.md):
  * every docs/**/*.md page with ≥ 600 bytes (smaller pages are navigation stubs),
  * except docs/concepts/cache.md, which is rendered to a PDF (cache.pdf) instead, so that
    the corpus contains a PDF without duplicating content,
  * plus one source-code file: python/uv/_find_uv.py,
  * mkdocs include directives (lines starting with --8<--) are removed (their targets are
    generated at docs build time and are not in the repository).
The checkout is only read; nothing from it is executed.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "corpus"          # SOURCE.md + licenses
DOCS = OUT / "docs"            # the documents that get indexed (docs_dir for the evaluation)
MIN_BYTES = 600
PDF_SOURCE = "docs/concepts/cache.md"
PDF_TARGET = "concepts/cache.pdf"
CODE_FILES = ["python/uv/_find_uv.py"]
FONT_DIR = Path("C:/Windows/Fonts")


def strip_md_inline(line: str) -> str:
    """Markdown → plain text for the PDF (a PDF would not contain markdown syntax)."""
    line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", line)
    line = line.replace("**", "").replace("`", "")
    return line


def render_pdf(md_text: str, out: Path) -> int:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_font("Body", "", str(FONT_DIR / "arial.ttf"))
    pdf.add_font("Body", "B", str(FONT_DIR / "arialbd.ttf"))
    pdf.add_font("Mono", "", str(FONT_DIR / "consola.ttf"))
    pdf.add_page()
    in_code = False
    for raw in md_text.split("\n"):
        if raw.strip().startswith("```"):
            in_code = not in_code
            pdf.ln(1)
            continue
        if in_code:
            pdf.set_font("Mono", size=9)
            pdf.multi_cell(0, 4.5, raw or " ", new_x="LMARGIN", new_y="NEXT")
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", raw)
        if m:
            size = {1: 16, 2: 13, 3: 11.5}.get(len(m.group(1)), 11)
            pdf.ln(2)
            pdf.set_font("Body", "B", size)
            pdf.multi_cell(0, 7, strip_md_inline(m.group(2)), new_x="LMARGIN", new_y="NEXT")
            continue
        pdf.set_font("Body", "", 10.5)
        text = strip_md_inline(raw)
        if not text.strip():
            pdf.ln(3)
            continue
        pdf.multi_cell(0, 5.2, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(out))
    return pdf.pages_count


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(src: Path) -> None:
    src = src.resolve()
    commit = subprocess.run(["git", "-C", str(src), "log", "-1", "--format=%H %cI"], capture_output=True,
                            text=True, check=True).stdout.split()
    tag = subprocess.run(["git", "-C", str(src), "describe", "--tags", "--exact-match"], capture_output=True,
                         text=True).stdout.strip() or "?"
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    included, excluded = [], []
    for p in sorted((src / "docs").rglob("*.md"), key=lambda x: x.as_posix()):
        rel = p.relative_to(src).as_posix()
        if rel == PDF_SOURCE:
            continue
        size = p.stat().st_size
        if size < MIN_BYTES:
            excluded.append((rel, f"{size} bytes (navigation stub)"))
            continue
        text = p.read_text(encoding="utf-8")
        text = "\n".join(ln for ln in text.split("\n") if not ln.lstrip().startswith("--8<--"))
        dest = DOCS / Path(rel).relative_to("docs")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        included.append(dest)
    pdf_dest = DOCS / PDF_TARGET
    pdf_dest.parent.mkdir(parents=True, exist_ok=True)
    n_pages = render_pdf((src / PDF_SOURCE).read_text(encoding="utf-8"), pdf_dest)
    included.append(pdf_dest)
    for c in CODE_FILES:
        dest = DOCS / "code" / Path(c).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / c, dest)
        included.append(dest)
    for lic in ("LICENSE-MIT", "LICENSE-APACHE"):
        shutil.copyfile(src / lic, OUT / lic)

    n_md = sum(1 for p in included if p.suffix == ".md")
    lines = [
        "# Evaluation corpus — source and license",
        "",
        "| Field | Value |",
        "|---|---|",
        "| Project | uv (Astral) — https://github.com/astral-sh/uv |",
        "| License | MIT OR Apache-2.0 (both license texts included: `LICENSE-MIT`, `LICENSE-APACHE`) |",
        f"| Release tag | `{tag}` |",
        f"| Commit | `{commit[0]}` ({commit[1]}) |",
        f"| Retrieved | {date.today().isoformat()} (shallow sparse `git clone` of `docs/` and `python/`) |",
        f"| Built by | `eval/build_corpus.py` (deterministic rules in its docstring) |",
        f"| Contents | {n_md} Markdown pages, 1 PDF ({n_pages} pages), {len(CODE_FILES)} source-code file |",
        "",
        "## Derived files",
        f"- `{PDF_TARGET}` was rendered from `{PDF_SOURCE}` with fpdf2 (Arial/Consolas fonts; markdown links, "
        "bold and backticks converted to plain text). The original `.md` is **not** included, so the PDF is the "
        "only source of that content.",
        "- mkdocs include directives (`--8<-- ...`) were removed from the Markdown pages; their targets are "
        "generated at docs build time and are not part of the repository.",
        "",
        "## Excluded pages",
        "| Page | Reason |",
        "|---|---|",
        *[f"| `{r}` | {why} |" for r, why in excluded],
        "",
        "## Files (sha256) — paths relative to `eval/corpus/docs/` (the evaluation `docs_dir`)",
        "| File | Bytes | sha256 |",
        "|---|---|---|",
        *[f"| `{p.relative_to(DOCS).as_posix()}` | {p.stat().st_size} | `{sha(p)}` |" for p in included],
        "",
    ]
    (OUT / "SOURCE.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"corpus: {n_md} md, 1 pdf ({n_pages} pages), {len(CODE_FILES)} code; excluded {len(excluded)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
