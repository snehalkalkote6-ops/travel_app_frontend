"""Database facts for the model inputs (Backend Guide 10.2), loaded once per request.

- holidays_events: is_holiday and event_flag per (city, date); a row with city NULL covers the
  whole state.
- routes.bus_type for every bus route used.
- headways.get_gaps for every bus boarding: prev_bus_gap_min and next_bus_gap_min (holidays use
  the Sunday timetable, so the holiday is looked up first).
A database problem never fails scoring (CLAUDE.md rule 4): the missing facts stay unknown (null
gaps and bus_type, no holiday), which the models and stubs accept, and the error is logged.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.scoring.inputs import DayInfo, ScoringContext
from app.data.headways import Gaps, get_gaps
from app.data.models import HolidayEvent, Route
from app.schemas.common import IST, Mode
from app.schemas.journey import Journey

log = logging.getLogger(__name__)


async def load_days(
    session: AsyncSession, cities: set[str], dates: set[date]
) -> dict[tuple[str, date], DayInfo]:
    rows = await session.execute(
        select(HolidayEvent.date, HolidayEvent.city, HolidayEvent.kind, HolidayEvent.event_flag)
        .where(HolidayEvent.date.in_(dates))
        .where((HolidayEvent.city.is_(None)) | (HolidayEvent.city.in_(cities)))
    )
    found: dict[tuple[str, date], DayInfo] = {}
    for day, city, kind, flag in rows:
        for c in [city] if city else cities:
            info = found.get((c, day), DayInfo())
            found[(c, day)] = DayInfo(
                is_holiday=info.is_holiday or kind == "holiday",
                event_flag=flag if kind == "event" and flag != "none" else info.event_flag,
            )
    return found


async def load_context(session: AsyncSession, journeys: Sequence[Journey]) -> ScoringContext:
    if not journeys:
        return ScoringContext()
    bus_legs = [
        (str(j.city), leg)
        for j in journeys
        for leg in j.legs
        if str(leg.mode) == Mode.bus.value and leg.route_id and leg.from_.stop_id
    ]
    try:
        # holidays for every journey: delay and eta use is_holiday too, not only the crowd model
        cities = {str(j.city) for j in journeys}
        dates = {leg.depart.astimezone(IST).date() for j in journeys for leg in j.legs}
        days = await load_days(session, cities, dates)
        bus_types: dict[str, str | None] = {}
        gaps: dict[tuple[str, str, datetime], Gaps] = {}
        if bus_legs:
            route_ids = {str(leg.route_id) for _, leg in bus_legs}
            rows = await session.execute(
                select(Route.route_id, Route.bus_type).where(Route.route_id.in_(route_ids))
            )
            bus_types = {route_id: bus_type for route_id, bus_type in rows}
        for city, leg in bus_legs:
            key = (str(leg.route_id), str(leg.from_.stop_id), leg.depart)
            if key not in gaps:
                day = days.get((city, leg.depart.astimezone(IST).date()), DayInfo())
                gaps[key] = await get_gaps(session, *key, holiday=day.is_holiday)
    except Exception as exc:  # noqa: BLE001 - scoring continues without database facts
        log.warning("scoring context unavailable, using unknowns: %s", exc)
        return ScoringContext()
    return ScoringContext(gaps=gaps, bus_types=bus_types, days=days)
