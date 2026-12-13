"""Approximate bolted fault current at a transformer's secondary terminals.

Formulas::

    three-phase:  I_FL = kVA * 1000 / (sqrt(3) * V_LL)
    single-phase: I_FL = kVA * 1000 / V
    I_sc = I_FL / (Z% / 100)

``Z%`` is the transformer's nameplate percent impedance. The calculation
assumes an **infinite primary source** (zero utility source impedance) and no
secondary conductor impedance or arc resistance, so the result is an **upper
bound** on the available bolted fault current at the secondary terminals.
Real fault current is lower once source and conductor impedance are included.

For a single-phase 120/240 V center-tapped transformer this gives the
240 V line-to-line value; a 120 V line-to-neutral fault can be higher (often
quoted as about 1.5x) because of how the half-windings share impedance.
Nameplate impedance also carries a manufacturing tolerance (commonly
+/-7.5 %), which is why some methods use the minimum expected impedance.
"""

from __future__ import annotations

import math

from .result import CalcResult, FieldCalcError, fmt, phases_arg, positive

#: Percent impedances outside this range are unusual for distribution transformers.
TYPICAL_Z_RANGE = (1.0, 10.0)

REFERENCE = (
    "Infinite-bus approximation: I_FL = kVA*1000/(sqrt(3)*V_LL) or kVA*1000/V; "
    "I_sc = I_FL/(Z%/100). See IEEE Std 551 (Violet Book) and IEEE Std 141 "
    "(Red Book) short-circuit chapters; the same quick method appears in "
    "transformer manufacturers' application guides. Upper bound only; a real "
    "short-circuit study includes source and conductor impedance."
)

ASSUMPTION = (
    "Assumes an infinite (zero-impedance) primary source and a bolted fault right at the secondary "
    "terminals: this is an UPPER BOUND. Actual fault current is lower once source, conductor and "
    "arc impedance are included."
)


def fault_current(kva: float, voltage_v: float, impedance_pct: float, phases: int = 3) -> CalcResult:
    """Bolted secondary fault current from nameplate kVA, voltage and %Z.

    Args:
        kva: Transformer rating (kVA), > 0.
        voltage_v: Secondary voltage (V), > 0; line-to-line for three-phase.
        impedance_pct: Nameplate percent impedance Z%, > 0 and <= 100.
        phases: 1 or 3.

    Example:
        3-phase 500 kVA, 480 V, 5.75 %Z:
        I_FL = 500*1000/(1.7321*480) = 601.4 A; I_sc = 601.4/0.0575 = 10,459 A.
    """
    s = positive("kva", kva)
    v = positive("voltage_v", voltage_v)
    z = positive("impedance_pct", impedance_pct)
    if z > 100:
        raise FieldCalcError(f"impedance_pct must be at most 100, got {fmt(z)}")
    ph = phases_arg(phases)

    if ph == 3:
        i_fl = s * 1000 / (math.sqrt(3) * v)
        fl_text = f"I_FL = kVA*1000/(sqrt(3)*V_LL) = {fmt(s)}*1000/(sqrt(3)*{fmt(v)}) = {fmt(round(i_fl, 2))} A"
    else:
        i_fl = s * 1000 / v
        fl_text = f"I_FL = kVA*1000/V = {fmt(s)}*1000/{fmt(v)} = {fmt(round(i_fl, 2))} A"
    i_sc = i_fl / (z / 100)
    formula = f"{fl_text}\nI_sc = I_FL/(Z%/100) = {fmt(round(i_fl, 2))}/({fmt(z)}/100) = {fmt(round(i_sc, 1))} A"

    warnings = [ASSUMPTION]
    lo, hi = TYPICAL_Z_RANGE
    if not lo <= z <= hi:
        warnings.append(
            f"{fmt(z)}% impedance is outside the {fmt(lo)}-{fmt(hi)}% typical of distribution "
            "transformers; check the nameplate."
        )
    if ph == 1:
        warnings.append(
            "Single-phase result is the full-winding (e.g. 240 V) value; on a 120/240 V center-tapped "
            "unit a 120 V line-to-neutral fault can be higher."
        )
    return CalcResult(
        name=f"Bolted fault current at secondary ({'single' if ph == 1 else 'three'}-phase, infinite bus)",
        value=round(i_sc, 1),
        units="A",
        formula=formula,
        reference=REFERENCE,
        inputs={"kva": s, "voltage_v": v, "impedance_pct": z, "phases": ph},
        extra={
            "full_load_amps": round(i_fl, 2),
            "fault_current_ka": round(i_sc / 1000, 3),
            "multiple_of_full_load": round(100 / z, 3),
        },
        warnings=tuple(warnings),
    )
