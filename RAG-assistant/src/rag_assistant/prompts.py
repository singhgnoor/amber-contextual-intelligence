"""System and user prompt templates (shared with the keyword assistant)."""

from __future__ import annotations

from typing import Protocol

from langchain_core.documents import Document
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

NOT_FOUND_SENTINEL = "I could not find the answer in the provided documents."

_RULES = [
    "Use only information stated in the context blocks. Do not use prior knowledge.",
    "After every sentence that states a fact, cite the block(s) that support it, like [S2] or [S1][S3]. "
    "Only cite labels that appear in the context.",
    f"If the context does not contain the answer, reply exactly with: {NOT_FOUND_SENTINEL}",
    "If the context only partly answers the question, answer that part and say explicitly what is missing.",
    "Never invent filenames, page numbers, commands, numbers, versions or APIs.",
    "Be concise.",
]
STRICT_RULE = "Only state facts quoted or directly paraphrased from the context; omit anything else."

_FORMAT = """Answer format (placeholders, not content):
<first factual sentence> [S1]. <second factual sentence> [S2][S3].
Put the citation at the end of each sentence it supports, not in a list at the end of the answer."""


def system_prompt(strict: bool = False) -> str:
    rules = _RULES + ([STRICT_RULE] if strict else [])
    numbered = "\n".join(f"{i}. {r}" for i, r in enumerate(rules, 1))
    return ("You are a documentation assistant. You answer questions using ONLY the context blocks "
            "provided by the user. Each block starts with a label such as [S1].\n\n"
            f"Rules:\n{numbered}\n\n{_FORMAT}")


SYSTEM_PROMPT = system_prompt()


class LabelledChunk(Protocol):
    label: str
    doc: Document


def block_header(label: str, doc: Document) -> str:
    md = doc.metadata
    page = md.get("page") if md.get("page") is not None else "-"
    if md.get("start_line") is not None:
        lines = f"{md['start_line']}-{md['end_line']}"
    else:
        lines = "-"
    return f"[{label}] (file: {md.get('filename', '?')}, page: {page}, lines: {lines})"


def format_context(chunks: list[LabelledChunk]) -> str:
    return "\n\n".join(f"{block_header(c.label, c.doc)}\n{c.doc.page_content}" for c in chunks)


def user_prompt(question: str, chunks: list[LabelledChunk]) -> str:
    return f"Context:\n\n{format_context(chunks)}\n\nQuestion: {question}\n\nAnswer (with [S#] citations):"


def build_messages(question: str, chunks: list[LabelledChunk], strict: bool = False) -> list[BaseMessage]:
    return [SystemMessage(content=system_prompt(strict)), HumanMessage(content=user_prompt(question, chunks))]


def estimate_tokens(messages: list[BaseMessage]) -> int:
    """chars/4 estimate of prompt size (PRD §7.3 step 5)."""
    return sum(len(str(m.content)) for m in messages) // 4 + 16
