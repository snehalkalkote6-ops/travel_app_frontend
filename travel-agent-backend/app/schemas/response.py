"""Outbound shapes: FinalResponse (Orchestrator output = /v1/plan response), the Next-bus and
What-if blocks, booking and feedback responses, and the API error envelope."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    City,
    CrowdLevel,
    IstDatetime,
    Language,
    Minutes,
    ModelName,
    NonNegInt,
    PrefixedId,
    Probability,
    Rupees,
    StrictModel,
    UnitScore,
)
from app.schemas.journey import Journey
from app.schemas.scoring import Metrics

ResponseStatus = Literal["ok", "clarify", "error"]


class Recommendation(StrictModel):
    rank: int = Field(ge=1)
    score: UnitScore
    journey: Journey
    metrics: Metrics
    reasons: list[str] = Field(
        default_factory=list, description="codes, e.g. cheapest, low_walk, 88pct_on_time"
    )
    model_versions: dict[ModelName, str] | None = Field(
        default=None, description="which model answered each metric (S08 'How we estimated this')"
    )


class RemovedJourney(StrictModel):
    journey_id: str = Field(min_length=1)
    reason: str = Field(
        min_length=1, description="over_budget, too_late, over_walk_limit, low_on_time_prob"
    )


class NextBusOption(StrictModel):
    trip_id: PrefixedId
    arrives_in_min: Minutes
    crowd_level: CrowdLevel
    seat_chance: Probability
    route_short_name: str | None = Field(default=None, description="display only (O3)")


class NextBusAdvice(StrictModel):
    decision: Literal["wait", "take_now"]
    extra_wait_min: Minutes = 0.0
    reason_code: str = Field(
        min_length=1, description="e.g. next_bus_less_crowded, estimate_from_schedule"
    )
    buses: list[NextBusOption] = Field(default_factory=list)
    p_on_time_if_wait: Probability | None = None


class WhatIfOption(StrictModel):
    label: str = Field(min_length=1, description="Leave now, Leave +20 min, Peak, After peak")
    depart: IstDatetime
    time_min: Minutes
    cost_inr: Rupees
    crowd_level: CrowdLevel
    p_on_time: Probability


class ErrorBody(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class FinalResponse(StrictModel):
    """Orchestrator (Agent 1) output; what POST /v1/plan returns."""

    request_id: str = Field(min_length=1)
    language: Language
    status: ResponseStatus
    recommendations: list[Recommendation] = Field(default_factory=list)
    removed: list[RemovedJourney] = Field(default_factory=list)
    next_bus_advice: NextBusAdvice | None = None
    what_if: list[WhatIfOption] = Field(default_factory=list)
    latest_safe_departure: IstDatetime | None = None
    explanation_text: str | None = None
    audio_url: str | None = None
    warnings: list[str] = Field(default_factory=list)
    latency_ms: NonNegInt
    clarification_question: str | None = Field(
        default=None, description="set when status is clarify"
    )
    error: ErrorBody | None = Field(default=None, description="set when status is error")

    @model_validator(mode="after")
    def _status_shape(self) -> FinalResponse:
        if self.status == "clarify" and not self.clarification_question:
            raise ValueError("status clarify requires clarification_question")
        if self.status == "error" and self.error is None:
            raise ValueError("status error requires error {code, message}")
        ranks = [r.rank for r in self.recommendations]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError("recommendations must be ordered with ranks 1..n")
        return self


class ErrorResponse(StrictModel):
    """Error envelope for every endpoint: {error: {code, message}, request_id}."""

    error: ErrorBody
    request_id: str | None = None


class Ticket(StrictModel):
    qr_payload: str = Field(min_length=1, description="TKT|booking_id|journey_id")
    valid_from: IstDatetime
    valid_to: IstDatetime

    @model_validator(mode="after")
    def _window(self) -> Ticket:
        if self.valid_to <= self.valid_from:
            raise ValueError("valid_to must be after valid_from")
        return self


BookingStatus = Literal["confirmed", "cancelled", "expired", "completed"]


class BookingResponse(StrictModel):
    """Booking agent (Agent 8) output; also GET /v1/bookings/{id} with the optional journey."""

    booking_id: str = Field(min_length=1)
    status: BookingStatus
    is_demo: bool = True
    ticket: Ticket
    total_cost_inr: Rupees
    request_id: str | None = Field(default=None, description="open item O2")
    journey: Journey | None = Field(default=None, description="present on GET /v1/bookings/{id}")
    created_at: IstDatetime | None = None


class BookingSummary(StrictModel):
    """One row of GET /v1/bookings (S15 trip history)."""

    booking_id: str = Field(min_length=1)
    status: BookingStatus
    is_demo: bool = True
    request_id: str
    journey_id: str
    route_summary: str = Field(description="e.g. Walk 350 m > Bus 125 > Walk 120 m")
    depart: IstDatetime
    arrive: IstDatetime
    total_cost_inr: Rupees
    passengers: int = Field(ge=1)
    has_feedback: bool = Field(description="false shows the Rate this ride button")
    created_at: IstDatetime


class BookingsListResponse(StrictModel):
    bookings: list[BookingSummary] = Field(default_factory=list)


class PlaceSuggestion(StrictModel):
    """One row of GET /v1/places/suggest."""

    name: str = Field(min_length=1, description="display name in the requested language")
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    kind: str = Field(description="college, it_park, station, temple, market, area, stop ...")
    city: City
    name_en: str | None = None
    source: Literal["gazetteer", "stops", "geocoder"] = "gazetteer"


class PlacesSuggestResponse(StrictModel):
    query: str
    suggestions: list[PlaceSuggestion] = Field(default_factory=list)


class VoiceUploadResponse(StrictModel):
    """POST /v1/voice/upload: where the recording can be fetched until it expires."""

    audio_url: str = Field(description="signed URL; send it as audio_url in POST /v1/plan")
    expires_at: IstDatetime = Field(description="the URL stops working and the file is deleted")
    format: Literal["wav", "m4a"]
    duration_s: float = Field(ge=0.0, le=30.0)
    size_bytes: int = Field(ge=1)


class Alert(StrictModel):
    """Monitoring agent (Agent 9) output row: GET /v1/alerts, POST /v1/alerts/{id}/read."""

    id: int
    booking_id: str
    type: str = Field(description="delay, crowd, cancellation, reroute ...")
    message: str
    suggested_action: str | None = Field(default=None, description="rebook, wait_next, none ...")
    read: bool = False
    created_at: IstDatetime


class AlertsResponse(StrictModel):
    booking_id: str
    alerts: list[Alert] = Field(default_factory=list)


class LiveEventResult(StrictModel):
    """POST /internal/live-events answer: what the Monitoring agent did with the event."""

    alerts_created: int
    booking_ids: list[str] = Field(default_factory=list)
    pushed: int = Field(default=0, description="push messages queued (0 while FCM is off)")


class FeedbackResponse(StrictModel):
    feedback_saved: bool = True
    rating_saved: bool | None = None
