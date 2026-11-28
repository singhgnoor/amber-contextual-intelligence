"""FR-6 privacy: loopback-only config (AC-7.1), network guard (AC-7.2), env hardening, docs."""

import ast
import json
import os
import socket
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

from rag_assistant.config import load_config
from rag_assistant.privacy import NetworkBlocked, harden_env, hf_model_cached, network_guard

from conftest import ollama_models_or_skip, make_test_config

ROOT = Path(__file__).resolve().parents[1]


# AC-7.1 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("section", ["llm", "embeddings", "eval"])
@pytest.mark.parametrize("url", [
    "http://10.0.0.5:11434", "http://192.168.1.20:11434", "https://api.example.com",
    "http://127.0.0.1.evil.com:11434", "http://0.0.0.0:11434", "http://ollama.local:11434",
])
def test_non_loopback_base_url_rejected(section, url):
    with pytest.raises(ValueError, match="not a loopback address"):
        load_config(overrides={section: {"base_url": url}})


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"])
def test_loopback_base_url_ok(url):
    cfg = load_config(overrides={"llm": {"base_url": url}, "embeddings": {"base_url": url}, "eval": {"base_url": url}})
    assert cfg.llm.base_url == url


def test_cli_refuses_to_start(tmp_path):
    bad = tmp_path / "config.yaml"
    bad.write_text((ROOT / "config.yaml").read_text(encoding="utf-8").replace(
        "base_url: http://127.0.0.1:11434", "base_url: http://10.1.2.3:11434"), encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "rag_assistant.cli", "ingest", "--config", str(bad)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 2 and "refusing to start" in r.stderr


# network guard itself -----------------------------------------------------------------------
def test_guard_blocks_external_and_allows_loopback():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    attempts = []
    with network_guard(attempts):
        with pytest.raises(NetworkBlocked):
            socket.create_connection(("93.184.216.34", 80), timeout=1)
        with pytest.raises(NetworkBlocked):
            socket.getaddrinfo("example.com", 443)
        s = socket.socket()
        with pytest.raises(NetworkBlocked):
            s.connect(("8.8.8.8", 53))
        with pytest.raises(NetworkBlocked):
            s.connect_ex(("1.1.1.1", 53))
        s.close()
        c = socket.create_connection(("127.0.0.1", port), timeout=2)  # allowed
        c.close()
        socket.getaddrinfo("localhost", port)  # allowed
    srv.close()
    assert [k for k, _ in attempts] == ["create_connection", "getaddrinfo", "connect", "connect_ex"]
    # restored afterwards
    assert socket.create_connection.__module__ == "socket"


@pytest.fixture
def guard():
    attempts: list = []
    with network_guard(attempts):
        yield attempts
    assert attempts == [], f"non-loopback network attempts: {attempts}"


# AC-7.2 unit variant: the full ingest -> query -> checks path with fakes ---------------------
def test_full_path_under_guard(guard, tmp_path, good_docs, cfg):
    from rag_assistant.generate import RAGPipeline
    from rag_assistant.grounding.checker import GroundingChecker
    from rag_assistant.grounding.lettuce import StubDetector
    from rag_assistant.index import build_index, get_or_build_index
    from rag_assistant.retrieval import DenseRetriever

    from fakes import FakeChat, KeywordEmbeddings

    emb = KeywordEmbeddings()
    build_index(cfg, emb, index_dir=tmp_path / "idx", docs_dir=good_docs)
    st = get_or_build_index(cfg, emb, index_dir=tmp_path / "idx", docs_dir=good_docs)  # reload path
    checker = GroundingChecker(cfg.grounding, StubDetector(), emb)
    llm = FakeChat(["Foo CLI requires Python 3.11 or newer on Windows [S1]."])
    ans = RAGPipeline(cfg, DenseRetriever(st.vectorstore, emb), llm, checker).ask(
        "Which Python version does Foo CLI require on Windows?")
    assert ans.status in ("answered", "answered_flagged") and ans.verification is not None


def test_app_under_guard(guard):
    from streamlit.testing.v1 import AppTest

    from test_app import FakeServices

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.session_state["services"] = FakeServices()
    at.session_state["_base_cfg"] = make_test_config()
    at.run()
    at.text_input[0].input("How do I install it?")
    [b for b in at.button if b.label == "Ask"][0].click()
    at.run()
    assert not at.exception


# env hardening --------------------------------------------------------------------------------
def test_harden_env_sets_and_respects_existing(monkeypatch):
    for k in ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "HF_HUB_DISABLE_TELEMETRY", "RAGAS_DO_NOT_TRACK"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "already-set")
    applied = harden_env(offline_hf=False)
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false"
    assert os.environ["RAGAS_DO_NOT_TRACK"] == "true"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert os.environ["LANGSMITH_TRACING"] == "already-set" and "LANGSMITH_TRACING" not in applied


def test_hf_offline_only_when_model_cached(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    repo = "KRLabsOrg/lettucedect-base-modernbert-en-v1"
    assert not hf_model_cached(repo)
    snap = tmp_path / "models--KRLabsOrg--lettucedect-base-modernbert-en-v1" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    assert hf_model_cached(repo)
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        monkeypatch.delenv(k, raising=False)
    applied = harden_env()
    assert applied.get("HF_HUB_OFFLINE") == "1" and applied.get("TRANSFORMERS_OFFLINE") == "1"


def test_harden_env_does_not_import_hf_and_offline_takes_effect():
    """Regression test for the Phase-6 finding: the offline flag must be set before HF is imported."""
    code = textwrap.dedent("""
        import json, sys
        from rag_assistant.privacy import harden_env, hf_model_cached
        harden_env()
        before = [m for m in ("huggingface_hub", "transformers", "langchain_core") if m in sys.modules]
        cached = hf_model_cached("KRLabsOrg/lettucedect-base-modernbert-en-v1")
        import huggingface_hub.constants as c
        print(json.dumps({"before": before, "cached": cached, "offline": bool(c.HF_HUB_OFFLINE)}))
    """)
    env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=env)
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["before"] == []
    if out["cached"]:
        assert out["offline"] is True


