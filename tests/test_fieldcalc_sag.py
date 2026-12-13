"""Sag and tension, checked against hand arithmetic."""

from __future__ import annotations

import math

import pytest

from stormsim.fieldcalc import FieldCalcError, sag_from_tension, tension_from_sag
from stormsim.fieldcalc.sag import SAG_RATIO_WARN


def test_sag_hand_worked():
    # 300 ft span, w = 0.5 lb/ft, H = 1000 lb
    # D = 0.5 * 300^2 / (8 * 1000) = 0.5 * 90000 / 8000 = 45000 / 8000 = 5.625 ft
    r = sag_from_tension(300, 0.5, 1000)
    assert r.value == pytest.approx(5.625)
    assert r.units == "ft"
    assert "0.5*300^2/(8*1000) = 5.625 ft" in r.formula


def test_sag_length_and_support_tension():
    # L = S + 8 D^2 / (3 S) = 300 + 8 * 31.640625 / 900 = 300 + 0.28125 = 300.28125 ft
    # T_support ~ H + w D = 1000 + 0.5 * 5.625 = 1002.8125 lb
    r = sag_from_tension(300, 0.5, 1000)
    assert r.extra["conductor_length_ft"] == pytest.approx(300.28125, abs=1e-4)
    assert r.extra["slack_ft"] == pytest.approx(0.28125, abs=1e-4)
    assert r.extra["support_tension_lb"] == pytest.approx(1002.81, abs=0.01)
    # D/S = 5.625 / 300 = 0.01875 -> below the 5% threshold, so no warning
    assert r.extra["sag_to_span_ratio"] == pytest.approx(0.01875)
    assert r.warnings == ()
    assert "catenary_sag_ft" not in r.extra


def test_tension_hand_worked_is_inverse_of_sag():
    # H = w S^2 / (8 D) = 0.5 * 90000 / (8 * 5.625) = 45000 / 45 = 1000 lb
    r = tension_from_sag(300, 0.5, 5.625)
    assert r.value == pytest.approx(1000.0)
    assert r.units == "lb"
    assert "0.5*300^2/(8*5.625) = 1000 lb" in r.formula


def test_tension_second_example():
    # 250 ft span, 1.2 lb/ft, 4 ft sag: H = 1.2 * 62500 / 32 = 75000 / 32 = 2343.75 lb
    r = tension_from_sag(250, 1.2, 4)
    assert r.value == pytest.approx(2343.75, abs=0.01)
    # L = 250 + 8 * 16 / 750 = 250 + 0.170667 = 250.170667 ft
    assert r.extra["conductor_length_ft"] == pytest.approx(250.1707, abs=1e-4)


def test_sag_second_example():
    # 150 ft span, 0.3 lb/ft, 600 lb: D = 0.3 * 22500 / 4800 = 6750 / 4800 = 1.40625 ft
    assert sag_from_tension(150, 0.3, 600).value == pytest.approx(1.40625, abs=1e-4)


@pytest.mark.parametrize("span, w, h", [(100, 0.2, 500), (300, 0.5, 1000), (600, 1.5, 4000), (75, 0.1, 50)])
def test_round_trip(span, w, h):
    sag = sag_from_tension(span, w, h).value
    assert tension_from_sag(span, w, sag).value == pytest.approx(h, rel=1e-3)


def test_large_sag_ratio_warns_and_reports_catenary():
    # 300 ft span, w = 0.5, D = 40 ft -> D/S = 0.1333 > 0.05
    # H = 0.5 * 90000 / 320 = 140.625 lb
    r = tension_from_sag(300, 0.5, 40)
    assert r.value == pytest.approx(140.625, abs=0.01)
    assert len(r.warnings) == 1 and "catenary" in r.warnings[0]
    # Exact catenary sag (H/w)(cosh(wS/2H) - 1) is a bit larger than the parabola's 40 ft.
    h = 0.5 * 300**2 / (8 * 40)
    expected = (h / 0.5) * (math.cosh(0.5 * 300 / (2 * h)) - 1)
    assert r.extra["catenary_sag_ft"] == pytest.approx(expected, abs=1e-3)
    assert r.extra["catenary_sag_ft"] > 40


def test_threshold_is_exclusive():
    # D/S exactly 0.05: 100 ft span, 5 ft sag -> no warning; slightly more -> warning
    assert SAG_RATIO_WARN == 0.05
    assert tension_from_sag(100, 0.5, 5.0).warnings == ()
    assert tension_from_sag(100, 0.5, 5.01).warnings


def test_parabola_close_to_catenary_at_threshold():
    # At D/S = 0.05 the parabolic sag error is about (4*0.05)^2/12 = 0.33 %.
    r = tension_from_sag(100, 0.5, 5.01)
    assert r.extra["catenary_sag_ft"] == pytest.approx(5.01, rel=0.005)


def test_inputs_recorded():
    r = sag_from_tension(300, 0.5, 1000)
    assert r.inputs == {"span_ft": 300.0, "weight_lb_per_ft": 0.5, "tension_lb": 1000.0}
    assert "Parabolic" in r.reference


@pytest.mark.parametrize("args", [
    (0, 0.5, 1000), (-300, 0.5, 1000), (300, 0, 1000), (300, -0.5, 1000), (300, 0.5, 0),
    (300, 0.5, -1000), (math.nan, 0.5, 1000), (300, math.inf, 1000), (300, 0.5, -math.inf),
    ("300", 0.5, 1000), (300, None, 1000),
])
def test_sag_invalid_inputs(args):
    with pytest.raises(FieldCalcError):
        sag_from_tension(*args)


@pytest.mark.parametrize("args", [(300, 0.5, 0), (300, 0.5, -2), (300, 0.5, math.nan), (0, 0.5, 5)])
def test_tension_invalid_inputs(args):
    with pytest.raises(FieldCalcError):
        tension_from_sag(*args)
