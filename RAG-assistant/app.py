"""Streamlit entry point for the main product: `streamlit run app.py`."""

import logging

# Privacy env vars (HF offline mode, no LangSmith tracing) must be set before
# huggingface_hub / transformers / langchain are imported anywhere.
from rag_assistant.privacy import harden_env

harden_env()

from rag_assistant.ui import main  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for _noisy in ("faiss", "httpx", "httpcore", "watchdog"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

main()
