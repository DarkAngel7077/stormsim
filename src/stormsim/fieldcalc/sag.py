"""Conductor sag and tension for a level span (parabolic approximation).

Units are US customary throughout:

* span ``S`` in feet (horizontal distance between level supports)
* conductor unit weight ``w`` in pounds per foot (bare wire, or wire plus
  ice/wind loading if you have already worked out the loaded weight)
* horizontal tension ``H`` in pounds
* sag ``D`` in feet, measured at mid-span

Formulas (level supports, parabola as an approximation of the catenary)::

    D = w * S^2 / (8 * H)          sag from tension
    H = w * S^2 / (8 * D)          tension from sag
    L = S + 8 * D^2 / (3 * S)      conductor length in the span
    T_support ~ H + w * D          tension at the attachment points

The parabola is very close to the exact catenary while sag is small compared
with the span. Its sag error is about ``(4*D/S)^2 / 12``: roughly 0.33 % at
D/S = 0.05 and 1.3 % at D/S = 0.10. A warning is attached whenever D/S is
above :data:`SAG_RATIO_WARN` (0.05) and the exact catenary sag is reported
alongside for comparison.

These are single-condition, level-span numbers. Real sag-tension work
(temperature, creep, ice and wind loading, ruling spans, inclined spans,
NESC loading districts) needs manufacturer sag charts or engineering software.
"""

from __future__ import annotations

import math

from .result import CalcResult, fmt, positive

#: Sag/span ratio above which the parabolic approximation is flagged.
SAG_RATIO_WARN = 0.05

REFERENCE = (
    "Parabolic approximation of the catenary for a level span: D = wS^2/(8H), "
    "L = S + 8D^2/(3S), T_support ~ H + wD. See e.g. Southwire Overhead "
    "Conductor Manual (sag-tension chapter) or any transmission/distribution "
    "line design text. Level span, single loading condition; not a substitute "
    "for manufacturer sag-tension charts."
)


def _catenary_sag(w: float, span: float, h: float) -> float:
    """Exact catenary mid-span sag for a level span: (H/w) * (cosh(wS/2H) - 1)."""
    return (h / w) * (math.cosh(w * span / (2 * h)) - 1)


def _common(span: float, w: float, h: float, sag: float) -> tuple[dict, tuple[str, ...]]:
    length = span + 8 * sag**2 / (3 * span)
    ratio = sag / span
    extra = {
        "sag_ft": round(sag, 4),
        "horizontal_tension_lb": round(h, 2),
        "conductor_length_ft": round(length, 4),
        "slack_ft": round(length - span, 4),
        "sag_to_span_ratio": round(ratio, 5),
        "support_tension_lb": round(h + w * sag, 2),
    }
    warnings: list[str] = []
    if ratio > SAG_RATIO_WARN:
        warnings.append(
            f"Sag is {ratio * 100:.1f}% of the span (above {SAG_RATIO_WARN * 100:g}%): the parabolic "
            "approximation starts to drift from the exact catenary; compare catenary_sag_ft."
        )
        extra["catenary_sag_ft"] = round(_catenary_sag(w, span, h), 4)
    return extra, tuple(warnings)


def sag_from_tension(span_ft: float, weight_lb_per_ft: float, tension_lb: float) -> CalcResult:
    """Mid-span sag ``D = w*S^2/(8*H)`` for a level span.

    Args:
        span_ft: Horizontal span length S (ft), > 0.
        weight_lb_per_ft: Conductor unit weight w (lb/ft), > 0.
        tension_lb: Horizontal tension H (lb), > 0.

    Example:
        300 ft span, w = 0.5 lb/ft, H = 1000 lb -> 0.5*300^2/(8*1000) = 5.625 ft.
    """
    s = positive("span_ft", span_ft)
    w = positive("weight_lb_per_ft", weight_lb_per_ft)
    h = positive("tension_lb", tension_lb)
    sag = w * s**2 / (8 * h)
    extra, warnings = _common(s, w, h, sag)
    length = extra["conductor_length_ft"]
    formula = (
        f"D = w*S^2/(8*H) = {fmt(w)}*{fmt(s)}^2/(8*{fmt(h)}) = {fmt(round(sag, 4))} ft\n"
        f"L = S + 8*D^2/(3*S) = {fmt(s)} + 8*{fmt(round(sag, 4))}^2/(3*{fmt(s)}) = {fmt(length)} ft"
    )
    return CalcResult(
        name="Mid-span sag (parabolic)",
        value=round(sag, 4),
        units="ft",
        formula=formula,
        reference=REFERENCE,
        inputs={"span_ft": s, "weight_lb_per_ft": w, "tension_lb": h},
        extra=extra,
        warnings=warnings,
    )


def tension_from_sag(span_ft: float, weight_lb_per_ft: float, sag_ft: float) -> CalcResult:
    """Horizontal tension ``H = w*S^2/(8*D)`` for a level span with measured sag.

    Args:
        span_ft: Horizontal span length S (ft), > 0.
        weight_lb_per_ft: Conductor unit weight w (lb/ft), > 0.
        sag_ft: Mid-span sag D (ft), > 0.

    Example:
        300 ft span, w = 0.5 lb/ft, D = 5.625 ft -> 0.5*300^2/(8*5.625) = 1000 lb.
    """
    s = positive("span_ft", span_ft)
    w = positive("weight_lb_per_ft", weight_lb_per_ft)
    d = positive("sag_ft", sag_ft)
    h = w * s**2 / (8 * d)
    extra, warnings = _common(s, w, h, d)
    length = extra["conductor_length_ft"]
    formula = (
        f"H = w*S^2/(8*D) = {fmt(w)}*{fmt(s)}^2/(8*{fmt(d)}) = {fmt(round(h, 2))} lb\n"
        f"L = S + 8*D^2/(3*S) = {fmt(s)} + 8*{fmt(d)}^2/(3*{fmt(s)}) = {fmt(length)} ft"
    )
    return CalcResult(
        name="Horizontal conductor tension (parabolic)",
        value=round(h, 2),
        units="lb",
        formula=formula,
        reference=REFERENCE,
        inputs={"span_ft": s, "weight_lb_per_ft": w, "sag_ft": d},
        extra=extra,
        warnings=warnings,
    )
