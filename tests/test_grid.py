from __future__ import annotations

import pytest

from stormsim.grid import (
    GRID_PRESETS,
    FacilityKind,
    Grid,
    GridConfig,
    GridError,
    GridSummary,
    Node,
    NodeKind,
    generate_grid,
)


# ----------------------------------------------------------- hand-built grid
def test_tiny_grid_totals(tiny_grid):
    assert len(tiny_grid) == 9
    assert tiny_grid.total_customers == 43
    assert tiny_grid.roots == ["S1"]


def test_path_to_root_and_ancestors(tiny_grid):
    assert tiny_grid.path_to_root("T2") == ["T2", "T1", "L1", "B1", "S1"]
    assert tiny_grid.ancestors("T4") == ["L2", "B2", "B1", "S1"]
    assert tiny_grid.ancestors("S1") == []
    assert tiny_grid.substation_of("T3") == "S1"


def test_subtree_is_everything_downstream(tiny_grid):
    assert set(tiny_grid.subtree("B2")) == {"B2", "T3", "L2", "T4"}
    assert tiny_grid.subtree("T2") == ["T2"]
    assert len(tiny_grid.subtree("S1")) == 9


def test_is_downstream(tiny_grid):
    assert tiny_grid.is_downstream("T4", of="B1")
    assert tiny_grid.is_downstream("B2", of="B2")
    assert not tiny_grid.is_downstream("T1", of="B2")
    assert not tiny_grid.is_downstream("B1", of="T4")


def test_customers_downstream(tiny_grid):
    assert tiny_grid.customers_downstream("B1") == 43
    assert tiny_grid.customers_downstream("L1") == 15
    assert tiny_grid.customers_downstream("B2") == 28


def test_no_faults_everything_energized(tiny_grid):
    assert tiny_grid.energized_nodes([]) == set(tiny_grid.nodes)


def test_upstream_fault_deenergizes_whole_subtree(tiny_grid):
    energized = tiny_grid.energized_nodes({"B1"})
    assert energized == {"S1"}


def test_lateral_fault_only_drops_its_lateral(tiny_grid):
    energized = tiny_grid.energized_nodes({"L1"})
    assert "T1" not in energized and "T2" not in energized
    assert {"T3", "T4", "B2"} <= energized


def test_mid_lateral_span_fault_drops_only_downstream_transformers(tiny_grid):
    energized = tiny_grid.energized_nodes({"T2"})
    assert "T1" in energized
    assert "T2" not in energized


def test_downstream_repair_alone_does_not_restore(tiny_grid):
    # Both B1 and L1 faulted: fixing L1 first still leaves T1 dark.
    assert "T1" not in tiny_grid.energized_nodes({"B1"})
    assert "T1" in tiny_grid.energized_nodes(set())


def test_facilities_lookup(tiny_grid):
    (hospital,) = tiny_grid.facilities_at("T4")
    assert hospital.kind is FacilityKind.HOSPITAL
    assert hospital.priority == 3
    assert tiny_grid.facilities_at("T1") == []


def test_distance(tiny_grid):
    assert tiny_grid.distance_km("S1", "T3") == pytest.approx(3.0)
    assert tiny_grid.distance_km("T1", "B2") == pytest.approx(5 ** 0.5)


# ------------------------------------------------------------- validation
def test_unknown_parent_rejected():
    with pytest.raises(GridError):
        Grid([Node("S1", NodeKind.SUBSTATION, 0, 0), Node("B1", NodeKind.BACKBONE, 1, 0, parent="X")])


def test_duplicate_ids_rejected():
    with pytest.raises(GridError):
        Grid([Node("S1", NodeKind.SUBSTATION, 0, 0), Node("S1", NodeKind.SUBSTATION, 1, 0)])


def test_cycle_rejected():
    nodes = [
        Node("S1", NodeKind.SUBSTATION, 0, 0),
        Node("A", NodeKind.BACKBONE, 1, 0, parent="B"),
        Node("B", NodeKind.BACKBONE, 2, 0, parent="A"),
    ]
    with pytest.raises(GridError, match="cycle"):
        Grid(nodes)


def test_parentless_non_substation_rejected():
    with pytest.raises(GridError):
        Grid([Node("B1", NodeKind.BACKBONE, 0, 0)])


# ------------------------------------------------------------- generator
def test_generated_grid_is_radial_and_rooted_at_substations():
    grid = generate_grid(GRID_PRESETS["medium"], seed=7)
    subs = grid.nodes_of_kind(NodeKind.SUBSTATION)
    assert len(subs) == 2
    assert sorted(grid.roots) == sorted(s.id for s in subs)
    for node in grid:
        assert grid[grid.path_to_root(node.id)[-1]].kind is NodeKind.SUBSTATION


def test_generated_grid_structure_rules():
    grid = generate_grid(GridConfig(), seed=3)
    for node in grid:
        if node.kind is NodeKind.TRANSFORMER:
            assert node.customers >= 1
            assert grid[node.parent].kind in (NodeKind.LATERAL, NodeKind.TRANSFORMER)
        elif node.kind is NodeKind.LATERAL:
            assert grid[node.parent].kind is NodeKind.BACKBONE
        else:
            assert node.customers == 0
    summary = GridSummary.of(grid)
    assert summary.feeders == 2 * 3
    assert summary.critical_facilities == 5


def test_generated_grid_same_seed_identical():
    a = generate_grid(GridConfig(), seed=42)
    b = generate_grid(GridConfig(), seed=42)
    assert list(a) == list(b)
    assert a.facilities == b.facilities


def test_generated_grid_different_seed_differs():
    a = generate_grid(GridConfig(), seed=1)
    b = generate_grid(GridConfig(), seed=2)
    assert list(a) != list(b)


def test_facilities_on_distinct_transformers():
    grid = generate_grid(GRID_PRESETS["large"], seed=5)
    sites = [f.node_id for f in grid.facilities]
    assert len(sites) == len(set(sites)) == 9
    assert all(grid[s].kind is NodeKind.TRANSFORMER for s in sites)


def test_presets_scale_up():
    sizes = [len(generate_grid(GRID_PRESETS[name], seed=1)) for name in ("small", "medium", "large")]
    assert sizes[0] < sizes[1] < sizes[2]


def test_invalid_config_rejected():
    with pytest.raises(ValueError):
        generate_grid(GridConfig(substations=0))
    with pytest.raises(ValueError):
        generate_grid(GridConfig(backbone_sections=(5, 2)))


def test_too_many_facilities_rejected():
    cfg = GridConfig(substations=1, feeders_per_substation=1, backbone_sections=(1, 1),
                     lateral_probability=0.0, hospitals=1)
    with pytest.raises(ValueError, match="not enough"):
        generate_grid(cfg)
