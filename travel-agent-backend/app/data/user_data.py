"""Delete my data (Backend Guide sections 5 and 13; India's DPDP Act): DELETE /v1/me.

Removed, in one database transaction:
    bookings          the user's trips; their alerts and trip_ratings go with them (CASCADE)
    plan_requests     the user's plans; plan_results go with them (CASCADE)
    users             the account; user_preferences and device_tokens go with it (CASCADE)
Then, outside the database:
    voice files       uploads and spoken replies (voice_store.delete_owned)
    Redis             refresh tokens (refresh:{jti} -> user id), clarification drafts
                      (partial:{request_id}) and rate-limit counters (rate:{user_id}:*)
Kept, because nothing in them points to the user: crowd_feedback, route_choices and
model_call_log. Their request_id only pointed to the user through plan_requests, which is gone.

The access token in the app stops working at once: its user no longer exists (401).
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.conversation.partial import key as partial_key
from app.core.config import Settings
from app.data import voice_store
from app.data.models import (
    Alert,
    Booking,
    DeviceToken,
    PlanRequest,
    PlanResult,
    TripRating,
    User,
    UserPreferences,
)

log = logging.getLogger(__name__)


async def _count(session: AsyncSession, query: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(query.subquery())) or 0)


async def delete_user_data(
    session: AsyncSession, redis: Any, user_id: str, settings: Settings
) -> dict[str, int]:
    """Remove everything that belongs to the user; returns what was removed, per kind."""
    bookings = select(Booking.booking_id).where(Booking.user_id == user_id)
    plans = select(PlanRequest.request_id).where(PlanRequest.user_id == user_id)
    request_ids = list(await session.scalars(plans))
    counts = {
        "bookings": await _count(session, bookings),
        "alerts": await _count(session, select(Alert.id).where(Alert.booking_id.in_(bookings))),
        "trip_ratings": await _count(
            session, select(TripRating.id).where(TripRating.booking_id.in_(bookings))
        ),
        "plan_requests": len(request_ids),
        "plan_results": await _count(
            session, select(PlanResult.request_id).where(PlanResult.request_id.in_(plans))
        ),
        "preferences": await _count(
            session, select(UserPreferences.user_id).where(UserPreferences.user_id == user_id)
        ),
        "device_tokens": await _count(
            session, select(DeviceToken.user_id).where(DeviceToken.user_id == user_id)
        ),
    }
    await session.execute(delete(Booking).where(Booking.user_id == user_id))
    await session.execute(delete(PlanRequest).where(PlanRequest.user_id == user_id))
    await session.execute(delete(User).where(User.id == user_id))
    await session.commit()

    counts["voice_files"] = await voice_store.delete_owned(redis, user_id, settings)
    counts["sessions"] = await _forget_in_redis(redis, user_id, request_ids)
    log.info("delete my data: user %s removed %s", user_id, counts)
    return counts


async def _forget_in_redis(redis: Any, user_id: str, request_ids: list[str]) -> int:
    """Revoke refresh tokens, drop drafts and rate counters; returns how many tokens."""
    revoked = 0
    async for key in redis.scan_iter(match="refresh:*", count=500):
        if await redis.get(key) == user_id:
            await redis.delete(key)
            revoked += 1
    stale = [partial_key(r) for r in request_ids]
    stale += [k async for k in redis.scan_iter(match=f"rate:{user_id}:*", count=500)]
    if stale:
        await redis.delete(*stale)
    return revoked
