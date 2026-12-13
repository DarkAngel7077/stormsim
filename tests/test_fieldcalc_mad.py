"""Educational minimum approach distance lookup."""

from __future__ import annotations

import math

import pytest

from stormsim.fieldcalc import MAD_TABLE, FieldCalcError, minimum_approach_distance
from stormsim.fieldcalc.mad import find_tier, table_rows


# Every row of 29 CFR 1910.269 Table R-6 "Alternative Minimum Approach Distances for
# Voltages of 72.5 kV and Less" (identical to 1926.960 Table V-5), typed in from the
# eCFR text (current as of 2026-12-01), NOT copied from mad.py:
# (tier, p-g m, p-g ft, p-p m, p-p ft); None = "Avoid Contact".
OFFICIAL_TABLE_R6 = [
    ("0.050 to 0.300 kV", None, None, None, None),
    ("0.301 to 0.750 kV", 0.33, 1.09, 0.33, 1.09),
    ("0.751 to 5.0 kV", 0.63, 2.07, 0.63, 2.07),
    ("5.1 to 15.0 kV", 0.65, 2.14, 0.68, 2.24),
    ("15.1 to 36.0 kV", 0.77, 2.53, 0.89, 2.92),
    ("36.1 to 46.0 kV", 0.84, 2.76, 0.98, 3.22),
    ("46.1 to 72.5 kV", 1.00, 3.29, 1.20, 3.94),
]


def test_table_matches_official_table_r6_exactly():
    actual = [
        (t.label, t.phase_to_ground_m, t.phase_to_ground_ft, t.phase_to_phase_m, t.phase_to_phase_ft)
        for t in MAD_TABLE
    ]
    assert actual == OFFICIAL_TABLE_R6


@pytest.mark.parametrize("kv, tier, p2p_ft, p2g_ft", [
    (0.12, "0.050 to 0.300 kV", None, None),
    (0.48, "0.301 to 0.750 kV", 1.09, 1.09),
    (2.4, "0.751 to 5.0 kV", 2.07, 2.07),
    (12.47, "5.1 to 15.0 kV", 2.24, 2.14),
    (24.94, "15.1 to 36.0 kV", 2.92, 2.53),
    (34.5, "15.1 to 36.0 kV", 2.92, 2.53),
    (46, "36.1 to 46.0 kV", 3.22, 2.76),
    (69, "46.1 to 72.5 kV", 3.94, 3.29),
])
def test_common_voltages(kv, tier, p2p_ft, p2g_ft):
    r = minimum_approach_distance(kv)
    assert r.extra["tier"] == tier
    assert r.value == p2p_ft
    assert r.extra["qualified_phase_to_phase_ft"] == p2p_ft
    assert r.extra["qualified_phase_to_ground_ft"] == p2g_ft
    assert r.extra["unqualified_ft"] == 10.0


@pytest.mark.parametrize("kv, tier", [
    (0.05, "0.050 to 0.300 kV"),      # lowest bound is inclusive
    (0.3, "0.050 to 0.300 kV"),       # upper bounds are inclusive
    (0.3001, "0.301 to 0.750 kV"),
    (0.75, "0.301 to 0.750 kV"),
    (0.7501, "0.751 to 5.0 kV"),
    (5.0, "0.751 to 5.0 kV"),
    (5.01, "5.1 to 15.0 kV"),
    (15.0, "5.1 to 15.0 kV"),
    (15.01, "15.1 to 36.0 kV"),
    (36.0, "15.1 to 36.0 kV"),
    (36.01, "36.1 to 46.0 kV"),
    (46.01, "46.1 to 72.5 kV"),
    (72.5, "46.1 to 72.5 kV"),
])
def test_tier_boundaries(kv, tier):
    assert find_tier(kv).label == tier


@pytest.mark.parametrize("kv", [0.049, 0.001, 72.51, 115, 230, 500])
def test_out_of_range_raises(kv):
    with pytest.raises(FieldCalcError, match="table|72.5"):
        minimum_approach_distance(kv)


@pytest.mark.parametrize("kv", [0, -12.47, math.nan, math.inf, "12.47"])
def test_invalid_inputs(kv):
    with pytest.raises(FieldCalcError):
        minimum_approach_distance(kv)


def test_avoid_contact_tier():
    r = minimum_approach_distance(0.24)
    assert r.value is None
    assert r.extra["qualified_rule"] == "avoid contact"
    assert "avoid contact" in r.display_value
    assert "avoid contact" in r.formula


def test_never_for_field_use_warning_always_present():
    for kv in (0.12, 12.47, 69):
        r = minimum_approach_distance(kv)
        assert any("NEVER USE THIS FOR LIVE FIELD DECISIONS" in w for w in r.warnings)
        assert "EDUCATIONAL" in r.name


def test_reference_cites_osha_and_snapshot_caveat():
    ref = minimum_approach_distance(12.47).reference
    for phrase in ["1910.269", "Table R-6", "Alternative Minimum Approach Distances", "1926.960",
                   "Table V-5", "1910.333", "eCFR", "EDUCATIONAL SNAPSHOT", "verify"]:
        assert phrase in ref
    # Table R-3 / V-2 are the equation tables, not this one.
    assert "V-2" not in ref and "AC Live-Line Work" not in ref


def test_table_footnotes_always_present():
    for kv in (0.24, 12.47, 69):
        warnings = " ".join(minimum_approach_distance(kv).warnings)
        assert "900 m (3,000 ft)" in warnings and "Table R-5" in warnings
        assert "single-phase" in warnings and "voltage-to-ground" in warnings


def test_voltage_to_ground_shown():
    # 12.47 / sqrt(3) = 7.1996 kV
    r = minimum_approach_distance(12.47)
    assert r.extra["voltage_to_ground_kv"] == pytest.approx(7.2, abs=1e-3)


def test_table_is_contiguous_and_monotonic():
    for prev, cur in zip(MAD_TABLE, MAD_TABLE[1:]):
        assert cur.low_kv == prev.high_kv
    distances = [t.phase_to_phase_ft for t in MAD_TABLE[1:]]
    assert distances == sorted(distances)


def test_published_feet_match_metres_rounded_up():
    # OSHA prints feet as the metric value rounded UP to 0.01 ft (conservative).
    for t in MAD_TABLE[1:]:
        for m, ft in ((t.phase_to_ground_m, t.phase_to_ground_ft), (t.phase_to_phase_m, t.phase_to_phase_ft)):
            assert ft == pytest.approx(math.ceil(m / 0.3048 * 100 - 1e-9) / 100)


def test_table_rows():
    rows = table_rows()
    assert len(rows) == len(MAD_TABLE) == 7
    assert rows[0]["qualified_phase_to_phase_ft"] is None
    assert rows[-1]["high_kv_inclusive"] == 72.5
