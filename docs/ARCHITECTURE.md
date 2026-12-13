# StormSim architecture

This document explains how StormSim is put together, the design decisions
behind it, and how to extend it. For usage and metric definitions see the
[README](../README.md). For a plain-English walk-through of the model itself
(grid, outage propagation, storm damage, crews, strategies, metrics and the
`fieldcalc` toolkit) see [DESIGN.md](../DESIGN.md).

## Module map and data flow

```
            seed                          seed
             |                              |
GridConfig --+--> generate_grid() --> Grid --+--> generate_damage() --> StormDamage
                                       |                                   | faults
                                       |                                   v
                         CrewConfig, TravelModel, Strategy ------> simulate() ----> SimulationResult
                                                                                       | metrics
                                                                                       v
                                                                              ReliabilityMetrics
```

| Module | Responsibility | Depends on |
|---|---|---|
| `grid.py` | `Node`, `CriticalFacility`, `Grid` (radial topology + queries), `GridConfig`, presets, `generate_grid` | stdlib |
| `storm.py` | `StormConfig`, storm profiles, `FaultType`, `CrewType`, `WorkStep`, `Fault`, `generate_damage` | `grid` |
| `metrics.py` | pure functions for CHI, SAIDI, SAIFI, CAIDI, % restored, utilization; `compute_metrics` | stdlib |
| `engine.py` | `CrewConfig`, `TravelModel`, `Crew`, `RestorationState`, `simulate` | `grid`, `storm`, `metrics`, `dispatch` |
| `dispatch.py` | `Strategy` interface, registry, five built-in strategies | `grid` (types from `engine`/`storm` only for hints) |
| `scenario.py` | `Scenario` (everything needed to reproduce a run), `run_scenario`, `compare` | all of the above |
| `report.py` | plain-text tables for the CLI | `scenario`, `engine`, `grid`, `storm` |
| `cli.py` | `argparse` front end: `run`, `compare`, `strategies`, `fieldcalc`, `web` | `scenario`, `report`, `fieldcalc.cli` |
| `web.py` | `stormsim web`: stdlib `ThreadingHTTPServer`, JSON API and the page in `static/index.html` | `scenario`, `fieldcalc` |
| `fieldcalc/` | educational line-crew field math (sag, voltage drop, fault current, transformer sizing, sling tension, MAD lookup); each returns a `CalcResult` | stdlib only; independent of the simulator |

`metrics.py` knows nothing about grids or crews: it turns a list of
`Interruption(customers, start, end)` records into indices. That keeps the
formulas easy to test by hand and reusable for other data sources (for
example, a real outage log) later.

## The grid model

`Grid` is an immutable forest: each substation is a root and every other node
has exactly one parent. Construction validates the structure (unique ids,
known parents, parentless nodes must be substations, no cycles) and computes
a depth-first preorder. In preorder every subtree is a contiguous slice, so
`subtree()` and `is_downstream()` are O(subtree) and O(1).

A fault is identified with the node *below* the broken span or device: a
fault at `X` de-energizes `X` and its whole subtree. `energized_nodes(faulted)`
is a single DFS from the roots that does not descend into faulted nodes.

The generator builds substations on a ring around the territory centre,
feeders radiating out as chains of backbone sections, fused lateral taps
branching off sections, and chains of transformers along each lateral. Ids
are readable paths, e.g. `S1-F2-B3-L1-T4` is transformer 4 on lateral 1 of
backbone section 3 of feeder 2 at substation 1.

## Randomness and reproducibility

Every random choice comes from a `random.Random` seeded with a string such as
`"stormsim-grid:42"` or `"stormsim-storm:42"`. String seeds are hashed with
SHA-512 by the standard library, independent of `PYTHONHASHSEED`, so results
are identical across processes and machines. Python formally guarantees
only `random()` itself to be stable between releases; methods such as
`randint`, `choices` and `sample` have not changed in the supported versions,
and `tests/test_cli.py::test_sample_benchmark_matches_live_output` pins a
full benchmark so CI on Python 3.10-3.13 would catch any drift. The grid and
the storm use separate streams, so changing storm settings never changes the
grid for the same seed. Nothing iterates over an unordered `set` when the
order could affect results; all strategy ties break on fault id.

## The simulation engine

`simulate()` is a classic discrete-event loop over a binary heap of
`(finish_time, sequence_number, crew_id, fault_id)` entries:

1. At t = 0 every crew is idle at the depot; `dispatch(0)` gives each one a job.
2. Pop the earliest finish time and apply **all** events at that instant: the
   crew becomes idle, the fault advances to its next work step, and if that
   was the last step the fault is repaired. `RestorationState.apply_repair`
   recomputes energization and returns the newly energized nodes, whose
   restoration time is recorded.
3. `dispatch(t)` offers each idle crew (in a fixed order) the open,
   unreserved faults whose next step needs that crew's type. The strategy
   picks one; the crew's travel and work time give the finish time, which is
   pushed on the heap. The fault is reserved so no other crew takes it.
