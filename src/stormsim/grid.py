"""Radial distribution grid model and a seeded synthetic grid generator.

The grid is a forest of trees, one tree per substation. Every non-substation
node has exactly one parent, and the span (wire plus the device protecting it)
that connects a node to its parent is identified by the node itself. So "a
fault at node X" means the span or device feeding X is broken, and X plus
everything downstream of X loses power until that fault is repaired.

Node kinds, from the source outward:

* ``substation``  - the source; never faulted in v0.1.
* ``backbone``    - a section of a feeder's three-phase main line (trunk).
* ``lateral``     - a fused tap where a single-phase lateral leaves the trunk.
* ``transformer`` - a pole-mounted distribution transformer serving customers.

Coordinates are in kilometres on a flat plane.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Collection, Iterable, Iterator


class NodeKind(str, Enum):
    SUBSTATION = "substation"
    BACKBONE = "backbone"
    LATERAL = "lateral"
    TRANSFORMER = "transformer"


class FacilityKind(str, Enum):
    HOSPITAL = "hospital"
    WATER_PUMP = "water_pump"
    SHELTER = "shelter"


#: Relative importance used by critical-load-aware strategies (higher first).
FACILITY_PRIORITY: dict[FacilityKind, int] = {
    FacilityKind.HOSPITAL: 3,
    FacilityKind.WATER_PUMP: 2,
    FacilityKind.SHELTER: 1,
}

#: Restoration order used by the backbone-first strategy (lower first).
NODE_LEVEL: dict[NodeKind, int] = {
    NodeKind.SUBSTATION: 0,
    NodeKind.BACKBONE: 1,
    NodeKind.LATERAL: 2,
    NodeKind.TRANSFORMER: 3,
}


@dataclass(frozen=True)
class Node:
    """One point in the radial network."""

    id: str
    kind: NodeKind
    x: float
    y: float
    parent: str | None = None
    customers: int = 0


@dataclass(frozen=True)
class CriticalFacility:
    """A critical load (hospital, water pump, shelter) served from a node."""

    id: str
    name: str
    kind: FacilityKind
    node_id: str

    @property
    def priority(self) -> int:
        return FACILITY_PRIORITY[self.kind]


class GridError(ValueError):
    """Raised when a grid is structurally invalid."""


class Grid:
    """An immutable radial (tree-shaped) distribution network.

    Node order is preserved from construction and used for every traversal,
    so all results that depend on iteration order are deterministic.
    """

    def __init__(self, nodes: Iterable[Node], facilities: Iterable[CriticalFacility] = ()):
        self.nodes: dict[str, Node] = {}
        for node in nodes:
            if node.id in self.nodes:
                raise GridError(f"duplicate node id {node.id!r}")
            if node.customers < 0:
                raise GridError(f"node {node.id!r} has negative customers")
            self.nodes[node.id] = node

        self.children: dict[str, list[str]] = {nid: [] for nid in self.nodes}
        self.roots: list[str] = []
        for node in self.nodes.values():
            if node.parent is None:
                if node.kind is not NodeKind.SUBSTATION:
                    raise GridError(f"node {node.id!r} has no parent but is not a substation")
                self.roots.append(node.id)
            else:
                if node.kind is NodeKind.SUBSTATION:
                    raise GridError(f"substation {node.id!r} must not have a parent")
                if node.parent not in self.nodes:
                    raise GridError(f"node {node.id!r} references unknown parent {node.parent!r}")
                self.children[node.parent].append(node.id)

        # Depth-first preorder from every root. Any node not reached sits on a
        # cycle (a radial grid cannot have one).
        self._order: list[str] = []
        self._depth: dict[str, int] = {}
        for root in self.roots:
            stack = [(root, 0)]
            while stack:
                nid, depth = stack.pop()
                self._order.append(nid)
                self._depth[nid] = depth
                stack.extend((c, depth + 1) for c in reversed(self.children[nid]))
        if len(self._order) != len(self.nodes):
            raise GridError("grid contains a cycle; distribution grids here must be radial")
        self._index = {nid: i for i, nid in enumerate(self._order)}
        # In preorder, a subtree is a contiguous slice: [index, index + size).
        self._subtree_size: dict[str, int] = {}
        for nid in reversed(self._order):
            self._subtree_size[nid] = 1 + sum(self._subtree_size[c] for c in self.children[nid])

        self.facilities: tuple[CriticalFacility, ...] = tuple(facilities)
        self._facilities_by_node: dict[str, list[CriticalFacility]] = {}
        seen: set[str] = set()
        for fac in self.facilities:
            if fac.id in seen:
                raise GridError(f"duplicate facility id {fac.id!r}")
            seen.add(fac.id)
            if fac.node_id not in self.nodes:
                raise GridError(f"facility {fac.id!r} references unknown node {fac.node_id!r}")
            self._facilities_by_node.setdefault(fac.node_id, []).append(fac)

    # ------------------------------------------------------------------ basics
    def __len__(self) -> int:
        return len(self.nodes)

    def __contains__(self, node_id: object) -> bool:
        return node_id in self.nodes

    def __getitem__(self, node_id: str) -> Node:
        return self.nodes[node_id]

    def __iter__(self) -> Iterator[Node]:
        return (self.nodes[nid] for nid in self._order)

    def nodes_of_kind(self, kind: NodeKind) -> list[Node]:
        return [n for n in self if n.kind is kind]

    @property
    def total_customers(self) -> int:
        return sum(n.customers for n in self.nodes.values())

    def depth(self, node_id: str) -> int:
        return self._depth[node_id]

    def substation_of(self, node_id: str) -> str:
        return self.path_to_root(node_id)[-1]

    def facilities_at(self, node_id: str) -> list[CriticalFacility]:
        return list(self._facilities_by_node.get(node_id, ()))

    # -------------------------------------------------------------- topology
    def path_to_root(self, node_id: str) -> list[str]:
        """Node ids from ``node_id`` (first) up to its substation (last)."""
        path = [node_id]
        parent = self.nodes[node_id].parent
        while parent is not None:
            path.append(parent)
            parent = self.nodes[parent].parent
        return path

    def ancestors(self, node_id: str) -> list[str]:
        """Strict ancestors, nearest first."""
        return self.path_to_root(node_id)[1:]

    def subtree(self, node_id: str) -> list[str]:
        """``node_id`` and everything downstream of it, in preorder."""
        start = self._index[node_id]
        return self._order[start : start + self._subtree_size[node_id]]

    def is_downstream(self, node_id: str, of: str) -> bool:
        """True if ``node_id`` is ``of`` or fed through ``of``."""
        start = self._index[of]
        return start <= self._index[node_id] < start + self._subtree_size[of]

    def customers_downstream(self, node_id: str) -> int:
        return sum(self.nodes[n].customers for n in self.subtree(node_id))

    def energized_nodes(self, faulted: Collection[str]) -> set[str]:
        """Nodes with a fault-free path to their substation.

        ``faulted`` holds node ids whose feeding span/device is broken; each one
        de-energizes itself and its whole subtree.
        """
        faulted = set(faulted)
        energized: set[str] = set()
        stack = [r for r in reversed(self.roots) if r not in faulted]
        while stack:
            nid = stack.pop()
            energized.add(nid)
            stack.extend(c for c in self.children[nid] if c not in faulted)
        return energized

    def distance_km(self, a: str, b: str) -> float:
        na, nb = self.nodes[a], self.nodes[b]
        return math.hypot(na.x - nb.x, na.y - nb.y)

    def summary(self) -> dict[str, int]:
        counts = {kind.value: 0 for kind in NodeKind}
        for node in self.nodes.values():
            counts[node.kind.value] += 1
        counts["feeders"] = sum(
            1
            for node in self.nodes.values()
            if node.kind is NodeKind.BACKBONE and self.nodes[node.parent].kind is NodeKind.SUBSTATION
        )
        counts["customers"] = self.total_customers
        counts["critical_facilities"] = len(self.facilities)
        return counts


# ---------------------------------------------------------------- generation
@dataclass(frozen=True)
class GridConfig:
    """Knobs for the synthetic grid generator. Distances are in km."""

    substations: int = 2
    feeders_per_substation: int = 3
    backbone_sections: tuple[int, int] = (6, 10)
    section_length_km: float = 0.8
    lateral_probability: float = 0.75
    max_laterals_per_section: int = 2
    transformers_per_lateral: tuple[int, int] = (2, 6)
    transformer_spacing_km: float = 0.15
    customers_per_transformer: tuple[int, int] = (1, 12)
    hospitals: int = 1
    water_pumps: int = 2
    shelters: int = 2
    area_km: float = 20.0

    def validate(self) -> None:
        if self.substations < 1:
            raise ValueError("need at least one substation")
        if self.feeders_per_substation < 1:
            raise ValueError("need at least one feeder per substation")
        for name in ("backbone_sections", "transformers_per_lateral", "customers_per_transformer"):
            lo, hi = getattr(self, name)
            if lo < 1 or hi < lo:
                raise ValueError(f"{name} must be a (low, high) range with 1 <= low <= high")
        if not 0.0 <= self.lateral_probability <= 1.0:
            raise ValueError("lateral_probability must be within [0, 1]")
        if self.max_laterals_per_section < 1:
            raise ValueError("max_laterals_per_section must be >= 1")
        if min(self.hospitals, self.water_pumps, self.shelters) < 0:
            raise ValueError("facility counts must be >= 0")
        if self.section_length_km <= 0 or self.transformer_spacing_km <= 0 or self.area_km <= 0:
            raise ValueError("lengths must be positive")


GRID_PRESETS: dict[str, GridConfig] = {
    "small": GridConfig(
        substations=1, feeders_per_substation=2, backbone_sections=(4, 6),
        hospitals=1, water_pumps=1, shelters=1, area_km=10.0,
    ),
    "medium": GridConfig(),
    "large": GridConfig(
        substations=4, feeders_per_substation=4, backbone_sections=(8, 14),
        hospitals=2, water_pumps=4, shelters=3, area_km=35.0,
    ),
}


def _substation_sites(cfg: GridConfig, rng: random.Random) -> list[tuple[float, float]]:
    centre = cfg.area_km / 2
    if cfg.substations == 1:
        return [(centre, centre)]
    radius = cfg.area_km / 4
    offset = rng.uniform(0, 2 * math.pi)
    sites = []
    for i in range(cfg.substations):
        angle = offset + 2 * math.pi * i / cfg.substations
        sites.append((
            round(centre + radius * math.cos(angle) + rng.uniform(-0.5, 0.5), 3),
            round(centre + radius * math.sin(angle) + rng.uniform(-0.5, 0.5), 3),
        ))
    return sites


def generate_grid(config: GridConfig | None = None, seed: int = 0) -> Grid:
    """Build a synthetic radial grid. The same ``config`` and ``seed`` always
    produce an identical grid (ids, coordinates, customer counts, facilities)."""
    cfg = config or GridConfig()
    cfg.validate()
    rng = random.Random(f"stormsim-grid:{seed}")
    nodes: list[Node] = []
    transformer_ids: list[str] = []

    def add(node: Node) -> Node:
        nodes.append(node)
        return node

    for s_idx, (sx, sy) in enumerate(_substation_sites(cfg, rng), start=1):
        sub = add(Node(f"S{s_idx}", NodeKind.SUBSTATION, sx, sy))
        heading0 = rng.uniform(0, 2 * math.pi)
        for f_idx in range(1, cfg.feeders_per_substation + 1):
            feeder_id = f"{sub.id}-F{f_idx}"
            heading = heading0 + 2 * math.pi * (f_idx - 1) / cfg.feeders_per_substation
            prev = sub
            for b_idx in range(1, rng.randint(*cfg.backbone_sections) + 1):
                heading += rng.uniform(-0.25, 0.25)
                step = cfg.section_length_km * rng.uniform(0.8, 1.2)
                section = add(Node(
                    f"{feeder_id}-B{b_idx}", NodeKind.BACKBONE,
                    round(prev.x + step * math.cos(heading), 3),
                    round(prev.y + step * math.sin(heading), 3),
                    parent=prev.id,
                ))
                prev = section
                if rng.random() >= cfg.lateral_probability:
                    continue
                for l_idx in range(1, rng.randint(1, cfg.max_laterals_per_section) + 1):
                    side = 1 if l_idx % 2 else -1
                    lat_heading = heading + side * rng.uniform(math.pi / 3, 2 * math.pi / 3)
                    tap = add(Node(
                        f"{section.id}-L{l_idx}", NodeKind.LATERAL,
                        round(section.x + 0.1 * math.cos(lat_heading), 3),
                        round(section.y + 0.1 * math.sin(lat_heading), 3),
                        parent=section.id,
                    ))
                    upstream = tap
                    for t_idx in range(1, rng.randint(*cfg.transformers_per_lateral) + 1):
                        lat_heading += rng.uniform(-0.3, 0.3)
                        spacing = cfg.transformer_spacing_km * rng.uniform(0.7, 1.3)
                        xfmr = add(Node(
                            f"{tap.id}-T{t_idx}", NodeKind.TRANSFORMER,
                            round(upstream.x + spacing * math.cos(lat_heading), 3),
                            round(upstream.y + spacing * math.sin(lat_heading), 3),
                            parent=upstream.id,
                            customers=rng.randint(*cfg.customers_per_transformer),
                        ))
                        transformer_ids.append(xfmr.id)
                        upstream = xfmr

    wanted = [
        (FacilityKind.HOSPITAL, "Hospital", cfg.hospitals),
        (FacilityKind.WATER_PUMP, "Water Pump", cfg.water_pumps),
        (FacilityKind.SHELTER, "Shelter", cfg.shelters),
    ]
    total_wanted = sum(count for _, _, count in wanted)
    if total_wanted > len(transformer_ids):
        raise ValueError(
            f"grid has {len(transformer_ids)} transformers, not enough for {total_wanted} critical facilities"
        )
    sites = rng.sample(transformer_ids, total_wanted)
    facilities: list[CriticalFacility] = []
    for kind, label, count in wanted:
        for i in range(1, count + 1):
            facilities.append(CriticalFacility(f"{kind.value}-{i}", f"{label} {i}", kind, sites.pop(0)))
    return Grid(nodes, facilities)


@dataclass(frozen=True)
class GridSummary:
    """Small serialisable description of a grid (used in reports)."""

    substations: int
    feeders: int
    backbone_sections: int
    laterals: int
    transformers: int
    customers: int
    critical_facilities: int = field(default=0)

    @classmethod
    def of(cls, grid: Grid) -> "GridSummary":
        s = grid.summary()
        return cls(
            substations=s["substation"], feeders=s["feeders"], backbone_sections=s["backbone"],
            laterals=s["lateral"], transformers=s["transformer"], customers=s["customers"],
            critical_facilities=s["critical_facilities"],
        )
