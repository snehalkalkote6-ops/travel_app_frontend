"""Delay alerts (Agent 9 step 2): a live event -> alerts for the active bookings on that route.

Active booking: status confirmed, now inside its ticket window (valid_from..valid_to), and the
booked journey (bookings.journey) has a leg on the event's route that has not arrived yet. The
route match is a JSONB containment query: journey @> {"legs": [{"route_id": "PUN:125"}]}.

Per booking, in the booking user's language (users.language):
    delay < ALERT_MIN_DELAY_MIN (3)      no alert
    delay < REBOOK_DELAY_MIN (10)        "Bus 125 is running 6 min late."       action none
    delay >= REBOOK_DELAY_MIN            "... You may want another route."      action rebook
An unread alert with the same message for the same booking is not repeated (a feed that pushes
the same delay every minute makes one alert). Bookings from before migration 0004 have no journey
copy and are skipped.

The app marks an alert read with POST /v1/alerts/{id}/read (mark_read; own alerts only, another
user's alert is 404 like a missing one), so GET /v1/alerts shrinks. Once the booking's ticket
window has ended (valid_to), its alerts are of no use: the worker deletes them hourly
(app/data/retention.py purge_alerts).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.data.models import Alert, Booking, User
from app.schemas.common import TRANSIT_MODES
from app.schemas.journey import Journey, Leg
from app.schemas.request import LiveEvent
from app.schemas.response import Alert as AlertOut
from app.utils.i18n import mode_name, t


@dataclass(frozen=True)
class NewAlert:
    row: Alert
    user_id: str | None
    title: str  # for the push notification


def route_label(leg: Leg, lang: str) -> str:
    """'Bus 125', 'Metro L1' in the user's language."""
    name = mode_name(lang, str(leg.mode))
    name = name[:1].upper() + name[1:]
    route = leg.route_short_name or (leg.route_id or "").split(":")[-1]
    return f"{name} {route}".strip()


def message_for(leg: Leg, delay_min: int, lang: str, settings: Settings) -> tuple[str, str]:
    """(message, suggested_action) for one delayed leg."""
    rebook = delay_min >= settings.rebook_delay_min
    key = "alert.delay_rebook" if rebook else "alert.delay"
    text = t(lang, key, route=route_label(leg, lang), minutes=delay_min)
    return text, "rebook" if rebook else "none"


def delayed_leg(journey: Journey, route_id: str, now: datetime) -> Leg | None:
    """The journey's next transit leg on that route that has not arrived yet."""
    return next(
        (
            leg
            for leg in journey.legs
            if str(leg.mode) in TRANSIT_MODES and leg.route_id == route_id and leg.arrive > now
        ),
        None,
    )


async def create_alerts(
    session: AsyncSession, event: LiveEvent, *, now: datetime, settings: Settings
) -> list[NewAlert]:
    """Write the alerts for one delay event (committed); returns what was created."""
    if event.delay_min < settings.alert_min_delay_min:
        return []
    bind = session.get_bind()
    is_sqlite = bind is not None and bind.dialect.name == "sqlite"
    stmt = (
        select(Booking, User.language)
        .outerjoin(User, User.id == Booking.user_id)
        .where(
            Booking.status == "confirmed",
            Booking.valid_from <= now,
            Booking.valid_to >= now,
        )
    )
    if not is_sqlite:
        stmt = stmt.where(Booking.journey.contains({"legs": [{"route_id": event.route_id}]}))
    raw_rows = (await session.execute(stmt)).all()
    rows: list[tuple[Booking, str | None]] = [(b, lang) for b, lang in raw_rows]
    if is_sqlite:
        rows = [
            (b, lang)
            for b, lang in rows
            if b.journey
            and any(leg.get("route_id") == event.route_id for leg in b.journey.get("legs", []))
        ]
    created: list[NewAlert] = []
    for booking, language in rows:
        if booking.journey is None:
            continue
        leg = delayed_leg(Journey.model_validate(booking.journey), event.route_id, now)
        if leg is None:  # already off that bus
            continue
        lang = language or "en"
        message, action = message_for(leg, event.delay_min, lang, settings)
        repeated = await session.scalar(
            select(Alert.id).where(
                Alert.booking_id == booking.booking_id,
                Alert.read.is_(False),
                Alert.message == message,
            )
        )
        if repeated is not None:
            continue
        alert = Alert(
            booking_id=booking.booking_id,
            type=event.type,
            message=message,
            suggested_action=action,
            read=False,
            created_at=now,
        )
        session.add(alert)
        created.append(NewAlert(alert, booking.user_id, t(lang, "alert.title")))
    await session.commit()
    return created


def to_out(a: Alert) -> AlertOut:
    return AlertOut(
        id=a.id,
        booking_id=a.booking_id,
        type=a.type,
        message=a.message,
        suggested_action=a.suggested_action,
        read=a.read,
        created_at=a.created_at,
    )


async def mark_read(session: AsyncSession, alert_id: int, user_id: str) -> AlertOut:
    """POST /v1/alerts/{id}/read: the alert, now read (again: no change). Not the user's: 404."""
    alert = await session.scalar(
        select(Alert)
        .join(Booking, Booking.booking_id == Alert.booking_id)
        .where(Alert.id == alert_id, Booking.user_id == user_id)
    )
    if alert is None:
        raise NotFoundError("No alert with this id.")
    if not alert.read:
        alert.read = True
        await session.commit()
    return to_out(alert)


async def unread_alerts(session: AsyncSession, booking_id: str, user_id: str) -> list[AlertOut]:
    """GET /v1/alerts: the booking's unread alerts, oldest first. Another user's booking is 404."""
    booking = await session.get(Booking, booking_id)
    if booking is None or booking.user_id != user_id:
        raise NotFoundError("No booking with this id.")
    rows = await session.scalars(
        select(Alert)
        .where(Alert.booking_id == booking_id, Alert.read.is_(False))
        .order_by(Alert.created_at, Alert.id)
    )
    return [to_out(a) for a in rows]
