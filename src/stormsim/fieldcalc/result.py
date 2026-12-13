"""Shared pieces of :mod:`stormsim.fieldcalc`: the safety notice, the result
type every calculation returns, the error type, input validation and number
formatting.
"""

from __future__ import annotations

import math
import textwrap
from dataclasses import dataclass, field
from typing import Any

#: Prominent safety notice. Printed at the top of every ``stormsim fieldcalc``
#: text output and included under ``"disclaimer"`` in every ``--json`` output.
DISCLAIMER = (
    "SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only. "
    "Its results are textbook approximations. They must NOT replace stamped "
    "engineering calculations, your utility's construction and work-practice "
    "standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269, "
    "1926 Subpart V) and NESC tables in the field. Never use it to make "
    "live-line, clearance, rigging or protection decisions. A qualified person "
    "must verify every number against the governing documents."
)


class FieldCalcError(ValueError):
    """Raised for invalid calculation input (bad type, NaN/inf, out of range)."""


@dataclass(frozen=True)
class CalcResult:
    """The structured, self-describing answer of one field calculation.

    Attributes:
        name: Human-readable name of the quantity, e.g. ``"Mid-span sag"``.
        value: The headline number, or ``None`` when the answer is a rule
            rather than a distance (for example "avoid contact").
        units: Units of ``value``.
        formula: The formula with the actual numbers substituted, so the
            arithmetic can be checked by hand.
        reference: Where the formula or table comes from, with caveats.
        inputs: The validated inputs, keyed by parameter name.
        extra: Secondary values (each key names its unit).
        warnings: Things the user must know before trusting the number.
    """

    name: str
    value: float | None
    units: str
    formula: str
    reference: str
    inputs: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @property
    def display_value(self) -> str:
        """``value`` formatted with its units (``extra['display']`` wins if set)."""
        if "display" in self.extra:
            return str(self.extra["display"])
        if self.value is None:
            return "n/a"
        return f"{fmt(self.value)} {self.units}"

    def to_dict(self) -> dict[str, Any]:
        """A JSON-serialisable copy of the result."""
        return {
            "name": self.name,
            "value": self.value,
            "units": self.units,
            "formula": self.formula,
            "reference": self.reference,
            "inputs": dict(self.inputs),
            "extra": dict(self.extra),
            "warnings": list(self.warnings),
        }

    def to_text(self) -> str:
        """A readable multi-line report (see :func:`format_result`)."""
        return format_result(self)


def _wrap(label: str, text: str, width: int = 78) -> list[str]:
    indent = " " * (len(label) + 2)
    return textwrap.wrap(text, width=width, initial_indent=f"{label}: ", subsequent_indent=indent) or [f"{label}:"]


def format_result(result: CalcResult) -> str:
    """Format a :class:`CalcResult` as plain text for a terminal."""
    lines = [result.name, "=" * len(result.name), f"Result: {result.display_value}", ""]
    lines.append("Formula:")
    lines.extend(f"  {part}" for part in result.formula.split("\n"))
    if result.inputs:
        lines += ["", "Inputs:"]
        width = max(map(len, result.inputs))
        lines.extend(f"  {k.ljust(width)}  {_fmt_any(v)}" for k, v in result.inputs.items())
    shown_extra = {k: v for k, v in result.extra.items() if k != "display"}
    if shown_extra:
        lines += ["", "Also:"]
        width = max(map(len, shown_extra))
        lines.extend(f"  {k.ljust(width)}  {_fmt_any(v)}" for k, v in shown_extra.items())
    if result.warnings:
        lines += ["", "Warnings:"]
        for w in result.warnings:
            lines.extend(textwrap.wrap(w, width=78, initial_indent="  ! ", subsequent_indent="    "))
    lines.append("")
    lines.extend(_wrap("Reference", result.reference))
    return "\n".join(lines)


# ----------------------------------------------------------------- numbers
def fmt(x: float) -> str:
    """Compact, exponent-free number formatting for formulas and reports.

    Whole numbers print without a decimal point; other values keep up to six
    significant digits (``0.5``, ``5.625``, ``112.5``, ``0.000123``).
    """
    if isinstance(x, bool):
        return str(x)
    if float(x).is_integer() and abs(x) < 1e15:
        return str(int(x))
    text = f"{x:.6g}"
    if "e" in text:
        text = f"{x:.6f}".rstrip("0").rstrip(".")
    return text


def _fmt_any(v: Any) -> str:
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, (int, float)):
        return fmt(v)
    if isinstance(v, (list, tuple)):
        return ", ".join(_fmt_any(i) for i in v)
    return str(v)


# --------------------------------------------------------------- validation
def number(name: str, value: Any) -> float:
    """Return ``value`` as a finite float or raise :class:`FieldCalcError`.

    ``bool`` and non-numeric types (including numeric strings) are rejected so
    that a mistake like passing ``True`` or ``"300"`` is caught early.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FieldCalcError(f"{name} must be a number, got {type(value).__name__} {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise FieldCalcError(f"{name} must be a finite number, got {value!r}")
    return value


def positive(name: str, value: Any) -> float:
    """A finite number strictly greater than zero."""
    v = number(name, value)
    if v <= 0:
        raise FieldCalcError(f"{name} must be greater than 0, got {fmt(v)}")
    return v


def non_negative(name: str, value: Any) -> float:
    """A finite number greater than or equal to zero."""
    v = number(name, value)
    if v < 0:
        raise FieldCalcError(f"{name} must be 0 or more, got {fmt(v)}")
    return v


def in_range(name: str, value: Any, lo: float, hi: float, lo_inclusive: bool = True) -> float:
    """A finite number within ``[lo, hi]`` (or ``(lo, hi]`` if ``lo_inclusive`` is false)."""
    v = number(name, value)
    ok_lo = v >= lo if lo_inclusive else v > lo
    if not ok_lo or v > hi:
        bracket = "[" if lo_inclusive else "("
        raise FieldCalcError(f"{name} must be within {bracket}{fmt(lo)}, {fmt(hi)}], got {fmt(v)}")
    return v


def phases_arg(value: Any) -> int:
    """Accept 1 or 3 (single- or three-phase)."""
    if isinstance(value, bool) or value not in (1, 3):
        raise FieldCalcError(f"phases must be 1 or 3, got {value!r}")
    return int(value)
