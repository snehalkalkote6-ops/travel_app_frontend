"""Later departures as journeys, so the Scoring agent's own rules score them. Pure, no I/O.

The Route planner keeps, per transit journey, up to 3 later departures of the same legs
(journey.next_departures: trip_id, depart from the boarding stop, arrive at the destination).
Together with the journey's own boarding trip that gives the next 3 to 4 buses (trips()).

Each trip becomes a full Journey (board_trip()), so crowd, delay, p_on_time, arrival and cost
come from exactly the same code as the recommendations (Backend Guide 10.3), with no second
definition to drift apart:
- legs before the boarding leg (walk, first-mile auto) move with the boarding time;
- the boarding leg gets the later trip_id and departure;
- the rest of the journey moves with the arrival time the planner gave for that trip;
- later transit legs keep their route but lose their trip_id: which trip of a transfer you
  catch after a later first bus is not known (the crowd and delay inputs allow null trip_id).

Scheduled headways (no live positions yet): the crowd model's prev_bus_gap_min and
next_bus_gap_min come from the departure list itself (minutes between consecutive trips); only
the gap before the first bus and after the last one come from the headways table, when loaded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.agents.route_planner.dedupe import boarding_leg
from app.agents.scoring.inputs import ScoringContext
from app.data.headways import Gaps
from app.schemas.common import IST, TRANSIT_MODES
from app.schemas.journey import Journey

MAX_TRIPS = 4  # the journey's own bus plus at most 3 later ones

GapKey = tuple[str, str, datetime]  # (route_id, stop_id, departure), as in ScoringContext.gaps


@dataclass(frozen=True)
class Trip:
    trip_id: str
    depart: datetime  # from the boarding stop
    arrive: datetime  # at the destination


def trips(journey: Journey, limit: int = MAX_TRIPS) -> list[Trip]:
    """The journey's boarding trip, then its next departures; empty without a transit trip."""
    board = boarding_leg(journey)
    if board is None or board.trip_id is None:
        return []
    found = [Trip(board.trip_id, board.depart, journey.arrive)]
    found += [Trip(nd.trip_id, nd.depart, nd.arrive) for nd in journey.next_departures]
    return found[:limit]


def _minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60.0, 1)


def trip_journey_id(journey: Journey, trip: Trip) -> str:
    return f"{journey.journey_id}@{trip.depart.astimezone(IST):%H%M}"


def board_trip(journey: Journey, trip: Trip) -> Journey:
    """The journey taken with `trip` at the boarding stop (see the module docstring)."""
    board = boarding_leg(journey)
    if board is None:
        raise ValueError(f"journey {journey.journey_id} has no transit leg")
    i = next(n for n, leg in enumerate(journey.legs) if leg.leg_id == board.leg_id)
    d_board = trip.depart - board.depart
    d_arrive = trip.arrive - journey.arrive

    data: dict[str, Any] = journey.model_dump(by_alias=True)
    legs: list[dict[str, Any]] = data["legs"]
    for leg in legs[:i]:
        leg["depart"] += d_board
        leg["arrive"] += d_board
    boarding = legs[i]
    boarding["trip_id"] = trip.trip_id
    boarding["depart"] += d_board
    # never shorter than zero, whatever the planner's arrival says
    boarding["arrive"] = max(boarding["arrive"] + d_arrive, boarding["depart"])
    after = boarding["arrive"] - (board.arrive + d_arrive)  # extra push from the clamp, else 0
    for leg in legs[i + 1 :]:
        leg["depart"] += d_arrive + after
        leg["arrive"] += d_arrive + after
        if leg["mode"] in TRANSIT_MODES:
            leg["trip_id"] = None
    data.update(
        journey_id=trip_journey_id(journey, trip),
        next_departures=[],
        scheduled_total_min=_minutes(legs[-1]["arrive"] - legs[0]["depart"]),
    )
    return Journey.model_validate(data)


def trip_gaps(
    journey: Journey, found: list[Trip], known: Mapping[GapKey, Gaps]
) -> dict[GapKey, Gaps]:
    """prev/next bus gaps for each trip at the boarding stop, from the departure list.

    The first trip's prev gap and the last trip's next gap come from `known` (the headways
    table, loaded by the Scoring agent) when it has them for the first trip, else None.
    """
    board = boarding_leg(journey)
    if board is None or board.route_id is None or board.from_.stop_id is None or not found:
        return {}
    route_id, stop_id = board.route_id, board.from_.stop_id
    table = known.get((route_id, stop_id, board.depart), Gaps(None, None))
    out: dict[GapKey, Gaps] = {}
    for n, trip in enumerate(found):
        prev = _minutes(trip.depart - found[n - 1].depart) if n > 0 else table.prev_bus_gap_min
        nxt = (
            _minutes(found[n + 1].depart - trip.depart)
            if n + 1 < len(found)
            else table.next_bus_gap_min
        )
        out[(route_id, stop_id, trip.depart)] = Gaps(prev, nxt)
    return out


def with_gaps(ctx: ScoringContext, gaps: Mapping[GapKey, Gaps]) -> ScoringContext:
    """The Scoring agent's context with the departure-list gaps added (they win)."""
    return ScoringContext(gaps={**ctx.gaps, **gaps}, bus_types=ctx.bus_types, days=ctx.days)
