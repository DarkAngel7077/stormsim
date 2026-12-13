"""Transformer sizing, standard-size rounding and full-load amps."""

from __future__ import annotations

import math

import pytest

from stormsim.fieldcalc import (
    STANDARD_KVA_1PH, STANDARD_KVA_3PH, FieldCalcError, next_standard_size, size_transformer,
)
from stormsim.fieldcalc.transformer import full_load_amps


def test_single_phase_hand_worked():
    # 40 kW * 0.8 / 0.9 * (1 + 25/100) = 32 / 0.9 * 1.25 = 35.556 * 1.25 = 44.444 kVA -> 50 kVA
    # I_sec = 50000 / 240 = 208.33 A ; I_pri = 50000 / 7200 = 6.944 A
    r = size_transformer(40, 240, phases=1, power_factor=0.9, demand_factor=0.8, growth_pct=25, primary_v=7200)
    assert r.extra["required_kva"] == pytest.approx(44.444, abs=1e-3)
    assert r.value == 50
    assert r.units == "kVA"
    assert r.extra["secondary_full_load_amps"] == pytest.approx(208.33, abs=0.01)
    assert r.extra["primary_full_load_amps"] == pytest.approx(6.944, abs=1e-3)
    # loading = 44.444 / 50 = 88.89 %
    assert r.extra["loading_pct"] == pytest.approx(88.89, abs=0.01)


def test_three_phase_hand_worked():
    # 200 kW, pf 0.85, df 1, no growth: 200 / 0.85 = 235.29 kVA -> 300 kVA
    # I_sec = 300000 / (1.7320508 * 480) = 360.84 A
    # I_pri = 300000 / (1.7320508 * 12470) = 13.890 A
    r = size_transformer(200, 480, phases=3, power_factor=0.85, primary_v=12470)
    assert r.extra["required_kva"] == pytest.approx(235.294, abs=1e-3)
    assert r.value == 300
    assert r.extra["secondary_full_load_amps"] == pytest.approx(360.84, abs=0.01)
    assert r.extra["primary_full_load_amps"] == pytest.approx(13.890, abs=1e-3)
    assert "sqrt(3)" in r.formula


def test_defaults_pf_09_no_primary():
    # 20 kW / 0.9 = 22.22 kVA -> 25 kVA (1-ph); no primary amps without primary_v
    r = size_transformer(20, 240)
    assert r.value == 25
    assert "primary_full_load_amps" not in r.extra
    assert r.inputs["primary_v"] is None


@pytest.mark.parametrize("required, phases, expected", [
    (4.0, 1, 5), (5.0, 1, 5), (5.01, 1, 10), (26, 1, 37.5), (37.5, 1, 37.5), (100.1, 1, 167),
    (168, 1, 250), (499, 1, 500), (10, 3, 15), (75, 3, 75), (76, 3, 112.5), (113, 3, 150),
    (501, 3, 750), (2500, 3, 2500),
])
def test_next_standard_size(required, phases, expected):
    assert next_standard_size(required, phases) == expected


def test_standard_lists_are_sorted_and_as_documented():
    assert list(STANDARD_KVA_1PH) == sorted(STANDARD_KVA_1PH)
    assert list(STANDARD_KVA_3PH) == sorted(STANDARD_KVA_3PH)
    assert STANDARD_KVA_1PH == (5, 10, 15, 25, 37.5, 50, 75, 100, 167, 250, 333, 500)
    assert STANDARD_KVA_3PH[:11] == (15, 30, 45, 75, 112.5, 150, 225, 300, 500, 750, 1000)


@pytest.mark.parametrize("required, phases", [(500.1, 1), (2600, 3)])
def test_too_big_for_table(required, phases):
    with pytest.raises(FieldCalcError, match="exceeds the largest"):
        next_standard_size(required, phases)


def test_single_vs_three_phase_choose_from_different_lists():
    # 100 kW / 1.0 = 100 kVA: 1-ph list has 100, 3-ph list jumps 75 -> 112.5
    assert size_transformer(100, 240, phases=1, power_factor=1.0).value == 100
    assert size_transformer(100, 480, phases=3, power_factor=1.0).value == 112.5


def test_full_load_amps():
    # 1-ph 25 kVA at 240 V: 25000/240 = 104.17 A ; 3-ph 75 kVA at 208 V: 208.18 A
    assert full_load_amps(25, 240, 1) == pytest.approx(104.1667, abs=1e-3)
    assert full_load_amps(75, 208, 3) == pytest.approx(208.18, abs=0.01)


def test_tight_loading_warning():
    # 24 kW / 1.0 = 24 kVA -> 25 kVA at 96 % loading
    r = size_transformer(24, 240, power_factor=1.0)
    assert r.value == 25 and any("headroom" in w for w in r.warnings)


def test_swapped_voltages_warning():
    r = size_transformer(20, 7200, primary_v=240)
    assert any("swapped" in w for w in r.warnings)


@pytest.mark.parametrize("kwargs", [
    {"load_kw": 0}, {"load_kw": -10}, {"load_kw": math.nan}, {"secondary_v": 0},
    {"power_factor": 0}, {"power_factor": 1.1}, {"demand_factor": 0}, {"demand_factor": 1.5},
    {"growth_pct": -5}, {"primary_v": 0}, {"phases": 2}, {"load_kw": 1000},
])
def test_invalid_inputs(kwargs):
    base = {"load_kw": 40, "secondary_v": 240}
    base.update(kwargs)
    with pytest.raises(FieldCalcError):
        size_transformer(**base)
