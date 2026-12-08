"""The next-bus rule (Backend Guide section 9, Agent 6 step 3; Document 2, Agent 6). Pure code.

    decide(buses, params) -> RuleOutcome

`buses` are the next 3 to 4 departures at the boarding stop, earliest first; buses[0] is the one
the user can take now (bus1). The user is told to WAIT for a later bus (bus2) only if ALL hold:

    1. bus1.crowd is High
    2. bus2.crowd is at least one level lower           (High -> Medium or Low)
    3. extra_wait_min <= max_extra_wait_min             (bus2.depart - bus1.depart, default 10)
    4. p_on_time_if_wait >= constraints.min_p_on_time   (skipped when there is no deadline)
    5. weights.crowd >= CROWD_WEIGHT_THRESHOLD          (the user cares about comfort, 0.15)
    6. the hard constraints still hold after waiting:   (project document)
         deadline  typical arrival (p50) with bus2 is not after arrive_by
         budget    the journey with bus2 costs at most max_cost_inr
Otherwise TAKE_NOW.

Conditions 1 and 5 do not depend on bus2 and are checked first. Then every later bus is tried in
time order and the FIRST one passing 2, 3, 4 and 6 is chosen: the least extra waiting.

reason_code says why (the explanation step words it):
    wait       next_bus_less_crowded
    take_now   bus_not_crowded        bus1 is not High (1)
               crowd_not_priority     the crowd weight is below the threshold (5)
               no_later_bus           no later departure is known
               no_less_crowded_bus    every later bus is High too (2)
               wait_too_long          the first less crowded bus is too far away (3)
               low_on_time_if_wait    ... it makes the on-time chance too low (4)
               late_if_wait           ... it arrives after the deadline (6)
               over_budget_if_wait    ... it costs more than the budget (6)
For take_now the reason names the first condition that the first LESS CROWDED later bus fails:
that is the bus the user would have waited for.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.schemas.common import CrowdLevel

WAIT = "next_bus_less_crowded"
BUS_NOT_CROWDED = "bus_not_crowded"
CROWD_NOT_PRIORITY = "crowd_not_priority"
NO_LATER_BUS = "no_later_bus"
NO_LESS_CROWDED_BUS = "no_less_crowded_bus"
WAIT_TOO_LONG = "wait_too_long"
LOW_ON_TIME_IF_WAIT = "low_on_time_if_wait"
LATE_IF_WAIT = "late_if_wait"
OVER_BUDGET_IF_WAIT = "over_budget_if_wait"
RULE_CODES: tuple[str, ...] = (
    WAIT,
    BUS_NOT_CROWDED,
    CROWD_NOT_PRIORITY,
    NO_LATER_BUS,
    NO_LESS_CROWDED_BUS,
    WAIT_TOO_LONG,
    LOW_ON_TIME_IF_WAIT,
    LATE_IF_WAIT,
    OVER_BUDGET_IF_WAIT,
)

CROWD_RANK: dict[str, int] = {CrowdLevel.Low: 0, CrowdLevel.Medium: 1, CrowdLevel.High: 2}
EPS = 1e-9  # weights are normalised floats: 0.15 may arrive as 0.15000000000000002 or 0.1499...


@dataclass(frozen=True)
class BusOption:
    """One departure at the boarding stop, scored as the whole journey taken with that bus."""

    trip_id: str
    depart: datetime  # leaves the boarding stop
    crowd_level: CrowdLevel | str
    seat_chance: float
    p_on_time: float  # of the whole journey when boarding this bus
    arrival_p50: datetime  # typical arrival at the destination with this bus
    cost_inr: float  # whole journey with this bus


@dataclass(frozen=True)
class RuleParams:
    crowd_weight: float  # weights.crowd
    crowd_weight_threshold: float  # CROWD_WEIGHT_THRESHOLD
    max_extra_wait_min: float  # MAX_EXTRA_WAIT_MIN
    min_p_on_time: float | None = None  # constraints.min_p_on_time (None: no deadline)
    arrive_by: datetime | None = None
    max_cost_inr: float | None = None


@dataclass(frozen=True)
class RuleOutcome:
    decision: Literal["wait", "take_now"]
    reason_code: str
    chosen: int | None = None  # index of bus2 in `buses` when waiting
    considered: int | None = None  # the later bus the decision is about (chosen, or the one
    # whose failed condition is the reason); None when no later bus was compared
    extra_wait_min: float = 0.0


def extra_wait_min(bus1: BusOption, bus2: BusOption) -> float:
    return round((bus2.depart - bus1.depart).total_seconds() / 60.0, 1)


def less_crowded(bus1: BusOption, bus2: BusOption) -> bool:
    """bus2 is at least one crowd level below bus1."""
    return CROWD_RANK[str(bus2.crowd_level)] <= CROWD_RANK[str(bus1.crowd_level)] - 1


def failed_condition(bus1: BusOption, bus2: BusOption, params: RuleParams) -> str | None:
    """The first of conditions 2, 3, 4, 6 that waiting for bus2 breaks; None = all hold."""
    if not less_crowded(bus1, bus2):
        return NO_LESS_CROWDED_BUS
    if extra_wait_min(bus1, bus2) > params.max_extra_wait_min:
        return WAIT_TOO_LONG
    if params.min_p_on_time is not None and bus2.p_on_time < params.min_p_on_time:
        return LOW_ON_TIME_IF_WAIT
    if params.arrive_by is not None and bus2.arrival_p50 > params.arrive_by:
        return LATE_IF_WAIT
    if params.max_cost_inr is not None and bus2.cost_inr > params.max_cost_inr:
        return OVER_BUDGET_IF_WAIT
    return None


def decide(buses: Sequence[BusOption], params: RuleParams) -> RuleOutcome:
    if not buses:
        raise ValueError("decide() needs at least the bus that can be taken now")
    bus1 = buses[0]
    if str(bus1.crowd_level) != CrowdLevel.High:
        return RuleOutcome("take_now", BUS_NOT_CROWDED)
    if params.crowd_weight + EPS < params.crowd_weight_threshold:
        return RuleOutcome("take_now", CROWD_NOT_PRIORITY)
    if len(buses) < 2:
        return RuleOutcome("take_now", NO_LATER_BUS)

    first_miss: tuple[int, str] | None = None
    for index, bus2 in enumerate(buses[1:], start=1):
        failed = failed_condition(bus1, bus2, params)
        if failed is None:
            return RuleOutcome("wait", WAIT, index, index, extra_wait_min(bus1, bus2))
        if failed != NO_LESS_CROWDED_BUS and first_miss is None:
            first_miss = (index, failed)
    if first_miss is None:
        return RuleOutcome("take_now", NO_LESS_CROWDED_BUS, considered=1)
    index, reason = first_miss
    return RuleOutcome("take_now", reason, considered=index)