def test_app_hardens_env_before_other_imports():
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    body = [n for n in tree.body if not isinstance(n, ast.Expr) or not isinstance(n.value, ast.Constant)]
    imports_rag = [i for i, n in enumerate(body) if isinstance(n, ast.ImportFrom) and n.module
                   and n.module.startswith("rag_assistant") and n.module != "rag_assistant.privacy"]
    call = [i for i, n in enumerate(body) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
            and getattr(n.value.func, "id", "") == "harden_env"]
    assert call and imports_rag and call[0] < imports_rag[0]


def test_streamlit_config():
    conf = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert conf["browser"]["gatherUsageStats"] is False
    assert conf["server"]["address"] == "127.0.0.1"
    assert conf["server"]["headless"] is True


# AC-7.3 ------------------------------------------------------------------------------------
def test_network_md_covers_models():
    text = (ROOT / "docs" / "NETWORK.md").read_text(encoding="utf-8")
    for item in ["pip install", "PyPI", "ollama pull", "llama3.1:8b", "llama3.2:3b", "nomic-embed-text",
                 "KRLabsOrg/lettucedect-base-modernbert-en-v1", "Granite", "Granite Guardian",
                 "tiktoken", "Streamlit", "HF_HUB_OFFLINE"]:
        assert item in text, item


# AC-7.2 integration variant: real Ollama + LettuceDetect, offline flags on -------------------
INTEGRATION_SCRIPT = textwrap.dedent(r"""
    import json, sys
    from pathlib import Path
    from rag_assistant.privacy import harden_env, network_guard
    attempts = []
    with network_guard(attempts):
        harden_env()
        sys.path.insert(0, sys.argv[3])
        from conftest import write_good_docs
        from rag_assistant.config import load_config
        from rag_assistant.factory import build_pipeline
        docs = write_good_docs(Path(sys.argv[1]))
        cfg = load_config(overrides={"paths": {"docs_dir": str(docs), "index_dir": sys.argv[2]}})
        pipe, state = build_pipeline(cfg)
        a1 = pipe.ask("Which Python version does Foo CLI require on Windows?")
        a2 = pipe.ask("What is the SLA for the paid support tier?")
    print(json.dumps({"attempts": attempts, "status": [a1.status, a2.status],
                      "verified": a1.verification is not None}))
""")


@pytest.mark.integration
def test_real_models_under_guard(tmp_path):
    from rag_assistant.envcheck import lettuce_cached

    cfg = load_config()
    ollama_models_or_skip([cfg.llm.active.model, cfg.embeddings.model])
    if not lettuce_cached(cfg.grounding.lettuce_model):
        pytest.skip("LettuceDetect model not downloaded")
    env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
    r = subprocess.run([sys.executable, "-c", INTEGRATION_SCRIPT, str(tmp_path / "docs"), str(tmp_path / "idx"),
                        str(ROOT / "tests")], capture_output=True, text=True, timeout=900, env=env)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["attempts"] == []
    assert out["status"][0] in ("answered", "answered_flagged") and out["verified"]
    assert out["status"][1] in ("not_found", "abstained_unverified")


# AC-7.2 eval variant: one question through generate_outputs + every judge, under the network guard
EVAL_SCRIPT = textwrap.dedent(r"""
    import json, shutil, sys
    from pathlib import Path
    import eval.env  # privacy env first
    import eval.blind, eval.generate_outputs, eval.judge
    tmp = Path(sys.argv[1]); tmp.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(sys.argv[2]) / "product_freeze.json", tmp / "product_freeze.json")
    for m in (eval.blind, eval.generate_outputs, eval.judge):
        m.RESULTS = tmp
    meta = eval.generate_outputs.generate("dev", ["PROD", "KW"], "guard-check", limit=1, guard=True)
    eval.blind.blind("guard-check")
    jm = eval.judge.run_judges("guard-check", ["J1", "J3", "J2"], guard=True)
    js = [json.loads(l) for l in (tmp / "judgments_guard-check.jsonl").read_text().splitlines()]
    print(json.dumps({"gen_blocked": meta["blocked_network_attempts"], "judge_blocked": jm["blocked_network_attempts"],
                      "n_outputs": meta["n_outputs"], "judges": sorted({j["judge"] for j in js})}))
""")


@pytest.mark.integration
def test_eval_path_under_guard(tmp_path):
    cfg = load_config()
    ollama_models_or_skip([cfg.llm.active.model, cfg.embeddings.model, "granite4.2:8b", "granite4.1-guardian:8b",
                           "granite-embedding:30m"])
    env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
    r = subprocess.run([sys.executable, "-c", EVAL_SCRIPT, str(tmp_path / "res"), str(ROOT / "results")],
                       capture_output=True, text=True, timeout=1800, env=env, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["gen_blocked"] == [] and out["judge_blocked"] == []
    assert out["n_outputs"] == 2 and out["judges"] == ["J1_reference", "J2_ragas", "J3_guardian"]
