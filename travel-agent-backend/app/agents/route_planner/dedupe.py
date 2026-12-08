"""Duplicates and departures (Backend Guide section 9, Agent 3 step 5). Two steps:

1. dedupe(): drop exact duplicates, the very same ride found twice. The BUS search and the mixed
   search both find "125 at 08:20", or OTP returns two walking paths to the same bus. Identity is
   journey_key = the ordered legs (mode, route, boarding and alighting stop per leg) plus the
   trip_id of every transit leg. Among duplicates the best copy stays: earliest arrival, then
   least walking, then shortest.

2. group_departures(): journeys with the same ordered legs (pattern_key, no trips) but different
   departure times are ONE way to travel. The earliest departure stays as the Journey; the next
   NEXT_DEPARTURES later ones go into journey.next_departures as {trip_id, depart, arrive}, which
   the Next-bus agent (Agent 6) compares with the first bus. Later ones are dropped.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from app.schemas.common import TRANSIT_MODES, Mode
from app.schemas.journey import Journey, Leg, LegEndpoint, NextDeparture

NEXT_DEPARTURES = 3

LegSignature = tuple[str, str | None, str, str]  # mode, route_id, from, to
PatternKey = tuple[LegSignature, ...]
JourneyKey = tuple[PatternKey, tuple[str | None, ...]]


def _place(end: LegEndpoint) -> str:
    """A stop by id; a free point (origin, destination) rounded to 4 decimals, about 11 m."""
    if end.stop_id is not None:
        return end.stop_id
    return f"{end.lat:.4f},{end.lon:.4f}"


def pattern_key(journey: Journey) -> PatternKey:
    """The ordered legs: (mode, route_id, from, to) per leg. Equal for every departure."""
    return tuple(
        (str(leg.mode), leg.route_id, _place(leg.from_), _place(leg.to)) for leg in journey.legs
    )


def journey_key(journey: Journey) -> JourneyKey:
    """pattern_key plus the trip of every transit leg: equal only for the very same ride."""
    trips = tuple(leg.trip_id for leg in journey.legs if str(leg.mode) in TRANSIT_MODES)
    return pattern_key(journey), trips


def boarding_leg(journey: Journey) -> Leg | None:
    """The first transit leg (where the user boards), None for walk / auto / cab journeys."""
    return next((leg for leg in journey.legs if str(leg.mode) in TRANSIT_MODES), None)


def walk_m(journey: Journey) -> int:
    return sum(leg.distance_m for leg in journey.legs if str(leg.mode) == Mode.walk.value)


def is_transit(journey: Journey) -> bool:
    return boarding_leg(journey) is not None


def _rank(journey: Journey) -> tuple[object, ...]:
    return (journey.arrive, walk_m(journey), journey.scheduled_total_min)


def _better(a: Journey, b: Journey) -> bool:
    return _rank(a) < _rank(b)


def dedupe(journeys: Iterable[Journey]) -> list[Journey]:
    """Step 1: one journey per journey_key, in order of first appearance, best copy kept."""
    best: dict[JourneyKey, Journey] = {}
    for journey in journeys:
        key = journey_key(journey)
        if key not in best or _better(journey, best[key]):
            best[key] = journey
    return list(best.values())


def _next_departure(journey: Journey) -> NextDeparture | None:
    board = boarding_leg(journey)
    if board is None or board.trip_id is None:
        return None
    return NextDeparture(trip_id=board.trip_id, depart=board.depart, arrive=journey.arrive)


def group_departures(journeys: Iterable[Journey], keep: int = NEXT_DEPARTURES) -> list[Journey]:
    """Step 2: one Journey per pattern (its earliest departure) with up to `keep` later ones.

    Input must already be deduped. Street journeys (walk, auto, cab) pass through unchanged.
    Order follows each pattern's first appearance.
    """
    groups: dict[PatternKey, list[Journey]] = defaultdict(list)
    for journey in journeys:
        groups[pattern_key(journey)].append(journey)

    result: list[Journey] = []
    for group in groups.values():
        board_times = {id(j): (leg.depart if (leg := boarding_leg(j)) else j.depart) for j in group}
        group.sort(key=lambda j: (board_times[id(j)], j.arrive))
        earliest, later = group[0], group[1:]
        if not is_transit(earliest):
            result.append(earliest)
            continue
        nexts: list[NextDeparture] = []
        last = board_times[id(earliest)]
        for journey in later:
            nd = _next_departure(journey)
            if nd is not None and nd.depart > last and len(nexts) < keep:  # strictly later only
                nexts.append(nd)
                last = nd.depart
        data = earliest.model_dump(by_alias=True)
        data["next_departures"] = [nd.model_dump() for nd in nexts]
        result.append(Journey.model_validate(data))  # re-validated, unlike model_copy
    return result
