"""Agent 9, Monitoring and feedback (Backend Guide section 9; Document 2 Agent 9).

    result, push = await run(session, event, now=..., settings=..., pusher=...)
        POST /internal/live-events: alerts for the active bookings on the event's route
        (alerts.py), then push messages for the users who registered a device (FCM, off by
        default). `push` is sent by the route after answering (FastAPI background task), so a
        slow FCM never holds the operator's feed.
    feedback_store.py   step 1, crowd taps and ratings (POST /v1/feedback)
    GET /v1/alerts      alerts.unread_alerts

Step 4 (nightly export for the ML person) is not built yet.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.monitoring import alerts
from app.clients.push_client import Pusher
from app.core.config import Settings
from app.data.models import DeviceToken
from app.schemas.request import LiveEvent
from app.schemas.response import LiveEventResult

log = logging.getLogger(__name__)

PushMessage = tuple[str, str, str, dict[str, str]]  # token, title, body, data


async def run(
    session: AsyncSession,
    event: LiveEvent,
    *,
    now: datetime,
    settings: Settings,
    pusher: Pusher | None = None,
) -> tuple[LiveEventResult, list[PushMessage]]:
    created = await alerts.create_alerts(session, event, now=now, settings=settings)
    messages: list[PushMessage] = []
    users = {a.user_id for a in created if a.user_id is not None}
    if pusher is not None and users:
        found = await session.execute(
            select(DeviceToken.user_id, DeviceToken.token).where(DeviceToken.user_id.in_(users))
        )
        tokens = {user_id: token for user_id, token in found.all()}
        for a in created:
            token = tokens.get(a.user_id or "")
            if token:
                data = {"booking_id": a.row.booking_id, "alert_id": str(a.row.id),
                        "suggested_action": a.row.suggested_action or "none"}  # fmt: skip
                messages.append((token, a.title, a.row.message, data))
    log.info(
        "live event %s %s +%d min: %d alert(s), %d push",
        event.type, event.route_id, event.delay_min, len(created), len(messages),
    )  # fmt: skip
    result = LiveEventResult(
        alerts_created=len(created),
        booking_ids=[a.row.booking_id for a in created],
        pushed=len(messages),
    )
    return result, messages
