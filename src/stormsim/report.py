"""Plain-text report formatting for the CLI."""

from __future__ import annotations

from typing import Sequence

from . import __version__
from .engine import SimulationResult
from .grid import Grid, GridSummary
from .scenario import Comparison, Scenario
from .storm import StormDamage

_FAULT_LABELS = {
    "backbone_fault": "backbone",
    "blown_fuse": "blown fuse",
    "downed_span": "downed span",
    "broken_pole": "broken pole",
    "tree_on_line": "tree on line",
}


def format_table(headers: Sequence[str], rows: Sequence[Sequence[str]], align: str | None = None) -> str:
    """Left-align column 0 and right-align the rest unless ``align`` ('l'/'r' per column) says otherwise."""
    align = align or "l" + "r" * (len(headers) - 1)
    widths = [max(len(str(c)) for c in col) for col in zip(headers, *rows)]

    def line(cells: Sequence[str]) -> str:
        parts = [str(c).ljust(w) if a == "l" else str(c).rjust(w) for c, w, a in zip(cells, widths, align)]
        return "  ".join(parts).rstrip()

    rule = "  ".join("-" * w for w in widths)
    return "\n".join([line(headers), rule, *(line(r) for r in rows)])


def fmt_num(value: float | None, digits: int = 1, unit: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value:,.{digits}f}{unit}"


def storm_label(scenario: Scenario) -> str:
    return f"{scenario.storm.severity_label} {scenario.storm.storm_type.value} storm"


def crews_label(scenario: Scenario) -> str:
    c = scenario.crews
    return f"{c.line} line, {c.tree} tree, {c.assessment} assessment"


def damage_label(damage: StormDamage) -> str:
    counts = [f"{n} {_FAULT_LABELS[k]}" for k, n in damage.counts_by_type().items() if n]
    return f"{len(damage.faults)} faults" + (f" ({', '.join(counts)})" if counts else "")


def plural(count: int, noun: str) -> str:
    """``plural(1, "feeder") -> "1 feeder"``, ``plural(3, "feeder") -> "3 feeders"``."""
    return f"{count:,} {noun}" + ("" if count == 1 else "s")


def grid_label(grid: Grid) -> str:
    s = GridSummary.of(grid)
    return ", ".join([
        plural(s.substations, "substation"), plural(s.feeders, "feeder"), plural(s.laterals, "lateral"),
        plural(s.transformers, "transformer"), plural(s.customers, "customer"),
        plural(s.critical_facilities, "critical facility").replace("facilitys", "facilities"),
    ])


def _curve(result: SimulationResult, width: int = 30) -> list[str]:
    peak = result.timeline[0][1]
    if peak == 0:
        return ["  nobody lost power"]
    etr = result.metrics.etr_hours
    end = etr if etr is not None else result.timeline[-1][0]
    marks = [0, 2, 4, 8, 12, 16, 24, 36, 48, 72, 96, 120, 168]
    hours = [h for h in marks if h < end] + [end]
    lines = []
    for h in hours:
        out = result.customers_out_at(h)
        bar = "#" * round(width * out / peak)
        lines.append(f"  {h:6.1f} h  {bar.ljust(width)}  {out:,} out")
    if etr is None:
        lines.append(f"  not complete: {result.metrics.unrestored_customers:,} customers never restored "
                     f"(no crew of a required type for {len(result.unworkable_faults)} fault(s))")
    return lines


