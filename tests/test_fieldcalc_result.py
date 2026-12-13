"""CalcResult, validation helpers, formatting and the disclaimer."""

from __future__ import annotations

import dataclasses
import json
import math

import pytest

import stormsim.fieldcalc as fc
from stormsim.fieldcalc import DISCLAIMER, CalcResult, FieldCalcError, format_result
from stormsim.fieldcalc.result import fmt, in_range, non_negative, number, phases_arg, positive

SAMPLE = CalcResult(
    name="Test quantity",
    value=1.5,
    units="ft",
    formula="x = 1 + 0.5 = 1.5 ft",
    reference="Made up for the test",
    inputs={"a": 1.0, "b": 0.5},
    extra={"flag": True, "note": None},
    warnings=("careful",),
)


def test_field_calc_error_is_a_value_error():
    assert issubclass(FieldCalcError, ValueError)


def test_result_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        SAMPLE.value = 2.0  # type: ignore[misc]


def test_to_dict_round_trips_through_json():
    data = json.loads(json.dumps(SAMPLE.to_dict()))
    assert data == {
        "name": "Test quantity", "value": 1.5, "units": "ft", "formula": "x = 1 + 0.5 = 1.5 ft",
        "reference": "Made up for the test", "inputs": {"a": 1.0, "b": 0.5},
        "extra": {"flag": True, "note": None}, "warnings": ["careful"],
    }


def test_to_dict_returns_copies():
    d = SAMPLE.to_dict()
    d["inputs"]["a"] = 99
    assert SAMPLE.inputs["a"] == 1.0


def test_text_formatter_shows_every_part():
    text = format_result(SAMPLE)
    assert text == SAMPLE.to_text()
    for part in ["Test quantity", "Result: 1.5 ft", "x = 1 + 0.5 = 1.5 ft", "Inputs:", "a", "Also:",
                 "flag", "True", "Warnings:", "! careful", "Reference: Made up for the test"]:
        assert part in text


def test_display_value_none_and_override():
    assert dataclasses.replace(SAMPLE, value=None).display_value == "n/a"
    assert dataclasses.replace(SAMPLE, extra={"display": "avoid contact"}).display_value == "avoid contact"
    # The display key is not repeated in the "Also" section.
    assert "display" not in format_result(dataclasses.replace(SAMPLE, extra={"display": "zz"}))


def test_minimal_result_formats_without_optional_sections():
    text = format_result(CalcResult("N", 2.0, "A", "f", "r"))
    assert "Inputs:" not in text and "Also:" not in text and "Warnings:" not in text


@pytest.mark.parametrize("value, text", [
    (300, "300"), (300.0, "300"), (0.5, "0.5"), (5.625, "5.625"), (112.5, "112.5"),
    (1e6, "1000000"), (0.000123, "0.000123"), (1 / 3, "0.333333"), (-2.0, "-2"),
])
def test_fmt(value, text):
    assert fmt(value) == text


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_number_rejects_non_finite(bad):
    with pytest.raises(FieldCalcError, match="finite"):
        number("x", bad)


@pytest.mark.parametrize("bad", ["300", None, True, False, [1], object()])
def test_number_rejects_bad_types(bad):
    with pytest.raises(FieldCalcError, match="must be a number"):
        number("x", bad)


def test_number_accepts_int_and_float():
    assert number("x", 3) == 3.0 and isinstance(number("x", 3), float)
    assert number("x", -2.5) == -2.5


@pytest.mark.parametrize("bad", [0, 0.0, -1, -1e-9])
def test_positive_rejects_zero_and_negative(bad):
    with pytest.raises(FieldCalcError, match="greater than 0"):
        positive("span_ft", bad)


def test_non_negative_allows_zero():
    assert non_negative("x", 0) == 0.0
    with pytest.raises(FieldCalcError, match="0 or more"):
        non_negative("x", -0.1)


def test_in_range_bounds():
    assert in_range("pf", 1.0, 0.0, 1.0, lo_inclusive=False) == 1.0
    assert in_range("pf", 0.0, 0.0, 1.0) == 0.0
    with pytest.raises(FieldCalcError, match=r"\(0, 1\]"):
        in_range("pf", 0.0, 0.0, 1.0, lo_inclusive=False)
    with pytest.raises(FieldCalcError):
        in_range("pf", 1.01, 0.0, 1.0)


@pytest.mark.parametrize("good", [1, 3, 3.0])
def test_phases_accepts_1_and_3(good):
    assert phases_arg(good) in (1, 3)


@pytest.mark.parametrize("bad", [2, 0, "3", None, True])
def test_phases_rejects_others(bad):
    with pytest.raises(FieldCalcError, match="phases"):
        phases_arg(bad)


def test_disclaimer_is_prominent_and_in_package_docstring():
    assert DISCLAIMER.startswith("SAFETY NOTICE")
    for phrase in ["EDUCATIONAL", "stamped engineering calculations", "OSHA", "NESC", "utility"]:
        assert phrase in DISCLAIMER
    assert fc.__doc__ is not None and "SAFETY NOTICE" in fc.__doc__
    assert "must NOT replace" in " ".join(fc.__doc__.split())


def test_registry_lists_every_cli_calculation():
    assert list(fc.CALCULATIONS) == ["sag", "voltage-drop", "fault-current", "transformer", "sling", "mad"]
    for name in fc.__all__:
        assert hasattr(fc, name)
