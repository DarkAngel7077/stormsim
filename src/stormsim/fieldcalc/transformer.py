"""Distribution transformer kVA sizing and full-load current.

Sizing::

    required kVA = kW * demand_factor / power_factor * (1 + growth_pct/100)

then pick the smallest standard rating at or above the required kVA from
:data:`STANDARD_KVA_1PH` or :data:`STANDARD_KVA_3PH`.

``demand_factor`` (0 < df <= 1) is the fraction of the connected load
expected at the same time at peak; use it for a combined demand/diversity
allowance. ``growth_pct`` is a future-load margin in percent.

Full-load current::

    three-phase:  I = kVA * 1000 / (sqrt(3) * V_LL)
    single-phase: I = kVA * 1000 / V

The standard ratings are the common preferred sizes listed in IEEE/ANSI
C57.12 series standards for distribution transformers. Real sizing also
weighs load profile and cyclic overload capability (IEEE C57.91), motor
starting, harmonics, ambient temperature and each utility's own size tables.
"""

from __future__ import annotations

import math

from .result import CalcResult, FieldCalcError, fmt, in_range, non_negative, phases_arg, positive

#: Common single-phase distribution transformer ratings (kVA).
STANDARD_KVA_1PH: tuple[float, ...] = (5, 10, 15, 25, 37.5, 50, 75, 100, 167, 250, 333, 500)

#: Common three-phase distribution transformer ratings (kVA).
STANDARD_KVA_3PH: tuple[float, ...] = (
    15, 30, 45, 75, 112.5, 150, 225, 300, 500, 750, 1000, 1500, 2000, 2500,
)

REFERENCE = (
    "kVA = kW x demand factor / pf x (1 + growth); next standard size up from common "
    "IEEE/ANSI C57.12-series distribution transformer ratings; full-load amps "
    "I = kVA*1000/(sqrt(3)*V_LL) or kVA*1000/V. Utility size tables, IEEE C57.91 loading "
    "guidance and the actual load profile govern real selections."
)


def standard_sizes(phases: int) -> tuple[float, ...]:
    """The standard kVA list for 1- or 3-phase units."""
    return STANDARD_KVA_1PH if phases_arg(phases) == 1 else STANDARD_KVA_3PH


def next_standard_size(required_kva: float, phases: int) -> float:
    """Smallest standard rating >= ``required_kva``.

    Raises:
        FieldCalcError: if the load is larger than the biggest listed rating.
    """
    req = positive("required_kva", required_kva)
    sizes = standard_sizes(phases)
    for size in sizes:
        if size >= req - 1e-9:
            return size
    raise FieldCalcError(
        f"required {fmt(round(req, 2))} kVA exceeds the largest standard {phases}-phase rating "
        f"({fmt(sizes[-1])} kVA) in this table; consider multiple units or a larger class"
    )


def full_load_amps(kva: float, voltage_v: float, phases: int) -> float:
    """Full-load current (A) of a transformer winding."""
    s = positive("kva", kva)
    v = positive("voltage_v", voltage_v)
    if phases_arg(phases) == 3:
        return s * 1000 / (math.sqrt(3) * v)
    return s * 1000 / v


def size_transformer(
    load_kw: float,
    secondary_v: float,
    phases: int = 1,
    power_factor: float = 0.9,
    demand_factor: float = 1.0,
    growth_pct: float = 0.0,
    primary_v: float | None = None,
) -> CalcResult:
    """Required kVA, selected standard size and full-load amps.

    Args:
        load_kw: Connected load (kW), > 0.
        secondary_v: Secondary voltage (V), > 0; line-to-line for three-phase.
        phases: 1 or 3.
        power_factor: Load power factor, 0 < pf <= 1 (default 0.9).
        demand_factor: Combined demand/diversity factor, 0 < df <= 1 (default 1.0).
        growth_pct: Future-growth margin in percent, >= 0 (default 0).
        primary_v: Optional primary voltage (V) for primary full-load amps.

    Example:
        1-phase, 40 kW, pf 0.9, df 0.8, 25 % growth, 240 V secondary:
        40*0.8/0.9*1.25 = 44.44 kVA -> 50 kVA; I_sec = 50*1000/240 = 208.3 A.
    """
    kw = positive("load_kw", load_kw)
    v2 = positive("secondary_v", secondary_v)
    ph = phases_arg(phases)
    pf = in_range("power_factor", power_factor, 0.0, 1.0, lo_inclusive=False)
    df = in_range("demand_factor", demand_factor, 0.0, 1.0, lo_inclusive=False)
    growth = non_negative("growth_pct", growth_pct)
    v1 = None if primary_v is None else positive("primary_v", primary_v)

    required = kw * df / pf * (1 + growth / 100)
    selected = next_standard_size(required, ph)
    i2 = full_load_amps(selected, v2, ph)
    amps_formula = (
        f"I_sec = kVA*1000/(sqrt(3)*V_LL) = {fmt(selected)}*1000/(sqrt(3)*{fmt(v2)}) = {fmt(round(i2, 2))} A"
        if ph == 3 else f"I_sec = kVA*1000/V = {fmt(selected)}*1000/{fmt(v2)} = {fmt(round(i2, 2))} A"
    )
    formula = (
        f"kVA_req = kW*DF/pf*(1 + growth/100) = {fmt(kw)}*{fmt(df)}/{fmt(pf)}*(1 + {fmt(growth)}/100) "
        f"= {fmt(round(required, 3))} kVA\n"
        f"next standard {ph}-phase size >= {fmt(round(required, 3))} kVA -> {fmt(selected)} kVA\n"
        f"{amps_formula}"
    )
    extra: dict = {
        "required_kva": round(required, 3),
        "selected_kva": selected,
        "loading_pct": round(required / selected * 100, 2),
        "secondary_full_load_amps": round(i2, 2),
    }
    if v1 is not None:
        extra["primary_full_load_amps"] = round(full_load_amps(selected, v1, ph), 3)
    warnings: list[str] = []
    if required / selected > 0.95:
        warnings.append(
            f"Required load is {required / selected * 100:.0f}% of the selected rating; little headroom "
            "is left for load you have not counted."
        )
    if v1 is not None and v1 < v2:
        warnings.append("primary_v is lower than secondary_v; check that the voltages are not swapped.")
    return CalcResult(
        name=f"Transformer size ({'single' if ph == 1 else 'three'}-phase)",
        value=selected,
        units="kVA",
        formula=formula,
        reference=REFERENCE,
        inputs={
            "load_kw": kw, "power_factor": pf, "demand_factor": df, "growth_pct": growth,
            "phases": ph, "secondary_v": v2, "primary_v": v1,
        },
        extra=extra,
        warnings=tuple(warnings),
    )
