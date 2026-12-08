"""Cache warm-up: crowd and safety answers for the busiest stops before each peak hour.

Backend Guide section 11 step 7 ("worker job warms Redis with crowd and safety scores per segment
and hour") and the section 12 speed tip. Run by the worker job warm_model_cache (app/worker.py).

When it runs: at :50 before every peak hour (peak_hours.py windows; for Pune 07:50, 08:50,
09:50, 16:50 ... 19:50 IST), warming the hour about to start. A run in the night could not
help: crowd entries live 1 h (section 5), so anything written at night has expired long
before the morning peak. Each run is cheap (two batches per city).

What one run does, per city whose next hour is a peak hour there:
1. Busiest stops: the WARM_CACHE_STOPS stops with the most buses in that hour and day type,
   from the headways table (buses per hour = sum over routes of 60 / median gap).
2. Crowd items for every (route, stop) of those stops with headway rows in that hour, built
   exactly as the Scoring agent builds them (inputs.crowd_item): the same headway gaps
   (gaps_from_table), bus_type, holiday and event of the day, live_delay 0, weather unknown,
   departure at the start of the hour; stop_sequence / stops_total from the route's OTP
   pattern (the one with the most trips that boards at the stop), as the planner gets them.
3. Safety items for those stops at the start of the hour.
4. Both batches through ModelClient.predict(..., cache="refresh"): the model always answers
   and every real answer is stored under the section 5 key (crowd 1 h, safety 6 h), but never
   shorter than until the END of the warmed hour (entry_ttl_s): a crowd entry written at 07:50
   for 08:00-09:00 lives 70 min, so the last 10 minutes of the peak hour are covered too (B6).

Nothing is warmed while a model runs on its stub (stub answers are never cached) or without a
cache. Failures (OTP, database, model) are logged and only shrink what gets warmed.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.next_bus_whatif.peak_hours import windows
from app.agents.scoring.context import load_days
from app.agents.scoring.inputs import UNKNOWN_POSITION, DayInfo, Item
from app.clients.model_client import ModelClient
from app.clients.routing_client import Pattern, RoutingClient
from app.core.errors import UpstreamDownError
from app.data.headways import day_type_of, gaps_from_table
from app.data.models import Headway, Route
from app.schemas.common import CITY_PREFIX, IST, City

log = logging.getLogger(__name__)

BEFORE_HOUR_MIN = 10  # the job runs this many minutes before the hour it warms


@dataclass
class WarmResult:
    hour: datetime | None = None  # the hour warmed (start), None when no city was due
    crowd: dict[str, int] = field(default_factory=dict)  # city -> items warmed
    safety: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.crowd.values()) + sum(self.safety.values())


# --------------------------------------------------------------------------- schedule


def peak_hours(city: City | str) -> set[int]:
    """Hours of day (IST) that overlap one of the city's peak windows."""
    hours: set[int] = set()
    for w in windows(city):
        for hour in range(24):
            start, end = hour * 60, hour * 60 + 60
            w_start = w.start.hour * 60 + w.start.minute
            w_end = w.end.hour * 60 + w.end.minute
            if start < w_end and w_start < end:
                hours.add(hour)
    return hours


def cron_hours() -> set[int]:
    """Hours at which the job runs (at :50): one hour before each peak hour of any city."""
    return {(h - 1) % 24 for city in City for h in peak_hours(city)}


def entry_ttl_s(now: datetime, hour: datetime) -> int:
    """Seconds from `now` until the end of the warmed `hour` (its start + 1 h); 0 if past."""
    return max(0, int((hour + timedelta(hours=1) - now).total_seconds()))


def next_hour(now: datetime) -> datetime:
    """The hour about to start: a run between 07:45 and 08:44 warms 08:00-09:00."""
    local = now.astimezone(IST) + timedelta(minutes=BEFORE_HOUR_MIN + 5)
    return local.replace(minute=0, second=0, microsecond=0)


# --------------------------------------------------------------------------- inputs


@dataclass(frozen=True)
class Boarding:
    route_id: str
    stop_id: str


async def busiest(
    session: AsyncSession, city: City, hour: int, day_type: str, limit: int
) -> list[Boarding]:
    """(route, stop) pairs at the `limit` stops with the most buses in that hour and day type."""
    prefix = next(p for p, c in CITY_PREFIX.items() if c == city) + ":%"
    buses = func.sum(60.0 / func.greatest(Headway.median_gap_min, 1.0))
    top = (
        select(Headway.stop_id)
        .where(Headway.stop_id.like(prefix), Headway.hour == hour, Headway.day_type == day_type)
        .group_by(Headway.stop_id)
        .order_by(buses.desc(), Headway.stop_id)
        .limit(limit)
    ).subquery()
    rows = await session.execute(
        select(Headway.route_id, Headway.stop_id)
        .where(Headway.stop_id.in_(select(top.c.stop_id)))
        .where(Headway.hour == hour, Headway.day_type == day_type)
        .order_by(Headway.stop_id, Headway.route_id)
    )
    return [Boarding(route_id, stop_id) for route_id, stop_id in rows]


