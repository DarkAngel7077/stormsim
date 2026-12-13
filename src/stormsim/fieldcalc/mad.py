"""Minimum approach distance (MAD) lookup - EDUCATIONAL SNAPSHOT ONLY.

This is a small, frozen copy of every row of OSHA 29 CFR 1910.269
Table R-6, "Alternative Minimum Approach Distances for Voltages of 72.5 kV and
Less". Footnote 1 to Table R-3 lets employers use Table R-6 instead of
computing distances with the Table R-3 equations. The identical table is
29 CFR 1926.960 Table V-5 (construction). Values were checked row by row
against the eCFR text of both sections (current as of 2026-12-01).

Table R-6 footnotes, which this module repeats as a warning:

1. The distances are valid only at elevations of 900 m (3,000 ft) or less;
   above that, multiply by the Table R-5 altitude correction factor.
2. For single-phase systems, use voltage-to-ground (this footnote is attached
   to the two lowest tiers, 0.050-0.300 kV and 0.301-0.750 kV).

Tiers above 72.5 kV (Table R-7, which depends on the transient overvoltage
analysis) and DC (Table R-8) are intentionally NOT included; those voltages
raise :class:`~stormsim.fieldcalc.result.FieldCalcError`.

For each tier the module reports:

* the qualified-employee MAD for phase-to-ground and phase-to-phase exposure
  (Table R-6), and
* the general distance for UNQUALIFIED persons near overhead lines from
  29 CFR 1910.333(c)(3)(i): 10 ft for voltages to ground of 50 kV or less.
  Every tier here is at most 72.5 kV phase-to-phase, i.e. at most about
  41.9 kV to ground, so the figure is 10 ft throughout. (Cranes and derricks
  have separate, larger clearances under 1926 Subpart CC.)

**Never use this module for live field decisions.** Regulations, consensus
standards (NESC Part 4, Rule 431) and utility work rules change and
add conditions (altitude correction, tool insulation, the employer's
engineering analysis). Always work from the current official tables and your
employer's rules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .result import CalcResult, FieldCalcError, fmt, positive

#: Unqualified-person distance (ft) for lines up to 50 kV to ground, 1910.333(c)(3)(i).
UNQUALIFIED_FT = 10.0

#: Where and when the table below was checked against the official text.
SNAPSHOT_NOTE = "values checked against the eCFR text of 29 CFR 1910.269 and 1926.960 as of 2026-12-01"


@dataclass(frozen=True)
class MadTier:
    """One voltage tier of the educational MAD table.

    ``low_kv`` is exclusive and ``high_kv`` inclusive, except the first tier,
    whose ``low_kv`` (0.050 kV) is inclusive. Distances are stored exactly as
    the regulation prints them, in metres and in feet (the published feet
    values are the metric values rounded up to the next 0.01 ft). ``None``
    means "avoid contact".
    """

    label: str
    low_kv: float
    high_kv: float
    phase_to_ground_m: float | None
    phase_to_ground_ft: float | None
    phase_to_phase_m: float | None
    phase_to_phase_ft: float | None


#: OSHA 1910.269 Table R-6 (= 1926.960 Table V-5), every row (educational snapshot).
MAD_TABLE: tuple[MadTier, ...] = (
    #       label                low    high   p-g m  p-g ft  p-p m  p-p ft
    MadTier("0.050 to 0.300 kV", 0.050, 0.300, None, None, None, None),
    MadTier("0.301 to 0.750 kV", 0.300, 0.750, 0.33, 1.09, 0.33, 1.09),
    MadTier("0.751 to 5.0 kV", 0.750, 5.0, 0.63, 2.07, 0.63, 2.07),
    MadTier("5.1 to 15.0 kV", 5.0, 15.0, 0.65, 2.14, 0.68, 2.24),
    MadTier("15.1 to 36.0 kV", 15.0, 36.0, 0.77, 2.53, 0.89, 2.92),
    MadTier("36.1 to 46.0 kV", 36.0, 46.0, 0.84, 2.76, 0.98, 3.22),
    MadTier("46.1 to 72.5 kV", 46.0, 72.5, 1.00, 3.29, 1.20, 3.94),
)

MIN_KV = MAD_TABLE[0].low_kv
MAX_KV = MAD_TABLE[-1].high_kv

NEVER_FOR_FIELD_USE = (
    "NEVER USE THIS FOR LIVE FIELD DECISIONS. Educational snapshot only - verify against the "
    "current OSHA 1910.269 / 1926 Subpart V tables, NESC Rule 431 and your utility's work rules "
    "before any work near energized parts."
)

#: The two Table R-6 footnotes, carried on every result.
TABLE_FOOTNOTES = (
    "Table R-6 footnotes: distances apply only at elevations of 900 m (3,000 ft) or less (above "
    "that, multiply by the Table R-5 altitude correction factor); for single-phase systems in the "
    "two lowest tiers (up to 0.750 kV), use voltage-to-ground."
)

REFERENCE = (
    "29 CFR 1910.269(l)(3) and Table R-6, 'Alternative Minimum Approach Distances for Voltages "
    "of 72.5 kV and Less' (permitted by footnote 1 to Table R-3; identical to 29 CFR 1926.960 "
    "Table V-5), nominal phase-to-phase voltage, elevation <= 900 m (3,000 ft); "
    f"{SNAPSHOT_NOTE}. Unqualified-person distance: "
    "29 CFR 1910.333(c)(3)(i) (10 ft for <= 50 kV to ground). EDUCATIONAL SNAPSHOT - verify "
    "against the current OSHA/NESC tables and your utility's standards; regulations may have "
    "been amended since this snapshot."
)


def find_tier(voltage_kv: float) -> MadTier:
    """Return the tier containing a phase-to-phase voltage in kV.

    Raises:
        FieldCalcError: below 50 V or above 72.5 kV (outside this table).
    """
    kv = positive("voltage_kv", voltage_kv)
    if kv < MIN_KV:
        raise FieldCalcError(
            f"{fmt(kv)} kV is below the table's lowest tier ({fmt(MIN_KV)} kV = 50 V); "
            "this table does not cover it"
        )
    if kv > MAX_KV:
        raise FieldCalcError(
            f"{fmt(kv)} kV is above {fmt(MAX_KV)} kV; tiers above 72.5 kV depend on the transient "
            "overvoltage factor and are deliberately not included in this educational table"
        )
    for tier in MAD_TABLE:
        if tier.low_kv < kv <= tier.high_kv or (tier is MAD_TABLE[0] and kv == tier.low_kv):
            return tier
    raise AssertionError("unreachable: table tiers are contiguous")  # pragma: no cover


def _show(ft: float | None, m: float | None) -> str:
    return "avoid contact" if ft is None else f"{fmt(ft)} ft ({fmt(m)} m)"


def minimum_approach_distance(voltage_kv: float) -> CalcResult:
    """Educational MAD lookup for an AC phase-to-phase voltage in kV.

    ``value`` is the qualified-employee phase-to-phase MAD in feet (``None``
    for the "avoid contact" tier). ``extra`` carries the phase-to-ground
    figure, metric values and the unqualified-person distance.

    Example:
        12.47 kV falls in "5.1 to 15.0 kV": 0.68 m (2.24 ft) phase-to-phase,
        0.65 m (2.14 ft) phase-to-ground; unqualified persons 10 ft.
    """
    tier = find_tier(voltage_kv)
    kv = float(voltage_kv)
    v_lg = kv / math.sqrt(3)
    p2p, p2g = tier.phase_to_phase_ft, tier.phase_to_ground_ft
    formula = (
        f"table lookup (not a formula): {fmt(kv)} kV phase-to-phase -> tier '{tier.label}'\n"
        f"qualified, phase-to-phase exposure: {_show(p2p, tier.phase_to_phase_m)}\n"
        f"qualified, phase-to-ground exposure: {_show(p2g, tier.phase_to_ground_m)}\n"
        f"unqualified persons: {fmt(kv)}/sqrt(3) = {fmt(round(v_lg, 2))} kV to ground <= 50 kV "
        f"-> {fmt(UNQUALIFIED_FT)} ft"
    )
    return CalcResult(
        name="Minimum approach distance (EDUCATIONAL SNAPSHOT)",
        value=p2p,
        units="ft",
        formula=formula,
        reference=REFERENCE,
        inputs={"voltage_kv": kv},
        extra={
            "display": (
                "avoid contact (qualified); 10 ft (unqualified)" if p2p is None
                else f"{fmt(p2p)} ft qualified phase-to-phase; {fmt(UNQUALIFIED_FT)} ft unqualified"
            ),
            "tier": tier.label,
            "qualified_phase_to_phase_ft": p2p,
            "qualified_phase_to_phase_m": tier.phase_to_phase_m,
            "qualified_phase_to_ground_ft": p2g,
            "qualified_phase_to_ground_m": tier.phase_to_ground_m,
            "qualified_rule": "avoid contact" if p2p is None else "minimum approach distance",
            "unqualified_ft": UNQUALIFIED_FT,
            "voltage_to_ground_kv": round(v_lg, 3),
            "snapshot": SNAPSHOT_NOTE,
        },
        warnings=(NEVER_FOR_FIELD_USE, TABLE_FOOTNOTES),
    )


def table_rows() -> list[dict]:
    """The whole educational table as plain, JSON-serialisable dicts."""
    return [
        {
            "tier": t.label,
            "low_kv_exclusive": t.low_kv,
            "high_kv_inclusive": t.high_kv,
            "qualified_phase_to_ground_ft": t.phase_to_ground_ft,
            "qualified_phase_to_phase_ft": t.phase_to_phase_ft,
            "unqualified_ft": UNQUALIFIED_FT,
        }
        for t in MAD_TABLE
    ]
