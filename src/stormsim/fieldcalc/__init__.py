"""stormsim.fieldcalc - line-crew field math with the work shown.

SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only.
Its results are textbook approximations. They must NOT replace stamped
engineering calculations, your utility's construction and work-practice
standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269,
1926 Subpart V) and NESC tables in the field. Never use it to make live-line,
clearance, rigging or protection decisions. A qualified person must verify
every number against the governing documents. (The same text is available
as :data:`DISCLAIMER`.)

Every calculation returns a frozen :class:`CalcResult` holding the value,
its units, the formula with the actual numbers substituted, a reference,
the validated inputs, secondary values and warnings. Invalid input raises
:class:`FieldCalcError` (a :class:`ValueError`).

Calculations (US customary units unless noted):

=============================  ===============================================
Function                       What it computes
=============================  ===============================================
``sag_from_tension``           mid-span sag D = w*S^2/(8*H), conductor length
``tension_from_sag``           horizontal tension H = w*S^2/(8*D)
``voltage_drop``               1- or 3-phase drop, k*I*(R cos + X sin)*L/1000
``fault_current``              bolted secondary fault current, infinite bus
``size_transformer``           required kVA -> next standard size, full-load A
``sling_tension``              leg tension (W/n)/sin(theta), load vs WLL
``minimum_approach_distance``  OSHA Table R-6 tier lookup (educational only)
=============================  ===============================================
"""

from __future__ import annotations

from .fault import fault_current
from .mad import MAD_TABLE, minimum_approach_distance
from .result import DISCLAIMER, CalcResult, FieldCalcError, format_result
from .rigging import sling_tension
from .sag import sag_from_tension, tension_from_sag
from .transformer import STANDARD_KVA_1PH, STANDARD_KVA_3PH, next_standard_size, size_transformer
from .voltage_drop import voltage_drop

#: CLI subcommand -> (function name(s), one-line description). Used by ``stormsim fieldcalc list``.
CALCULATIONS: dict[str, tuple[str, str]] = {
    "sag": ("sag_from_tension / tension_from_sag",
            "Level-span conductor sag from tension, or tension from sag (parabolic)."),
    "voltage-drop": ("voltage_drop", "Single- or three-phase voltage drop and percent of nominal."),
    "fault-current": ("fault_current", "Bolted fault current at a transformer secondary (infinite-bus upper bound)."),
    "transformer": ("size_transformer", "Required kVA, next standard transformer size and full-load amps."),
    "sling": ("sling_tension", "Sling leg tension from load, leg count and angle; checks against WLL."),
    "mad": ("minimum_approach_distance", "Educational OSHA Table R-6 minimum approach distance lookup."),
}

__all__ = [
    "CALCULATIONS",
    "DISCLAIMER",
    "MAD_TABLE",
    "STANDARD_KVA_1PH",
    "STANDARD_KVA_3PH",
    "CalcResult",
    "FieldCalcError",
    "fault_current",
    "format_result",
    "minimum_approach_distance",
    "next_standard_size",
    "sag_from_tension",
    "size_transformer",
    "sling_tension",
    "tension_from_sag",
    "voltage_drop",
]
