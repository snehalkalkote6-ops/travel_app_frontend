"""Retention (Backend Guide sections 5 and 13; STATUS risk R8). Run by the worker (app/worker.py).

    purge_plan_results     plan_results past expires_at (24 h after the plan): booking can no
                           longer use them, and they hold the user's whole plan
    purge_plan_requests    plan_requests older than PLAN_REQUESTS_RETENTION_DAYS (90); their
                           plan_results go with them (ON DELETE CASCADE)
    trim_model_call_log    model_call_log older than MODEL_CALL_LOG_RETENTION_DAYS (30)
    purge_alerts           alerts of bookings whose ticket window has ended (valid_to passed):
                           a delay alert only matters during the trip (STATUS R16)
    voice files            voice_store.delete_expired (uploads and spoken replies, 24 h)

Each returns how many rows it deleted. Bookings, route_choices and crowd_feedback are not touched:
bookings are the user's trip history (removed by Delete my data), the other two carry no user id.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import Alert, Booking, ModelCallLog, PlanRequest, PlanResult


def _count(result: object) -> int:
    return int(result.rowcount) if isinstance(result, CursorResult) else 0


async def purge_plan_results(session: AsyncSession, now: datetime) -> int:
    result = await session.execute(delete(PlanResult).where(PlanResult.expires_at <= now))
    await session.commit()
    return _count(result)


async def purge_plan_requests(session: AsyncSession, now: datetime, days: int) -> int:
    cutoff = now - timedelta(days=days)
    result = await session.execute(delete(PlanRequest).where(PlanRequest.created_at < cutoff))
    await session.commit()
    return _count(result)


async def trim_model_call_log(session: AsyncSession, now: datetime, days: int) -> int:
    cutoff = now - timedelta(days=days)
    result = await session.execute(delete(ModelCallLog).where(ModelCallLog.created_at < cutoff))
    await session.commit()
    return _count(result)


async def purge_alerts(session: AsyncSession, now: datetime) -> int:
    ended = select(Booking.booking_id).where(Booking.valid_to < now)
    result = await session.execute(delete(Alert).where(Alert.booking_id.in_(ended)))
    await session.commit()
    return _count(result)
