"""Agent 8, Booking (demo) (Backend Guide sections 6 and 9; Document 2 Agent 8).

    booking = await run(session, body, user_id=..., now=..., settings=...)   POST /v1/book
    history = await list_bookings(session, user_id, now=..., lang=...)       GET /v1/bookings
    ticket  = await get_booking(session, booking_id, user_id, now=...)       GET /v1/bookings/{id}

run():
1. Load the plan by request_id (open item O2). It must be this user's plan: another user's
   request_id answers 404, exactly like one that never existed. plan_results expired (24 h) or
   gone -> 404 plan_expired ("plan the trip again").
2. The journey must be one of that plan's recommendations: its rank and one person's cost come
   from there, the journey itself from plan_results.journeys.
3. Same user, request_id and journey_id booked before -> that booking again (a retried tap must
   not make two tickets or two route_choices rows).
4. The journey has already ended (valid_to in the past) -> 410 journey_departed.
5. DEMO_MODE off -> 503 booking_unavailable: no real operator is connected, so nothing but a demo
   ticket can be issued, and is_demo=false would be a lie.
6. Ticket (ticket.py), then ONE transaction: bookings (with a copy of the journey, which outlives
   the 24 h plan) and route_choices (request_id, chosen_journey_id, rank_position, weights, NO user
   id: ranker dataset D16).

No payment code: total_cost_inr is shown, never charged.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.booking import ticket
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.data.models import Booking, RouteChoice, TripRating
from app.data.models import PlanRequest as PlanRequestRow
from app.data.models import PlanResult as PlanResultRow
from app.schemas.common import Language
from app.schemas.journey import Journey
from app.schemas.request import BookingRequest
from app.schemas.response import (
    BookingResponse,
    BookingsListResponse,
    BookingSummary,
    FinalResponse,
    Ticket,
)

log = logging.getLogger(__name__)

HISTORY_LIMIT = 50


async def _load_plan(
    session: AsyncSession, request_id: str, user_id: str, now: datetime
) -> tuple[PlanRequestRow, PlanResultRow]:
    plan = await session.get(PlanRequestRow, request_id)
    if plan is None or plan.user_id != user_id:
        raise NotFoundError("No plan with this request_id. Plan the trip first.")
    result = await session.get(PlanResultRow, request_id)
    if result is None or result.expires_at <= now:
        raise NotFoundError(
            "This plan has expired. Please plan the trip again.", code="plan_expired"
        )
    return plan, result


async def _existing(
    session: AsyncSession, user_id: str, request_id: str, journey_id: str
) -> Booking | None:
    query = select(Booking).where(
        Booking.user_id == user_id,
        Booking.request_id == request_id,
        Booking.journey_id == journey_id,
        Booking.status == "confirmed",
    )
    found: Booking | None = (await session.scalars(query)).first()
    return found


def _response(row: Booking, now: datetime, *, with_journey: bool = False) -> BookingResponse:
    journey = (
        Journey.model_validate(row.journey) if with_journey and row.journey is not None else None
    )
    return BookingResponse(
        booking_id=row.booking_id,
        status=ticket.status_at(row.status, row.valid_to, now),
        is_demo=row.is_demo,
        ticket=Ticket(qr_payload=row.qr_payload, valid_from=row.valid_from, valid_to=row.valid_to),
        total_cost_inr=float(row.total_cost_inr),
        request_id=row.request_id,
        journey=journey,
        created_at=row.created_at,
    )


async def run(
    session: AsyncSession,
    body: BookingRequest,
    *,
    user_id: str,
    now: datetime,
    settings: Settings,
) -> BookingResponse:
    """Book one journey of the user's plan (demo). Raises AppError with the HTTP status."""
    plan, result = await _load_plan(session, body.request_id, user_id, now)
    response = FinalResponse.model_validate(result.response)
    chosen = next(
        (r for r in response.recommendations if r.journey.journey_id == body.journey_id), None
    )
    if chosen is None:
        raise NotFoundError("This journey is not one of the plan's recommendations.")
    stored_journey: dict[str, Any] | None = (result.journeys or {}).get(body.journey_id)
    journey = Journey.model_validate(stored_journey) if stored_journey else chosen.journey

    again = await _existing(session, user_id, body.request_id, body.journey_id)
    if again is not None:
        log.info("booking %s returned again (retry)", again.booking_id)
        return _response(again, now)

    booking_id = ticket.new_booking_id()
    demo_ticket = ticket.make_ticket(booking_id, journey)
    if demo_ticket.valid_to <= now:
        raise AppError(
            "This journey has already ended. Please plan the trip again.",
            code="journey_departed",
            status_code=410,
        )
    if not settings.demo_mode:
        raise AppError(
            "Real ticketing is not connected yet; only demo tickets exist (DEMO_MODE).",
            code="booking_unavailable",
            status_code=503,
        )
    cost = ticket.booking_cost(journey, chosen.metrics.total_cost_inr, body.passengers)
    weights = (plan.parsed_request or {}).get("weights")

    row = Booking(
        booking_id=booking_id,
        user_id=user_id,
        request_id=body.request_id,
        journey_id=journey.journey_id,
        passengers=body.passengers,
        status="confirmed",
        is_demo=True,
        total_cost_inr=Decimal(str(cost.total_inr)),
        qr_payload=demo_ticket.qr_payload,
        valid_from=demo_ticket.valid_from,
        valid_to=demo_ticket.valid_to,
        journey=journey.model_dump(mode="json", by_alias=True),
        created_at=now,
    )
    session.add(row)
    session.add(
        RouteChoice(  # no user id (section 13; dataset D16)
            request_id=body.request_id,
            chosen_journey_id=journey.journey_id,
            rank_position=chosen.rank,
            weights=weights,
            created_at=now,
        )
    )
    await session.commit()
    log.info(
        "booking %s: journey %s rank %d passengers %d cost %.2f (demo)",
        booking_id, journey.journey_id, chosen.rank, body.passengers, cost.total_inr,
    )  # fmt: skip
    return _response(row, now)


