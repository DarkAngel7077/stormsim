from __future__ import annotations

import pytest

from stormsim.metrics import (
    FacilityOutcome,
    Interruption,
    caidi_minutes,
    compute_metrics,
    crew_utilization,
    customer_hours_interrupted,
    percent_restored_by,
    saidi_minutes,
    saifi,
)


def test_customer_hours_hand_case():
    # 100 customers out 2 h, 50 out 6 h -> 200 + 300 = 500 customer-hours
    ints = [Interruption(100, 0, 2), Interruption(50, 0, 6)]
    assert customer_hours_interrupted(ints, horizon=48) == pytest.approx(500)


def test_unrestored_counts_until_horizon():
    assert customer_hours_interrupted([Interruption(10, 0, None)], horizon=48) == pytest.approx(480)


def test_index_formulas():
    # 1,000 customers served, 150 interrupted, 500 customer-hours
    assert saidi_minutes(500, 1000) == pytest.approx(30.0)
    assert saifi(150, 1000) == pytest.approx(0.15)
    assert caidi_minutes(500, 150) == pytest.approx(200.0)
    assert caidi_minutes(500, 150) == pytest.approx(saidi_minutes(500, 1000) / saifi(150, 1000))


def test_index_formulas_divide_by_zero_safe():
    assert saidi_minutes(0, 0) == 0
    assert saifi(0, 0) == 0
    assert caidi_minutes(0, 0) == 0


def test_percent_restored_by():
    ints = [Interruption(30, 0, 10), Interruption(70, 0, 30), Interruption(0, 0, None)]
    assert percent_restored_by(ints, 24) == pytest.approx(30.0)
    assert percent_restored_by(ints, 30) == pytest.approx(100.0)
    assert percent_restored_by([], 24) == 100.0


def test_crew_utilization():
    # two crews, 10 h makespan, busy 10 h and 5 h -> 15 / 20 = 75 %
    assert crew_utilization([10, 5], 10) == pytest.approx(75.0)
    assert crew_utilization([], 10) == 0.0
    assert crew_utilization([1.0], 0) == 0.0


def test_compute_metrics_full_hand_case():
    ints = [Interruption(100, 0, 2), Interruption(50, 0, 6)]
    facs = [
        FacilityOutcome("h", "Hospital 1", "hospital", True, 2.0),
        FacilityOutcome("w", "Water Pump 1", "water_pump", True, 6.0),
        FacilityOutcome("s", "Shelter 1", "shelter", False, None),
    ]
    m = compute_metrics(1000, ints, horizon=48, crew_busy_hours=[6, 3], makespan=6, facilities=facs)
    assert m.customers_interrupted == 150
    assert m.customer_hours == pytest.approx(500)
    assert m.saidi_min == pytest.approx(30.0)
    assert m.saifi == pytest.approx(0.15)
    assert m.caidi_min == pytest.approx(200.0)
    assert m.etr_hours == pytest.approx(6.0)
    assert m.pct_restored_24h == pytest.approx(100.0)
    assert m.unrestored_customers == 0
    assert m.crew_utilization_pct == pytest.approx(75.0)
    assert m.critical_avg_hours == pytest.approx(4.0)
    assert m.critical_max_hours == pytest.approx(6.0)


def test_compute_metrics_incomplete_restoration():
    m = compute_metrics(100, [Interruption(10, 0, None), Interruption(5, 0, 3)], horizon=100,
                        facilities=[FacilityOutcome("h", "Hospital 1", "hospital", True, None)])
    assert m.etr_hours is None
    assert m.unrestored_customers == 10
    assert m.customer_hours == pytest.approx(10 * 100 + 5 * 3)
    assert m.critical_avg_hours is None and m.critical_max_hours is None


def test_compute_metrics_no_outage():
    m = compute_metrics(500, [], horizon=10)
    assert (m.customer_hours, m.saidi_min, m.saifi, m.caidi_min) == (0, 0, 0, 0)
    assert m.etr_hours == 0.0
    assert m.critical_avg_hours == 0.0
    assert m.to_dict()["saidi_minutes"] == 0
