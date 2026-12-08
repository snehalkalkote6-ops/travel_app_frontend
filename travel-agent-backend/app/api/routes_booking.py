"""Booking (demo) endpoints (Backend Guide section 6; Agent 8 in app/agents/booking/).

POST /v1/book              {request_id, journey_id, passengers, payment_mode: demo} -> the ticket.
                           404 not_found (no such plan or journey, or another user's plan),
                           404 plan_expired (plan_results older than 24 h), 410 journey_departed,
                           503 booking_unavailable (DEMO_MODE off: no real operator exists yet).
GET /v1/bookings           the user's trip history, newest first (S15).
GET /v1/bookings/{id}      one ticket with its journey; another user's booking is 404.

Everything needs the Bearer token; the user always comes from it (a user_id in the body is
ignored). No payment code anywhere.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.agents import booking
from app.api.deps import ClockDep, CurrentUser, SessionDep, SettingsDep
from app.schemas.request import BookingRequest
from app.schemas.response import BookingResponse, BookingsListResponse

router = APIRouter(prefix="/v1", tags=["booking"])


@router.post("/book", response_model=BookingResponse, response_model_exclude_none=True)
async def post_book(
    body: BookingRequest,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> BookingResponse:
    return await booking.run(session, body, user_id=user.id, now=clock(), settings=settings)


@router.get("/bookings", response_model=BookingsListResponse)
async def get_bookings(
    user: CurrentUser, session: SessionDep, clock: ClockDep
) -> BookingsListResponse:
    return await booking.list_bookings(session, user.id, now=clock(), lang=user.language)


@router.get(
    "/bookings/{booking_id}", response_model=BookingResponse, response_model_exclude_none=True
)
async def get_booking(
    booking_id: str, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> BookingResponse:
    return await booking.get_booking(session, booking_id, user.id, now=clock())
