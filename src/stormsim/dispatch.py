"""Dispatch strategies and their registry.

A strategy answers one question, over and over: *this crew is free; which of
these faults should it go to next?* Candidates are always faults whose next
work step matches the crew's type and that no other crew is working.

To add a strategy, subclass :class:`Strategy` (or :class:`RankedStrategy`),
give it a unique ``name`` and decorate it with :func:`register`::

    @register
    class LongestWaitFirst(RankedStrategy):
        name = "longest-wait"
        description = "..."
        def rank(self, fault, crew, state):
            return (...,)   # smallest tuple wins

All built-in strategies break remaining ties on fault id, so results are
deterministic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Sequence

from .grid import NODE_LEVEL

if TYPE_CHECKING:  # pragma: no cover
    from .engine import Crew, RestorationState
    from .storm import Fault


class Strategy(ABC):
    name: ClassVar[str] = ""
    description: ClassVar[str] = ""

    @abstractmethod
    def choose(self, crew: "Crew", candidates: Sequence["Fault"], state: "RestorationState") -> "Fault | None":
        """Return one of ``candidates`` (or ``None`` to leave the crew idle)."""


class RankedStrategy(Strategy):
    """Pick the candidate with the smallest ``rank`` tuple (ties: fault id)."""

    def choose(self, crew, candidates, state):
        if not candidates:
            return None
        return min(candidates, key=lambda f: (*self.rank(f, crew, state), f.id))

    @abstractmethod
    def rank(self, fault: "Fault", crew: "Crew", state: "RestorationState") -> tuple:
        ...


_REGISTRY: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    if not cls.name:
        raise ValueError("strategy classes need a non-empty name")
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        raise ValueError(f"strategy name {cls.name!r} is already registered")
    _REGISTRY[cls.name] = cls
    return cls


def strategy_names() -> list[str]:
    return list(_REGISTRY)


def strategy_descriptions() -> dict[str, str]:
    return {name: cls.description for name, cls in _REGISTRY.items()}


def get_strategy(name: str, **kwargs) -> Strategy:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise ValueError(f"unknown strategy {name!r}; choose from {', '.join(_REGISTRY)}") from None
    return cls(**kwargs)


def _critical_score(facilities) -> int:
    return sum(f.priority for f in facilities)


# --------------------------------------------------------------- built-ins
@register
class NearestFirst(RankedStrategy):
    name = "nearest"
    description = "Go to the closest open fault (minimise windshield time)."

    def rank(self, fault, crew, state):
        return (state.travel_hours(crew, fault),)


@register
class LargestOutageFirst(RankedStrategy):
    name = "largest-outage"
    description = "Fix whatever puts the most customers back on right now."

    def rank(self, fault, crew, state):
        return (
            -state.restorable_customers(fault),
            -state.blocked_customers(fault),
            state.travel_hours(crew, fault),
        )


@register
class CriticalFirst(RankedStrategy):
    name = "critical-first"
    description = "Hospitals, then water pumps, then shelters; customers break ties."

    def rank(self, fault, crew, state):
        return (
            -_critical_score(state.restorable_facilities(fault)),
            -_critical_score(state.blocked_facilities(fault)),
            -state.restorable_customers(fault),
            state.travel_hours(crew, fault),
        )


@register
class BackboneFirst(RankedStrategy):
    name = "backbone-first"
    description = "Main line first, then lateral taps, then transformer spans."

    def rank(self, fault, crew, state):
        return (
            NODE_LEVEL[state.grid[fault.node_id].kind],
            -state.restorable_customers(fault),
            -state.blocked_customers(fault),
            state.travel_hours(crew, fault),
        )


@dataclass
class WeightedPriority(RankedStrategy):
    """Balanced score: customer-equivalents restored per crew-hour.

    ``value = eff(customers) + critical_weight * eff(critical priority)``
    where ``eff(x) = x_restorable_now + future_weight * (x_blocked - x_restorable_now)``,
    and ``score = value / (travel hours + remaining work hours)``.
    Travel time sits in the denominator, so a far-away job must restore
    proportionally more to win.
    """

    critical_weight: float = 100.0
    future_weight: float = 0.25

    name: ClassVar[str] = "weighted"
    description: ClassVar[str] = (
        "Balanced score: (customers + critical loads) restored per hour of travel + work."
    )

    def score(self, fault, crew, state) -> float:
        now_c = state.restorable_customers(fault)
        later_c = state.blocked_customers(fault)
        now_k = _critical_score(state.restorable_facilities(fault))
        later_k = _critical_score(state.blocked_facilities(fault))
        value = (now_c + self.future_weight * (later_c - now_c)) + self.critical_weight * (
            now_k + self.future_weight * (later_k - now_k)
        )
        hours = state.travel_hours(crew, fault) + state.remaining_work_hours(fault)
        return value / hours

    def rank(self, fault, crew, state):
        return (-self.score(fault, crew, state), state.travel_hours(crew, fault))


register(WeightedPriority)
