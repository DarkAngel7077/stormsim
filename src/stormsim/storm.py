"""Seeded storm damage model.

A storm is a straight track across the service territory. Damage likelihood
is highest near the track and falls off with distance, scaled by severity and
by how exposed each kind of node is. Each damaged node gets exactly one fault,
and every fault is an ordered list of work steps, each needing a crew type:

==================  ============================================  =====================
Fault type          Typical cause                                 Work steps (in order)
==================  ============================================  =====================
backbone_fault      insulator/crossarm failure, breaker lockout   assessment -> line
blown_fuse          lateral fuse operated, needs patrol + refuse  line
downed_span         conductor on the ground                       line
broken_pole         pole snapped or leaning                       assessment -> line
tree_on_line        tree or limb through the conductors           tree -> line
==================  ============================================  =====================

Ice storms bring more downed spans and trees, slower line work and slower
travel; wind storms bring more broken poles and backbone faults. All numbers
are illustrative planning values, not utility standards.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from .grid import Grid, NodeKind


class StormType(str, Enum):
    WIND = "wind"
    ICE = "ice"


class CrewType(str, Enum):
    ASSESSMENT = "assessment"
    TREE = "tree"
    LINE = "line"


class FaultType(str, Enum):
    BACKBONE_FAULT = "backbone_fault"
    BLOWN_FUSE = "blown_fuse"
    DOWNED_SPAN = "downed_span"
    BROKEN_POLE = "broken_pole"
    TREE_ON_LINE = "tree_on_line"


SEVERITY_LEVELS: dict[str, float] = {
    "light": 0.5,
    "moderate": 1.0,
    "severe": 2.0,
    "extreme": 3.5,
}


@dataclass(frozen=True)
class WorkStep:
    crew_type: CrewType
    hours: float


@dataclass(frozen=True)
class Fault:
    """A single piece of storm damage on the span/device feeding ``node_id``."""

    id: str
    fault_type: FaultType
    node_id: str
    x: float
    y: float
    steps: tuple[WorkStep, ...]

    def __post_init__(self) -> None:
        if not self.steps:
            raise ValueError(f"fault {self.id} needs at least one work step")
        # Reject NaN/inf too: a NaN finish time never compares equal in the event loop.
        if any(not (math.isfinite(step.hours) and step.hours > 0) for step in self.steps):
            raise ValueError(f"fault {self.id} needs finite, positive step durations")

    @property
    def total_work_hours(self) -> float:
        return sum(step.hours for step in self.steps)

    @property
    def crew_types(self) -> tuple[CrewType, ...]:
        return tuple(step.crew_type for step in self.steps)


@dataclass(frozen=True)
class StormProfile:
    """Per-storm-type behaviour."""

    node_exposure: Mapping[NodeKind, float]
    fault_weights: Mapping[NodeKind, Mapping[FaultType, float]]
    line_work_factor: float
    travel_speed_factor: float


# Probability a node of this kind is damaged at severity 1.0, on the track.
_BASE_DAMAGE = {NodeKind.BACKBONE: 0.06, NodeKind.LATERAL: 0.09, NodeKind.TRANSFORMER: 0.035}

STORM_PROFILES: dict[StormType, StormProfile] = {
    StormType.WIND: StormProfile(
        node_exposure={NodeKind.BACKBONE: 1.0, NodeKind.LATERAL: 1.0, NodeKind.TRANSFORMER: 1.0},
        fault_weights={
            NodeKind.BACKBONE: {
                FaultType.BACKBONE_FAULT: 3, FaultType.BROKEN_POLE: 2,
                FaultType.TREE_ON_LINE: 3, FaultType.DOWNED_SPAN: 2,
            },
            NodeKind.LATERAL: {
                FaultType.BLOWN_FUSE: 5, FaultType.TREE_ON_LINE: 3,
                FaultType.DOWNED_SPAN: 2, FaultType.BROKEN_POLE: 1,
            },
            NodeKind.TRANSFORMER: {
                FaultType.DOWNED_SPAN: 4, FaultType.TREE_ON_LINE: 3, FaultType.BROKEN_POLE: 2,
            },
        },
        line_work_factor=1.0,
        travel_speed_factor=1.0,
    ),
    StormType.ICE: StormProfile(
        node_exposure={NodeKind.BACKBONE: 0.8, NodeKind.LATERAL: 1.2, NodeKind.TRANSFORMER: 1.1},
        fault_weights={
            NodeKind.BACKBONE: {
                FaultType.BACKBONE_FAULT: 2, FaultType.BROKEN_POLE: 1,
                FaultType.TREE_ON_LINE: 3, FaultType.DOWNED_SPAN: 4,
            },
            NodeKind.LATERAL: {
                FaultType.BLOWN_FUSE: 4, FaultType.TREE_ON_LINE: 4,
                FaultType.DOWNED_SPAN: 3, FaultType.BROKEN_POLE: 1,
            },
            NodeKind.TRANSFORMER: {
                FaultType.DOWNED_SPAN: 5, FaultType.TREE_ON_LINE: 4, FaultType.BROKEN_POLE: 1,
            },
        },
        line_work_factor=1.25,
        travel_speed_factor=0.7,
    ),
}

# Uniform ranges (hours) for each step of each fault type.
_STEP_RANGES: dict[FaultType, tuple[tuple[CrewType, float, float], ...]] = {
    FaultType.BACKBONE_FAULT: ((CrewType.ASSESSMENT, 0.5, 1.5), (CrewType.LINE, 2.0, 5.0)),
    FaultType.BLOWN_FUSE: ((CrewType.LINE, 0.5, 1.5),),
    FaultType.DOWNED_SPAN: ((CrewType.LINE, 2.0, 4.0),),
    FaultType.BROKEN_POLE: ((CrewType.ASSESSMENT, 0.5, 1.0), (CrewType.LINE, 4.0, 8.0)),
    FaultType.TREE_ON_LINE: ((CrewType.TREE, 1.0, 3.0), (CrewType.LINE, 1.0, 3.0)),
}


def parse_severity(value: str | float) -> float:
    """Accept a level name (``light`` .. ``extreme``) or a positive number."""
    if isinstance(value, str):
        key = value.strip().lower()
        if key in SEVERITY_LEVELS:
            return SEVERITY_LEVELS[key]
        try:
            value = float(key)
        except ValueError:
            raise ValueError(
                f"unknown severity {value!r}; use one of {', '.join(SEVERITY_LEVELS)} or a number"
            ) from None
    if not math.isfinite(value) or value < 0:
        raise ValueError("severity must be a finite number >= 0")
    return float(value)


@dataclass(frozen=True)
class StormConfig:
    storm_type: StormType = StormType.WIND
    severity: float = 1.0
    track_width_km: float = 6.0

    @classmethod
    def build(cls, storm_type: str | StormType = "wind", severity: str | float = "moderate") -> "StormConfig":
        return cls(StormType(storm_type), parse_severity(severity))

    @property
    def profile(self) -> StormProfile:
        return STORM_PROFILES[self.storm_type]

    @property
    def severity_label(self) -> str:
        for name, level in SEVERITY_LEVELS.items():
            if math.isclose(level, self.severity):
                return name
        return f"severity {self.severity:g}"


@dataclass(frozen=True)
class StormTrack:
    """A straight line through ``(x, y)`` with direction ``heading`` (radians)."""

    x: float
    y: float
    heading: float

    def distance_km(self, px: float, py: float) -> float:
        dx, dy = px - self.x, py - self.y
        return abs(dx * math.sin(self.heading) - dy * math.cos(self.heading))


@dataclass(frozen=True)
class StormDamage:
    config: StormConfig
    track: StormTrack
    faults: tuple[Fault, ...]

    def counts_by_type(self) -> dict[str, int]:
        counts = {ft.value: 0 for ft in FaultType}
        for fault in self.faults:
            counts[fault.fault_type.value] += 1
        return counts

    def fault_nodes(self) -> set[str]:
        return {f.node_id for f in self.faults}


def _quarter_hours(hours: float) -> float:
    """Round to the nearest 15 minutes, never below 15 minutes."""
    return max(0.25, round(hours * 4) / 4)


def damage_probability(kind: NodeKind, config: StormConfig, distance_to_track_km: float) -> float:
    """Chance a node is damaged: base rate x exposure x severity x track intensity."""
    if kind is NodeKind.SUBSTATION:
        return 0.0
    intensity = 0.35 + 0.65 * math.exp(-((distance_to_track_km / config.track_width_km) ** 2))
    p = _BASE_DAMAGE[kind] * config.profile.node_exposure[kind] * config.severity * intensity
    return min(p, 0.95)


def make_fault(
    fault_id: str, fault_type: FaultType, node_id: str, x: float, y: float,
    rng: random.Random, line_work_factor: float = 1.0,
) -> Fault:
    steps = []
    for crew_type, lo, hi in _STEP_RANGES[fault_type]:
        hours = rng.uniform(lo, hi)
        if crew_type is CrewType.LINE:
            hours *= line_work_factor
        steps.append(WorkStep(crew_type, _quarter_hours(hours)))
    return Fault(fault_id, fault_type, node_id, x, y, tuple(steps))


def generate_damage(grid: Grid, config: StormConfig | None = None, seed: int = 0) -> StormDamage:
    """Apply a storm to ``grid``. Identical inputs give identical faults."""
    cfg = config or StormConfig()
    rng = random.Random(f"stormsim-storm:{seed}")
    xs = [n.x for n in grid.nodes.values()]
    ys = [n.y for n in grid.nodes.values()]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    spread = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    track = StormTrack(
        round(cx + rng.uniform(-0.25, 0.25) * spread, 3),
        round(cy + rng.uniform(-0.25, 0.25) * spread, 3),
        round(rng.uniform(0, math.pi), 4),
    )
    profile = cfg.profile
    faults: list[Fault] = []
    for node in grid:
        if node.kind is NodeKind.SUBSTATION:
            continue
        p = damage_probability(node.kind, cfg, track.distance_km(node.x, node.y))
        if rng.random() >= p:
            continue
        weights = profile.fault_weights[node.kind]
        kinds = list(weights)
        fault_type = rng.choices(kinds, weights=[weights[k] for k in kinds])[0]
        if fault_type is FaultType.BLOWN_FUSE:
            # The fuse sits at the tap itself.
            x, y = node.x, node.y
        else:
            # Damage is on the span between the parent and this node.
            parent = grid[node.parent]
            x, y = round((node.x + parent.x) / 2, 3), round((node.y + parent.y) / 2, 3)
        faults.append(make_fault(
            f"F{len(faults) + 1:03d}", fault_type, node.id, x, y, rng, profile.line_work_factor,
        ))
    return StormDamage(cfg, track, tuple(faults))
