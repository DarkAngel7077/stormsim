from __future__ import annotations

import math

import pytest

from helpers import DEPOT, SLOW, crews, line_fault
from stormsim.engine import CrewConfig, RestorationState, TravelModel, simulate
from stormsim.grid import GRID_PRESETS, generate_grid
from stormsim.storm import CrewType, Fault, FaultType, StormConfig, WorkStep, generate_damage


def run(grid, faults, strategy="largest-outage", crew_cfg=None, horizon=100.0):
    return simulate(grid, faults, strategy, crew_cfg or crews(), SLOW, horizon, depot=DEPOT)


def test_no_damage(tiny_grid):
    result = run(tiny_grid, [])
    m = result.metrics
    assert m.customers_interrupted == 0 and m.customer_hours == 0
    assert m.etr_hours == 0.0
    assert result.assignments == [] and result.complete
    assert result.timeline == [(0.0, 0)]


def test_single_backbone_fault_hand_computed(tiny_grid):
    # Crew at (0,0) drives 0.5 km at 10 km/h (0.05 h) then works 2 h.
    result = run(tiny_grid, [line_fault("F1", "B1", 0.5, 0.0, hours=2.0)])
    m = result.metrics
    assert m.customers_interrupted == 43
    assert m.etr_hours == pytest.approx(2.05)
    assert m.customer_hours == pytest.approx(43 * 2.05)
    assert m.saidi_min == pytest.approx(2.05 * 60)
    assert m.saifi == pytest.approx(1.0)
    assert m.caidi_min == pytest.approx(123.0)
    assert m.crew_utilization_pct == pytest.approx(100.0)
    (hospital,) = m.facilities
    assert hospital.lost_power and hospital.restored_hours == pytest.approx(2.05)


def test_upstream_then_downstream_hand_computed(tiny_grid):
    faults = [line_fault("F1", "B1", 1.0, 0.0, 2.0), line_fault("F2", "L1", 1.0, 1.0, 1.0)]
    result = run(tiny_grid, faults)
    # B1 first (restores T3+T4 = 28 at 0.1 + 2 = 2.1), then L1 (+0.1 travel + 1 h = 3.2).
    assert [a.fault_id for a in result.assignments] == ["F1", "F2"]
    assert result.node_restore_hours["T3"] == pytest.approx(2.1)
    assert result.node_restore_hours["T1"] == pytest.approx(3.2)
    assert result.metrics.customer_hours == pytest.approx(28 * 2.1 + 15 * 3.2)
    assert result.timeline == [(0.0, 43), (pytest.approx(2.1), 15), (pytest.approx(3.2), 0)]


def test_downstream_repair_waits_for_upstream(tiny_grid):
    # Two crews: one fixes the lateral quickly, but T1 stays dark until B1 is done.
    faults = [line_fault("F1", "B1", 1.0, 0.0, 3.0), line_fault("F2", "L1", 0.1, 0.1, 0.5)]
    result = run(tiny_grid, faults, "nearest", crews(line=2))
    assert result.fault_repair_hours["F2"] < result.fault_repair_hours["F1"]
    assert result.node_restore_hours["T1"] == pytest.approx(result.fault_repair_hours["F1"])
    assert result.customers_out_at(1.0) == 43


def test_multi_step_fault_needs_both_crews_in_order(tiny_grid):
    tree_fault = Fault("F1", FaultType.TREE_ON_LINE, "L1", 0.0, 1.0,
                       (WorkStep(CrewType.TREE, 1.5), WorkStep(CrewType.LINE, 1.0)))
    result = run(tiny_grid, [tree_fault], crew_cfg=crews(line=1, tree=1))
    tree_job, line_job = result.assignments
    assert tree_job.crew_type is CrewType.TREE and line_job.crew_type is CrewType.LINE
    # tree: 0.1 h travel + 1.5 h work = 1.6; line crew leaves the depot at 1.6
    assert line_job.dispatched == pytest.approx(1.6)
    assert result.fault_repair_hours["F1"] == pytest.approx(1.6 + 0.1 + 1.0)


def test_missing_crew_type_leaves_fault_unrepaired(tiny_grid):
    tree_fault = Fault("F1", FaultType.TREE_ON_LINE, "L1", 0.0, 1.0,
                       (WorkStep(CrewType.TREE, 1.0), WorkStep(CrewType.LINE, 1.0)))
    ok = line_fault("F2", "L2", 2.0, 0.5, 1.0)
    result = run(tiny_grid, [tree_fault, ok], crew_cfg=crews(line=1, tree=0), horizon=100.0)
    assert not result.complete
    assert result.unworkable_faults == ["F1"]
    m = result.metrics
    assert m.etr_hours is None
    assert m.unrestored_customers == 15
    # 15 customers dark for the whole 100 h horizon; 8 customers (L2) back at 0.206.. + 1
    restore_l2 = result.node_restore_hours["T4"]
    assert m.customer_hours == pytest.approx(15 * 100 + 8 * restore_l2)


def test_no_crews_at_all(tiny_grid):
    result = run(tiny_grid, [line_fault("F1", "B1", 1, 0)], crew_cfg=CrewConfig(0, 0, 0), horizon=24)
    assert result.metrics.customer_hours == pytest.approx(43 * 24)
    assert result.metrics.crew_utilization_pct == 0


