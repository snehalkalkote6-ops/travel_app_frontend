"""Choose at most max_results candidates (input: grouped journeys, one per pattern).

The street options (walk only, cab, auto) are always kept as a comparison; the rest are filled
in by earliest arrival, then shortest, then least walking. The result is in arrival order.
Each transit journey already carries its next departures (dedupe.group_departures), so the cap
counts ways to travel, not buses.

short_of_departures() tells the agent which of the best transit options still have fewer than 3
next departures, so it can page OTP for later trips.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.agents.route_planner.dedupe import (
    NEXT_DEPARTURES,
    PatternKey,
    is_transit,
    pattern_key,
    walk_m,
)
from app.schemas.journey import Journey

MAX_RESULTS = 30
BEST_OPTIONS = 3  # transit options that must come with NEXT_DEPARTURES later departures


def order_key(journey: Journey) -> tuple[object, ...]:
    return (journey.arrive, journey.scheduled_total_min, walk_m(journey))


def best_transit(journeys: Sequence[Journey], n: int = BEST_OPTIONS) -> list[Journey]:
    """The n best transit options: earliest arrival, then fewer transfers, then less walking."""
    transit = [j for j in journeys if is_transit(j)]
    return sorted(transit, key=lambda j: (j.arrive, j.transfers, walk_m(j)))[:n]


def short_of_departures(
    grouped: Sequence[Journey], best_options: int = BEST_OPTIONS, wanted: int = NEXT_DEPARTURES
) -> set[PatternKey]:
    """Patterns of the best options that have fewer than `wanted` next departures."""
    return {
        pattern_key(j)
        for j in best_transit(grouped, best_options)
        if len(j.next_departures) < wanted
    }


def select(journeys: Sequence[Journey], *, max_results: int = MAX_RESULTS) -> list[Journey]:
    if max_results < 1:
        raise ValueError("max_results must be at least 1")
    street = sorted((j for j in journeys if not is_transit(j)), key=order_key)
    transit = sorted((j for j in journeys if is_transit(j)), key=order_key)
    chosen = (street + transit)[:max_results]
    return sorted(chosen, key=order_key)
