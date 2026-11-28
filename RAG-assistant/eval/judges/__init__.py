"""Evaluation judges. None of them uses LettuceDetect or any product component (PROTOCOL §4)."""

LABELS = ("correct_abstention", "over_refusal", "faithful", "hallucinated")


def abstention_label(item: dict) -> str | None:
    """PROTOCOL §5: shared abstention rule. None if the output is not an abstention."""
    if not item["abstention"]:
        return None
    return "over_refusal" if item["answerable"] else "correct_abstention"
