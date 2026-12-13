"""Small builders shared by the engine and strategy tests."""

from __future__ import annotations

from stormsim.engine import CrewConfig, TravelModel
from stormsim.storm import CrewType, Fault, FaultType, WorkStep

#: 10 km/h with no road factor: travel hours = straight-line km / 10.
SLOW = TravelModel(speed_kmh=10.0, road_factor=1.0)
DEPOT = (0.0, 0.0)


def line_fault(fid: str, node: str, x: float, y: float, hours: float = 1.0,
               fault_type: FaultType = FaultType.DOWNED_SPAN) -> Fault:
    return Fault(fid, fault_type, node, x, y, (WorkStep(CrewType.LINE, hours),))


def crews(line: int = 1, tree: int = 0, assessment: int = 0) -> CrewConfig:
    return CrewConfig(line=line, tree=tree, assessment=assessment)
