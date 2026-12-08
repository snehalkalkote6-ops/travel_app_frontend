"""Headways: how many minutes apart the buses of one route are at one stop.

Two halves, both plain deterministic Python (CLAUDE.md rule 2):

1. Offline, scripts/build_headways.py -> median_headways(): from the GTFS timetable, the median
   gap in minutes per (route_id, stop_id, hour, day_type), written to the headways table.
2. Online, get_gaps(): for one bus leaving a stop at a given time, prev_bus_gap_min and
   next_bus_gap_min for the crowd model (Backend Guide section 10.2). A long gap before your bus
   means more people waiting, so a fuller bus.

How a gap is counted
- A trip's last stop is not a departure (nobody boards there) and is left out by the builder.
- Departures are grouped per (route, stop, direction) and per weekday. Directions are kept apart
  because both directions of a route can use the same stop_id (a terminus, or a feed with one
  stop_id per road); mixing them would halve the gap.
- Times are sorted, duplicates dropped, and each consecutive pair gives one gap, booked to the
  hour of the LATER bus: "for buses leaving in hour h, how long since the previous one".
  Times past 24:00 (GTFS allows 25:10:00 for after-midnight trips) fold into hours 0-23.
- Gaps from all directions and all days of one day_type (Mon-Fri = weekday) are pooled and the
  median is stored, rounded to 0.1 min. The median ignores the odd irregular gap.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import Headway
from app.schemas.common import IST

DAY_TYPES = ("weekday", "saturday", "sunday")

# (route_id, stop_id, direction) -> [(departure seconds after service-day midnight, service_id)]
DepartureKey = tuple[str, str, str]
# (route_id, stop_id, hour, day_type)
HeadwayKey = tuple[str, str, int, str]


@dataclass(frozen=True)
class Gaps:
    prev_bus_gap_min: float | None
    next_bus_gap_min: float | None


# --------------------------------------------------------------------------- day types


def day_type_for_weekday(weekday: int) -> str:
    """0..4 (Mon-Fri) -> weekday, 5 -> saturday, 6 -> sunday."""
    return {5: "saturday", 6: "sunday"}.get(weekday, "weekday")


def day_type_of(day: date, *, holiday: bool = False) -> str:
    """Public holidays run the Sunday timetable."""
    return "sunday" if holiday else day_type_for_weekday(day.weekday())


# --------------------------------------------------------------------------- offline: build


def gaps_by_hour(departures_s: Iterable[int]) -> dict[int, list[float]]:
    """Departure times (seconds) of ONE route, stop, direction and day -> {hour: [gap minutes]}.

    Each gap is booked to the hour of the later bus. The first bus of the day has no gap.
    """
    times = sorted(set(departures_s))
    by_hour: dict[int, list[float]] = defaultdict(list)
    for earlier, later in zip(times, times[1:], strict=False):
        by_hour[(later // 3600) % 24].append((later - earlier) / 60.0)
    return dict(by_hour)


def median_headways(
    departures: Mapping[DepartureKey, Sequence[tuple[int, str]]],
    services_by_weekday: Mapping[int, set[str]],
) -> dict[HeadwayKey, float]:
    """Median gap per (route_id, stop_id, hour, day_type), pooled over directions and days."""
    pooled: dict[HeadwayKey, list[float]] = defaultdict(list)
    for (route_id, stop_id, _direction), deps in departures.items():
        for weekday in range(7):
            active = services_by_weekday.get(weekday, set())
            times = [t for t, service_id in deps if service_id in active]
            day_type = day_type_for_weekday(weekday)
            for hour, gaps in gaps_by_hour(times).items():
                pooled[(route_id, stop_id, hour, day_type)].extend(gaps)
    return {key: round(median(gaps), 1) for key, gaps in pooled.items()}


# --------------------------------------------------------------------------- online: lookup


def gaps_from_table(hourly: Mapping[int, float], departure_time: datetime) -> Gaps:
    """prev / next gap for a bus leaving at departure_time, from {hour: median_gap_min}.

    prev = the median gap for the departure hour (by definition of the table).
    next = the gap of the NEXT bus, which leaves about `prev` minutes later, so it is read from
           the hour of departure + prev (this follows the change into or out of a peak). With
           no prev, the next bus is looked up one hour on.
    The table is an hourly median, so it cannot know that a bus is the last one of the night;
    live positions or the full timetable would be needed for that.
    """
    when = departure_time.astimezone(IST)
    prev = hourly.get(when.hour)
    later = when + (timedelta(minutes=prev) if prev is not None else timedelta(hours=1))
    return Gaps(prev_bus_gap_min=prev, next_bus_gap_min=hourly.get(later.hour))


async def get_gaps(
    session: AsyncSession,
    route_id: str,
    stop_id: str,
    departure_time: datetime,
    *,
    holiday: bool = False,
) -> Gaps:
    """prev_bus_gap_min and next_bus_gap_min for the crowd model; None where the table has no row.

    route_id and stop_id are prefixed (PUN:125, PUN:SWARGATE); departure_time must be
    timezone-aware (CLAUDE.md rule 5). One indexed query fetches the <= 24 hourly rows.
    """
    if departure_time.tzinfo is None:
        raise ValueError("departure_time must be timezone-aware")
    day_type = day_type_of(departure_time.astimezone(IST).date(), holiday=holiday)
    rows = await session.execute(
        select(Headway.hour, Headway.median_gap_min).where(
            Headway.route_id == route_id,
            Headway.stop_id == stop_id,
            Headway.day_type == day_type,
        )
    )
    hourly = {int(hour): float(gap) for hour, gap in rows}
    return gaps_from_table(hourly, departure_time)
