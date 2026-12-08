"""Pydantic models = the shared data objects. JSON schemas are exported to contracts/agents/."""

from app.schemas.common import (
    IST,
    Accessibility,
    City,
    Constraints,
    Coordinates,
    CrowdLevel,
    Language,
    Mode,
    Place,
    StrictModel,
    Weights,
    city_from_id,
)
from app.schemas.journey import Journey, Leg, LegEndpoint, MileLeg
from app.schemas.request import (
    BookingRequest,
    FeedbackRequest,
    FormInput,
    ParsedRequest,
    PlanRequest,
    UiOverrides,
    UserDefaults,
)
from app.schemas.response import (
    Alert,
    AlertsResponse,
    BookingResponse,
    BookingsListResponse,
    BookingSummary,
    ErrorResponse,
    FeedbackResponse,
    FinalResponse,
    NextBusAdvice,
    NextBusOption,
    PlacesSuggestResponse,
    PlaceSuggestion,
    Recommendation,
    RemovedJourney,
    Ticket,
    VoiceUploadResponse,
    WhatIfOption,
)
from app.schemas.scoring import Metrics, ScoredJourney
from app.schemas.user import ConfigOut, DeleteMeOut, DeviceTokenIn, PreferencesIn, PreferencesOut

# The four agent contracts exported to contracts/agents/ (Backend Guide section 7).
CONTRACT_MODELS: dict[str, type[StrictModel]] = {
    "parsed_request": ParsedRequest,
    "journey": Journey,
    "scored_journey": ScoredJourney,
    "final_response": FinalResponse,
}

# Support-endpoint shapes for the frontend (open item O7), exported next to the agent contracts.
API_MODELS: dict[str, type[StrictModel]] = {
    "plan_request": PlanRequest,
    "booking_request": BookingRequest,
    "booking_response": BookingResponse,
    "bookings_list": BookingsListResponse,
    "feedback_request": FeedbackRequest,
    "feedback_response": FeedbackResponse,
    "config": ConfigOut,
    "preferences": PreferencesOut,
    "preferences_update": PreferencesIn,
    "places_suggest": PlacesSuggestResponse,
    "voice_upload": VoiceUploadResponse,
    "alerts": AlertsResponse,
    "alert_read": Alert,  # POST /v1/alerts/{id}/read (1.5.0, R16)
    "device_token_request": DeviceTokenIn,  # PUT /v1/me/device-token, answers 204 (1.5.0, C9)
    "delete_me_response": DeleteMeOut,  # DELETE /v1/me (1.5.0, C9)
    "error_response": ErrorResponse,
}

__all__ = [
    "API_MODELS",
    "IST",
    "Accessibility",
    "Alert",
    "AlertsResponse",
    "BookingRequest",
    "BookingResponse",
    "BookingSummary",
    "BookingsListResponse",
    "CONTRACT_MODELS",
    "ConfigOut",
    "City",
    "Constraints",
    "Coordinates",
    "CrowdLevel",
    "DeleteMeOut",
    "DeviceTokenIn",
    "ErrorResponse",
    "FeedbackRequest",
    "FeedbackResponse",
    "FinalResponse",
    "FormInput",
    "Journey",
    "Language",
    "Leg",
    "LegEndpoint",
    "Metrics",
    "MileLeg",
    "Mode",
    "NextBusAdvice",
    "NextBusOption",
    "ParsedRequest",
    "Place",
    "PlaceSuggestion",
    "PlacesSuggestResponse",
    "PlanRequest",
    "PreferencesIn",
    "PreferencesOut",
    "Recommendation",
    "RemovedJourney",
    "ScoredJourney",
    "Ticket",
    "VoiceUploadResponse",
    "UiOverrides",
    "UserDefaults",
    "Weights",
    "WhatIfOption",
    "city_from_id",
]
