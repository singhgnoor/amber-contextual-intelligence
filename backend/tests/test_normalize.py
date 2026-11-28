import pytest

from amber_site.normalize import compare_codes, norm_code, parse_value, simplify_text, words_to_numbers
from amber_site.vocab import canonical_attribute, convert


@pytest.mark.parametrize("raw,expected", [("DB-3C", "DB3C"), ("db 3c", "DB3C"), ("26 24 13 §2.3.C", "26241323C"),
                                          ("PO-1042", "PO1042"), ("", "")])
def test_norm_code(raw, expected):
    assert norm_code(raw) == expected


@pytest.mark.parametrize("spoken,value,unit", [
    ("thirty-five K A", 35, "kA"), ("the 35kA board", 35, "kA"), ("35 kay", 35, "kA"),
    ("twenty metres of conduit", 20, "m"), ("one point two metre", 1.2, "m"), ("a hundred and twenty m", 120, "m"),
    ("50 kA symmetrical", 50, "kA")])
def test_spoken_values(spoken, value, unit):
    pv = parse_value(spoken, unit)
    assert pv is not None and pv.value == pytest.approx(value) and pv.unit == unit


def test_parse_value_prefers_expected_unit():
    pv = parse_value("twenty metres more of the 25 mm conduit", "m")
    assert pv.value == 20 and pv.unit == "m"
    assert parse_value("about three weeks", "kA") is None  # a bare number is never silently a kA value
    assert parse_value("set it to 35", "kA") is None
    assert parse_value("set it to 35", "kA", allow_unitless=True).value == 35


def test_words_to_numbers_keeps_plain_text():
    assert words_to_numbers("take a look at that panel") == "take a look at that panel"


def test_code_comparison_levels():
    assert compare_codes("BL-CR160", "BL-CR160").method == "exact"
    assert compare_codes("bl cr160", "BL-CR160").method == "normalized"
    assert compare_codes("8L-CR16O", "BL-CR160").method == "ocr"  # 8/B and O/0 confusions
    assert compare_codes("BL-CR120", "BL-CR160").method == "fuzzy"  # a different model, one char off
    assert compare_codes("XYZ-1", "BL-CR160").method == "none"


@pytest.mark.parametrize("name", ["SCCR", "interrupting rating (AIC)", "kA rating", "short-circuit current rating", "sccr_kA"])
def test_attribute_synonyms(name):
    assert canonical_attribute(name) == "sccr_kA"


def test_unknown_attribute_is_none():
    assert canonical_attribute("paint colour") is None


def test_units():
    assert convert(35000, "A", "kA") == 35
    assert convert(1, "kA", "m") is None


def test_simplify_text():
    assert simplify_text("We'll take the 35 kA switchboard!") == "we ll take the 35ka switchboard"


def test_ground_value_converts_units():
    from amber_site.grounding import ground_value
    spans = {"S1": {"text": "The working clearance drops to nine hundred millimetres because of the column."}}
    g, pv = ground_value("900 mm", {"span_id": "S1", "quote": "drops to nine hundred millimetres"}, spans, "m")
    assert g.ok and pv.value == 900 and pv.unit == "mm"
    g, pv = ground_value("0.9 m", {"span_id": "S1", "quote": "drops to nine hundred millimetres"}, spans, "m")
    assert g.ok and pv.unit == "mm"
    g, _ = ground_value("800 mm", {"span_id": "S1", "quote": "drops to nine hundred millimetres"}, spans, "m")
    assert not g.ok and "not in the recording" in g.reason
