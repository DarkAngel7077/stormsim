"""Shared fixtures: a tiny hand-built grid whose answers can be worked by hand.

Layout (coordinates in km; customers in brackets)::

    S1 (0,0)
     └─ B1 (1,0)
         ├─ L1 (1,1) ── T1 (1,2) [10] ── T2 (1,3) [5]
         └─ B2 (2,0)
             ├─ T3 (3,0) [20]
             └─ L2 (2,1) ── T4 (2,2) [8]   <- Hospital 1

Total customers: 43.
"""

from __future__ import annotations

import pytest

from stormsim.grid import CriticalFacility, FacilityKind, Grid, Node, NodeKind


@pytest.fixture
def tiny_grid() -> Grid:
    nodes = [
        Node("S1", NodeKind.SUBSTATION, 0.0, 0.0),
        Node("B1", NodeKind.BACKBONE, 1.0, 0.0, parent="S1"),
        Node("L1", NodeKind.LATERAL, 1.0, 1.0, parent="B1"),
        Node("T1", NodeKind.TRANSFORMER, 1.0, 2.0, parent="L1", customers=10),
        Node("T2", NodeKind.TRANSFORMER, 1.0, 3.0, parent="T1", customers=5),
        Node("B2", NodeKind.BACKBONE, 2.0, 0.0, parent="B1"),
        Node("T3", NodeKind.TRANSFORMER, 3.0, 0.0, parent="B2", customers=20),
        Node("L2", NodeKind.LATERAL, 2.0, 1.0, parent="B2"),
        Node("T4", NodeKind.TRANSFORMER, 2.0, 2.0, parent="L2", customers=8),
    ]
    facilities = [CriticalFacility("hospital-1", "Hospital 1", FacilityKind.HOSPITAL, "T4")]
    return Grid(nodes, facilities)
