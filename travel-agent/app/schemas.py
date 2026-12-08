"""Pydantic v2 data contracts for all agents and ML models.

Follows Document 2 shared conventions:
- ISO 8601 timestamps with timezone (e.g., 2026-11-10T08:45:00+05:30)
- Distance in distance_m / distance_km, duration with _min, money with _inr
- Coordinates as {"lat": ..., "lon": ...}
- City GTFS prefixes: PUN:, MUM:, NSK:
- Language codes: en, hi, mr
- model_version included on every ML model output
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# Shared Primitive Types & Conventions
# ---------------------------------------------------------------------------

LanguageCode = Literal["en", "hi", "mr"]
CityName = Literal["pune", "mumbai", "nashik"]
TravelMode = Literal["walk", "bus", "metro", "train", "auto", "cab"]
CrowdLevel = Literal["Low", "Medium", "High"]
FootpathQuality = Literal["good", "moderate", "poor"]
CITY_PREFIXES: dict[CityName, str] = {
    "pune": "PUN:",
    "mumbai": "MUM:",
    "nashik": "NSK:",
}


class Coords(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)


class LocationPoint(BaseModel):
    name: str | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    stop_id: str | None = None

    @model_validator(mode="after")
    def ensure_identifier_or_coords(self) -> LocationPoint:
        has_coords = self.lat is not None and self.lon is not None
        if not (has_coords or self.stop_id or self.name):
            raise ValueError("LocationPoint must include lat/lon, stop_id, or name")
        return self


class Constraints(BaseModel):
    max_cost_inr: float | None = Field(default=None, ge=0)
    arrive_by: datetime | None = None
    max_walk_m: int | None = Field(default=800, ge=0)
    min_p_on_time: float | None = Field(default=0.7, ge=0.0, le=1.0)
    modes_allowed: list[TravelMode] = Field(
        default_factory=lambda: ["bus", "metro", "train", "auto", "cab"]
    )


class Weights(BaseModel):
    time: float = Field(default=0.25, ge=0.0)
    cost: float = Field(default=0.25, ge=0.0)
    safety: float = Field(default=0.10, ge=0.0)
    crowd: float = Field(default=0.15, ge=0.0)
    walk: float = Field(default=0.15, ge=0.0)
    on_time: float = Field(default=0.10, ge=0.0)

    @model_validator(mode="after")
    def normalize_or_validate_sum(self) -> Weights:
        total = (
            self.time
            + self.cost
            + self.safety
            + self.crowd
            + self.walk
            + self.on_time
        )
        if total <= 0:
            raise ValueError("Weights must have a positive sum")
        if abs(total - 1.0) > 1e-4:
            # Automatically re-normalize minor float drift or unnormalized caller weights
            self.time = round(self.time / total, 6)
            self.cost = round(self.cost / total, 6)
            self.safety = round(self.safety / total, 6)
            self.crowd = round(self.crowd / total, 6)
            self.walk = round(self.walk / total, 6)
            # Adjust last weight so sum is exact 1.0
            used = self.time + self.cost + self.safety + self.crowd + self.walk
            self.on_time = round(max(0.0, 1.0 - used), 6)
        return self


class AccessibilityInfo(BaseModel):
    step_free: bool | None = True
    footpath_quality: FootpathQuality | Literal["unknown"] = "good"
    accessibility_status: Literal["accessible", "inaccessible", "unknown"] = "accessible"
    wheelchair_accessible: bool | None = None
    has_footpath: bool | None = None
    has_stairs: bool | None = None
    is_simulated: bool = True


# ---------------------------------------------------------------------------
# Shared Data Objects (Document 2 Section 4)
# ---------------------------------------------------------------------------


class ParsedRequest(BaseModel):
    request_id: str
    language: LanguageCode = "en"
    origin: LocationPoint | None = None
    destination: LocationPoint | None = None
    depart_after: datetime
    constraints: Constraints = Field(default_factory=Constraints)
    weights: Weights = Field(default_factory=Weights)
    needs_clarification: bool = False
    clarification_question: str | None = None
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class Leg(BaseModel):
    leg_id: str
    mode: TravelMode
    route_id: str | None = None
    trip_id: str | None = None
    from_loc: LocationPoint = Field(..., alias="from")
    to_loc: LocationPoint = Field(..., alias="to")
    depart: datetime
    arrive: datetime
    distance_m: int = Field(..., ge=0)
    stop_sequence: int | None = Field(default=None, ge=0)
    stops_total: int | None = Field(default=None, ge=1)
    prev_bus_gap_min: float | None = Field(default=None, ge=0)

    model_config = {"populate_by_name": True}


class FirstLastMile(BaseModel):
    mode: Literal["walk", "auto"]
    distance_m: int = Field(..., ge=0)
    duration_min: float = Field(..., ge=0)
    cost_inr: float = Field(default=0.0, ge=0)
    wait_p50_min: float = Field(default=0.0, ge=0)
    availability_prob: float | None = Field(default=None, ge=0.0, le=1.0)
    accessibility: AccessibilityInfo | None = None
    is_estimate: bool = False


class Journey(BaseModel):
    journey_id: str
    city: CityName
    legs: list[Leg] = Field(default_factory=list)
    transfers: int = Field(default=0, ge=0)
    scheduled_total_min: float = Field(..., ge=0)
    first_mile: FirstLastMile | None = None
    last_mile: FirstLastMile | None = None
    variants: list[str] = Field(default_factory=list)
    model_versions: dict[str, str] = Field(default_factory=dict)
    is_simulated: bool = True


class JourneyMetrics(BaseModel):
    time_min_p50: float = Field(..., ge=0)
    time_min_p90: float = Field(..., ge=0)
    p_on_time: float = Field(..., ge=0.0, le=1.0)
    total_cost_inr: float = Field(..., ge=0)
    cost_is_estimate: bool = False
    crowd_level: CrowdLevel
    crowd_score: float = Field(..., ge=0.0, le=1.0)
    seat_chance: float = Field(..., ge=0.0, le=1.0)
    safety_score: float = Field(..., ge=0.0, le=1.0)
    walk_m: int = Field(..., ge=0)
    accessibility: AccessibilityInfo = Field(default_factory=AccessibilityInfo)


class ScoredJourney(BaseModel):
    journey_id: str
    metrics: JourneyMetrics
    model_versions: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Agent 1-9 Input / Output Contracts (Document 2 Section 5)
# ---------------------------------------------------------------------------


class UIOverrides(BaseModel):
    weights: Weights | None = None
    night_mode: bool = False


class UserDefaults(BaseModel):
    weights: Weights | None = None
    max_walk_m: int = Field(default=800, ge=0)


class PlanRequest(BaseModel):
    request_id: str
    user_id: str = "u_anon"
    input_type: Literal["text", "voice"] = "text"
    text: str | None = None
    audio_url: str | None = None
    language_hint: LanguageCode | None = "en"
    user_location: Coords | None = None
    now: datetime
    ui_overrides: UIOverrides | None = None
    user_defaults: UserDefaults | None = None


class ConversationInput(BaseModel):
    request_id: str
    input_type: Literal["text", "voice"] = "text"
    text: str | None = None
    audio_url: str | None = None
    language_hint: LanguageCode | None = "en"
    user_location: Coords | None = None
    now: datetime
    user_defaults: UserDefaults = Field(default_factory=UserDefaults)


class LLMExtractedQuery(BaseModel):
    """Structured JSON schema expected from an optional LLM parser."""

    language: LanguageCode | None = None
    origin_text: str | None = None
    destination_text: str | None = None
    depart_time_text: str | None = None
    arrive_by_text: str | None = None
    max_cost_inr: float | None = Field(default=None, ge=0)
    max_walk_m: int | None = Field(default=None, ge=0)
    modes_allowed: list[TravelMode] | None = None
    preferences: dict[str, float] = Field(default_factory=dict)
    walking_ambiguous: bool = False
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class RoutePlannerInput(BaseModel):
    origin: Coords | None = None
    destination: Coords | None = None
    depart_after: datetime
    arrive_by: datetime | None = None
    max_walk_m: int | None = Field(default=None, ge=0)
    max_cost_inr: float | None = Field(default=None, ge=0)
    modes_allowed: list[TravelMode] = Field(
        default_factory=lambda: ["bus", "metro", "train", "auto", "cab"]
    )
    max_results: int = Field(default=30, ge=1, le=50)
    city: CityName | None = None


class RoutePlannerOutput(BaseModel):
    candidates: list[Journey]
    status: Literal["ok", "unavailable"] = "ok"
    engine: str = "simulated_gtfs_raptor"
    engine_version: str = "sim-0.1.0"
    is_simulated: bool = True
    warnings: list[str] = Field(default_factory=list)


class LastMileInput(BaseModel):
    candidates: list[Journey]
    time: datetime
    max_walk_m: int = Field(default=800, ge=0)
    preferences: Weights = Field(default_factory=Weights)
    modes_allowed: list[TravelMode] | None = None
    origin: Coords | None = None
    destination: Coords | None = None


class ScoringInput(BaseModel):
    journeys: list[Journey]
    constraints: Constraints
    now: datetime
    night_mode: bool = False


class BusOptionAdvice(BaseModel):
    trip_id: str
    arrives_in_min: float = Field(..., ge=0)
    crowd_level: CrowdLevel
    seat_chance: float = Field(..., ge=0.0, le=1.0)
    journey_id: str | None = None
    route_id: str | None = None
    stop_id: str | None = None
    scheduled_depart: datetime | None = None
    expected_arrival: datetime | None = None
    expected_travel_min: float | None = Field(default=None, ge=0)
    is_live: bool = False
    is_simulated: bool = True


class NextBusAdvice(BaseModel):
    decision: Literal["take_now", "wait"]
    extra_wait_min: float = Field(default=0.0, ge=0)
    reason_code: str
    buses: list[BusOptionAdvice] = Field(default_factory=list)
    p_on_time_if_wait: float = Field(..., ge=0.0, le=1.0)
    route_id: str | None = None
    stop_id: str | None = None
    explanation: str = ""
    is_live: bool = False
    is_simulated: bool = True


class WhatIfOption(BaseModel):
    label: str
    depart: datetime
    time_min: float = Field(..., ge=0)
    cost_inr: float = Field(..., ge=0)
    crowd_level: CrowdLevel
    p_on_time: float = Field(..., ge=0.0, le=1.0)
    journey_id: str | None = None
    route_id: str | None = None
    wait_min: float = Field(default=0.0, ge=0)
    expected_arrival: datetime | None = None
    expected_delay_min: float = Field(default=0.0, ge=0)
    meets_deadline: bool | None = None
    available: bool = True
    is_simulated: bool = True


class NextBusWhatIfInput(BaseModel):
    top_journeys: list[ScoredJourney]
    journeys: list[Journey]
    now: datetime
    constraints: Constraints
    weights: Weights
    max_extra_wait_min: int = Field(default=10, ge=0)
    offsets: list[Any] = Field(
        default_factory=lambda: [0, 20, "peak", "after_peak"]
    )


class NextBusWhatIfOutput(BaseModel):
    next_bus_advice: NextBusAdvice | None = None
    what_if: list[WhatIfOption] = Field(default_factory=list)
    latest_safe_departure: datetime | None = None
    status: Literal["ok", "unavailable"] = "ok"
    unavailable_reason: str | None = None
    model_versions: dict[str, str] = Field(default_factory=dict)
    is_simulated: bool = True


class RankedJourneySummary(BaseModel):
    rank: int = Field(..., ge=1)
    journey_id: str
    score: float = Field(..., ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list)
    contributions: dict[str, float] = Field(default_factory=dict)


class RemovedJourney(BaseModel):
    journey_id: str
    reason: str


class LLMExplanationOutput(BaseModel):
    """Structured JSON schema expected from an optional LLM explanation adapter."""

    explanation_text: str = Field(..., min_length=1, max_length=1000)


class DecisionInput(BaseModel):
    scored_journeys: list[ScoredJourney]
    journeys: list[Journey]
    constraints: Constraints
    weights: Weights
    what_if: list[WhatIfOption] = Field(default_factory=list)
    next_bus_advice: NextBusAdvice | None = None
    language: LanguageCode = "en"
    user_id: str = "u_anon"
    allow_closest_fallback: bool = True


class DecisionOutput(BaseModel):
    ranked: list[RankedJourneySummary] = Field(default_factory=list)
    removed: list[RemovedJourney] = Field(default_factory=list)
    explanation_text: str
    facts_numbers: list[str] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    language: LanguageCode = "en"
    status: Literal["ok", "no_feasible_routes", "unavailable"] = "ok"
    model_versions: dict[str, str] = Field(default_factory=dict)


class RecommendationItem(BaseModel):
    rank: int = Field(..., ge=1)
    score: float = Field(..., ge=0.0, le=1.0)
    journey: Journey
    metrics: JourneyMetrics
    reasons: list[str] = Field(default_factory=list)


class FinalResponse(BaseModel):
    request_id: str
    language: LanguageCode = "en"
    status: Literal["ok", "clarify", "error"] = "ok"
    decision_status: Literal["ok", "no_feasible_routes", "unavailable"] = "ok"
    clarification_question: str | None = None
    recommendations: list[RecommendationItem] = Field(default_factory=list)
    removed: list[RemovedJourney] = Field(default_factory=list)
    next_bus_advice: NextBusAdvice | None = None
    what_if: list[WhatIfOption] = Field(default_factory=list)
    latest_safe_departure: datetime | None = None
    explanation_text: str = ""
    facts: dict[str, Any] = Field(default_factory=dict)
    audio_url: str | None = None
    warnings: list[str] = Field(default_factory=list)
    model_versions: dict[str, str] = Field(default_factory=dict)
    latency_ms: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# Agent 8 (Booking) & Agent 9 (Monitoring & Feedback) Contracts
# ---------------------------------------------------------------------------


class BookingRequest(BaseModel):
    user_id: str
    journey_id: str
    passengers: int = Field(default=1, ge=1, le=10)
    payment_mode: Literal["demo"] = "demo"


class TicketInfo(BaseModel):
    qr_payload: str
    valid_from: datetime
    valid_to: datetime


class BookingResponse(BaseModel):
    booking_id: str
    status: Literal["confirmed", "failed"] = "confirmed"
    is_demo: bool = True
    ticket: TicketInfo
    total_cost_inr: float = Field(..., ge=0)


class LiveEvent(BaseModel):
    type: Literal["delay", "cancellation", "crowd_surge"]
    route_id: str
    delay_min: int | None = Field(default=None, ge=0)


class CrowdFeedback(BaseModel):
    """Strictly anonymized passenger crowd & boarding report."""

    model_config = {"extra": "forbid"}

    route_id: str = Field(..., min_length=1, max_length=64)
    stop_id: str = Field(..., min_length=1, max_length=64)
    time: datetime
    crowd: Literal["Empty", "Seated", "Standing", "Packed", "Low", "Medium", "High"]
    could_board: bool

    @field_validator("route_id", "stop_id")
    @classmethod
    def _validate_clean_identifier(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Identifier must not be blank")
        if "@" in cleaned:
            raise ValueError("Personal identifiers are not allowed in route_id or stop_id")
        return cleaned


class MonitoringInput(BaseModel):
    booking_id: str | None = None
    live_events: list[LiveEvent] = Field(default_factory=list)
    feedback: CrowdFeedback | None = None


class AlertItem(BaseModel):
    type: str
    message: str
    suggested_action: str
    route_id: str | None = None
    stop_id: str | None = None
    severity: Literal["low", "medium", "high"] = "medium"
    source: Literal["simulated_event", "user_feedback"] = "simulated_event"
    observation_count: int | None = None
    reason: str | None = None


class MonitoringResponse(BaseModel):
    alerts: list[AlertItem] = Field(default_factory=list)
    feedback_saved: bool = False
    status: Literal["ok", "empty", "degraded"] = "ok"
    summary: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    is_live_transit: bool = False


# ---------------------------------------------------------------------------
# ML Model Batch Input / Output Contracts (7 Models)
# ---------------------------------------------------------------------------


class CrowdModelInputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    route_id: str
    trip_id: str | None = None
    stop_id: str | None = None
    city: CityName
    mode: TravelMode
    depart_time: datetime
    stop_sequence: int = Field(default=1, ge=0)
    stops_total: int = Field(default=10, ge=1)
    prev_bus_gap_min: float | None = Field(default=None, ge=0)


class CrowdModelOutputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    load_pct: float = Field(..., ge=0.0, le=100.0)
    crowd_level: CrowdLevel
    crowd_score: float = Field(..., ge=0.0, le=1.0)
    seat_chance: float = Field(..., ge=0.0, le=1.0)
    is_estimate: bool = True
    model_version: str


class DelayModelInputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    route_id: str
    trip_id: str | None = None
    city: CityName
    mode: TravelMode
    scheduled_duration_min: float = Field(..., ge=0)
    depart_time: datetime
    stop_sequence: int = Field(default=1, ge=0)
    stops_total: int = Field(default=10, ge=1)


class DelayModelOutputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    duration_p50_min: float = Field(..., ge=0)
    duration_p90_min: float = Field(..., ge=0)
    delay_p50_min: float = Field(..., ge=0)
    delay_p90_min: float = Field(..., ge=0)
    is_estimate: bool = True
    model_version: str


class EtaModelInputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    city: CityName
    mode: Literal["auto", "cab"]
    origin: Coords
    destination: Coords
    distance_m: int = Field(..., ge=0)
    depart_time: datetime


class EtaModelOutputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    duration_p50_min: float = Field(..., ge=0)
    duration_p90_min: float = Field(..., ge=0)
    is_estimate: bool = True
    model_version: str


class SafetyModelInputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    city: CityName
    mode: TravelMode
    stop_ids: list[str] = Field(default_factory=list)
    polyline_coords: list[Coords] = Field(default_factory=list)
    time: datetime
    night_mode: bool = False


class SafetyModelOutputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    safety_score: float = Field(..., ge=0.0, le=1.0)
    segment_scores: list[float] = Field(default_factory=list)
    stop_scores: dict[str, float] = Field(default_factory=dict)
    model_version: str


class LastMileModelInputItem(BaseModel):
    city: CityName
    origin: Coords
    destination: Coords
    stop_id: str | None = None
    distance_m: int = Field(..., ge=0)
    time: datetime
    leg_type: Literal["first_mile", "last_mile"]


class LastMileModelOutputItem(BaseModel):
    walk_duration_min: float = Field(..., ge=0)
    auto_duration_min: float = Field(..., ge=0)
    auto_wait_p50_min: float = Field(..., ge=0)
    auto_availability_prob: float = Field(..., ge=0.0, le=1.0)
    step_free: bool = True
    footpath_quality: FootpathQuality = "good"
    is_estimate: bool = True
    model_version: str


class FareModelInputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    city: CityName
    mode: TravelMode
    distance_m: int = Field(..., ge=0)
    route_id: str | None = None
    passengers: int = Field(default=1, ge=1)


class FareModelOutputItem(BaseModel):
    item_id: str | None = None
    journey_id: str | None = None
    fare_inr: float = Field(..., ge=0)
    is_estimate: bool = False
    model_version: str


class RankModelInputItem(BaseModel):
    journey_id: str
    user_id: str
    base_score: float = Field(..., ge=0.0, le=1.0)
    metrics: dict[str, Any] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=dict)


class RankModelOutputItem(BaseModel):
    journey_id: str
    personalized_score: float = Field(..., ge=0.0, le=1.0)
    model_version: str


# ---------------------------------------------------------------------------
# JSON Schema Export Utility (Requirement 8: Share Contracts with Teammates)
# ---------------------------------------------------------------------------

CONTRACT_MODELS: dict[str, type[BaseModel]] = {
    "agents/parsed_request": ParsedRequest,
    "agents/journey": Journey,
    "agents/scored_journey": ScoredJourney,
    "agents/final_response": FinalResponse,
    "models/crowd.input": CrowdModelInputItem,
    "models/crowd.output": CrowdModelOutputItem,
    "models/delay.input": DelayModelInputItem,
    "models/delay.output": DelayModelOutputItem,
    "models/eta.input": EtaModelInputItem,
    "models/eta.output": EtaModelOutputItem,
    "models/safety.input": SafetyModelInputItem,
    "models/safety.output": SafetyModelOutputItem,
    "models/lastmile.input": LastMileModelInputItem,
    "models/lastmile.output": LastMileModelOutputItem,
    "models/fare.input": FareModelInputItem,
    "models/fare.output": FareModelOutputItem,
    "models/rank.input": RankModelInputItem,
    "models/rank.output": RankModelOutputItem,
}


def generate_contract_schemas() -> dict[str, dict[str, Any]]:
    """Return JSON schemas for all shared agent and ML model contracts."""
    return {name: model.model_json_schema() for name, model in CONTRACT_MODELS.items()}


def export_contract_schemas(output_dir: str | Path) -> list[Path]:
    """Write Pydantic JSON schemas to disk when sharing contracts with teammates."""
    base = Path(output_dir)
    written: list[Path] = []
    for name, schema in generate_contract_schemas().items():
        target = base / f"{name}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(schema, indent=2), encoding="utf-8")
        written.append(target)
    return written
