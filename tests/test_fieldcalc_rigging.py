"""Sling leg tension and angle limits."""

from __future__ import annotations

import math

import pytest

from stormsim.fieldcalc import FieldCalcError, sling_tension


def test_two_legs_at_60_hand_worked():
    # 2000 lb, 2 legs, 60 deg: factor = 1/sin 60 = 1/0.866025 = 1.154701
    # T = (2000/2) * 1.154701 = 1154.7 lb
    r = sling_tension(2000, 60)
    assert r.extra["angle_factor"] == pytest.approx(1.1547, abs=1e-4)
    assert r.value == pytest.approx(1154.7, abs=0.1)
    assert r.units == "lb"
    assert r.warnings == ()
    assert "(2000/2)*1.1547 = 1154.7 lb" in r.formula


@pytest.mark.parametrize("angle, factor", [
    (90, 1.0),          # 1/sin 90 = 1
    (60, 1.1547),       # 1/0.8660
    (45, 1.4142),       # 1/0.7071
    (30, 2.0),          # 1/0.5
])
def test_angle_factors(angle, factor):
    assert sling_tension(1000, angle).extra["angle_factor"] == pytest.approx(factor, abs=1e-4)


def test_vertical_single_leg():
    # 1 leg, 90 deg: T = 1500 / 1 / 1 = 1500 lb
    r = sling_tension(1500, 90, legs=1)
    assert r.value == pytest.approx(1500.0)
    assert r.extra["horizontal_force_per_leg_lb"] == pytest.approx(0.0, abs=0.1)


def test_30_degrees_is_allowed_but_warns():
    # 30 deg: (1000/2)/0.5 = 1000 lb per leg
    r = sling_tension(1000, 30)
    assert r.value == pytest.approx(1000.0)
    assert any("below 45" in w for w in r.warnings)


@pytest.mark.parametrize("angle", [29.99, 20, 10, 0, -5])
def test_below_30_rejected(angle):
    with pytest.raises(FieldCalcError, match="30-degree minimum|30"):
        sling_tension(1000, angle)


@pytest.mark.parametrize("angle, warns", [(44.9, True), (45, False), (50, False), (89, False)])
def test_45_degree_warning_boundary(angle, warns):
    assert any("below 45" in w for w in sling_tension(1000, angle).warnings) is warns


@pytest.mark.parametrize("angle", [90.01, 95, 120, 180])
def test_above_90_rejected(angle):
    with pytest.raises(FieldCalcError, match="90"):
        sling_tension(1000, angle)


def test_wll_within_capacity():
    # T = 1154.7 lb vs 2000 lb WLL: load factor 0.57735
    r = sling_tension(2000, 60, wll_lb=2000)
    assert r.extra["load_factor"] == pytest.approx(0.5774, abs=1e-4)
    assert r.extra["percent_of_wll"] == pytest.approx(57.74, abs=0.01)
    assert r.extra["within_rated_capacity"] is True
    assert "load factor" in r.formula


def test_wll_over_capacity():
    # 4000 lb, 2 legs, 45 deg: T = 2000 * 1.41421 = 2828.4 lb vs 2500 WLL -> 1.1314
    r = sling_tension(4000, 45, wll_lb=2500)
    assert r.value == pytest.approx(2828.4, abs=0.1)
    assert r.extra["load_factor"] == pytest.approx(1.1314, abs=1e-4)
    assert r.extra["within_rated_capacity"] is False
    assert any("OVER CAPACITY" in w for w in r.warnings)


def test_exactly_at_wll_is_within_capacity():
    # 2000 lb, 2 legs, 90 deg -> 1000 lb per leg vs 1000 lb WLL
    assert sling_tension(2000, 90, wll_lb=1000).extra["within_rated_capacity"] is True


def test_four_leg_bridle_warns_about_load_sharing():
    # 4 legs at 60: (4000/4) * 1.1547 = 1154.7 lb, but warn that 2 legs may carry it
    r = sling_tension(4000, 60, legs=4)
    assert r.value == pytest.approx(1154.7, abs=0.1)
    assert any("two legs" in w for w in r.warnings)
    assert sling_tension(4000, 60, legs=2).value == pytest.approx(2309.4, abs=0.1)


@pytest.mark.parametrize("legs", [0, 5, 2.5, True, "2"])
def test_bad_leg_counts(legs):
    with pytest.raises(FieldCalcError, match="legs"):
        sling_tension(1000, 60, legs=legs)


def test_single_leg_must_be_vertical():
    with pytest.raises(FieldCalcError, match="single-leg"):
        sling_tension(1000, 60, legs=1)


@pytest.mark.parametrize("kwargs", [
    {"load_lb": 0}, {"load_lb": -1}, {"load_lb": math.nan}, {"angle_deg": math.nan},
    {"angle_deg": math.inf}, {"wll_lb": 0}, {"wll_lb": -100},
])
def test_invalid_inputs(kwargs):
    base = {"load_lb": 1000, "angle_deg": 60}
    base.update(kwargs)
    with pytest.raises(FieldCalcError):
        sling_tension(**base)
