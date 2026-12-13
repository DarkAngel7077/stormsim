from __future__ import annotations

import pytest

from helpers import DEPOT, SLOW, crews, line_fault
from stormsim.dispatch import (
    RankedStrategy,
    Strategy,
    WeightedPriority,
    _REGISTRY,
    get_strategy,
    register,
    strategy_names,
)
from stormsim.engine import Crew, RestorationState, simulate
from stormsim.grid import GRID_PRESETS, Grid, Node, NodeKind, generate_grid
from stormsim.storm import CrewType, StormConfig, generate_damage

ALL = ["nearest", "largest-outage", "critical-first", "backbone-first", "weighted"]


def first_pick(grid, faults, name, **kwargs):
    result = simulate(grid, faults, get_strategy(name, **kwargs), crews(), SLOW, depot=DEPOT)
    return result.assignments[0].fault_id, result


def test_registry_has_all_builtins():
    assert strategy_names()[:5] == ALL
    for name in ALL:
        assert get_strategy(name).name == name


def test_unknown_strategy():
    with pytest.raises(ValueError, match="unknown strategy"):
        get_strategy("coin-flip")


def test_custom_strategy_can_be_registered(tiny_grid):
    @register
    class FarthestFirst(RankedStrategy):
        name = "test-farthest"
        description = "test only"

        def rank(self, fault, crew, state):
            return (-state.travel_hours(crew, fault),)

    try:
        faults = [line_fault("F1", "L1", 1, 1), line_fault("F2", "T3", 3, 0)]
        pick, _ = first_pick(tiny_grid, faults, "test-farthest")
        assert pick == "F2"
        with pytest.raises(ValueError, match="already registered"):
            register(type("Other", (FarthestFirst,), {}))
    finally:
        _REGISTRY.pop("test-farthest")


def test_strategy_must_pick_a_candidate(tiny_grid):
    class Rogue(Strategy):
        name = "rogue"

        def choose(self, crew, candidates, state):
            return line_fault("X", "B1", 0, 0)

    with pytest.raises(RuntimeError, match="not offered"):
        simulate(tiny_grid, [line_fault("F1", "B1", 1, 0)], Rogue(), crews(), SLOW)


def test_nearest_vs_largest_outage_hand_computed(tiny_grid):
    # F1 on L1 (15 customers) is closer; F2 on B2 (28 customers) is bigger.
    faults = [line_fault("F1", "L1", 1.0, 0.5), line_fault("F2", "B2", 1.5, 0.0)]
    near_pick, near = first_pick(tiny_grid, faults, "nearest")
    big_pick, big = first_pick(tiny_grid, faults, "largest-outage")
    assert near_pick == "F1" and big_pick == "F2"
    d1, d12 = (1.0 ** 2 + 0.5 ** 2) ** 0.5 / 10, (0.5 ** 2 + 0.5 ** 2) ** 0.5 / 10
    assert near.metrics.customer_hours == pytest.approx(15 * (d1 + 1) + 28 * (d1 + 1 + d12 + 1))
    assert big.metrics.customer_hours == pytest.approx(28 * (0.15 + 1) + 15 * (0.15 + 1 + d12 + 1))
    assert big.metrics.customer_hours < near.metrics.customer_hours


def test_critical_first_goes_to_the_hospital(tiny_grid):
    # Hospital is on L2 (8 customers); L1 has 15 customers and is closer.
    faults = [line_fault("F1", "L1", 1.0, 0.5), line_fault("F2", "L2", 2.0, 0.5)]
    assert first_pick(tiny_grid, faults, "critical-first")[0] == "F2"
    assert first_pick(tiny_grid, faults, "largest-outage")[0] == "F1"


def test_critical_first_clears_upstream_path_to_hospital(tiny_grid):
    # Hospital is blocked by B2 (upstream) and L2; B2 must go first since only it restores now.
    faults = [line_fault("F1", "L2", 2.0, 0.5), line_fault("F2", "B2", 1.5, 0.0),
              line_fault("F3", "L1", 0.5, 0.5)]
    _, result = first_pick(tiny_grid, faults, "critical-first")
    assert [a.fault_id for a in result.assignments] == ["F2", "F1", "F3"]


def test_backbone_first_prefers_main_line_over_bigger_lateral():
    grid = Grid([
        Node("S1", NodeKind.SUBSTATION, 0, 0),
        Node("B1", NodeKind.BACKBONE, 1, 0, parent="S1"),
        Node("L1", NodeKind.LATERAL, 1, 1, parent="B1"),
        Node("T1", NodeKind.TRANSFORMER, 1, 2, parent="L1", customers=50),
        Node("B2", NodeKind.BACKBONE, 2, 0, parent="B1"),
        Node("T2", NodeKind.TRANSFORMER, 2, 1, parent="B2", customers=5),
    ])
    faults = [line_fault("F1", "L1", 1, 0.5), line_fault("F2", "B2", 1.5, 0)]
    assert first_pick(grid, faults, "backbone-first")[0] == "F2"
    assert first_pick(grid, faults, "largest-outage")[0] == "F1"


def test_weighted_score_hand_computed(tiny_grid):
    faults = [line_fault("F1", "L1", 1.0, 0.0, hours=1.5)]
    state = RestorationState(tiny_grid, faults, SLOW)
    crew = Crew("line-1", CrewType.LINE, 0.0, 0.0)
    # 15 customers restorable now, no critical load; 0.1 h travel + 1.5 h work.
    assert WeightedPriority().score(faults[0], crew, state) == pytest.approx(15 / 1.6)
    # Blocked-but-not-restorable value is discounted by future_weight.
    faults = [line_fault("F1", "B2", 2, 0, 1.0), line_fault("F2", "L2", 2, 1, 1.0)]
    state = RestorationState(tiny_grid, faults, SLOW)
    w = WeightedPriority(critical_weight=100, future_weight=0.25)
    # F1: now 20 customers, later 28 -> 20 + 0.25*8 = 22; hospital (3) blocked only -> 100*0.25*3 = 75
    assert w.score(faults[0], crew, state) == pytest.approx((22 + 75) / 1.2)


def test_weighted_trades_off_critical_weight(tiny_grid):
    faults = [line_fault("F1", "L1", 1.0, 0.5), line_fault("F2", "L2", 2.0, 0.5)]
    assert first_pick(tiny_grid, faults, "weighted")[0] == "F2"
    assert first_pick(tiny_grid, faults, "weighted", critical_weight=0)[0] == "F1"


@pytest.mark.parametrize("name", ALL)
def test_every_strategy_restores_a_real_storm(name):
    grid = generate_grid(GRID_PRESETS["small"], seed=4)
    damage = generate_damage(grid, StormConfig.build("wind", "extreme"), seed=4)
    assert damage.faults
    result = simulate(grid, damage.faults, name)
    assert result.complete
    assert result.metrics.unrestored_customers == 0
    assert result.metrics.customer_hours > 0
    assert len(result.assignments) == sum(len(f.steps) for f in damage.faults)


@pytest.mark.parametrize("name", ALL)
def test_every_strategy_is_deterministic(name):
    grid = generate_grid(GRID_PRESETS["small"], seed=9)
    damage = generate_damage(grid, StormConfig.build("ice", "severe"), seed=9)
    assert simulate(grid, damage.faults, name).to_dict() == simulate(grid, damage.faults, name).to_dict()
