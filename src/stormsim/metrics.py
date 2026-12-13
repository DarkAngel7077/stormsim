"""Reliability metrics for a single storm event.

Definitions follow the customer-based indices in IEEE Std 1366, applied to one
event rather than a year of history:

* CHI   (customer-hours interrupted) = sum over interruptions of customers x hours out
* SAIDI (minutes) = CHI x 60 / total customers served
* SAIFI           = customers interrupted / total customers served
* CAIDI (minutes) = CHI x 60 / customers interrupted  (= SAIDI / SAIFI)

Every outage in the simulation starts when the storm hits (t = 0). A customer
that is never restored is counted as out until the analysis horizon.
Utilities normally exclude Major Event Days from reported SAIDI/SAIFI; this
module simply measures the storm itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class Interruption:
    """``customers`` lost power at ``start`` and got it back at ``end``
    (``None`` = not restored within the simulation)."""

    customers: int
    start: float = 0.0
    end: float | None = None

    def duration(self, horizon: float) -> float:
        end = horizon if self.end is None else self.end
        return max(0.0, end - self.start)


@dataclass(frozen=True)
class FacilityOutcome:
    id: str
    name: str
    kind: str
    lost_power: bool
    restored_hours: float | None  # None: lost power and never restored


def customer_hours_interrupted(interruptions: Iterable[Interruption], horizon: float) -> float:
    return sum(i.customers * i.duration(horizon) for i in interruptions)


def saidi_minutes(customer_hours: float, total_customers: int) -> float:
    return customer_hours * 60.0 / total_customers if total_customers else 0.0


def saifi(customers_interrupted: int, total_customers: int) -> float:
    return customers_interrupted / total_customers if total_customers else 0.0


def caidi_minutes(customer_hours: float, customers_interrupted: int) -> float:
    return customer_hours * 60.0 / customers_interrupted if customers_interrupted else 0.0


def percent_restored_by(interruptions: Sequence[Interruption], hours: float) -> float:
    """Share of interrupted customers back on by ``hours`` (100 if nobody was out)."""
    out = sum(i.customers for i in interruptions)
    if out == 0:
        return 100.0
    back = sum(i.customers for i in interruptions if i.end is not None and i.end <= hours)
    return 100.0 * back / out


def crew_utilization(busy_hours: Sequence[float], makespan: float) -> float:
    """Percent of available crew time spent travelling to or working on faults.

    Available time is (number of crews) x (makespan), where makespan is when
    the last piece of work finished.
    """
    if not busy_hours or makespan <= 0:
        return 0.0
    return 100.0 * sum(busy_hours) / (len(busy_hours) * makespan)


@dataclass(frozen=True)
class ReliabilityMetrics:
    total_customers: int
    customers_interrupted: int
    customer_hours: float
    saidi_min: float
    saifi: float
    caidi_min: float
    etr_hours: float | None  # time the last customer was restored; None if some never were
    pct_restored_24h: float
    unrestored_customers: int
    crew_utilization_pct: float
    facilities: tuple[FacilityOutcome, ...] = ()

    @property
    def critical_avg_hours(self) -> float | None:
        times = [f.restored_hours for f in self.facilities if f.lost_power]
        if not times or any(t is None for t in times):
            return None if times else 0.0
        return sum(times) / len(times)

    @property
    def critical_max_hours(self) -> float | None:
        times = [f.restored_hours for f in self.facilities if f.lost_power]
        if not times:
            return 0.0
        if any(t is None for t in times):
            return None
        return max(times)

    def to_dict(self) -> dict:
        return {
            "total_customers": self.total_customers,
            "customers_interrupted": self.customers_interrupted,
            "customer_hours_interrupted": round(self.customer_hours, 3),
            "saidi_minutes": round(self.saidi_min, 3),
            "saifi": round(self.saifi, 5),
            "caidi_minutes": round(self.caidi_min, 3),
            "etr_hours": None if self.etr_hours is None else round(self.etr_hours, 3),
            "pct_restored_24h": round(self.pct_restored_24h, 2),
            "unrestored_customers": self.unrestored_customers,
            "crew_utilization_pct": round(self.crew_utilization_pct, 2),
            "critical_avg_hours": _round_opt(self.critical_avg_hours),
            "critical_max_hours": _round_opt(self.critical_max_hours),
            "critical_facilities": [
                {
                    "id": f.id, "name": f.name, "kind": f.kind, "lost_power": f.lost_power,
                    "restored_hours": _round_opt(f.restored_hours),
                }
                for f in self.facilities
            ],
        }


def _round_opt(value: float | None, ndigits: int = 3) -> float | None:
    return None if value is None else round(value, ndigits)


def compute_metrics(
    total_customers: int,
    interruptions: Sequence[Interruption],
    horizon: float,
    crew_busy_hours: Sequence[float] = (),
    makespan: float = 0.0,
    facilities: Sequence[FacilityOutcome] = (),
) -> ReliabilityMetrics:
    interruptions = [i for i in interruptions if i.customers > 0]
    chi = customer_hours_interrupted(interruptions, horizon)
    interrupted = sum(i.customers for i in interruptions)
    unrestored = sum(i.customers for i in interruptions if i.end is None)
    if unrestored:
        etr = None
    else:
        etr = max((i.end for i in interruptions), default=0.0)
    return ReliabilityMetrics(
        total_customers=total_customers,
        customers_interrupted=interrupted,
        customer_hours=chi,
        saidi_min=saidi_minutes(chi, total_customers),
        saifi=saifi(interrupted, total_customers),
        caidi_min=caidi_minutes(chi, interrupted),
        etr_hours=etr,
        pct_restored_24h=percent_restored_by(interruptions, 24.0),
        unrestored_customers=unrestored,
        crew_utilization_pct=crew_utilization(crew_busy_hours, makespan),
        facilities=tuple(facilities),
    )
