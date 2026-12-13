from __future__ import annotations

import random

import pytest

from stormsim.grid import GRID_PRESETS, NodeKind, generate_grid
from stormsim.storm import (
    CrewType,
    Fault,
    FaultType,
    StormConfig,
    StormType,
    WorkStep,
    damage_probability,
    generate_damage,
    make_fault,
    parse_severity,
)


@pytest.fixture(scope="module")
def grid():
    return generate_grid(GRID_PRESETS["medium"], seed=11)


def test_same_seed_same_damage(grid):
    cfg = StormConfig.build("wind", "severe")
    assert generate_damage(grid, cfg, seed=9) == generate_damage(grid, cfg, seed=9)


def test_different_seed_different_damage(grid):
    cfg = StormConfig.build("wind", "severe")
    assert generate_damage(grid, cfg, seed=1).faults != generate_damage(grid, cfg, seed=2).faults


def test_zero_severity_means_no_damage(grid):
    damage = generate_damage(grid, StormConfig.build("wind", 0), seed=1)
    assert damage.faults == ()


def test_more_severe_storms_do_more_damage(grid):
    def total(level):
        return sum(len(generate_damage(grid, StormConfig.build("wind", level), seed=s).faults) for s in range(5))
    assert total("light") < total("moderate") < total("severe") < total("extreme")


def test_faults_reference_real_non_substation_nodes_once(grid):
    damage = generate_damage(grid, StormConfig.build("ice", "extreme"), seed=4)
    nodes = [f.node_id for f in damage.faults]
    assert len(nodes) == len(set(nodes))
    for nid in nodes:
        assert nid in grid and grid[nid].kind is not NodeKind.SUBSTATION


def test_fault_types_match_node_kinds(grid):
    damage = generate_damage(grid, StormConfig.build("wind", "extreme"), seed=8)
    for fault in damage.faults:
        kind = grid[fault.node_id].kind
        if fault.fault_type is FaultType.BLOWN_FUSE:
            assert kind is NodeKind.LATERAL
        if fault.fault_type is FaultType.BACKBONE_FAULT:
            assert kind is NodeKind.BACKBONE


def test_crew_requirements_per_fault_type(grid):
    damage = generate_damage(grid, StormConfig.build("wind", "extreme"), seed=8)
    expected = {
        FaultType.BACKBONE_FAULT: (CrewType.ASSESSMENT, CrewType.LINE),
        FaultType.BLOWN_FUSE: (CrewType.LINE,),
        FaultType.DOWNED_SPAN: (CrewType.LINE,),
        FaultType.BROKEN_POLE: (CrewType.ASSESSMENT, CrewType.LINE),
        FaultType.TREE_ON_LINE: (CrewType.TREE, CrewType.LINE),
    }
    seen = set()
    for fault in damage.faults:
        assert fault.crew_types == expected[fault.fault_type]
        seen.add(fault.fault_type)
    assert seen == set(FaultType)  # an extreme storm on this grid hits every type


def test_durations_are_quarter_hours(grid):
    damage = generate_damage(grid, StormConfig.build("ice", "severe"), seed=3)
    for fault in damage.faults:
        for step in fault.steps:
            assert step.hours >= 0.25
            assert (step.hours * 4) == pytest.approx(round(step.hours * 4))


def test_ice_slows_line_work():
    wind = make_fault("F1", FaultType.DOWNED_SPAN, "X", 0, 0, random.Random(1), line_work_factor=1.0)
    ice = make_fault("F1", FaultType.DOWNED_SPAN, "X", 0, 0, random.Random(1), line_work_factor=1.25)
    assert ice.total_work_hours > wind.total_work_hours


def test_damage_probability_shape():
    cfg = StormConfig(StormType.WIND, 1.0)
    assert damage_probability(NodeKind.SUBSTATION, cfg, 0) == 0
    near = damage_probability(NodeKind.LATERAL, cfg, 0)
    far = damage_probability(NodeKind.LATERAL, cfg, 50)
    assert near > far > 0
    assert damage_probability(NodeKind.LATERAL, StormConfig(StormType.WIND, 100.0), 0) == 0.95


def test_parse_severity():
    assert parse_severity("Severe") == 2.0
    assert parse_severity("1.5") == 1.5
    assert parse_severity(3) == 3.0
    with pytest.raises(ValueError):
        parse_severity("apocalyptic")
    with pytest.raises(ValueError):
        parse_severity(-1)


def test_severity_label():
    assert StormConfig.build("ice", "severe").severity_label == "severe"
    assert StormConfig.build("ice", 1.7).severity_label == "severity 1.7"


def test_fault_validation():
    with pytest.raises(ValueError):
        Fault("F1", FaultType.DOWNED_SPAN, "X", 0, 0, ())
    with pytest.raises(ValueError):
        Fault("F1", FaultType.DOWNED_SPAN, "X", 0, 0, (WorkStep(CrewType.LINE, 0),))


def test_counts_by_type_adds_up(grid):
    damage = generate_damage(grid, StormConfig.build("wind", "severe"), seed=5)
    assert sum(damage.counts_by_type().values()) == len(damage.faults)