async def hourly_gaps(
    session: AsyncSession, boardings: Sequence[Boarding], day_type: str
) -> dict[Boarding, dict[int, float]]:
    """{boarding: {hour: median_gap_min}} for gaps_from_table (the next bus may be next hour)."""
    if not boardings:
        return {}
    rows = await session.execute(
        select(Headway.route_id, Headway.stop_id, Headway.hour, Headway.median_gap_min)
        .where(Headway.day_type == day_type)
        .where(Headway.stop_id.in_({b.stop_id for b in boardings}))
        .where(Headway.route_id.in_({b.route_id for b in boardings}))
    )
    found: dict[Boarding, dict[int, float]] = defaultdict(dict)
    for route_id, stop_id, hour, gap in rows:
        found[Boarding(route_id, stop_id)][int(hour)] = float(gap)
    return dict(found)


def positions(
    patterns: Sequence[Pattern], boardings: Sequence[Boarding]
) -> dict[Boarding, tuple[int, int]]:
    """(stop_sequence, stops_total) per boarding, from the busiest pattern boarding there."""
    by_route: dict[str, list[Pattern]] = defaultdict(list)
    for pattern in patterns:
        by_route[pattern.route_id].append(pattern)
    found: dict[Boarding, tuple[int, int]] = {}
    for b in boardings:
        best: tuple[int, int, int] | None = None  # (trips, sequence, total)
        for pattern in by_route.get(b.route_id, []):
            stops = pattern.stop_ids
            if b.stop_id in stops[:-1]:  # nobody boards at the last stop
                candidate = (pattern.trips, stops.index(b.stop_id) + 1, len(stops))
                if best is None or candidate[0] > best[0]:
                    best = candidate
        if best is not None:
            found[b] = (best[1], best[2])
    return found


def crowd_items(
    city: City,
    when: datetime,
    boardings: Sequence[Boarding],
    gaps: dict[Boarding, dict[int, float]],
    places: dict[Boarding, tuple[int, int]],
    bus_types: dict[str, str | None],
    day: DayInfo,
) -> list[Item]:
    items: list[Item] = []
    for b in boardings:
        g = gaps_from_table(gaps.get(b, {}), when)
        seq, total = places.get(b, UNKNOWN_POSITION)
        items.append(
            {
                "city": city.value,
                "route_id": b.route_id,
                "trip_id": None,
                "stop_id": b.stop_id,
                "stop_sequence": seq,
                "stops_total": total,
                "departure_time": when.isoformat(timespec="seconds"),
                "prev_bus_gap_min": g.prev_bus_gap_min,
                "next_bus_gap_min": g.next_bus_gap_min,
                "live_delay_min": 0.0,
                "bus_type": bus_types.get(b.route_id),
                "weather": None,
                "is_holiday": day.is_holiday,
                "event_flag": day.event_flag,
            }
        )
    return items


def safety_items(city: City, when: datetime, stop_ids: Sequence[str]) -> list[Item]:
    return [
        {
            "city": city.value,
            "entity_type": "stop",
            "entity_id": stop_id,
            "polyline": None,
            "time": when.isoformat(timespec="seconds"),
        }
        for stop_id in stop_ids
    ]


# --------------------------------------------------------------------------- one run


async def run(
    session: AsyncSession,
    models: ModelClient,
    otp: RoutingClient,
    *,
    now: datetime,
    stops: int,
    cities: Sequence[City] = tuple(City),
) -> WarmResult:
    result = WarmResult()
    warm_crowd = not models.use_stub("crowd")
    warm_safety = not models.use_stub("safety")
    if models.cache is None or not (warm_crowd or warm_safety):
        log.info("warm cache: nothing to do (no cache, or crowd and safety run on stubs)")
        return result

    hour = next_hour(now)
    min_ttl_s = entry_ttl_s(now, hour)
    for city in cities:
        if hour.hour not in peak_hours(city):
            continue
        result.hour = hour
        days = await load_days(session, {city.value}, {hour.date()})
        day = days.get((city.value, hour.date()), DayInfo())
        day_type = day_type_of(hour.date(), holiday=day.is_holiday)  # holidays: Sunday buses
        boardings = await busiest(session, city, hour.hour, day_type, stops)
        if not boardings:
            continue
        stop_ids = sorted({b.stop_id for b in boardings})

        if warm_safety:
            items = safety_items(city, hour, stop_ids)
            answer = await asyncio.to_thread(
                models.predict, "safety", items, cache="refresh", min_ttl_s=min_ttl_s
            )
            result.safety[city.value] = 0 if answer.is_estimate else len(items)

        if warm_crowd:
            gaps = await hourly_gaps(session, boardings, day_type)
            rows = await session.execute(
                select(Route.route_id, Route.bus_type).where(
                    Route.route_id.in_({b.route_id for b in boardings})
                )
            )
            bus_types = {route_id: bus_type for route_id, bus_type in rows}
            try:
                patterns = await asyncio.to_thread(
                    otp.route_patterns, sorted(bus_types or {b.route_id for b in boardings})
                )
            except UpstreamDownError as exc:
                log.warning("warm cache: OTP patterns unavailable (%s); positions unknown", exc)
                patterns = []
            items = crowd_items(
                city, hour, boardings, gaps, positions(patterns, boardings), bus_types, day
            )
            answer = await asyncio.to_thread(
                models.predict, "crowd", items, cache="refresh", min_ttl_s=min_ttl_s
            )
            result.crowd[city.value] = 0 if answer.is_estimate else len(items)

    log.info(
        "warm cache hour=%s crowd=%s safety=%s",
        hour.isoformat(timespec="minutes"),
        result.crowd,
        result.safety,
    )
    return result
