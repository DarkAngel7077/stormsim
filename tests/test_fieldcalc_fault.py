"""Bolted secondary fault current (infinite bus)."""

from __future__ import annotations

import math

import pytest

from stormsim.fieldcalc import FieldCalcError, fault_current


def test_three_phase_hand_worked():
    # 500 kVA, 480 V, 5.75 %Z
    # I_FL = 500000 / (1.7320508 * 480) = 500000 / 831.3844 = 601.407 A
    # I_sc = 601.407 / 0.0575 = 10459.2 A
    r = fault_current(500, 480, 5.75, phases=3)
    assert r.extra["full_load_amps"] == pytest.approx(601.41, abs=0.01)
    assert r.value == pytest.approx(10459.2, abs=0.1)
    assert r.extra["fault_current_ka"] == pytest.approx(10.459, abs=1e-3)
    assert r.units == "A"
    assert "sqrt(3)*480" in r.formula


def test_single_phase_hand_worked():
    # 50 kVA, 240 V, 2 %Z
    # I_FL = 50000 / 240 = 208.333 A ; I_sc = 208.333 / 0.02 = 10416.7 A
    r = fault_current(50, 240, 2.0, phases=1)
    assert r.extra["full_load_amps"] == pytest.approx(208.33, abs=0.01)
    assert r.value == pytest.approx(10416.7, abs=0.1)
    assert "kVA*1000/V = 50*1000/240" in r.formula
    assert any("center-tapped" in w for w in r.warnings)


def test_three_phase_208v():
    # 75 kVA, 208 V, 3 %Z: I_FL = 75000/(1.7320508*208) = 75000/360.2666 = 208.18 A
    # I_sc = 208.18/0.03 = 6939.4 A
    r = fault_current(75, 208, 3.0)
    assert r.extra["full_load_amps"] == pytest.approx(208.18, abs=0.01)
    assert r.value == pytest.approx(6939.4, abs=0.2)


def test_multiple_of_full_load_is_100_over_z():
    # 100 / 4 = 25x
    assert fault_current(300, 480, 4.0).extra["multiple_of_full_load"] == pytest.approx(25.0)


def test_upper_bound_assumption_always_stated():
    r = fault_current(500, 480, 5.75)
    assert any("infinite" in w and "UPPER BOUND" in w for w in r.warnings)
    assert "Upper bound" in r.reference
    assert "infinite bus" in r.name


def test_lower_impedance_means_more_fault_current():
    assert fault_current(500, 480, 2).value > fault_current(500, 480, 5.75).value


@pytest.mark.parametrize("z, unusual", [(0.5, True), (1.0, False), (5.75, False), (10, False), (12, True)])
def test_unusual_impedance_warning(z, unusual):
    r = fault_current(500, 480, z)
    assert any("outside" in w for w in r.warnings) is unusual


@pytest.mark.parametrize("args", [
    (0, 480, 5), (-500, 480, 5), (500, 0, 5), (500, -480, 5), (500, 480, 0), (500, 480, -1),
    (500, 480, 101), (math.nan, 480, 5), (500, math.inf, 5), (500, 480, 5, 2),
])
def test_invalid_inputs(args):
    with pytest.raises(FieldCalcError):
        fault_current(*args)
