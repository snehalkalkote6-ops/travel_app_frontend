"""Inbound shapes: the /v1/plan body (Orchestrator input), ParsedRequest (Conversation agent
output), and the booking and feedback bodies from Document 2 agents 8 and 9."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    Constraints,
    Coordinates,
    CrowdFeedbackLevel,
    IstDatetime,
    Language,
    Metres,
    NightMode,
    Place,
    PrefixedId,
    Probability,
    StrictModel,
    Weights,
)

InputType = Literal["text", "voice", "form"]


class UiOverrides(StrictModel):
    weights: Weights | None = Field(default=None, description="slider values; win over parsed text")
    night_mode: bool = False


class FormInput(StrictModel):
    """Open item O1: a ready request from the form screen; the LLM parse is skipped."""

    origin: Place
    destination: Place
    depart_after: IstDatetime | None = None
    constraints: Constraints = Field(default_factory=Constraints)


class PlanRequest(StrictModel):
    """POST /v1/plan body = Orchestrator (Agent 1) input."""

    request_id: str = Field(min_length=1, examples=["r_8f21"])
    user_id: str | None = Field(default=None, description="ignored; the user comes from the token")
    input_type: InputType
    text: str | None = None
    audio_url: str | None = None
    language_hint: Language | None = None
    user_location: Coordinates | None = None
    now: IstDatetime
    ui_overrides: UiOverrides = Field(default_factory=UiOverrides)
    form: FormInput | None = None

    @model_validator(mode="after")
    def _payload_matches_type(self) -> PlanRequest:
        if self.input_type == "text" and not (self.text and self.text.strip()):
            raise ValueError("input_type text requires text")
        if self.input_type == "voice" and not self.audio_url:
            raise ValueError("input_type voice requires audio_url")
        if self.input_type == "form" and self.form is None:
            raise ValueError("input_type form requires form")
        return self


class UserDefaults(StrictModel):
    """Saved preferences (user_preferences) handed to the Conversation agent and the form path."""

    weights: Weights | None = None
    max_walk_m: Metres | None = None
    night_mode: NightMode = Field(
        default="auto",
        description="saved switch: on, off, or auto (after sunset); ui_overrides.night_mode true "
        "still turns night mode on for one request",
    )


class ParsedRequest(StrictModel):
    """Conversation agent (Agent 2) output; the contract every later agent reads."""

    request_id: str = Field(min_length=1)
    language: Language
    origin: Place | None = None
    destination: Place | None = None
    depart_after: IstDatetime
    constraints: Constraints = Field(default_factory=Constraints)
    weights: Weights
    needs_clarification: bool = False
    clarification_question: str | None = None
    confidence: Probability

    @model_validator(mode="after")
    def _complete_or_clarifying(self) -> ParsedRequest:
        if self.needs_clarification:
            if not self.clarification_question:
                raise ValueError("needs_clarification requires one clarification_question")
        elif self.origin is None or self.destination is None:
            raise ValueError("origin and destination are required unless needs_clarification")
        return self


class BookingRequest(StrictModel):
    """POST /v1/book body = Booking agent (Agent 8) input; request_id added by open item O2."""

    user_id: str | None = Field(default=None, description="ignored; the user comes from the token")
    request_id: str = Field(min_length=1)
    journey_id: str = Field(min_length=1)
    passengers: int = Field(default=1, ge=1, le=6)
    payment_mode: Literal["demo"] = "demo"


class LiveEvent(StrictModel):
    """POST /internal/live-events body (Agent 9 input; internal, not an app contract)."""

    type: Literal["delay"]
    route_id: PrefixedId
    delay_min: int = Field(ge=0, le=600)


class CrowdFeedback(StrictModel):
    """One crowd tap. Stored without any user id (ML dataset D10)."""

    route_id: PrefixedId
    stop_id: PrefixedId
    time: IstDatetime
    crowd: CrowdFeedbackLevel
    could_board: bool


class TripRating(StrictModel):
    booking_id: str = Field(min_length=1)
    stars: int = Field(ge=1, le=5)


class FeedbackRequest(StrictModel):
    """POST /v1/feedback body: a crowd tap, a rating, or both."""

    feedback: CrowdFeedback | None = None
    rating: TripRating | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> FeedbackRequest:
        if self.feedback is None and self.rating is None:
            raise ValueError("send feedback, rating or both")
        return self
