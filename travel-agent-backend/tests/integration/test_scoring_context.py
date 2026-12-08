"""Scoring context against the docker PostGIS: headway gaps, bus_type, holidays and events.

Rows are inserted inside a transaction that is rolled back. Skipped when Postgres is down.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.scoring.context import load_context
from app.core.config import Settings
from app.data import db
from app.data.headways import Gaps
from app.schemas.journey import Journey
from tests.otp_fakes import dt


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = db.make_engine(Settings().database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    async with engine.connect() as conn:
        outer = await conn.begin()
        s = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
        await s.execute(
            text(
                "INSERT INTO routes (route_id, city, short_name, mode, bus_type) "
                "VALUES ('PUN:ZZ1', 'pune', 'ZZ1', 'bus', 'ac')"
            )
        )
        await s.execute(text(
            "INSERT INTO headways (route_id, stop_id, hour, day_type, median_gap_min) VALUES "
            "('PUN:ZZ1', 'PUN:ZS1', 8, 'weekday', 12), ('PUN:ZZ1', 'PUN:ZS1', 9, 'weekday', 10), "
            "('PUN:ZZ1', 'PUN:ZS1', 8, 'sunday', 30)"
        ))  # fmt: skip
        try:
            yield s
        finally:
            await s.close()
            await outer.rollback()
    await engine.dispose()


def bus(day: str = "2026-11-16") -> Journey:
    stop: dict[str, Any] = {"stop_id": "PUN:ZS1", "lat": 18.55, "lon": 73.8}
    end: dict[str, Any] = {"stop_id": "PUN:ZS2", "lat": 18.52, "lon": 73.85}
    return Journey.model_validate({
        "journey_id": "j_1", "transfers": 0, "scheduled_total_min": 30,
        "legs": [{"leg_id": "l1", "mode": "bus", "route_id": "PUN:ZZ1", "trip_id": "PUN:T1",
                  "from": stop, "to": end, "depart": f"{day}T08:55:00+05:30",
                  "arrive": f"{day}T09:25:00+05:30", "distance_m": 9000}],
    })  # fmt: skip


async def test_gaps_bus_type_and_a_plain_weekday(session: AsyncSession) -> None:
    ctx = await load_context(session, [bus()])
    # 08:55 bus: 12 min since the previous one; the next leaves ~09:07, where the gap is 10
    assert ctx.gaps[("PUN:ZZ1", "PUN:ZS1", dt("08:55"))] == Gaps(12.0, 10.0)
    assert ctx.bus_types == {"PUN:ZZ1": "ac"}
    assert ctx.day("pune", dt("08:55")).is_holiday is False


async def test_a_holiday_switches_to_the_sunday_timetable(session: AsyncSession) -> None:
    await session.execute(text(
        "INSERT INTO holidays_events (date, city, kind, name, event_flag) VALUES "
        "('2026-11-16', NULL, 'holiday', 'State holiday', 'none'), "
        "('2026-11-16', 'pune', 'event', 'Cricket at MCA', 'cricket_match')"
    ))  # fmt: skip
    ctx = await load_context(session, [bus()])
    day = ctx.day("pune", dt("08:55"))
    assert (day.is_holiday, day.event_flag) == (True, "cricket_match")
    assert ctx.gaps[("PUN:ZZ1", "PUN:ZS1", dt("08:55"))].prev_bus_gap_min == 30.0  # Sunday table


class BrokenSession:
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise ConnectionError("database went away")


async def test_a_database_problem_leaves_facts_unknown() -> None:
    ctx = await load_context(BrokenSession(), [bus()])  # type: ignore[arg-type]
    assert ctx.gaps == {} and ctx.bus_types == {} and ctx.days == {}
