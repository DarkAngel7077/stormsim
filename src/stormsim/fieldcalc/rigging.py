"""Sling leg tension from load weight and sling angle.

Formula (``theta`` = angle of each leg measured from the HORIZONTAL)::

    angle factor        = 1 / sin(theta)
    tension per leg     = (W / n_legs) * (1 / sin(theta))
    load factor         = tension per leg / rated WLL of one leg

At 90 degrees (vertical legs) the factor is 1.0; at 60 degrees about 1.155; at
45 degrees about 1.414; at 30 degrees 2.0. Below 30 degrees the factor climbs
steeply, which is why rigging standards treat 30 degrees from horizontal as
the minimum sling angle. This module:

* rejects angles below 30 degrees (:data:`MIN_ANGLE_DEG`) and above 90,
* warns below 45 degrees (:data:`WARN_ANGLE_DEG`),
* assumes the load is shared equally, with the center of gravity under the hook.

For three- and four-leg bridles, a common conservative rigging practice
(found in many rigging handbooks and employers' rules) is to assume only two
legs carry the load, because leg lengths are never exactly equal. A warning says so; pass ``legs=2`` for
the conservative figure. Hitch type (choker, basket) reduces the sling's
rated capacity further and is not modelled here; use the rated capacity from
the sling tag for the hitch and angle actually used.
"""

from __future__ import annotations

import math

from .result import CalcResult, FieldCalcError, fmt, number, positive

#: Hard lower limit on the sling angle from horizontal (degrees).
MIN_ANGLE_DEG = 30.0
#: Angles below this (but >= MIN_ANGLE_DEG) get a warning.
WARN_ANGLE_DEG = 45.0
MAX_LEGS = 4

REFERENCE = (
    "Sling angle (load angle) factor 1/sin(theta), theta measured from horizontal; tension per "
    "leg = (W/n)/sin(theta) (statics of a symmetric bridle; see any rigging handbook or "
    "ASME B30.9, Slings). OSHA 29 CFR 1910.184 and 1926.251 require slings to be used within "
    "their marked rated capacity for the hitch and angle. Equal load sharing assumed; always "
    "use the rated capacity on the sling tag for the actual hitch and angle."
)


def sling_tension(
    load_lb: float,
    angle_deg: float,
    legs: int = 2,
    wll_lb: float | None = None,
) -> CalcResult:
    """Tension in each sling leg and, if a WLL is given, how much of it is used.

    Args:
        load_lb: Total load weight W (lb), > 0.
        angle_deg: Sling angle from horizontal (degrees), 30 <= theta <= 90.
        legs: Number of load-bearing legs, 1 to 4. A single leg must be vertical (90).
        wll_lb: Optional rated working load limit of ONE leg (lb), > 0.

    Example:
        2,000 lb, 2 legs at 60 degrees: (2000/2)/sin(60) = 1000/0.8660 = 1154.7 lb per leg.
    """
    w = positive("load_lb", load_lb)
    theta = number("angle_deg", angle_deg)
    if isinstance(legs, bool) or not isinstance(legs, int) or not 1 <= legs <= MAX_LEGS:
        raise FieldCalcError(f"legs must be a whole number from 1 to {MAX_LEGS}, got {legs!r}")
    if theta > 90:
        raise FieldCalcError(
            f"angle_deg is measured from horizontal and cannot exceed 90 degrees, got {fmt(theta)}"
        )
    if theta < MIN_ANGLE_DEG:
        raise FieldCalcError(
            f"sling angle {fmt(theta)} degrees is below the {fmt(MIN_ANGLE_DEG)}-degree minimum from "
            "horizontal; re-rig with longer slings or a spreader bar"
        )
    if legs == 1 and theta != 90:
        raise FieldCalcError("a single-leg (vertical) hitch must be at 90 degrees from horizontal")
    wll = None if wll_lb is None else positive("wll_lb", wll_lb)

    sin_t = math.sin(math.radians(theta))
    factor = 1 / sin_t
    tension = w / legs * factor
    formula = (
        f"angle factor = 1/sin(theta) = 1/sin({fmt(theta)} deg) = 1/{fmt(round(sin_t, 4))} "
        f"= {fmt(round(factor, 4))}\n"
        f"T_leg = (W/n)/sin(theta) = ({fmt(w)}/{legs})*{fmt(round(factor, 4))} = {fmt(round(tension, 1))} lb"
    )
    extra: dict = {
        "angle_factor": round(factor, 4),
        "load_per_leg_vertical_lb": round(w / legs, 2),
        "horizontal_force_per_leg_lb": round(tension * math.cos(math.radians(theta)), 1),
    }
    warnings: list[str] = []
    if theta < WARN_ANGLE_DEG:
        warnings.append(
            f"Sling angle {fmt(theta)} degrees is below {fmt(WARN_ANGLE_DEG)} degrees: leg tension is "
            f"{factor:.2f}x the vertical share and rises quickly as the angle flattens."
        )
    if legs > 2:
        warnings.append(
            f"{legs}-leg bridle: unequal leg lengths mean two legs may carry the whole load. "
            "Rigging practice usually rates multi-leg bridles as if only two legs share it; rerun with "
            "legs=2 for that figure."
        )
    if wll is not None:
        load_factor = tension / wll
        extra["wll_lb"] = wll
        extra["load_factor"] = round(load_factor, 4)
        extra["percent_of_wll"] = round(load_factor * 100, 2)
        extra["within_rated_capacity"] = load_factor <= 1.0
        formula += (
            f"\nload factor = T_leg/WLL = {fmt(round(tension, 1))}/{fmt(wll)} = {fmt(round(load_factor, 4))}"
        )
        if load_factor > 1.0:
            warnings.append(
                f"OVER CAPACITY: each leg sees {load_factor * 100:.0f}% of its rated working load limit. "
                "Do not make this lift as rigged."
            )
    return CalcResult(
        name="Sling leg tension",
        value=round(tension, 1),
        units="lb",
        formula=formula,
        reference=REFERENCE,
        inputs={"load_lb": w, "angle_deg": theta, "legs": legs, "wll_lb": wll},
        extra=extra,
        warnings=tuple(warnings),
    )
