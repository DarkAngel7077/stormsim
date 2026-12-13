"""Command-line interface: ``stormsim run``, ``compare``, ``strategies``, ``fieldcalc`` and ``web``."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import replace
from typing import Sequence

from . import __version__
from .dispatch import strategy_descriptions, strategy_names
from .engine import CrewConfig
from .fieldcalc import cli as fieldcalc_cli
from .grid import GRID_PRESETS, GridSummary
from .scenario import Scenario, compare, run_scenario
from .storm import SEVERITY_LEVELS, StormConfig, StormType
from .report import format_compare, format_run
from . import web as web_mod


def parse_seeds(spec: str) -> list[int]:
    """Parse ``"1-5"``, ``"1,4,9"`` or ``"1-3,10"`` into a list of ints."""
    seeds: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part[1:]:
            lo, hi = part.split("-", 1) if not part.startswith("-") else (part, "")
            lo_i, hi_i = int(lo), int(hi)
            if hi_i < lo_i:
                raise argparse.ArgumentTypeError(f"bad seed range {part!r}")
            seeds.extend(range(lo_i, hi_i + 1))
        else:
            seeds.append(int(part))
    if not seeds:
        raise argparse.ArgumentTypeError("no seeds given")
    return seeds


def _seeds_arg(spec: str) -> list[int]:
    try:
        return parse_seeds(spec)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid seeds {spec!r}: {exc}") from None


def _non_negative_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return value


def _positive_float(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be a finite number > 0")
    return value


def _port(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number from 0 to 65535") from None
    if not 0 <= value <= 65535:
        raise argparse.ArgumentTypeError("must be a whole number from 0 to 65535")
    return value


def _add_scenario_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("scenario")
    g.add_argument("--size", choices=list(GRID_PRESETS), default="medium", help="grid size preset (default: medium)")
    g.add_argument("--substations", type=int, help="override the preset's number of substations")
    g.add_argument("--feeders", type=int, help="override feeders per substation")
    g.add_argument("--storm", choices=[t.value for t in StormType], default="wind", help="storm type (default: wind)")
    g.add_argument("--severity", default="severe",
                   help=f"{', '.join(SEVERITY_LEVELS)} or a number (default: severe)")
    g.add_argument("--line-crews", type=_non_negative_int, default=4, help="line crews (default: 4)")
    g.add_argument("--tree-crews", type=_non_negative_int, default=2, help="tree crews (default: 2)")
    g.add_argument("--assessment-crews", type=_non_negative_int, default=2,
                   help="damage assessors (default: 2)")
    g.add_argument("--speed-kmh", type=_positive_float, default=40.0,
                   help="truck speed in fair weather (default: 40)")
    g.add_argument("--horizon", type=_positive_float, default=336.0,
                   help="hours an unrestored customer counts as out (default: 336 = 14 days)")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON instead of tables")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stormsim",
        description="Simulate storm damage on a synthetic distribution grid and compare crew-dispatch strategies.",
    )
    parser.add_argument("--version", action="version", version=f"stormsim {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="simulate one storm with one dispatch strategy")
    run.add_argument("--strategy", choices=strategy_names(), default="weighted",
                     help="dispatch strategy (default: weighted)")
    run.add_argument("--seed", type=int, default=1, help="seed for grid and storm (default: 1)")
    _add_scenario_args(run)

    cmp_ = sub.add_parser("compare", help="run every strategy on the same storm(s) and average the results")
    cmp_.add_argument("--seeds", type=_seeds_arg, default=[1, 2, 3, 4, 5],
                      help='seeds, e.g. "1-5" or "3,7,11" (default: 1-5)')
    cmp_.add_argument("--strategies", help="comma-separated subset of strategies (default: all)")
    _add_scenario_args(cmp_)

    sub.add_parser("strategies", help="list the available dispatch strategies")
    fieldcalc_cli.add_parser(sub)

    web = sub.add_parser("web", help="open the simple browser interface (simulated data, training only)",
                         description="Start a small local website for comparing crew plans and running "
                                     "the field calculators. Needs no extra installs.")
    web.add_argument("--host", default=web_mod.DEFAULT_HOST,
                     help=f"address to listen on (default: {web_mod.DEFAULT_HOST}, this computer only)")
    web.add_argument("--port", type=_port, default=web_mod.DEFAULT_PORT,
                     help=f"port to listen on (default: {web_mod.DEFAULT_PORT})")
    web.add_argument("--no-browser", action="store_true", help="don't open a web browser automatically")
    return parser


def scenario_from_args(args: argparse.Namespace, seed: int = 1) -> Scenario:
    grid_cfg = GRID_PRESETS[args.size]
    if args.substations is not None:
        grid_cfg = replace(grid_cfg, substations=args.substations)
    if args.feeders is not None:
        grid_cfg = replace(grid_cfg, feeders_per_substation=args.feeders)
    grid_cfg.validate()
    return Scenario(
        seed=seed,
        grid=grid_cfg,
        storm=StormConfig.build(args.storm, args.severity),
        crews=CrewConfig(line=args.line_crews, tree=args.tree_crews, assessment=args.assessment_crews),
        speed_kmh=args.speed_kmh,
        horizon_hours=args.horizon,
    )


def _cmd_run(args: argparse.Namespace) -> str:
    scenario = scenario_from_args(args, args.seed)
    grid, damage = scenario.build()
    result = run_scenario(scenario, args.strategy, (grid, damage))
    if args.json:
        return json.dumps({
            "version": __version__,
            "seed": scenario.seed,
            "storm": {"type": scenario.storm.storm_type.value, "severity": scenario.storm.severity,
                      "faults": len(damage.faults), "faults_by_type": damage.counts_by_type()},
            "grid": vars(GridSummary.of(grid)),
            "result": result.to_dict(),
        }, indent=2)
    return format_run(scenario, grid, damage, result)


def _cmd_compare(args: argparse.Namespace) -> str:
    strategies = None
    if args.strategies:
        strategies = [s.strip() for s in args.strategies.split(",") if s.strip()]
        unknown = [s for s in strategies if s not in strategy_names()]
        if unknown:
            raise ValueError(f"unknown strategy: {', '.join(unknown)} (choose from {', '.join(strategy_names())})")
    comp = compare(scenario_from_args(args), args.seeds, strategies)
    if args.json:
        return json.dumps({"version": __version__, **comp.to_dict()}, indent=2)
    return format_compare(comp)


def _cmd_strategies(_: argparse.Namespace) -> str:
    descs = strategy_descriptions()
    width = max(map(len, descs))
    return "\n".join(f"{name.ljust(width)}  {desc}" for name, desc in descs.items())


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "web":
        return web_mod.serve(args.host, args.port, open_browser=not args.no_browser)
    handlers = {
        "run": _cmd_run, "compare": _cmd_compare, "strategies": _cmd_strategies,
        "fieldcalc": fieldcalc_cli.run,
    }
    try:
        output = handlers[args.command](args)
    except ValueError as exc:
        prog = "stormsim fieldcalc" if args.command == "fieldcalc" else "stormsim"
        parser.exit(2, f"{prog}: error: {exc}\n")
    print(output)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
