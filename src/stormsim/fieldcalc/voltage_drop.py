"""Approximate voltage drop on a run of conductor.

Inputs use the units found on conductor data sheets and NEC Chapter 9
Table 9: resistance ``R`` and reactance ``X`` in ohms per 1000 ft of a single
conductor, and the one-way run length ``L`` in feet.

Formulas (``theta = arccos(pf)``, lagging power factor assumed)::

    single-phase:  VD = 2       * I * (R*cos(theta) + X*sin(theta)) * L / 1000
    three-phase:   VD = sqrt(3) * I * (R*cos(theta) + X*sin(theta)) * L / 1000
    percent drop   = VD / V_nominal * 100

The factor 2 counts the out-and-back path of a single-phase circuit; sqrt(3)
converts per-phase drop to line-to-line drop for a balanced three-phase load.
With ``X = 0`` and ``pf = 1`` these reduce to the familiar ``2*I*R*L/1000``.
This "effective Z" form is the approximation used by the NEC Chapter 9
Table 9 notes; it ignores the small angle between sending and receiving end
voltages.

Informational notes under NEC 210.19 (branch circuits) and 215.2 (feeders)
suggest sizing so a branch circuit or feeder drops no more than 3 %,
and feeder plus branch together no more than 5 %. Those notes are
recommendations, not enforceable requirements (note numbering differs
between NEC editions); utility secondary/service
design limits are set by each utility.
"""

from __future__ import annotations

import math

from .result import CalcResult, FieldCalcError, fmt, in_range, non_negative, phases_arg, positive

#: Informational-note thresholds (percent of nominal voltage).
BRANCH_OR_FEEDER_PCT = 3.0
COMBINED_PCT = 5.0

REFERENCE = (
    "Effective-impedance voltage-drop approximation, VD = k*I*(R cos(theta) + X sin(theta))*L/1000 "
    "with R, X in ohm/1000 ft and k = 2 (single-phase) or sqrt(3) (three-phase); see NFPA 70 (NEC) Chapter 9 Table 9 "
    "notes. 3% / 5% guidance: informational notes under NEC 210.19 and 215.2 (numbering varies "
    "by edition; recommendations, not requirements). Check the NEC edition and "
    "utility standards that apply to you."
)


def voltage_drop(
    current_a: float,
    length_ft: float,
    r_ohm_per_kft: float,
    nominal_v: float,
    phases: int = 1,
    x_ohm_per_kft: float = 0.0,
    power_factor: float = 1.0,
) -> CalcResult:
    """Voltage drop for a single- or three-phase run.

    Args:
        current_a: Load current I (A), > 0.
        length_ft: One-way run length L (ft), > 0.
        r_ohm_per_kft: Conductor AC resistance R (ohm per 1000 ft), > 0.
        nominal_v: Nominal circuit voltage (V), > 0; line-to-line for three-phase.
        phases: 1 or 3.
        x_ohm_per_kft: Conductor reactance X (ohm per 1000 ft), >= 0 (default 0).
        power_factor: Load power factor, 0 < pf <= 1 (lagging assumed; default 1).

    Example:
        1-phase, 50 A, 200 ft, R = 0.2 ohm/kft, 240 V, pf 1:
        2*50*(0.2*1 + 0*0)*200/1000 = 4.0 V = 1.667 %.
    """
    i = positive("current_a", current_a)
    length = positive("length_ft", length_ft)
    r = positive("r_ohm_per_kft", r_ohm_per_kft)
    v = positive("nominal_v", nominal_v)
    ph = phases_arg(phases)
    x = non_negative("x_ohm_per_kft", x_ohm_per_kft)
    pf = in_range("power_factor", power_factor, 0.0, 1.0, lo_inclusive=False)

    cos_t = pf
    sin_t = math.sqrt(max(0.0, 1.0 - pf * pf))
    z_eff = r * cos_t + x * sin_t
    k = 2.0 if ph == 1 else math.sqrt(3)
    vd = k * i * z_eff * length / 1000.0
    # Round away float noise so a drop of exactly 3.0 % is not reported as 3.0000000000000004 %.
    pct = round(vd / v * 100.0, 9)
    if vd >= v:
        raise FieldCalcError(
            f"computed drop ({fmt(round(vd, 2))} V) is not less than the nominal voltage ({fmt(v)} V); "
            "check the inputs"
        )

    k_text = "2" if ph == 1 else "sqrt(3)"
    formula = (
        f"VD = {k_text}*I*(R*cos(theta) + X*sin(theta))*L/1000\n"
        f"   = {k_text}*{fmt(i)}*({fmt(r)}*{fmt(round(cos_t, 4))} + {fmt(x)}*{fmt(round(sin_t, 4))})"
        f"*{fmt(length)}/1000 = {fmt(round(vd, 3))} V\n"
        f"%VD = VD/V*100 = {fmt(round(vd, 3))}/{fmt(v)}*100 = {fmt(round(pct, 3))} %"
    )
    warnings: list[str] = []
    if pct > COMBINED_PCT:
        warnings.append(
            f"Voltage drop is {pct:.2f}%, above the {COMBINED_PCT:g}% combined feeder + branch "
            "guidance in the NEC informational notes; consider a larger conductor or shorter run."
        )
    elif pct > BRANCH_OR_FEEDER_PCT:
        warnings.append(
            f"Voltage drop is {pct:.2f}%, above the {BRANCH_OR_FEEDER_PCT:g}% guidance for a single "
            "branch circuit or feeder in the NEC informational notes."
        )
    return CalcResult(
        name=f"Voltage drop ({'single' if ph == 1 else 'three'}-phase)",
        value=round(vd, 3),
        units="V",
        formula=formula,
        reference=REFERENCE,
        inputs={
            "current_a": i, "length_ft": length, "r_ohm_per_kft": r, "x_ohm_per_kft": x,
            "power_factor": pf, "nominal_v": v, "phases": ph,
        },
        extra={
            "percent_drop": round(pct, 3),
            "voltage_at_load_v": round(v - vd, 3),
            "effective_z_ohm_per_kft": round(z_eff, 5),
            "within_3_percent": pct <= BRANCH_OR_FEEDER_PCT,
            "within_5_percent": pct <= COMBINED_PCT,
        },
        warnings=tuple(warnings),
    )