4. Repeat until the heap is empty. Faults still open at that point have a
   step that no available crew can do; they are reported as
   `unworkable_faults` and their customers count as out until the horizon.

Dispatch happens only at event times, so a crew that is idle because nothing
matches its type (for example a line crew waiting for a tree crew) is
reconsidered as soon as anything finishes.

### RestorationState: what strategies can see

| Method | Meaning |
|---|---|
| `restorable_nodes(f)` / `restorable_customers(f)` | nodes/customers that would be energized if `f` alone were repaired now (0 if another fault is upstream) |
| `blocked_customers(f)` | customers downstream of `f` (all dark while it is open) |
| `restorable_facilities(f)` / `blocked_facilities(f)` | the same for critical facilities |
| `travel_hours(crew, f)` | travel time from the crew's position |
| `remaining_work_hours(f)` | sum of the fault's unfinished steps |
| `pending_step(f)` | the next `WorkStep` |
| `grid`, `time`, `energized` | the grid, current time and energized node set |

`restorable_nodes` is cached and the cache is cleared on every repair, since
that is the only thing that changes it.

## Adding a dispatch strategy

Subclass `RankedStrategy` (smallest rank tuple wins, ties on fault id) or
`Strategy` (full control over `choose`), give it a unique `name`, and
register it:

```python
from stormsim.dispatch import RankedStrategy, register

@register
class OldestTicketFirst(RankedStrategy):
    name = "oldest-ticket"
    description = "Work faults in the order they were reported."

    def rank(self, fault, crew, state):
        return (fault.id,)
```

Once the module defining it is imported, the strategy appears in
`stormsim strategies`, is accepted by `--strategy` and is included in
`compare`. `choose` may return `None` to leave a crew idle; returning a
fault that was not offered raises an error, which keeps strategies honest.

## Testing approach

* A nine-node hand-drawn grid (`tests/conftest.py`) with known customer
  counts. With travel at 10 km/h and no road factor, travel hours are
  distance / 10, so expected restoration times and customer-hours can be
  worked out on paper and asserted exactly.
* Hand-built cases where strategies *must* disagree (closest vs biggest,
  hospital vs bigger lateral, backbone vs bigger lateral).
* Property-style checks on generated grids and storms: radial structure,
  facility placement, fault types matching node kinds, quarter-hour
  durations, damage rising with severity, every work step done exactly once.
* Reproducibility: the same seed gives identical results and JSON output.
* Hand-worked SAIDI / SAIFI / CAIDI for a partial outage driven through the
  whole engine, not just the metric functions.
* Edge cases: no damage, one fault, a missing crew type, no crews at all,
  simultaneous completions, NaN/infinite travel, durations and horizon.
* CLI tests through `main()` and one through `python -m stormsim`.
* `fieldcalc`: every formula checked against hand-worked numbers (arithmetic
  in the test comments), the MAD table pinned row by row to OSHA Table R-6,
  every hard/soft limit at its boundary, invalid
  input (zero, negative, NaN, inf, wrong types), and each CLI subcommand in
  text and `--json` form including exit code 2 on bad input.

## The fieldcalc package

```
src/stormsim/fieldcalc/
  __init__.py      public API, DISCLAIMER, CALCULATIONS registry (for `fieldcalc list`)
  result.py        CalcResult, FieldCalcError, DISCLAIMER, validation and number formatting
  sag.py           sag_from_tension, tension_from_sag
  voltage_drop.py  voltage_drop
  fault.py         fault_current
  transformer.py   size_transformer, next_standard_size, full_load_amps
  rigging.py       sling_tension
  mad.py           minimum_approach_distance, MAD_TABLE (educational snapshot)
  cli.py           `stormsim fieldcalc` subparsers and output (text / --json)
```

To add a calculation: write a function that validates its inputs with the
helpers in `result.py` (`positive`, `non_negative`, `in_range`,
`phases_arg`) and returns a `CalcResult` whose `formula` shows the numbers
used; add it to `CALCULATIONS` and give it a subparser in `fieldcalc/cli.py`;
add hand-worked tests. The design rules are in
[DESIGN.md section 7](../DESIGN.md#7-fieldcalc-line-crew-field-math).

## Design decisions

* **Standard library only at runtime.** The model needs a heap, a seeded
  RNG and a tree; `heapq`, `random` and plain dicts are enough, and having no
  dependencies makes it easy to install and audit. Graph and simulation
  libraries can be added if the model outgrows this.
* **Greedy, event-time dispatch.** It mirrors how a dispatcher actually works
  (the next free crew gets the next best job) and keeps strategies small and
  comparable. Optimisation-based planners are on the roadmap as a separate
  kind of strategy.
* **One fault per span, all damage at t = 0.** This keeps energization a
  pure function of the set of open faults, which makes correctness easy to
  test. Damage discovery over time is a planned extension.
