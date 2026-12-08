"""Agent 4, Last-mile: complete each journey door to door and offer an auto where walking is long.

Backend Guide section 9 (Agent 4) and Document 2 section 5. Deterministic code, no LLM.

    run(journeys, parsed_request) -> list[Journey]

Steps
1. Measure the first and last walk of every transit journey (walking.py): OTP walking-route
   distance, minutes = distance / WALK_SPEED_M_PER_MIN.
2. Accessibility of each walk (accessibility.py): looked up in PostGIS once per request BEFORE
   run() and passed in as {segment_key: Accessibility}; missing = unknown defaults.
3. Walking limit (Backend Guide, "Walking limit reconciliation"): every walk longer than
   max_walk_m (the user's, else the app default 800 m) gets an auto alternative, if autos are
   allowed. The walk version is ALWAYS kept; each auto version is a separate journey, so a route
   is almost never lost and the ranking chooses:
       j_001              walk first, walk last           (the original)
       j_001-auto_first   auto replaces the first walk
       j_001-auto_last    auto replaces the last walk
       j_001-auto_both    both (only when both walks are too long)
4. One OTP CAR route per distinct auto ride (road distance, driving time), in parallel.
5. ONE lastmile batch for every auto ride (wait and availability at the pickup point and time),
   then ONE fare batch (needs wait_min from step 5). Through ModelClient: stubs today, real
   models later, stub fallback on any failure; warnings stay in ModelClient.calls.
6. Fill first_mile, last_mile and variants exactly as in Document 2 (and the plan fixtures):
     walk mile: {mode walk, distance_m, duration_min, cost_inr 0, wait_p50_min 0, accessibility}
     auto mile: {mode auto, distance_m, duration_min, cost_inr, wait_p50_min, availability_prob,
                 is_estimate}
     variants:  "walk_last_mile" always, plus "auto_last_mile" when the auto version exists;
                "walk_first_mile" + "auto_first_mile" only when a first-mile auto version exists.
   In an auto version the walk leg becomes an auto leg: last mile leaves wait_p50 after the
   transit leg arrives; first mile arrives at the stop when the walk would have, so the same bus
   is caught. Times after the change shift, next_departures arrivals included.
7. When given a LegShapes book, record OTP's shape of each auto ride (and of any walk routed in
   step 1), so the display step draws an auto leg along the road, not along the footpath.

Walk-only, auto and cab journeys pass through unchanged (they have no first or last mile).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations
from typing import Any

from app.agents.last_mile.accessibility import UNKNOWN, segment_key
from app.agents.last_mile.walking import (
    End,
    Ride,
    Walk,
    auto_rides,
    measure_walks,
    ride_key,
)
from app.agents.route_planner.shapes import LegShapes
from app.clients.model_client import ModelClient
from app.clients.routing_client import RoutingClient
from app.core.config import Settings, get_settings
from app.schemas.common import (
    DEFAULT_MAX_WALK_M,
    TRANSIT_MODES,
    Accessibility,
    Coordinates,
    Mode,
)
from app.schemas.journey import Journey, MileLeg
from app.schemas.request import ParsedRequest

log = logging.getLogger(__name__)

SUFFIX: dict[tuple[End, ...], str] = {
    ("first",): "auto_first",
    ("last",): "auto_last",
    ("first", "last"): "auto_both",
}


@dataclass(frozen=True)
class Pickup:
    """Where and when an auto would be needed for one long walk."""

    city: str
    point: Coordinates
    time: datetime
    ride: Ride


@dataclass(frozen=True)
class Quote:
    """lastmile + fare model answers for one pickup."""

    wait_p50_min: float
    availability_prob: float
    fare_inr: float
    is_estimate: bool


# --------------------------------------------------------------------------- models (2 batches)


def quote_autos(pickups: Mapping[Any, Pickup], models: ModelClient) -> dict[Any, Quote]:
    """ONE lastmile call and ONE fare call for all pickups (identical pickups share an item)."""
    index: dict[tuple[Any, ...], int] = {}
    unique: list[Pickup] = []
    for p in pickups.values():
        k = (p.city, p.point.lat, p.point.lon, p.time, p.ride.distance_m)
        if k not in index:
            index[k] = len(unique)
            unique.append(p)
    if not unique:
        return {}

    lastmile = models.predict(
        "lastmile",
        [
            {
                "city": p.city,
                "point": {"lat": p.point.lat, "lon": p.point.lon},
                "mode": Mode.auto.value,
                "time": p.time.isoformat(),
                "nearest_auto_stand_m": None,  # auto_stands not loaded yet (D11)
                "weather": None,  # weather_client not built yet
                "is_holiday": False,  # holidays_events not loaded yet (D7)
            }
            for p in unique
        ],
    )
    fare = models.predict(
        "fare",
        [
            {
                "city": p.city,
                "mode": Mode.auto.value,
                "distance_km": round(p.ride.distance_m / 1000.0, 2),
                "time": p.time.isoformat(),
                "from_stop_id": None,  # stop ids are for transit fares
                "to_stop_id": None,
                "wait_min": lm["wait_p50_min"],
            }
            for p, lm in zip(unique, lastmile.items, strict=True)
        ],
    )
    quotes = [
        Quote(
            wait_p50_min=float(lm["wait_p50_min"]),
            availability_prob=float(lm["availability_prob"]),
            fare_inr=float(fr["fare_inr"]),
            is_estimate=bool(fr["is_estimate"]) or lastmile.is_estimate,
        )
        for lm, fr in zip(lastmile.items, fare.items, strict=True)
    ]
    return {
        key: quotes[index[(p.city, p.point.lat, p.point.lon, p.time, p.ride.distance_m)]]
        for key, p in pickups.items()
    }


# --------------------------------------------------------------------------- building blocks


def _minutes(value: float) -> timedelta:
    return timedelta(seconds=round(value * 60))


def pickup_for(journey: Journey, walk: Walk, ride: Ride) -> Pickup:
    leg = journey.legs[walk.leg_index]
    if walk.end == "first":  # leave so that the auto reaches the stop when the walk would have
        when = leg.arrive - _minutes(ride.drive_min)
    else:  # picked up at the alighting stop when the transit leg arrives
        when = leg.depart
    return Pickup(city=str(journey.city), point=walk.start, time=when, ride=ride)


def walk_mile(walk: Walk | None, access: Mapping[str, Accessibility]) -> MileLeg:
    if walk is None:  # the journey starts/ends right at the stop
        return MileLeg(mode=Mode.walk, distance_m=0, duration_min=0.0, cost_inr=0.0)
    return MileLeg(
        mode=Mode.walk,
        distance_m=walk.distance_m,
        duration_min=walk.duration_min,
        cost_inr=0.0,
        wait_p50_min=0.0,
        is_estimate=walk.estimated,
        accessibility=access.get(segment_key(walk.start, walk.stop), UNKNOWN),
    )


def auto_mile(ride: Ride, quote: Quote) -> MileLeg:
    return MileLeg(
        mode=Mode.auto,
        distance_m=ride.distance_m,
        duration_min=ride.drive_min,
        cost_inr=quote.fare_inr,
        wait_p50_min=quote.wait_p50_min,
        availability_prob=quote.availability_prob,
        is_estimate=quote.is_estimate or ride.estimated,
    )


def variant_tags(long_ends: Sequence[End]) -> list[str]:
    tags = ["walk_first_mile", "auto_first_mile"] if "first" in long_ends else []
    tags.append("walk_last_mile")
    if "last" in long_ends:
        tags.append("auto_last_mile")
    return tags


def _shift(leg: dict[str, Any], delta: timedelta) -> None:
    leg["depart"] += delta
    leg["arrive"] += delta


def auto_version(
    journey: Journey,
    ends: tuple[End, ...],
    walks: Mapping[End, Walk],
    rides: Mapping[End, Ride],
    quotes: Mapping[End, Quote],
    base: dict[str, Any],
) -> Journey:
    """`base` (the walk version as a dict) with the walks in `ends` replaced by auto rides."""
    data: dict[str, Any] = {
        **base,
        "journey_id": f"{journey.journey_id}-{SUFFIX[ends]}",
        "legs": [dict(leg) for leg in base["legs"]],
        "next_departures": [dict(nd) for nd in base["next_departures"]],
    }
    legs = data["legs"]
    for end in ends:
        walk, ride, quote = walks[end], rides[end], quotes[end]
        i = walk.leg_index
        old = legs[i]
        if end == "last":
            depart = old["depart"] + _minutes(quote.wait_p50_min)
            arrive = depart + _minutes(ride.drive_min)
            delta = arrive - old["arrive"]
            for later in legs[i + 1 :]:
                _shift(later, delta)
            for nd in data["next_departures"]:
                nd["arrive"] += delta
        else:
            arrive = old["arrive"]
            depart = arrive - _minutes(ride.drive_min)
            delta = depart - old["depart"]
            for earlier in legs[:i]:
                _shift(earlier, delta)
        legs[i] = {**old, "mode": Mode.auto.value, "depart": depart, "arrive": arrive,
                   "distance_m": ride.distance_m}  # fmt: skip
        data[f"{end}_mile"] = auto_mile(ride, quote).model_dump()
    data["scheduled_total_min"] = round(
        (legs[-1]["arrive"] - legs[0]["depart"]).total_seconds() / 60.0, 1
    )
    return Journey.model_validate(data)


# --------------------------------------------------------------------------- entry point


def run(
    journeys: Sequence[Journey],
    parsed_request: ParsedRequest,
    *,
    otp: RoutingClient | None = None,
    models: ModelClient | None = None,
    accessibility: Mapping[str, Accessibility] | None = None,
    settings: Settings | None = None,
    shapes: LegShapes | None = None,
) -> list[Journey]:
    """Each journey with first_mile / last_mile / variants, followed by its auto versions."""
    cfg = settings or get_settings()
    constraints = parsed_request.constraints
    limit = constraints.max_walk_m if constraints.max_walk_m is not None else DEFAULT_MAX_WALK_M
    autos_allowed = Mode.auto.value in {str(m) for m in constraints.modes_allowed}
    access = accessibility or {}

    own_otp, own_models = otp is None, models is None
    otp = otp or RoutingClient()
    models = models or ModelClient(settings=cfg)
    try:
        walks = measure_walks(journeys, otp, cfg.walk_speed_m_per_min)
        long = {k: w for k, w in walks.items() if autos_allowed and w.distance_m > limit}
        rides = auto_rides(list(long.values()), otp)
        by_journey = {j.journey_id: j for j in journeys}
        pickups = {k: pickup_for(by_journey[k[0]], w, rides[ride_key(w)]) for k, w in long.items()}
        quotes = quote_autos(pickups, models)
        if shapes is not None:
            record_shapes(shapes, walks.values(), long.values(), rides)
    finally:
        if own_otp:
            otp.close()
        if own_models:
            models.close()

    result: list[Journey] = []
    for journey in journeys:
        if not _has_transit(journey):
            result.append(journey)  # walk-only, auto or cab: no first or last mile
            continue
        first = walks.get((journey.journey_id, "first"))
        last = walks.get((journey.journey_id, "last"))
        long_ends: tuple[End, ...] = tuple(
            e for e in ("first", "last") if (journey.journey_id, e) in long
        )
        base = journey.model_dump(by_alias=True)
        base["first_mile"] = walk_mile(first, access).model_dump()
        base["last_mile"] = walk_mile(last, access).model_dump()
        base["variants"] = variant_tags(long_ends)
        result.append(Journey.model_validate(base))
        for size in range(1, len(long_ends) + 1):
            for ends in combinations(long_ends, size):
                keys = {e: (journey.journey_id, e) for e in ends}
                result.append(
                    auto_version(
                        journey,
                        ends,
                        walks={e: long[k] for e, k in keys.items()},
                        rides={e: rides[ride_key(long[k])] for e, k in keys.items()},
                        quotes={e: quotes[k] for e, k in keys.items()},
                        base=base,
                    )
                )
    log.info(
        "last_mile journeys=%d long_walks=%d returned=%d", len(journeys), len(long), len(result)
    )
    return result


def record_shapes(
    shapes: LegShapes,
    walks: Iterable[Walk],
    long_walks: Iterable[Walk],
    rides: Mapping[tuple[float, ...], Ride],
) -> None:
    """Step 7: OTP shapes of the walks routed here and of every auto ride."""
    for walk in walks:
        if walk.geometry:
            shapes.add("walk", _ll(walk.start), _ll(walk.stop), walk.geometry)
    for walk in long_walks:
        ride = rides.get(ride_key(walk))
        if ride is not None and ride.geometry:
            shapes.add("road", _ll(walk.start), _ll(walk.stop), ride.geometry)


def _ll(point: Coordinates) -> tuple[float, float]:
    return (point.lat, point.lon)


def _has_transit(journey: Journey) -> bool:
    return any(str(leg.mode) in TRANSIT_MODES for leg in journey.legs)
