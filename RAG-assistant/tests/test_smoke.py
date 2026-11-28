import rag_assistant
from rag_assistant.config import load_config


def test_version():
    assert rag_assistant.__version__


def test_config_loads():
    cfg = load_config()
    assert cfg.llm.active.model == "llama3.1:8b"
    assert cfg.llm.active.num_ctx <= 4096
