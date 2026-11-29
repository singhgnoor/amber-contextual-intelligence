"""The real LettuceDetect model. Skipped unless the model is already in the local HuggingFace cache
(first download: `uv run amber-site models-check --download`)."""

from __future__ import annotations

import pytest

from amber_site.rag.grounding.lettuce import DEFAULT_MODEL


def _cached() -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
        return isinstance(try_to_load_from_cache(DEFAULT_MODEL, "config.json"), str)
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _cached(), reason="LettuceDetect model not in the local HuggingFace cache")


def test_real_detector_flags_changed_rating():
    from amber_site.rag.grounding.checker import GroundingChecker
    from amber_site.rag.grounding.lettuce import get_detector
    from amber_site.rag.grounding.types import Source

    src = [Source("1", "Switchboards shall have a short-circuit current rating of not less than 50 kA symmetrical at 480 V.")]
    checker = GroundingChecker(get_detector())
    good = checker.check("What SCCR do switchboards need?", "Switchboards need at least 50 kA SCCR [1].", src)
    bad = checker.check("What SCCR do switchboards need?", "Switchboards need at least 35 kA SCCR [1].", src)
    assert good.sentences[0].verdict == "supported"
    assert bad.sentences[0].verdict == "unsupported"