def format_run(scenario: Scenario, grid: Grid, damage: StormDamage, result: SimulationResult) -> str:
    m = result.metrics
    pct_out = 100 * m.customers_interrupted / m.total_customers if m.total_customers else 0
    lines = [
        f"StormSim {__version__}  |  strategy: {result.strategy}  |  seed {scenario.seed}",
        "",
        f"Grid    {grid_label(grid)}",
        f"Storm   {storm_label(scenario)}: {damage_label(damage)}",
        f"Crews   {crews_label(scenario)}",
        f"Outage  {m.customers_interrupted:,} of {m.total_customers:,} customers lost power ({pct_out:.1f}%)",
        "",
        "Reliability",
        format_table(["Metric", "Value"], [
            ["SAIDI", fmt_num(m.saidi_min, 1, " min")],
            ["SAIFI", fmt_num(m.saifi, 3)],
            ["CAIDI", fmt_num(m.caidi_min, 1, " min")],
            ["Customer-hours interrupted", fmt_num(m.customer_hours, 1)],
            ["ETR (last customer restored)", fmt_num(m.etr_hours, 2, " h")],
            ["Restored within 24 h", fmt_num(m.pct_restored_24h, 1, " %")],
            ["Crew utilization", fmt_num(m.crew_utilization_pct, 1, " %")],
            ["Faults repaired", f"{sum(t is not None for t in result.fault_repair_hours.values())} / "
                                f"{len(result.fault_repair_hours)}"],
        ]),
    ]
    if m.facilities:
        rows = []
        for f in m.facilities:
            if not f.lost_power:
                status = "never lost power"
            elif f.restored_hours is None:
                status = "NOT restored"
            else:
                status = f"{f.restored_hours:.2f} h"
            rows.append([f.name, f.kind.replace("_", " "), status])
        lines += ["", "Critical facilities", format_table(["Facility", "Type", "Restored"], rows, "llr")]
    lines += ["", "Restoration curve (customers still out)", *_curve(result)]
    return "\n".join(lines)


def _seed_label(seeds: Sequence[int]) -> str:
    if len(seeds) > 1 and list(seeds) == list(range(seeds[0], seeds[0] + len(seeds))):
        return f"seeds {seeds[0]}-{seeds[-1]}"
    return ("seed " if len(seeds) == 1 else "seeds ") + ", ".join(map(str, seeds))


def format_compare(comp: Comparison) -> str:
    sc = comp.scenario
    n = len(comp.seeds)
    summaries = comp.summaries()
    saifi = summaries[0].means["saifi"]
    rows = []
    for s in summaries:
        m = s.means
        rows.append([
            s.strategy, f"{s.wins}/{n}", fmt_num(m["saidi_min"]), fmt_num(m["caidi_min"]),
            fmt_num(m["customer_hours"], 0), fmt_num(m["etr_hours"]), fmt_num(m["pct_restored_24h"]),
            fmt_num(m["critical_avg_hours"]), fmt_num(m["critical_max_hours"]),
            fmt_num(m["crew_utilization_pct"]),
        ])
    headers = ["Strategy", "Wins", "SAIDI min", "CAIDI min", "Cust-hrs", "ETR h",
               "24h %", "Crit avg h", "Crit max h", "Util %"]
    total_cust = sum(comp.customers_per_seed)
    total_out = sum(comp.interrupted_per_seed)
    lines = [
        f"StormSim {__version__}  |  compare  |  {storm_label(sc)}  |  {_seed_label(comp.seeds)}",
        f"Crews: {crews_label(sc)}  |  grid: {plural(sc.grid.substations, 'substation')} x "
        f"{plural(sc.grid.feeders_per_substation, 'feeder')}",
        "",
        "Per seed: " + "  |  ".join(
            f"{seed}: {f} faults, {o:,}/{c:,} out"
            for seed, f, o, c in zip(comp.seeds, comp.faults_per_seed, comp.interrupted_per_seed,
                                     comp.customers_per_seed)
        ) if n <= 3 else f"Faults per seed: {', '.join(map(str, comp.faults_per_seed))}  |  "
        f"customers out: {total_out:,} of {total_cust:,} across all seeds ({100 * total_out / max(total_cust, 1):.1f}%)",
        "",
        f"Means over {n} seed{'s' if n != 1 else ''}, best customer-hours first:",
        format_table(headers, rows),
        "",
        f"Mean SAIFI is {fmt_num(saifi, 3)} for every strategy: dispatch order changes how long customers are out,",
        "not whether they lose power. Wins = seeds where the strategy had the fewest customer-hours.",
    ]
    return "\n".join(lines)