async def list_bookings(
    session: AsyncSession, user_id: str, *, now: datetime, lang: Language | str = "en"
) -> BookingsListResponse:
    """The user's bookings, newest first (at most HISTORY_LIMIT)."""
    rows = list(
        await session.scalars(
            select(Booking)
            .where(Booking.user_id == user_id)
            .order_by(Booking.created_at.desc())
            .limit(HISTORY_LIMIT)
        )
    )
    rated = set(
        await session.scalars(
            select(TripRating.booking_id).where(
                TripRating.booking_id.in_([r.booking_id for r in rows])
            )
        )
    )
    summaries = []
    for row in rows:
        journey = Journey.model_validate(row.journey) if row.journey is not None else None
        summaries.append(
            BookingSummary(
                booking_id=row.booking_id,
                status=ticket.status_at(row.status, row.valid_to, now),
                is_demo=row.is_demo,
                request_id=row.request_id,
                journey_id=row.journey_id,
                route_summary=ticket.route_summary(journey, lang) if journey else "",
                depart=ticket.departure(journey) if journey else row.valid_from,
                arrive=ticket.arrival(journey) if journey else row.valid_to,
                total_cost_inr=float(row.total_cost_inr),
                passengers=row.passengers,
                has_feedback=row.booking_id in rated,
                created_at=row.created_at,
            )
        )
    return BookingsListResponse(bookings=summaries)


async def get_booking(
    session: AsyncSession, booking_id: str, user_id: str, *, now: datetime
) -> BookingResponse:
    """One booking with its journey; another user's booking is 404 like a missing one."""
    row = await session.get(Booking, booking_id)
    if row is None or row.user_id != user_id:
        raise NotFoundError("No booking with this id.")
    return _response(row, now, with_journey=True)
