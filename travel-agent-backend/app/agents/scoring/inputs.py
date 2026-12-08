"""Model inputs for the Scoring agent, exactly as in Backend Guide section 10.2. Pure, no I/O.

One batch per model for ALL journeys; identical items (the same stop at the same minute, the same
bus found in two journeys) are sent once and shared. Per leg:

  bus leg            crowd   city, route_id, trip_id, stop_id (boarding), stop_sequence,
                             stops_total, departure_time, prev/next_bus_gap_min (headways),
                             live_delay_min 0 (no GTFS-Realtime yet), bus_type (routes table),
                             weather, is_holiday, event_flag (holidays_events)
  bus/metro/train    delay   mode, route_id, trip_id, from/to_stop_id, scheduled_departure,
                             scheduled_travel_min, slack_min (journey slack), weather, is_holiday
                     fare    mode, distance_km, time, from/to_stop_id, wait_min null
                     safety  boarding stop at departure and alighting stop at arrival
  auto/cab leg       eta     vehicle, origin, destination, departure_time, distance_km,
                             api_eta_min null (no traffic API yet), weather, is_holiday
                     fare    only when the Last-mile agent did not already price it as a mile
                     safety  the leg as a 2-point polyline (OTP shapes are display-only)
  walk leg           safety  the leg as a 2-point polyline (0 m walks are skipped)
Metro and train get no crowd item: aggregate.rail_crowd fills them (open item O6).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.agents.scoring.aggregate import kind, minutes, road_miles, slack_min
from app.clients.weather_client import Weather
from app.data.headways import Gaps
from app.schemas.common import IST, Mode
from app.schemas.journey import Journey, Leg, LegEndpoint

MODELS = ("crowd", "delay", "eta", "safety", "fare")
UNKNOWN_POSITION = (1, 2)  # stop_sequence / stops_total when the planner gave none: mid-route

Item = dict[str, Any]
WeatherFn = Callable[[str, datetime], Weather | None]
TrafficFn = Callable[[tuple[float, float], tuple[float, float], datetime], float | None]


@dataclass(frozen=True)
class DayInfo:
    is_holiday: bool = False
    event_flag: str = "none"


@dataclass
class ScoringContext:
    """Facts from the database, loaded before building the batches (see context.py)."""

    gaps: Mapping[tuple[str, str, datetime], Gaps] = field(default_factory=dict)
    bus_types: Mapping[str, str | None] = field(default_factory=dict)
    days: Mapping[tuple[str, date], DayInfo] = field(default_factory=dict)

    def day(self, city: str, when: datetime) -> DayInfo:
        return self.days.get((city, when.astimezone(IST).date()), DayInfo())


def item_key(item: Item) -> str:
    """Identity of a model input: equal keys get the same answer (shared in a batch, reused by
    score_transit -> run)."""
    return json.dumps(item, sort_keys=True, default=str)


class Batch:
    """Items for one model; adding an identical item returns the existing position."""

    def __init__(self) -> None:
        self.items: list[Item] = []
        self._index: dict[str, int] = {}

    def add(self, item: Item) -> int:
        key = item_key(item)
        if key not in self._index:
            self._index[key] = len(self.items)
            self.items.append(item)
        return self._index[key]


@dataclass
class BatchPlan:
    batches: dict[str, Batch] = field(default_factory=lambda: {m: Batch() for m in MODELS})
    # (journey_id, leg_id) -> {model: position in that model's batch}
    legs: dict[tuple[str, str], dict[str, int]] = field(default_factory=dict)
    # journey_id -> positions in the safety batch (stops and walk/road legs)
    safety: dict[str, list[int]] = field(default_factory=dict)

    def ref(self, journey_id: str, leg_id: str, model: str, position: int) -> None:
        self.legs.setdefault((journey_id, leg_id), {})[model] = position


# --------------------------------------------------------------------------- one item each


def _iso(when: datetime) -> str:
    return when.astimezone(IST).isoformat(timespec="seconds")


def _point(end: LegEndpoint) -> dict[str, float] | None:
    return None if end.lat is None or end.lon is None else {"lat": end.lat, "lon": end.lon}


def crowd_item(city: str, leg: Leg, ctx: ScoringContext, weather: Weather | None) -> Item | None:
    if leg.route_id is None or leg.from_.stop_id is None:
        return None
    gaps = ctx.gaps.get((leg.route_id, leg.from_.stop_id, leg.depart), Gaps(None, None))
    day = ctx.day(city, leg.depart)
    seq, total = leg.stop_sequence, leg.stops_total
    if seq is None or total is None:
        seq, total = UNKNOWN_POSITION
    return {
        "city": city,
        "route_id": leg.route_id,
        "trip_id": leg.trip_id,
        "stop_id": leg.from_.stop_id,
        "stop_sequence": seq,
        "stops_total": total,
        "departure_time": _iso(leg.depart),
        "prev_bus_gap_min": gaps.prev_bus_gap_min,
        "next_bus_gap_min": gaps.next_bus_gap_min,
        "live_delay_min": 0.0,
        "bus_type": ctx.bus_types.get(leg.route_id),
        "weather": weather,
        "is_holiday": day.is_holiday,
        "event_flag": day.event_flag,
    }


def delay_item(
    city: str, leg: Leg, slack: float, ctx: ScoringContext, weather: Weather | None
) -> Item | None:
    if leg.route_id is None or leg.from_.stop_id is None or leg.to.stop_id is None:
        return None
    return {
        "city": city,
        "mode": str(leg.mode),
        "route_id": leg.route_id,
        "trip_id": leg.trip_id,
        "from_stop_id": leg.from_.stop_id,
        "to_stop_id": leg.to.stop_id,
        "scheduled_departure": _iso(leg.depart),
        "scheduled_travel_min": round(minutes(leg), 1),
        "slack_min": slack,
        "weather": weather,
        "is_holiday": ctx.day(city, leg.depart).is_holiday,
    }


def eta_item(
    city: str,
    leg: Leg,
    ctx: ScoringContext,
    weather: Weather | None,
    api_eta_min: float | None = None,
) -> Item | None:
    origin, destination = _point(leg.from_), _point(leg.to)
    if origin is None or destination is None:
        return None
    return {
        "city": city,
        "vehicle": str(leg.mode),
        "origin": origin,
        "destination": destination,
        "departure_time": _iso(leg.depart),
        "distance_km": round(leg.distance_m / 1000.0, 2),
        "api_eta_min": api_eta_min,
        "weather": weather,
        "is_holiday": ctx.day(city, leg.depart).is_holiday,
    }


def fare_item(city: str, leg: Leg) -> Item:
    transit = kind(leg) == "transit"
    return {
        "city": city,
        "mode": str(leg.mode),
        "distance_km": round(leg.distance_m / 1000.0, 2),
        "time": _iso(leg.depart),
        "from_stop_id": leg.from_.stop_id if transit else None,
        "to_stop_id": leg.to.stop_id if transit else None,
        "wait_min": None,
    }


def stop_safety_item(city: str, stop_id: str, when: datetime) -> Item:
    return {"city": city, "entity_type": "stop", "entity_id": stop_id, "polyline": None,
            "time": _iso(when)}  # fmt: skip


def route_safety_item(city: str, leg: Leg) -> Item | None:
    a, b = _point(leg.from_), _point(leg.to)
    if a is None or b is None or leg.distance_m == 0:
        return None
    return {"city": city, "entity_type": "route", "entity_id": None, "polyline": [a, b],
            "time": _iso(leg.depart)}  # fmt: skip


# --------------------------------------------------------------------------- the whole plan


def build_batches(
    journeys: list[Journey],
    arrive_by: datetime | None,
    default_slack_min: float,
    ctx: ScoringContext,
    weather_at: WeatherFn,
    traffic_at: TrafficFn | None = None,
) -> BatchPlan:
    plan = BatchPlan()
    weather_cache: dict[tuple[str, str], Weather | None] = {}
    traffic_cache: dict[tuple[float, float, float, float, str], float | None] = {}

    def weather(city: str, when: datetime) -> Weather | None:
        key = (city, when.astimezone(IST).strftime("%Y-%m-%dT%H"))  # once per city and hour
        if key not in weather_cache:
            weather_cache[key] = weather_at(city, when)
        return weather_cache[key]

    def traffic_eta(leg: Leg) -> float | None:
        if traffic_at is None or leg.from_.lat is None or leg.from_.lon is None:
            return None
        if leg.to.lat is None or leg.to.lon is None:
            return None
        key = (
            round(leg.from_.lat, 3),
            round(leg.from_.lon, 3),
            round(leg.to.lat, 3),
            round(leg.to.lon, 3),
            leg.depart.astimezone(IST).strftime("%Y-%m-%dT%H"),
        )
        if key not in traffic_cache:
            traffic_cache[key] = traffic_at(
                (leg.from_.lat, leg.from_.lon), (leg.to.lat, leg.to.lon), leg.depart
            )
        return traffic_cache[key]

    for journey in journeys:
        city = str(journey.city)
        jid = journey.journey_id
        slack = slack_min(journey, arrive_by, default_slack_min)
        miles = road_miles(journey)
        safety_positions = plan.safety.setdefault(jid, [])
        for leg in journey.legs:
            k = kind(leg)
            w = weather(city, leg.depart)
            if k == "transit":
                if str(leg.mode) == Mode.bus.value and (item := crowd_item(city, leg, ctx, w)):
                    plan.ref(jid, leg.leg_id, "crowd", plan.batches["crowd"].add(item))
                if item := delay_item(city, leg, slack, ctx, w):
                    plan.ref(jid, leg.leg_id, "delay", plan.batches["delay"].add(item))
                plan.ref(jid, leg.leg_id, "fare", plan.batches["fare"].add(fare_item(city, leg)))
                for stop_id, when in (
                    (leg.from_.stop_id, leg.depart),
                    (leg.to.stop_id, leg.arrive),
                ):
                    if stop_id is not None:
                        item = stop_safety_item(city, stop_id, when)
                        safety_positions.append(plan.batches["safety"].add(item))
            else:
                if k == "road":
                    if item := eta_item(city, leg, ctx, w, api_eta_min=traffic_eta(leg)):
                        plan.ref(jid, leg.leg_id, "eta", plan.batches["eta"].add(item))
                    if leg.leg_id not in miles:
                        position = plan.batches["fare"].add(fare_item(city, leg))
                        plan.ref(jid, leg.leg_id, "fare", position)
                if item := route_safety_item(city, leg):
                    safety_positions.append(plan.batches["safety"].add(item))
    return plan
