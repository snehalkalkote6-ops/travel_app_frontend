"""GET /v1/alerts?booking_id= and POST /v1/alerts/{id}/read (Backend Guide section 6; Agent 9; S13).

GET: the booking's unread alerts (delay, ...), oldest first, for the logged-in user only: another
user's booking answers 404 like a missing one. The app polls this every 30 s while the trip screen
is open; FCM push (off by default) covers the closed app.
POST .../read: the user has seen the alert; it leaves the GET list. Idempotent (an alert already
read answers the same). Another user's alert answers 404 like a missing one.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.agents.monitoring import alerts
from app.api.deps import CurrentUser, SessionDep
from app.schemas.response import Alert, AlertsResponse

router = APIRouter(prefix="/v1", tags=["alerts"])


@router.get("/alerts", response_model=AlertsResponse)
async def get_alerts(
    booking_id: Annotated[str, Query(min_length=1, max_length=32)],
    user: CurrentUser,
    session: SessionDep,
) -> AlertsResponse:
    found = await alerts.unread_alerts(session, booking_id, user.id)
    return AlertsResponse(booking_id=booking_id, alerts=found)


@router.post("/alerts/{alert_id}/read", response_model=Alert)
async def read_alert(
    alert_id: Annotated[int, Path(ge=1, le=2**31 - 1)],
    user: CurrentUser,
    session: SessionDep,
) -> Alert:
    return await alerts.mark_read(session, alert_id, user.id)
