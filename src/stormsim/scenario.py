"""Scenarios (grid + storm + crews) and head-to-head strategy comparison."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Sequence

from .dispatch import get_strategy, strategy_names
from .engine import CrewConfig, SimulationResult, TravelModel, simulate
from .grid import GRID_PRESETS, Grid, GridConfig, generate_grid
from .storm import StormConfig, StormDamage, generate_damage


@dataclass(frozen=True)
class Scenario:
    """Everything needed to reproduce one simulated storm."""

    seed: int = 1
    grid: GridConfig = field(default_factory=lambda: GRID_PRESETS["medium"])
    storm: StormConfig = field(default_factory=StormConfig)
    crews: CrewConfig = field(default_factory=CrewConfig)
    speed_kmh: float = 40.0
    road_factor: float = 1.4
    horizon_hours: float = 336.0

    def with_seed(self, seed: int) -> "Scenario":
        return Scenario(seed, self.grid, self.storm, self.crews, self.speed_kmh, self.road_factor, self.horizon_hours)

    def build(self) -> tuple[Grid, StormDamage]:
        grid = generate_grid(self.grid, seed=self.seed)
        return grid, generate_damage(grid, self.storm, seed=self.seed)

    def travel_model(self) -> TravelModel:
        return TravelModel(self.speed_kmh, self.road_factor, self.storm.profile.travel_speed_factor)


def run_scenario(scenario: Scenario, strategy: str = "weighted", built: tuple[Grid, StormDamage] | None = None) -> SimulationResult:
    grid, damage = built or scenario.build()
    return simulate(
        grid, damage.faults, get_strategy(strategy), scenario.crews,
        scenario.travel_model(), scenario.horizon_hours,
    )


# ReliabilityMetrics attributes averaged in a comparison. Lower is better for
# all except pct_restored_24h.
_AVERAGED = (
    "saidi_min", "saifi", "caidi_min", "customer_hours", "etr_hours",
    "pct_restored_24h", "critical_avg_hours", "critical_max_hours", "crew_utilization_pct",
)


def _mean_or_none(values: Sequence[float | None]) -> float | None:
    if not values or any(v is None for v in values):
        return None
    return mean(values)


@dataclass
class StrategySummary:
    strategy: str
    runs: int
    wins: int
    means: dict[str, float | None]

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy, "runs": self.runs, "wins": self.wins,
            "mean": {k: None if v is None else round(v, 3) for k, v in self.means.items()},
        }


@dataclass
class Comparison:
    scenario: Scenario
    seeds: list[int]
    results: dict[str, list[SimulationResult]]
    faults_per_seed: list[int]
    customers_per_seed: list[int]
    interrupted_per_seed: list[int]

    def summaries(self) -> list[StrategySummary]:
        """Mean metrics per strategy, best (lowest customer-hours) first.

        ``wins`` counts seeds where the strategy had the lowest customer-hours
        interrupted (ties within 1e-9 all count as wins).
        """
        wins = {name: 0 for name in self.results}
        for i in range(len(self.seeds)):
            chis = {name: runs[i].metrics.customer_hours for name, runs in self.results.items()}
            best = min(chis.values())
            for name, chi in chis.items():
                if chi - best <= 1e-9:
                    wins[name] += 1
        out = []
        for name, runs in self.results.items():
            means = {attr: _mean_or_none([getattr(r.metrics, attr) for r in runs]) for attr in _AVERAGED}
            out.append(StrategySummary(name, len(runs), wins[name], means))
        out.sort(key=lambda s: (s.means["customer_hours"], s.strategy))
        return out

    def to_dict(self) -> dict:
        return {
            "seeds": self.seeds,
            "storm": {"type": self.scenario.storm.storm_type.value, "severity": self.scenario.storm.severity},
            "crews": {"line": self.scenario.crews.line, "tree": self.scenario.crews.tree,
                      "assessment": self.scenario.crews.assessment},
            "faults_per_seed": self.faults_per_seed,
            "customers_per_seed": self.customers_per_seed,
            "customers_interrupted_per_seed": self.interrupted_per_seed,
            "strategies": [s.to_dict() for s in self.summaries()],
        }


def compare(scenario: Scenario, seeds: Sequence[int], strategies: Sequence[str] | None = None) -> Comparison:
    """Run every strategy on the same storm(s); each seed builds one grid+storm."""
    if not seeds:
        raise ValueError("need at least one seed")
    names = list(strategies or strategy_names())
    results: dict[str, list[SimulationResult]] = {name: [] for name in names}
    faults, customers, interrupted = [], [], []
    for seed in seeds:
        sc = scenario.with_seed(seed)
        built = sc.build()
        faults.append(len(built[1].faults))
        customers.append(built[0].total_customers)
        for name in names:
            results[name].append(run_scenario(sc, name, built))
        interrupted.append(results[names[0]][-1].metrics.customers_interrupted)
    return Comparison(scenario, list(seeds), results, faults, customers, interrupted)
