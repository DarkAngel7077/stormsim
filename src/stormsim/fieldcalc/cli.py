"""``stormsim fieldcalc`` subcommands.

:func:`add_parser` attaches the ``fieldcalc`` command to the main ``stormsim``
parser and :func:`run` executes it. Every subcommand prints :data:`DISCLAIMER`
first (text) or under ``"disclaimer"`` (``--json``). Invalid values raise
:class:`FieldCalcError`, which the main CLI turns into exit code 2 with a
one-line message on stderr.
"""

from __future__ import annotations

import argparse
import json
import textwrap
from typing import Any

from .. import __version__
from . import CALCULATIONS, DISCLAIMER
from .fault import fault_current
from .mad import minimum_approach_distance
from .result import CalcResult, format_result
from .rigging import sling_tension
from .sag import sag_from_tension, tension_from_sag
from .transformer import size_transformer
from .voltage_drop import voltage_drop


def _phases(text: str) -> int:
    if text not in ("1", "3"):
        raise argparse.ArgumentTypeError("must be 1 or 3")
    return int(text)


def _json_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")


def add_parser(sub: Any) -> argparse.ArgumentParser:
    """Register ``fieldcalc`` and its subcommands on ``sub`` (an argparse subparsers object)."""
    fc = sub.add_parser(
        "fieldcalc",
        help="line-crew field math with the formula shown (educational only)",
        description="Line-crew field calculations. " + DISCLAIMER,
    )
    fsub = fc.add_subparsers(dest="calc", required=True, metavar="CALC")

    p = fsub.add_parser("sag", help="conductor sag from tension, or tension from sag (level span, ft/lb)")
    p.add_argument("--span", type=float, required=True, help="span length S, ft")
    p.add_argument("--weight", type=float, required=True, help="conductor unit weight w, lb/ft")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--tension", type=float, help="horizontal tension H, lb (computes sag)")
    g.add_argument("--sag", type=float, help="mid-span sag D, ft (computes tension)")
    _json_flag(p)

    p = fsub.add_parser("voltage-drop", help="single- or three-phase voltage drop")
    p.add_argument("--phases", type=_phases, default=1, help="1 or 3 (default: 1)")
    p.add_argument("--current", type=float, required=True, help="load current I, A")
    p.add_argument("--length", type=float, required=True, help="one-way run length L, ft")
    p.add_argument("--r", type=float, required=True, help="conductor resistance R, ohm per 1000 ft")
    p.add_argument("--x", type=float, default=0.0, help="conductor reactance X, ohm per 1000 ft (default: 0)")
    p.add_argument("--pf", type=float, default=1.0, help="power factor, 0 < pf <= 1 (default: 1)")
    p.add_argument("--voltage", type=float, required=True, help="nominal voltage, V (line-to-line for 3-phase)")
    _json_flag(p)

    p = fsub.add_parser("fault-current", help="bolted fault current at a transformer secondary (upper bound)")
    p.add_argument("--kva", type=float, required=True, help="transformer rating, kVA")
    p.add_argument("--voltage", type=float, required=True, help="secondary voltage, V (line-to-line for 3-phase)")
    p.add_argument("--impedance", type=float, required=True, help="nameplate impedance, percent")
    p.add_argument("--phases", type=_phases, default=3, help="1 or 3 (default: 3)")
    _json_flag(p)

    p = fsub.add_parser("transformer", help="transformer kVA sizing and full-load amps")
    p.add_argument("--load-kw", type=float, required=True, help="connected load, kW")
    p.add_argument("--secondary-v", type=float, required=True, help="secondary voltage, V")
    p.add_argument("--primary-v", type=float, help="primary voltage, V (optional, for primary amps)")
    p.add_argument("--phases", type=_phases, default=1, help="1 or 3 (default: 1)")
    p.add_argument("--pf", type=float, default=0.9, help="power factor (default: 0.9)")
    p.add_argument("--demand-factor", type=float, default=1.0, help="demand/diversity factor, 0-1 (default: 1)")
    p.add_argument("--growth-pct", type=float, default=0.0, help="future growth margin, percent (default: 0)")
    _json_flag(p)

    p = fsub.add_parser("sling", help="sling leg tension from load and angle")
    p.add_argument("--load", type=float, required=True, help="total load weight, lb")
    p.add_argument("--angle", type=float, required=True, help="sling angle from HORIZONTAL, degrees (30-90)")
    p.add_argument("--legs", type=int, default=2, help="load-bearing legs, 1-4 (default: 2)")
    p.add_argument("--wll", type=float, help="rated working load limit of one leg, lb (optional)")
    _json_flag(p)

    p = fsub.add_parser("mad", help="minimum approach distance lookup (EDUCATIONAL snapshot)")
    p.add_argument("--kv", type=float, required=True, help="nominal AC phase-to-phase voltage, kV (0.05-72.5)")
    _json_flag(p)

    p = fsub.add_parser("list", help="list the available calculations")
    _json_flag(p)
    return fc


def compute(args: argparse.Namespace) -> CalcResult:
    """Run the calculation selected by parsed ``args``."""
    if args.calc == "sag":
        if args.tension is not None:
            return sag_from_tension(args.span, args.weight, args.tension)
        return tension_from_sag(args.span, args.weight, args.sag)
    if args.calc == "voltage-drop":
        return voltage_drop(args.current, args.length, args.r, args.voltage, args.phases, args.x, args.pf)
    if args.calc == "fault-current":
        return fault_current(args.kva, args.voltage, args.impedance, args.phases)
    if args.calc == "transformer":
        return size_transformer(
            args.load_kw, args.secondary_v, args.phases, args.pf, args.demand_factor,
            args.growth_pct, args.primary_v,
        )
    if args.calc == "sling":
        return sling_tension(args.load, args.angle, args.legs, args.wll)
    if args.calc == "mad":
        return minimum_approach_distance(args.kv)
    raise ValueError(f"unknown calculation {args.calc!r}")  # pragma: no cover


def _banner() -> str:
    body = textwrap.wrap(DISCLAIMER, width=76)
    bar = "!" * 80
    return "\n".join([bar, *(f"! {line.ljust(76)} !" for line in body), bar])


def run(args: argparse.Namespace) -> str:
    """Execute ``stormsim fieldcalc <calc>`` and return the text to print."""
    if args.calc == "list":
        if args.json:
            return json.dumps({
                "disclaimer": DISCLAIMER,
                "version": __version__,
                "calculations": [
                    {"command": cmd, "function": fn, "description": desc}
                    for cmd, (fn, desc) in CALCULATIONS.items()
                ],
            }, indent=2)
        width = max(map(len, CALCULATIONS))
        rows = [f"{cmd.ljust(width)}  {desc}" for cmd, (_, desc) in CALCULATIONS.items()]
        return "\n".join([_banner(), "", "stormsim fieldcalc calculations:", "", *rows,
                          "", "Run 'stormsim fieldcalc CALC --help' for the options of each."])
    result = compute(args)
    if args.json:
        return json.dumps({"disclaimer": DISCLAIMER, "version": __version__, "result": result.to_dict()}, indent=2)
    return f"{_banner()}\n\n{format_result(result)}"
