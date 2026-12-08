"""Agent 9, feedback part: write crowd taps and trip ratings to the database.

Crowd rows are stored WITHOUT any user id (Backend Guide section 9, Agent 9 rule 1): they are the
ML person's main crowd training data (D10) and leave the system through export_feedback.py.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.data.models import Booking, CrowdFeedback, TripRating
from app.schemas.common import city_from_id
from app.schemas.request import CrowdFeedback as CrowdFeedbackIn
from app.schemas.request import TripRating as TripRatingIn


def city_for_feedback(feedback: CrowdFeedbackIn) -> str:
    """City from the route_id prefix; the stop_id must belong to the same city."""
    city = city_from_id(feedback.route_id)
    if city_from_id(feedback.stop_id) != city:
        raise AppError(
            f"route_id {feedback.route_id} and stop_id {feedback.stop_id} are in different cities",
            code="validation_error",
            status_code=422,
        )
    return city.value


async def save_crowd_feedback(session: AsyncSession, feedback: CrowdFeedbackIn) -> CrowdFeedback:
    row = CrowdFeedback(
        city=city_for_feedback(feedback),
        route_id=feedback.route_id,
        stop_id=feedback.stop_id,
        time=feedback.time,
        crowd=feedback.crowd,
        could_board=feedback.could_board,
    )
    session.add(row)
    await session.flush()
    return row


async def save_rating(session: AsyncSession, rating: TripRatingIn) -> TripRating:
    exists = await session.scalar(
        select(Booking.booking_id).where(Booking.booking_id == rating.booking_id)
    )
    if exists is None:
        raise NotFoundError(f"unknown booking_id {rating.booking_id}")
    row = TripRating(booking_id=rating.booking_id, stars=rating.stars)
    session.add(row)
    await session.flush()
    return row