def test_simultaneous_completions_are_deterministic(tiny_grid):
    faults = [line_fault("F1", "L1", 1.0, 1.0), line_fault("F2", "L2", 1.0, -1.0)]
    a = run(tiny_grid, faults, "nearest", crews(line=2)).to_dict()
    b = run(tiny_grid, faults, "nearest", crews(line=2)).to_dict()
    assert a == b


def test_restoration_state_queries(tiny_grid):
    faults = [line_fault("F1", "B1", 1, 0), line_fault("F2", "L2", 2, 1)]
    state = RestorationState(tiny_grid, faults, SLOW)
    f1, f2 = faults
    assert state.restorable_customers(f1) == 15 + 20  # T1, T2, T3 (L2 still broken)
    assert state.restorable_customers(f2) == 0  # B1 still broken upstream
    assert state.blocked_customers(f2) == 8
    assert [f.id for f in state.blocked_facilities(f1)] == ["hospital-1"]
    assert state.restorable_facilities(f1) == []
    newly = state.apply_repair("F1", 1.0)
    assert set(newly) == {"B1", "L1", "T1", "T2", "B2", "T3"}
    assert state.restorable_customers(f2) == 8
    assert [f.id for f in state.restorable_facilities(f2)] == ["hospital-1"]


def test_restoration_state_rejects_bad_faults(tiny_grid):
    with pytest.raises(ValueError):
        RestorationState(tiny_grid, [line_fault("F1", "NOPE", 0, 0)], SLOW)
    with pytest.raises(ValueError):
        RestorationState(tiny_grid, [line_fault("F1", "B1", 0, 0), line_fault("F2", "B1", 0, 0)], SLOW)


def test_travel_model():
    assert TravelModel(40, 1.5).hours(0, 0, 4, 0) == pytest.approx(4 * 1.5 / 40)
    assert TravelModel(40, 1.0, speed_factor=0.5).hours(0, 0, 20, 0) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        TravelModel(0)


def test_full_storm_restores_everyone_and_is_reproducible():
    grid = generate_grid(GRID_PRESETS["medium"], seed=21)
    damage = generate_damage(grid, StormConfig.build("ice", "severe"), seed=21)
    a = simulate(grid, damage.faults, "weighted")
    b = simulate(grid, damage.faults, "weighted")
    assert a.complete and a.metrics.unrestored_customers == 0
    assert a.timeline[-1][1] == 0
    assert a.to_dict() == b.to_dict()
    # every work step of every fault was done exactly once
    assert len(a.assignments) == sum(len(f.steps) for f in damage.faults)


def test_partial_outage_saidi_saifi_caidi_hand_computed(tiny_grid):
    # Two lateral faults: L1 (T1+T2 = 15 customers) and L2 (T4 = 8). B1/B2/T3 stay on,
    # so 23 of 43 customers are out. One line crew, largest-outage: L1 first.
    #   L1: depot (0,0) -> (1,1) = sqrt(2) km / 10 km/h = 0.141421 h, + 1 h work -> t1 = 1.141421 h
    #   L2: (1,1) -> (2,1) = 1 km = 0.1 h, + 2 h work -> t2 = 1.141421 + 2.1 = 3.241421 h
    #   CHI   = 15 * 1.141421 + 8 * 3.241421 = 17.121320 + 25.931371 = 43.052691 customer-hours
    #   SAIDI = 43.052691 * 60 / 43 = 60.0735 min
    #   SAIFI = 23 / 43 = 0.534884
    #   CAIDI = 43.052691 * 60 / 23 = 112.3114 min (= SAIDI / SAIFI)
    faults = [line_fault("F1", "L1", 1.0, 1.0, 1.0), line_fault("F2", "L2", 2.0, 1.0, 2.0)]
    result = run(tiny_grid, faults)
    m = result.metrics
    assert [a.fault_id for a in result.assignments] == ["F1", "F2"]
    assert result.node_restore_hours["T1"] == pytest.approx(1.141421, abs=1e-6)
    assert result.node_restore_hours["T4"] == pytest.approx(3.241421, abs=1e-6)
    assert "T3" not in result.node_restore_hours  # never lost power
    assert m.customers_interrupted == 23
    assert m.customer_hours == pytest.approx(43.052691, abs=1e-6)
    assert m.saidi_min == pytest.approx(60.0735, abs=1e-4)
    assert m.saifi == pytest.approx(0.534884, abs=1e-6)
    assert m.caidi_min == pytest.approx(112.3114, abs=1e-4)
    assert m.caidi_min == pytest.approx(m.saidi_min / m.saifi)
    (hospital,) = m.facilities
    assert hospital.restored_hours == pytest.approx(3.241421, abs=1e-6)


@pytest.mark.parametrize("bad", [math.nan, math.inf, 0.0, -1.0])
def test_non_finite_or_non_positive_inputs_rejected(bad):
    # A NaN finish time would never compare equal in the event loop, so it must be refused up front.
    with pytest.raises(ValueError):
        TravelModel(speed_kmh=bad)
    with pytest.raises(ValueError):
        Fault("F1", FaultType.DOWNED_SPAN, "B1", 0.0, 0.0, (WorkStep(CrewType.LINE, bad),))


@pytest.mark.parametrize("bad", [math.nan, math.inf, -1.0])
def test_bad_horizon_rejected(tiny_grid, bad):
    with pytest.raises(ValueError, match="horizon"):
        run(tiny_grid, [], horizon=bad)
