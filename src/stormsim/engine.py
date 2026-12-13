"""Event-driven restoration simulation.

The storm hits at t = 0, so every fault exists from the start. Crews begin at a
service centre (depot). Whenever a crew is idle, the dispatch strategy picks
one of the faults whose *next* work step matches that crew's type. The crew
travels there, works the step, and becomes idle again. A fault is repaired
when its last step finishes; at that moment every node with no other broken
span between it and its substation is re-energized.

Events live in a binary heap keyed on (finish time, sequence number), so runs
are fully deterministic. All events that finish at the same instant are
applied before anybody is re-dispatched.
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterable, Sequence

from .grid import CriticalFacility, Grid
from .metrics import FacilityOutcome, Interruption, ReliabilityMetrics, compute_metrics
from .storm import CrewType, Fault, WorkStep

if TYPE_CHECKING:  # pragma: no cover
    from .dispatch import Strategy


@dataclass(frozen=True)
class CrewConfig:
    """How many crews of each type are on the system."""

    line: int = 4
    tree: int = 2
    assessment: int = 2

    def __post_init__(self) -> None:
        if min(self.line, self.tree, self.assessment) < 0:
            raise ValueError("crew counts must be >= 0")

    def counts(self) -> dict[CrewType, int]:
        return {CrewType.ASSESSMENT: self.assessment, CrewType.TREE: self.tree, CrewType.LINE: self.line}

    @property
    def total(self) -> int:
        return self.line + self.tree + self.assessment


@dataclass(frozen=True)
class TravelModel:
    """Straight-line distance x road factor / speed. ``speed_factor`` < 1
    models storm conditions (ice, debris) slowing trucks down."""

    speed_kmh: float = 40.0
    road_factor: float = 1.4
    speed_factor: float = 1.0

    def __post_init__(self) -> None:
        params = (self.speed_kmh, self.road_factor, self.speed_factor)
        if not all(math.isfinite(p) and p > 0 for p in params):
            raise ValueError("travel parameters must be finite and positive")

    def hours(self, x1: float, y1: float, x2: float, y2: float) -> float:
        km = math.hypot(x2 - x1, y2 - y1) * self.road_factor
        return km / (self.speed_kmh * self.speed_factor)


@dataclass
class Crew:
    id: str
    crew_type: CrewType
    x: float
    y: float
    busy: bool = False
    travel_hours: float = 0.0
    work_hours: float = 0.0
    jobs: int = 0

    @property
    def busy_hours(self) -> float:
        return self.travel_hours + self.work_hours


@dataclass(frozen=True)
class Assignment:
    crew_id: str
    fault_id: str
    step: int
    crew_type: CrewType
    dispatched: float
    arrived: float
    finished: float


class RestorationState:
    """Live view of the grid during restoration; this is what strategies query."""

    def __init__(self, grid: Grid, faults: Iterable[Fault], travel: TravelModel):
        self.grid = grid
        self.travel = travel
        self.time = 0.0
        self.faults: dict[str, Fault] = {}
        self.fault_at_node: dict[str, str] = {}
        for fault in faults:
            if fault.id in self.faults:
                raise ValueError(f"duplicate fault id {fault.id!r}")
            if fault.node_id not in grid:
                raise ValueError(f"fault {fault.id} is on unknown node {fault.node_id!r}")
            if fault.node_id in self.fault_at_node:
                raise ValueError(f"node {fault.node_id!r} has more than one fault")
            self.faults[fault.id] = fault
            self.fault_at_node[fault.node_id] = fault.id
        self.next_step: dict[str, int] = {fid: 0 for fid in self.faults}
        self.reserved: set[str] = set()
        self.repaired_at: dict[str, float] = {}
        self.energized: set[str] = grid.energized_nodes(self.fault_at_node)
        self._restorable_cache: dict[str, list[str]] = {}

    # --------------------------------------------------------------- queries
    def open_faults(self) -> list[Fault]:
        return [f for fid, f in self.faults.items() if fid not in self.repaired_at]

    def pending_step(self, fault: Fault) -> WorkStep | None:
        idx = self.next_step[fault.id]
        return fault.steps[idx] if idx < len(fault.steps) else None

    def remaining_work_hours(self, fault: Fault) -> float:
        return sum(step.hours for step in fault.steps[self.next_step[fault.id]:])

    def travel_hours(self, crew: Crew, fault: Fault) -> float:
        return self.travel.hours(crew.x, crew.y, fault.x, fault.y)

    def restorable_nodes(self, fault: Fault) -> list[str]:
        """Nodes that would come back on if this fault alone were repaired now."""
        cached = self._restorable_cache.get(fault.id)
        if cached is not None:
            return cached
        result: list[str] = []
        if fault.id not in self.repaired_at and not any(
            a in self.fault_at_node for a in self.grid.ancestors(fault.node_id)
        ):
            stack = [fault.node_id]
            while stack:
                nid = stack.pop()
                result.append(nid)
                stack.extend(c for c in self.grid.children[nid] if c not in self.fault_at_node)
        self._restorable_cache[fault.id] = result
        return result

    def restorable_customers(self, fault: Fault) -> int:
        return sum(self.grid[n].customers for n in self.restorable_nodes(fault))

    def blocked_customers(self, fault: Fault) -> int:
        """Customers downstream of this fault (all are dark while it is open)."""
        return self.grid.customers_downstream(fault.node_id)

    def restorable_facilities(self, fault: Fault) -> list[CriticalFacility]:
        return [f for n in self.restorable_nodes(fault) for f in self.grid.facilities_at(n)]

    def blocked_facilities(self, fault: Fault) -> list[CriticalFacility]:
        return [f for f in self.grid.facilities if self.grid.is_downstream(f.node_id, of=fault.node_id)]

    # ------------------------------------------------------------- mutation
    def apply_repair(self, fault_id: str, t: float) -> list[str]:
        """Mark a fault repaired at time ``t``; return newly energized nodes."""
        fault = self.faults[fault_id]
        self.repaired_at[fault_id] = t
        del self.fault_at_node[fault.node_id]
        self._restorable_cache.clear()
        now = self.grid.energized_nodes(self.fault_at_node)
        newly = [n for n in self.grid.subtree(fault.node_id) if n in now and n not in self.energized]
        self.energized = now
        return newly


@dataclass
class SimulationResult:
    strategy: str
    metrics: ReliabilityMetrics
    assignments: list[Assignment]
    crews: list[Crew]
    fault_repair_hours: dict[str, float | None]
    node_restore_hours: dict[str, float | None]
    timeline: list[tuple[float, int]] = field(default_factory=list)
    unworkable_faults: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return all(t is not None for t in self.fault_repair_hours.values())

    def customers_out_at(self, hours: float) -> int:
        out = 0
        for t, customers in self.timeline:
            if t <= hours:
                out = customers
        return out

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "complete": self.complete,
            "metrics": self.metrics.to_dict(),
            "unworkable_faults": self.unworkable_faults,
            "timeline": [{"hours": round(t, 3), "customers_out": c} for t, c in self.timeline],
            "crews": [
                {
                    "id": c.id, "type": c.crew_type.value, "jobs": c.jobs,
                    "travel_hours": round(c.travel_hours, 3), "work_hours": round(c.work_hours, 3),
                }
                for c in self.crews
            ],
            "assignments": [
                {
                    "crew": a.crew_id, "fault": a.fault_id, "step": a.step, "crew_type": a.crew_type.value,
                    "dispatched": round(a.dispatched, 3), "arrived": round(a.arrived, 3),
                    "finished": round(a.finished, 3),
                }
                for a in self.assignments
            ],
        }


def default_depot(grid: Grid) -> tuple[float, float]:
    """Service centre at the centroid of the substations."""
    subs = [grid[r] for r in grid.roots]
    return (sum(s.x for s in subs) / len(subs), sum(s.y for s in subs) / len(subs))


def build_crews(config: CrewConfig, depot: tuple[float, float]) -> list[Crew]:
    crews = []
    for crew_type, count in config.counts().items():
        for i in range(1, count + 1):
            crews.append(Crew(f"{crew_type.value}-{i}", crew_type, depot[0], depot[1]))
    return crews


def simulate(
    grid: Grid,
    faults: Sequence[Fault],
    strategy: "Strategy | str",
    crews: CrewConfig | None = None,
    travel: TravelModel | None = None,
    horizon_hours: float = 336.0,
    depot: tuple[float, float] | None = None,
) -> SimulationResult:
    """Run one restoration and return metrics plus the full assignment log."""
    from .dispatch import Strategy, get_strategy

    if isinstance(strategy, str):
        strategy = get_strategy(strategy)
    if not isinstance(strategy, Strategy):
        raise TypeError("strategy must be a Strategy instance or a registered name")
    if not (math.isfinite(horizon_hours) and horizon_hours >= 0):
        raise ValueError("horizon_hours must be a finite number >= 0")
    crews = crews or CrewConfig()
    travel = travel or TravelModel()
    depot = depot or default_depot(grid)

    state = RestorationState(grid, faults, travel)
    crew_list = build_crews(crews, depot)
    crew_by_id = {c.id: c for c in crew_list}
    dark_at_start = [n for n in grid.nodes if n not in state.energized]
    restore_time: dict[str, float] = {}
    assignments: list[Assignment] = []
    heap: list[tuple[float, int, str, str]] = []
    seq = itertools.count()

    def dispatch(t: float) -> None:
        for crew in crew_list:
            if crew.busy:
                continue
            candidates = [
                f for f in state.open_faults()
                if f.id not in state.reserved and state.pending_step(f).crew_type is crew.crew_type
            ]
            if not candidates:
                continue
            choice = strategy.choose(crew, candidates, state)
            if choice is None:
                continue
            if choice not in candidates:
                raise RuntimeError(f"strategy {strategy.name!r} chose a fault that was not offered")
            step = state.pending_step(choice)
            travel_h = state.travel_hours(crew, choice)
            arrive = t + travel_h
            finish = arrive + step.hours
            crew.busy = True
            crew.travel_hours += travel_h
            crew.work_hours += step.hours
            crew.jobs += 1
            crew.x, crew.y = choice.x, choice.y
            state.reserved.add(choice.id)
            assignments.append(Assignment(
                crew.id, choice.id, state.next_step[choice.id], crew.crew_type, t, arrive, finish,
            ))
            heapq.heappush(heap, (finish, next(seq), crew.id, choice.id))

    dispatch(0.0)
    makespan = 0.0
    while heap:
        t = heap[0][0]
        state.time = t
        makespan = t
        while heap and heap[0][0] == t:
            _, _, crew_id, fault_id = heapq.heappop(heap)
            crew_by_id[crew_id].busy = False
            state.reserved.discard(fault_id)
            state.next_step[fault_id] += 1
            if state.pending_step(state.faults[fault_id]) is None:
                for node_id in state.apply_repair(fault_id, t):
                    restore_time[node_id] = t
        dispatch(t)

    horizon = max(horizon_hours, makespan)
    interruptions = [
        Interruption(grid[n].customers, 0.0, restore_time.get(n))
        for n in dark_at_start if grid[n].customers > 0
    ]
    dark = set(dark_at_start)
    facilities = [
        FacilityOutcome(f.id, f.name, f.kind.value, f.node_id in dark, restore_time.get(f.node_id))
        for f in grid.facilities
    ]
    metrics = compute_metrics(
        grid.total_customers, interruptions, horizon,
        crew_busy_hours=[c.busy_hours for c in crew_list], makespan=makespan, facilities=facilities,
    )

    out = sum(i.customers for i in interruptions)
    timeline = [(0.0, out)]
    restored_by_time: dict[float, int] = {}
    for i in interruptions:
        if i.end is not None:
            restored_by_time[i.end] = restored_by_time.get(i.end, 0) + i.customers
    for t in sorted(restored_by_time):
        out -= restored_by_time[t]
        if t == 0.0:
            timeline[0] = (0.0, out)
        else:
            timeline.append((t, out))

    unworkable = [fid for fid in state.faults if fid not in state.repaired_at]
    return SimulationResult(
        strategy=strategy.name,
        metrics=metrics,
        assignments=assignments,
        crews=crew_list,
        fault_repair_hours={fid: state.repaired_at.get(fid) for fid in state.faults},
        node_restore_hours={n: restore_time.get(n) for n in dark_at_start},
        timeline=timeline,
        unworkable_faults=unworkable,
    )
