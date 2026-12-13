"""Voltage drop, single- and three-phase."""

from __future__ import annotations

import math

import pytest

from stormsim.fieldcalc import FieldCalcError, voltage_drop


def test_single_phase_resistive_hand_worked():
    # 1-ph, 50 A, 200 ft one way, R = 0.2 ohm/kft, pf 1, 240 V
    # VD = 2 * 50 * 0.2 * 200 / 1000 = 4000 / 1000 = 4.0 V
    # %  = 4 / 240 * 100 = 1.6667 %
    r = voltage_drop(50, 200, 0.2, 240)
    assert r.value == pytest.approx(4.0)
    assert r.units == "V"
    assert r.extra["percent_drop"] == pytest.approx(1.667, abs=1e-3)
    assert r.extra["voltage_at_load_v"] == pytest.approx(236.0)
    assert r.extra["within_3_percent"] and r.extra["within_5_percent"]
    assert r.warnings == ()
    assert "2*50*(0.2*1 + 0*0)*200/1000 = 4 V" in r.formula


def test_three_phase_resistive_hand_worked():
    # 3-ph, 100 A, 300 ft, R = 0.1, pf 1, 480 V
    # VD = 1.7320508 * 100 * 0.1 * 300 / 1000 = 1.7320508 * 3 = 5.19615 V
    # %  = 5.19615 / 480 * 100 = 1.0825 %
    r = voltage_drop(100, 300, 0.1, 480, phases=3)
    assert r.value == pytest.approx(5.196, abs=1e-3)
    assert r.extra["percent_drop"] == pytest.approx(1.083, abs=1e-3)
    assert "sqrt(3)" in r.formula and "three-phase" in r.name


def test_reactance_and_power_factor_hand_worked():
    # 1-ph, 100 A, 250 ft, R = 0.2, X = 0.05, pf 0.8 (sin = 0.6), 240 V
    # Z_eff = 0.2*0.8 + 0.05*0.6 = 0.16 + 0.03 = 0.19 ohm/kft
    # VD = 2 * 100 * 0.19 * 250 / 1000 = 9.5 V ; % = 9.5/240*100 = 3.958 %
    r = voltage_drop(100, 250, 0.2, 240, phases=1, x_ohm_per_kft=0.05, power_factor=0.8)
    assert r.extra["effective_z_ohm_per_kft"] == pytest.approx(0.19)
    assert r.value == pytest.approx(9.5)
    assert r.extra["percent_drop"] == pytest.approx(3.958, abs=1e-3)
    # 3-5 %: warns about the 3 % branch/feeder note but not the 5 % one
    assert len(r.warnings) == 1 and "3%" in r.warnings[0]
    assert not r.extra["within_3_percent"] and r.extra["within_5_percent"]


def test_three_phase_with_reactance():
    # 3-ph, 100 A, 500 ft, R = 0.2, X = 0.05, pf 0.85, 208 V
    # sin = sqrt(1 - 0.7225) = sqrt(0.2775) = 0.526783
    # Z_eff = 0.17 + 0.05 * 0.526783 = 0.196339
    # VD = 1.7320508 * 100 * 0.196339 * 0.5 = 17.0033 V ; % = 8.1747 %
    r = voltage_drop(100, 500, 0.2, 208, phases=3, x_ohm_per_kft=0.05, power_factor=0.85)
    assert r.value == pytest.approx(17.003, abs=1e-3)
    assert r.extra["percent_drop"] == pytest.approx(8.175, abs=1e-3)
    assert len(r.warnings) == 1 and "5%" in r.warnings[0]
    assert not r.extra["within_5_percent"]


def test_three_phase_is_sqrt3_over_2_of_single_phase():
    one = voltage_drop(80, 400, 0.3, 480, phases=1).value
    three = voltage_drop(80, 400, 0.3, 480, phases=3).value
    assert three / one == pytest.approx(math.sqrt(3) / 2, rel=1e-3)


def test_reactance_ignored_at_unity_pf():
    a = voltage_drop(50, 200, 0.2, 240, x_ohm_per_kft=0.0)
    b = voltage_drop(50, 200, 0.2, 240, x_ohm_per_kft=0.5)
    assert a.value == pytest.approx(b.value)


@pytest.mark.parametrize("current, expect_warnings", [
    (90, 0),    # 2*90*0.2*200/1000 = 7.2 V = 3.0 % exactly -> within 3 %
    (91, 1),    # 7.28 V = 3.033 %
    (150, 1),   # 12 V = 5.0 % exactly -> 3 % note only
    (151, 1),   # 12.08 V = 5.033 % -> the 5 % warning replaces the 3 % one
])
def test_percent_thresholds(current, expect_warnings):
    r = voltage_drop(current, 200, 0.2, 240)
    assert len(r.warnings) == expect_warnings
    if current == 151:
        assert "5%" in r.warnings[0]


def test_reference_mentions_nec_notes():
    r = voltage_drop(50, 200, 0.2, 240)
    assert "NEC" in r.reference and "3%" in r.reference and "5%" in r.reference


def test_drop_larger_than_supply_is_rejected():
    # 2 * 1000 * 1 * 1000 / 1000 = 2000 V on a 120 V circuit is nonsense input
    with pytest.raises(FieldCalcError, match="not less than the nominal"):
        voltage_drop(1000, 1000, 1.0, 120)


@pytest.mark.parametrize("kwargs", [
    {"current_a": 0}, {"current_a": -5}, {"length_ft": 0}, {"r_ohm_per_kft": 0},
    {"nominal_v": 0}, {"nominal_v": math.nan}, {"x_ohm_per_kft": -0.1}, {"power_factor": 0},
    {"power_factor": 1.2}, {"power_factor": -0.5}, {"phases": 2}, {"length_ft": math.inf},
    {"current_a": "50"},
])
def test_invalid_inputs(kwargs):
    base = {"current_a": 50, "length_ft": 200, "r_ohm_per_kft": 0.2, "nominal_v": 240}
    base.update(kwargs)
    with pytest.raises(FieldCalcError):
        voltage_drop(**base)
