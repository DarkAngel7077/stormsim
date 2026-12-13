from __future__ import annotations

from stormsim.engine import CrewConfig
from stormsim.grid import GRID_PRESETS
from stormsim.scenario import Scenario, compare, run_scenario
from stormsim.storm import StormConfig


def small(**kw):
    return Scenario(grid=GRID_PRESETS["small"], storm=StormConfig.build("wind", "severe"), **kw)


def test_run_scenario_reproducible():
    assert run_scenario(small(seed=3)).to_dict() == run_scenario(small(seed=3)).to_dict()


def test_compare_shapes_and_wins():
    comp = compare(small(), seeds=[1, 2, 3])
    summaries = comp.summaries()
    assert len(summaries) == 5
    assert all(s.runs == 3 for s in summaries)
    # at least one strategy wins each seed; ties may give more
    assert sum(s.wins for s in summaries) >= 3
    chis = [s.means["customer_hours"] for s in summaries]
    assert chis == sorted(chis)
    # SAIFI does not depend on dispatch: every strategy sees the same outage
    assert len({round(s.means["saifi"], 9) for s in summaries}) == 1


def test_compare_subset_and_json():
    comp = compare(small(crews=CrewConfig(2, 1, 1)), seeds=[5], strategies=["nearest", "weighted"])
    data = comp.to_dict()
    assert [s["strategy"] for s in data["strategies"]] == [s.strategy for s in comp.summaries()]
    assert {s["strategy"] for s in data["strategies"]} == {"nearest", "weighted"}
    assert data["seeds"] == [5]
    assert data["crews"] == {"line": 2, "tree": 1, "assessment": 1}


def test_ice_storm_slows_travel():
    wind = Scenario(storm=StormConfig.build("wind", "severe")).travel_model()
    ice = Scenario(storm=StormConfig.build("ice", "severe")).travel_model()
    assert ice.hours(0, 0, 10, 0) > wind.hours(0, 0, 10, 0)
