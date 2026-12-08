"""Agent 8: Demo Booking Service.

Issues clearly labeled DEMO tickets (`is_demo=True`, `DEMO|TKT|...`) for valid
planned journeys. Does NOT process real payments or connect to real transit
operator ticketing systems.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from app.sample_data import IST
from app.schemas import (
    BookingRequest,
    BookingResponse,
    Journey,
    RecommendationItem,
    TicketInfo,
)


class JourneyNotFoundError(LookupError):
    """Raised when booking is requested for an unknown or unplanned journey_id."""


class InvalidBookingError(ValueError):
    """Raised when booking inputs fail validation rules."""


class BookingService:
    """In-memory demo ticket registry and booking issuer."""

    def __init__(self) -> None:
        self._bookable: dict[str, tuple[Journey, float]] = {}
        self._bookings: dict[str, BookingResponse] = {}

    def register_journey(self, journey: Journey, unit_cost_inr: float) -> None:
        self._bookable[journey.journey_id] = (journey, float(unit_cost_inr))

    def register_recommendations(self, recommendations: list[RecommendationItem]) -> None:
        for rec in recommendations:
            self.register_journey(rec.journey, rec.metrics.total_cost_inr)

    def get_booking(self, booking_id: str) -> BookingResponse | None:
        return self._bookings.get(booking_id)

    def book(self, payload: BookingRequest | dict) -> BookingResponse:
        req = payload if isinstance(payload, BookingRequest) else BookingRequest.model_validate(payload)
        if not req.user_id.strip():
            raise InvalidBookingError("user_id must not be blank")
        if not req.journey_id.strip():
            raise InvalidBookingError("journey_id must not be blank")

        entry = self._bookable.get(req.journey_id)
        if entry is None:
            raise JourneyNotFoundError(
                f"Journey '{req.journey_id}' is not registered. Run /v1/plan first to get valid journey IDs."
            )

        journey, unit_cost_inr = entry
        booking_id = f"b_{uuid4().hex[:6]}"

        if journey.legs:
            valid_from = journey.legs[0].depart - timedelta(minutes=10)
            valid_to = journey.legs[-1].arrive + timedelta(minutes=60)
        else:
            now = datetime.now(tz=IST)
            valid_from = now
            valid_to = now + timedelta(hours=2)

        total_cost = round(unit_cost_inr * req.passengers, 2)
        qr_payload = f"DEMO|TKT|{booking_id}|{req.journey_id}|PAX:{req.passengers}"

        response = BookingResponse(
            booking_id=booking_id,
            status="confirmed",
            is_demo=True,
            ticket=TicketInfo(
                qr_payload=qr_payload,
                valid_from=valid_from,
                valid_to=valid_to,
            ),
            total_cost_inr=total_cost,
        )
        self._bookings[booking_id] = response
        return response


default_booking_service = BookingService()


def run(
    payload: BookingRequest | dict,
    service: BookingService | None = None,
) -> BookingResponse:
    """Agent 8 entry point returning a demo BookingResponse."""
    svc = service or default_booking_service
    return svc.book(payload)
