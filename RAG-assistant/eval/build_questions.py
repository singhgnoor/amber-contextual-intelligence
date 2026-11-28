"""Draft question set for the evaluation (PRD §8.2) → eval/questions.jsonl.

    .venv\\Scripts\\python.exe -m eval.build_questions            # write + validate
    .venv\\Scripts\\python.exe -m eval.build_questions --check    # validate the existing file only

The questions were drafted by the implementing agent from the corpus text and must be reviewed
and approved by the user (eval/APPROVAL.md) before they are frozen. Splits are assigned
deterministically: stratified by category, random.Random(SEED) shuffle, 40% dev / 60% test.

Validation (fails loudly):
  * ≥100 questions, dev 40 / test 60, ~70% answerable;
  * every gold source exists (and PDF pages exist);
  * every key fact of an answerable question occurs (normalised) in at least one gold source;
  * for unanswerable questions, none of the listed absence probes occurs anywhere in the corpus
    (Markdown, code and the extracted PDF text).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from eval.metrics import fact_present, normalize

HERE = Path(__file__).resolve().parent
DOCS = HERE / "corpus" / "docs"
OUT = HERE / "questions.jsonl"
SEED = 1234
PDF = "concepts/cache.pdf"


def G(source, page=None):
    return {"source": source, "page": page} if page is not None else {"source": source}


# (category, question, reference_answer, gold_sources, key_facts)
ANSWERABLE = [
    # ---------------------------------------------------------------- exact_keyword
    ("exact_keyword", "What does the `--isolated` flag do when running a tool with `uvx`?",
     "`uvx --isolated` avoids refreshing the cache but ignores the installed version of the tool, so the latest version is used.",
     [G("concepts/tools.md")], ["cache", "installed version"]),
    ("exact_keyword", "What is `UV_NO_MODIFY_PATH` used for?",
     "Setting `UV_NO_MODIFY_PATH` (e.g. `UV_NO_MODIFY_PATH=1`) stops the uv installer from updating your shell profiles to put uv on the `PATH`; later operations like `uv self update` also won't modify shell profiles.",
     [G("reference/installer.md"), G("getting-started/installation.md")], ["shell profile"]),
    ("exact_keyword", "What does `uv cache prune --ci` remove from the cache?",
     "It removes all pre-built wheels and unzipped source distributions from the cache, but retains any wheels that were built from source.",
     [G(PDF, 3), G(PDF, 4)], ["pre-built wheels", "built from source"]),
    ("exact_keyword", "What does the `--frozen` option do for `uv run`?",
     "`--frozen` uses the lockfile without checking whether it is up-to-date.",
     [G("concepts/projects/sync.md")], ["lockfile", "without checking"]),
    ("exact_keyword", "What does the `unsafe-best-match` index strategy do?",
     "With `unsafe-best-match` uv searches for each package across all indexes and selects the best version from the combined set of candidate versions. It is closest to pip's behaviour but exposes users to dependency confusion attacks.",
     [G("concepts/indexes.md")], ["best version"]),
    ("exact_keyword", "What is the `--with-executables-from` option of `uv tool install` for?",
     "It installs the executables of the listed additional packages alongside the main tool, in the same tool environment (unlike `--with`, which only adds the packages as dependencies without installing their executables).",
     [G("concepts/tools.md")], ["executables"]),
    ("exact_keyword", "What does setting `UV_COMPILE_BYTECODE` do in a Dockerfile?",
     "`ENV UV_COMPILE_BYTECODE=1` makes all uv commands in the Dockerfile compile Python source files to bytecode, which improves startup time at the cost of installation time and image size.",
     [G("guides/integration/docker.md")], ["bytecode"]),
    ("exact_keyword", "What does `authenticate = \"never\"` do for a `[[tool.uv.index]]` entry?",
     "uv will never search for credentials for that index, and it will error if credentials are provided directly.",
     [G("concepts/indexes.md")], ["never", "credentials"]),
    ("exact_keyword", "What does `uv sync --no-install-project` do?",
     "It installs the project's dependencies but not the current project itself, which is useful e.g. for Docker layer caching.",
     [G("concepts/projects/sync.md"), G("guides/integration/docker.md")], ["dependencies"]),
    ("exact_keyword", "What does uv do with the `HF_TOKEN` environment variable?",
     "If `HF_TOKEN` is set, uv propagates it to requests to `huggingface.co` (automatic Hugging Face Hub authentication). It can be disabled with `UV_NO_HF_TOKEN=1`.",
     [G("concepts/authentication/third-party.md")], ["huggingface.co"]),
    ("exact_keyword", "What does `uv python find --system` do?",
     "It finds a Python executable while ignoring virtual environments.",
     [G("concepts/python-versions.md")], ["virtual environments"]),
    ("exact_keyword", "What is `tool.uv.cache-keys` used for?",
     "It adds information to a package's cache key (file paths, Git commit hashes, etc.) so uv knows when to rebuild and reinstall a local package. Setting it replaces the defaults, so files like `pyproject.toml` should still be included.",
     [G(PDF, 1), G(PDF, 2)], ["cache key"]),
    ("exact_keyword", "What does `uv lock --check` do?",
     "It checks whether the lockfile is up-to-date (equivalent to `--locked` for other commands).",
     [G("concepts/projects/sync.md")], ["up-to-date"]),
    ("exact_keyword", "What does `uv cache prune` remove?",
     "`uv cache prune` removes all unused cache entries and all centralized project environments; it is safe to run periodically.",
     [G(PDF, 3)], ["unused"]),
    # ---------------------------------------------------------------- paraphrase
    ("paraphrase", "How can I stop uv from removing packages that aren't in my lockfile when I sync?",
     "`uv sync` is exact by default; pass `--inexact` (`uv sync --inexact`) to retain extraneous packages.",
     [G("concepts/projects/sync.md")], ["--inexact"]),
    ("paraphrase", "Is it safe to run several uv commands at the same time against one virtual environment?",
     "Yes. uv's cache supports multiple concurrent readers and writers, and uv applies a file-based lock to the target virtual environment when installing.",
     [G(PDF, 3)], ["lock"]),
    ("paraphrase", "How do I get rid of uv completely, including the Python versions and tools it installed?",
     "Optionally clean stored data with `uv cache clean`, `rm -r \"$(uv python dir)\"` and `rm -r \"$(uv tool dir)\"`, then remove the uv, uvx (and uvw on Windows) binaries, e.g. `rm ~/.local/bin/uv ~/.local/bin/uvx`.",
     [G("getting-started/installation.md")], ["uv cache clean", "uv python dir", "uv tool dir"]),
    ("paraphrase", "My company's private package server needs a login. How can I avoid putting the password in pyproject.toml?",
     "Define the index by name without credentials and set `UV_INDEX_<NAME>_USERNAME` and `UV_INDEX_<NAME>_PASSWORD` (e.g. `UV_INDEX_INTERNAL_PROXY_USERNAME` / `..._PASSWORD`), where the name is upper-cased with non-alphanumerics replaced by underscores.",
     [G("concepts/indexes.md")], ["username", "password"]),
    ("paraphrase", "How can I make a Python file directly runnable from the shell with its dependencies handled by uv?",
     "Add the shebang `#!/usr/bin/env -S uv run --script` (optionally with inline script metadata), make the file executable with `chmod +x`, and run it directly.",
     [G("guides/scripts.md")], ["uv run --script"]),
    ("paraphrase", "How do I make uv use a 64-bit Intel interpreter while still honouring my project's Python version?",
     "Set `UV_PYTHON_ARCH=x86_64`; uv then uses an `x86_64` interpreter while honoring the project's Python version request.",
     [G("concepts/python-versions.md")], ["UV_PYTHON_ARCH"]),
    ("paraphrase", "Can I limit a single script to package releases published before a certain date?",
     "Yes: add `exclude-newer` in the `[tool.uv]` section of the script's inline metadata, with an RFC 3339 timestamp such as `2023-10-16T00:00:00Z`.",
     [G("guides/scripts.md")], ["exclude-newer"]),
    ("paraphrase", "How do I make uv trust my company's root certificate that is installed in the operating system's certificate store?",
     "Use system certificates: pass `--system-certs`, set `UV_SYSTEM_CERTS=true`, or set `system-certs = true` in `uv.toml`.",
     [G("concepts/authentication/certificates.md")], ["system-certs"]),
    ("paraphrase", "Why does uv keep installing a package from my internal index even though PyPI has a newer version?",
     "By default uv uses the `first-index` strategy: it stops at the first index that has the package and limits candidates to that index, to prevent dependency confusion attacks. Other strategies can be chosen with `--index-strategy`.",
     [G("concepts/indexes.md")], ["first-index", "dependency confusion"]),
    ("paraphrase", "How can I get more detail about why uv is behaving a certain way?",
     "Use the `-v` flag for verbose output (e.g. `uv sync -v`); repeat it (`-vv`) for more verbosity.",
     [G("getting-started/help.md")], ["verbose"]),
    ("paraphrase", "If I add a dependency from a password-protected index with `uv add`, will my credentials end up in my project files?",
     "No. uv will not persist index credentials to `pyproject.toml` or `uv.lock`; it only persists credentials for direct URLs.",
     [G("concepts/authentication/http.md")], ["pyproject.toml", "uv.lock"]),
    ("paraphrase", "How do I turn on tab completion for uv commands in zsh?",
     "Run `echo 'eval \"$(uv generate-shell-completion zsh)\"' >> ~/.zshrc` and restart the shell.",
     [G("getting-started/installation.md")], ["generate-shell-completion zsh"]),
    ("paraphrase", "Can I use a Python build with extra internal assertions turned on for debugging?",
     "Yes, uv supports debug builds of Python, requested e.g. with `3.13d` or `3.13+debug`; they are slower and not appropriate for general use.",
     [G("concepts/python-versions.md")], ["debug"]),
    ("paraphrase", "How can I stop uv from fetching Python interpreters on its own, while still allowing explicit installs?",
     "Set the `python-downloads` option to `manual` (default is `automatic`), which only allows downloads during `uv python install`; `--no-python-downloads` disables downloads for a command.",
     [G("concepts/python-versions.md")], ["manual"]),
    # ---------------------------------------------------------------- multi_chunk
    ("multi_chunk", "How do `uvx` and `uv tool install` differ in where they keep a tool's environment, and where is the installed one stored by default?",
     "`uvx` keeps the environment in the uv cache directory and treats it as disposable (e.g. `uv cache clean` deletes it). `uv tool install` creates it in the uv tools directory, by default the `tools/` subdirectory of the persistent data directory, e.g. `~/.local/share/uv/tools`, and it is only removed when the tool is uninstalled.",
     [G("concepts/tools.md"), G("reference/storage.md")], ["cache", "~/.local/share/uv/tools"]),
    ("multi_chunk", "Which Python versions have Tier 1 support in uv, and up to which Python version do PyPy distributions currently go?",
     "Tier 1: Python 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15. PyPy currently only supports Python versions up to 3.11.",
     [G("reference/policies/python.md"), G("concepts/python-versions.md")], ["3.10", "3.15", "3.11"]),
    ("multi_chunk", "Why does uv warn about linking files when its cache is on another filesystem, and how do you silence that in a Docker build with a cache mount?",
     "uv links files from the cache into the environment, which only works if the cache is on the same file system; otherwise it falls back to slow copies. In Docker, set `UV_LINK_MODE=copy` to silence the warnings when the cache mount and sync target are on separate file systems.",
     [G(PDF, 4), G("guides/integration/docker.md")], ["UV_LINK_MODE", "copy"]),
    ("multi_chunk", "What is the order of precedence between command-line flags, environment variables and configuration files in uv, and which file wins if `uv.toml` and `pyproject.toml` are in the same directory?",
     "Command-line settings take precedence over environment variables, which take precedence over persistent configuration (project over user over system). If both files exist in a directory, `uv.toml` takes precedence and the `[tool.uv]` section of `pyproject.toml` is ignored.",
     [G("concepts/configuration-files.md")], ["uv.toml", "command line"]),
    ("multi_chunk", "How do I install Python 3.12 with uv and then make it the default for my project directory?",
     "Install it with `uv python install 3.12`, then create a `.python-version` file with `uv python pin` (e.g. `uv python pin 3.12`).",
     [G("concepts/python-versions.md")], ["uv python install 3.12", "uv python pin"]),
    ("multi_chunk", "How do I add dependencies to a script's inline metadata and then lock them?",
     "Use `uv add --script example.py 'requests<3' 'rich'` to add them, then `uv lock --script example.py`, which creates an adjacent `example.py.lock` file.",
     [G("guides/scripts.md")], ["uv add --script", "uv lock --script"]),
    ("multi_chunk", "Which environment variables let me supply an additional index and choose the index search strategy?",
     "`UV_INDEX` (or `UV_DEFAULT_INDEX` for the default index) supplies an index, and `UV_INDEX_STRATEGY` selects the strategy (`first-index`, `unsafe-first-match`, `unsafe-best-match`).",
     [G("concepts/indexes.md")], ["UV_INDEX", "UV_INDEX_STRATEGY"]),
    ("multi_chunk", "In a workspace, where does uv start searching for configuration, and how do I run a command in one particular member?",
     "uv begins its configuration search at the workspace root, ignoring configuration in workspace members. To run a command in a specific member, use `uv run --package <member>` (e.g. `uv run --package bird-feeder`).",
     [G("concepts/configuration-files.md"), G("concepts/projects/workspaces.md")], ["workspace root", "--package"]),
    ("multi_chunk", "How do I find out where uv's cache is, and how can I point it somewhere else?",
     "`uv cache dir` shows the cache directory. It can be changed with `--cache-dir`, the `UV_CACHE_DIR` environment variable, or `tool.uv.cache-dir`.",
     [G("reference/storage.md"), G(PDF, 4)], ["uv cache dir", "UV_CACHE_DIR"]),
    ("multi_chunk", "Does `uv sync` install the `dev` dependency group by default, and how do I leave it out when building a Docker image?",
     "Yes, the `dev` group is synced by default; exclude it with `--no-dev`. The Docker guide does this with `ENV UV_NO_DEV=1` before `uv sync --locked`.",
     [G("concepts/projects/sync.md"), G("guides/integration/docker.md")], ["--no-dev", "UV_NO_DEV"]),
    ("multi_chunk", "How do I upgrade just one locked package in a project, and just one package inside a tool's environment?",
     "Project: `uv lock --upgrade-package <package>`. Tool: `uv tool upgrade <tool> --upgrade-package <package>`, e.g. `uv tool upgrade black --upgrade-package click`.",
     [G("concepts/projects/sync.md"), G("concepts/tools.md")], ["--upgrade-package"]),
    ("multi_chunk", "What is the difference between constraints and overrides in `uv pip compile`?",
     "Constraints (`--constraint constraints.txt`) only bound the version of a requirement, are additive and don't trigger installation. Overrides (`--override overrides.txt`) are absolute: they force a version and replace the requirements of constituent packages.",
     [G("pip/compile.md")], ["--constraint", "--override"]),
    ("multi_chunk", "How do I clear the cache for a single package, and is it OK to just delete files in the cache directory myself?",
     "Run `uv cache clean <package-name>` (e.g. `uv cache clean ruff`). It is never safe to modify the cache directly, e.g. by removing a file or directory.",
     [G(PDF, 1), G(PDF, 3)], ["uv cache clean", "never"]),
    ("multi_chunk", "Which build backends can `uv init --build-backend` select, and which of them are needed for extension modules?",
     "`hatchling`, `uv_build`, `flit-core`, `pdm-backend`, `setuptools`, `maturin` and `scikit-build-core`; for extension modules use `maturin` (Rust) or `scikit-build-core` (C, C++, FORTRAN, Cython).",
     [G("concepts/projects/init.md")], ["maturin", "scikit-build-core"]),
    # ---------------------------------------------------------------- code_api
    ("code_api", "What exception does `find_uv_bin()` raise when it cannot find the uv binary?",
     "`UvNotFound`, a subclass of `FileNotFoundError`, listing the locations it searched.",
     [G("code/_find_uv.py")], ["UvNotFound"]),
    ("code_api", "In `_find_uv.py`, which user scheme name is used on Windows for Python versions older than 3.10?",
     "`nt_user` (for Python 3.10+ it uses `sysconfig.get_preferred_scheme(\"user\")`).",
     [G("code/_find_uv.py")], ["nt_user"]),
    ("code_api", "Which directories does `find_uv_bin()` check for the uv executable?",
     "The scripts directory of the current Python, the scripts directory for the base prefix, the directory above the package root (e.g. `pip install --prefix` or `uv run --with`), the directory adjacent to the package root (`pip install --target`), and the user scheme scripts directory (e.g. `~/.local/bin`).",
     [G("code/_find_uv.py")], ["scripts", "base prefix"]),
    ("code_api", "How do I make sure `torch` is always installed from a custom index named `pytorch`?",
     "Pin it in `[tool.uv.sources]` with `torch = { index = \"pytorch\" }` and define the index in `[[tool.uv.index]]` with `name = \"pytorch\"` and its `url` (e.g. `https://download.pytorch.org/whl/cpu`).",
     [G("concepts/indexes.md")], ["tool.uv.sources", "pytorch"]),
    ("code_api", "What configuration makes the uv build backend use a module called `FOO` located in the project root instead of `src/`?",
     "In `[tool.uv.build-backend]` set `module-name = \"FOO\"` and `module-root = \"\"`.",
     [G("concepts/build-backend.md")], ["module-name", "module-root"]),
    ("code_api", "What `cache-keys` entry makes uv rebuild a package when its Git commit or Git tags change?",
     "`cache-keys = [{ file = \"pyproject.toml\" }, { git = { commit = true, tags = true } }]` under `[tool.uv]`.",
     [G(PDF, 2)], ["commit = true", "tags = true"]),
    ("code_api", "How do I declare a workspace that includes everything under `packages/` except `packages/seeds`?",
     "In the root `pyproject.toml`: `[tool.uv.workspace]` with `members = [\"packages/*\"]` and `exclude = [\"packages/seeds\"]`.",
     [G("concepts/projects/workspaces.md")], ["members", "exclude"]),
    ("code_api", "Which pre-commit hook id keeps `uv.lock` up to date?",
     "`uv-lock`, from the `https://github.com/astral-sh/uv-pre-commit` repository.",
     [G("guides/integration/pre-commit.md")], ["uv-lock"]),
    ("code_api", "If I set `exclude-newer` to one week, what should I add to my Dependabot configuration?",
     "Set the equivalent Dependabot `cooldown` option: `cooldown:` with `default-days: 7` in the uv `package-ecosystem` update entry.",
     [G("guides/integration/dependabot.md")], ["cooldown", "7"]),
    ("code_api", "How do I mark an index so that packages are only installed from it when explicitly pinned to it?",
     "Set `explicit = true` on its `[[tool.uv.index]]` entry and pin packages to it via `tool.uv.sources`.",
     [G("concepts/indexes.md")], ["explicit = true"]),
    ("code_api", "How do I force uv to always revalidate an index's package metadata?",
     "Set `cache-control = { api = \"no-cache\" }` on the `[[tool.uv.index]]` entry.",
     [G("concepts/indexes.md")], ["no-cache"]),
    ("code_api", "How do I tell uv to ignore HTTP 403 errors, but not 401s, for a private index?",
     "Add `ignore-error-codes = [403]` to that `[[tool.uv.index]]` entry (the docs' example also sets `authenticate = \"always\"`).",
     [G("concepts/indexes.md")], ["ignore-error-codes", "403"]),
    ("code_api", "What does the `[build-system]` table in a project created by `uv init` contain?",
     "`requires = [\"uv_build>=0.13.0,<0.14\"]` and `build-backend = \"uv_build\"`.",
     [G("concepts/projects/init.md")], ["uv_build", "0.13.0"]),
    ("code_api", "How do I enable uv's on-sync malware checks?",
     "Set `audit.malware-check = true` in uv settings or `UV_MALWARE_CHECK=1` in the environment (the feature is in preview).",
     [G("concepts/projects/sync.md")], ["malware-check", "UV_MALWARE_CHECK"]),
    # ---------------------------------------------------------------- numeric_version
    ("numeric_version", "How long do `uv cache` commands wait for other uv processes by default before giving up?",
     "They have a 5 min timeout by default, which can be changed with `UV_LOCK_TIMEOUT`.",
     [G(PDF, 3)], ["5 min"]),
    ("numeric_version", "For how long does PyPI's cache header allow uv to cache package metadata?",
     "PyPI serves package metadata with `max-age=600`, so uv caches it for 10 minutes.",
     [G("concepts/indexes.md")], ["10 minutes"]),
    ("numeric_version", "Before which uv version was uv installed into `~/.cargo/bin`?",
     "Prior to 0.5.0, uv was installed into `~/.cargo/bin`.",
     [G("getting-started/installation.md")], ["0.5.0"]),
    ("numeric_version", "Which uv release changed the core metadata cache bucket version, and from what to what?",
     "uv 0.4.13 included a breaking change to the core metadata bucket, increasing its version from v12 to v13.",
     [G(PDF, 4)], ["0.4.13", "v12", "v13"]),
    ("numeric_version", "What minimum glibc version does the `manylinux_2_17_x86_64` wheel tag require?",
     "glibc 2.17 or newer.",
     [G("reference/policies/platforms.md")], ["2.17"]),
    ("numeric_version", "What is the minimum macOS version that uv supports?",
     "macOS 13+ (Ventura). It is known to work on macOS 12 but then requires a `realpath` executable.",
     [G("reference/policies/platforms.md")], ["13", "Ventura"]),
    ("numeric_version", "What is the oldest Python version that uv works with?",
     "Python 3.6; uv does not work with Python versions prior to 3.6 (3.6–3.9 are Tier 2).",
     [G("reference/policies/python.md")], ["3.6"]),
    ("numeric_version", "Since which uv version do the derived Docker images set `UV_TOOL_BIN_DIR`, and to what?",
     "Starting with 0.8, each derived image sets `UV_TOOL_BIN_DIR` to `/usr/local/bin`.",
     [G("guides/integration/docker.md")], ["0.8", "/usr/local/bin"]),
    ("numeric_version", "Which Docker Compose version is required for the `watch` feature used in the uv Docker guide?",
     "Compose 2.22.0, which is bundled with Docker Desktop 4.24.",
     [G("guides/integration/docker.md")], ["2.22.0"]),
    ("numeric_version", "Before which uv version was `uv version` used instead of `uv self version`?",
     "Before uv 0.7.0.",
     [G("getting-started/help.md")], ["0.7.0"]),
    ("numeric_version", "Before which uv version did `uv init` not define a build system for applications by default?",
     "Prior to v0.12.",
     [G("concepts/projects/init.md")], ["0.12"]),
    ("numeric_version", "Which RSA key sizes does uv accept for X.509 certificate signatures?",
     "RSA PKCS#1 v1.5 and RSA-PSS with 2048–8192 bit keys (with SHA-256, SHA-384 or SHA-512).",
     [G("concepts/authentication/certificates.md")], ["2048", "8192"]),
    ("numeric_version", "Which CycloneDX version does `uv export` produce?",
     "A JSON-encoded CycloneDX v1.5 document (`uv export --format cyclonedx1.5`).",
     [G("concepts/projects/export.md")], ["1.5"]),
    ("numeric_version", "Which `requires-python` value does `uv init` write for a new application in the docs example?",
     "`requires-python = \">=3.11\"`.",
     [G("concepts/projects/init.md")], ["3.11"]),
]

# (question, absence probes that must NOT occur anywhere in the corpus)
UNANSWERABLE = [
    ("How much does Astral's paid enterprise support plan for uv cost per year?", ["enterprise", "pricing"]),
    ("What response-time SLA does Astral guarantee for security vulnerabilities reported in uv?", ["service level", "response time"]),
    ("What is the default number of concurrent downloads uv uses?", ["concurrent-downloads", "UV_CONCURRENT_DOWNLOADS"]),
    ("What is the default value of the `UV_HTTP_TIMEOUT` environment variable?", ["UV_HTTP_TIMEOUT"]),
    ("How do I configure uv to send its traffic through a SOCKS5 proxy?", ["SOCKS"]),
    ("How many times does uv retry a failed HTTP request by default?", ["UV_HTTP_RETRIES", "retry count"]),
    ("What telemetry or usage statistics does uv collect?", ["telemetry", "usage statistics"]),
    ("What is the minimum supported Rust version (MSRV) for building uv from source?", ["MSRV", "minimum supported Rust"]),
    ("Which PyCharm plugin does Astral maintain for uv?", ["PyCharm"]),
    ("How many monthly downloads does uv have on PyPI?", ["monthly downloads", "downloads per month"]),
    ("What does the `uv audit` command report?", ["uv audit"]),
    ("How much memory does uv use when resolving a very large dependency graph?", ["memory usage", "gigabytes of memory"]),
    ("How do I set a maximum size limit, in gigabytes, for uv's cache?", ["max-cache-size", "cache size limit"]),
    ("How do I sign wheels with GPG when running `uv build`?", ["GPG", "gpg"]),
    ("Who maintains uv and how are new maintainers chosen?", ["maintainers", "governance"]),
    ("How do I convert a Pipenv `Pipfile.lock` into a uv project?", ["Pipfile", "pipenv"]),
    ("How do I install packages from the conda-forge channel with uv?", ["conda-forge"]),
    ("What port does the `uv serve` development server listen on by default?", ["uv serve"]),
    ("How much RAM is recommended for running uv in CI?", ["recommended RAM", "of RAM"]),
    ("What is the default value of `UV_CONCURRENT_BUILDS`?", ["UV_CONCURRENT_BUILDS", "concurrent-builds"]),
    ("Which link mode does uv use by default on Linux?", ["default link mode", "link mode by default"]),
    ("Which uv release first added support for Python 3.15?", ["added support for Python 3.15", "first added"]),
    ("What upload timeout does `uv publish` use?", ["publish timeout", "upload timeout"]),
    ("What is the maximum number of members a uv workspace can have?", ["maximum number of members", "members limit"]),
    ("Under which license are the python-build-standalone distributions released?", ["python-build-standalone is licensed", "license of python-build-standalone"]),
    ("How do I add a Windows Defender exclusion for uv's cache directory?", ["Defender"]),
    ("How do I install uv on ChromeOS?", ["ChromeOS", "Chromebook"]),
    ("How do I make uv automatically delete cache entries older than 30 days?", ["older than 30 days", "cache-max-age"]),
    ("How do I disable colored output in uv?", ["NO_COLOR", "--color"]),
    ("How long does Astral provide security patches for older uv releases (LTS policy)?", ["long-term support", "LTS release"]),
]

ANSWERABLE_CATS = ["exact_keyword", "paraphrase", "multi_chunk", "code_api", "numeric_version"]


def corpus_texts() -> dict[str, list[str]]:
    """source -> [text] (one entry per PDF page, index page-1)."""
    from pypdf import PdfReader

    out: dict[str, list[str]] = {}
    for p in sorted(DOCS.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(DOCS).as_posix()
        if p.suffix == ".pdf":
            out[rel] = [pg.extract_text() or "" for pg in PdfReader(str(p)).pages]
        else:
            out[rel] = [p.read_text(encoding="utf-8")]
    return out


def build() -> list[dict]:
    rows = []
    for cat, q, ref, gold, facts in ANSWERABLE:
        rows.append({"type": "answerable", "category": cat, "question": q, "reference_answer": ref,
                     "gold_sources": gold, "key_facts": facts})
    for q, _ in UNANSWERABLE:
        rows.append({"type": "unanswerable", "category": "out_of_scope", "question": q,
                     "reference_answer": None, "gold_sources": [], "key_facts": []})
    # stratified split: 40% dev overall (28 answerable + 12 unanswerable)
    rng = random.Random(SEED)
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    dev_per_cat = {"out_of_scope": 12}
    extra = ANSWERABLE_CATS[:]
    rng.shuffle(extra)
    for i, c in enumerate(extra):
        dev_per_cat[c] = 6 if i < 3 else 5  # 6+6+6+5+5 = 28
    for cat, items in by_cat.items():
        idx = list(range(len(items)))
        rng.shuffle(idx)
        dev = set(idx[:dev_per_cat[cat]])
        for i, r in enumerate(items):
            r["split"] = "dev" if i in dev else "test"
    rng.shuffle(rows)
    rows.sort(key=lambda r: r["split"])  # dev first, then test; order within split is shuffled
    out = []
    for i, r in enumerate(rows, 1):
        out.append({"id": f"q{i:03d}", "split": r["split"], "type": r["type"], "category": r["category"],
                    "question": r["question"], "reference_answer": r["reference_answer"],
                    "gold_sources": r["gold_sources"], "key_facts": r["key_facts"]})
    return out


def validate(rows: list[dict]) -> list[str]:
    errs = []
    texts = corpus_texts()
    all_text = "\n".join(t for ts in texts.values() for t in ts)
    n = Counter((r["split"], r["type"]) for r in rows)
    if len(rows) < 100:
        errs.append(f"only {len(rows)} questions")
    if sum(v for (s, _), v in n.items() if s == "dev") != 40 or sum(v for (s, _), v in n.items() if s == "test") != 60:
        errs.append(f"split sizes wrong: {dict(n)}")
    ans = sum(v for (_, t), v in n.items() if t == "answerable") / len(rows)
    if not 0.65 <= ans <= 0.75:
        errs.append(f"answerable share {ans:.2f}")
    if len({r["id"] for r in rows}) != len(rows) or len({r["question"] for r in rows}) != len(rows):
        errs.append("duplicate ids or questions")
    for r in rows:
        if r["type"] == "answerable":
            gold_texts = []
            for g in r["gold_sources"]:
                if g["source"] not in texts:
                    errs.append(f"{r['id']}: gold source missing: {g['source']}")
                    continue
                pages = texts[g["source"]]
                if g.get("page") is not None:
                    if not 1 <= g["page"] <= len(pages):
                        errs.append(f"{r['id']}: page {g['page']} out of range for {g['source']}")
                        continue
                    gold_texts.append(pages[g["page"] - 1])
                else:
                    gold_texts.extend(pages)
            for f in r["key_facts"]:
                if not any(fact_present(f, t) for t in gold_texts):
                    errs.append(f"{r['id']}: key fact {f!r} not found in its gold sources")
            if not r["key_facts"]:
                errs.append(f"{r['id']}: no key facts")
    probes = {q: p for q, p in UNANSWERABLE}
    norm_all = normalize(all_text)
    for r in rows:
        if r["type"] == "unanswerable":
            for p in probes.get(r["question"], []):
                if normalize(p) in norm_all:
                    errs.append(f"{r['id']}: absence probe {p!r} occurs in the corpus")
    return errs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate the existing questions.jsonl only")
    args = ap.parse_args(argv)
    if args.check:
        rows = [json.loads(line) for line in OUT.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        rows = build()
    errs = validate(rows)
    if errs:
        print("VALIDATION FAILED:")
        for e in errs:
            print("  -", e)
        return 1
    if not args.check:
        OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    c = Counter((r["split"], r["category"]) for r in rows)
    print(f"{len(rows)} questions OK ->", OUT if not args.check else "(checked)")
    for split in ("dev", "test"):
        print(split, {k[1]: v for k, v in sorted(c.items()) if k[0] == split})
    return 0


if __name__ == "__main__":
    sys.exit(main())
