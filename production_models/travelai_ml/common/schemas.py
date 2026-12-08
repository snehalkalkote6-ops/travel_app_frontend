"""Pydantic schemas shared by TravelAIClient and the FastAPI ML serving app."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class LatLonPoint(BaseModel):
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)


class WeatherInput(BaseModel):
    rain_mm: float = Field(default=0.0, ge=0.0)
    temp_c: float = 27.0


# --------------------------------------------------------------------------- Crowd


class CrowdInputItem(BaseModel):
    city: str
    route_id: str
    trip_id: str | None = None
    stop_id: str = "PUN:S1"
    stop_sequence: int = Field(default=5, ge=1)
    stops_total: int = Field(default=20, ge=1)
    departure_time: str
    prev_bus_gap_min: float | None = 12.0
    next_bus_gap_min: float | None = None
    live_delay_min: float | None = 0.0
    bus_type: str | None = None
    weather: WeatherInput | None = None
    is_holiday: bool = False
    event_flag: str | None = "none"


class CrowdBatchRequest(BaseModel):
    items: list[CrowdInputItem]


class CrowdOutputItem(BaseModel):
    crowd_level: Literal["Low", "Medium", "High"]
    load_pct: float = Field(ge=0.0, le=100.0)
    seat_chance: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    model_version: str


class CrowdBatchResponse(BaseModel):
    items: list[CrowdOutputItem]

    @property
    def results(self) -> list[CrowdOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Delay


class DelayInputItem(BaseModel):
    city: str
    mode: str
    route_id: str
    trip_id: str | None = None
    from_stop_id: str
    to_stop_id: str
    scheduled_departure: str
    scheduled_travel_min: float = Field(ge=0.0)
    slack_min: float = 5.0
    weather: WeatherInput | None = None
    is_holiday: bool = False


class DelayBatchRequest(BaseModel):
    items: list[DelayInputItem]


class DelayOutputItem(BaseModel):
    delay_p50_min: float
    delay_p90_min: float
    p_on_time: float = Field(ge=0.0, le=1.0)
    model_version: str


class DelayBatchResponse(BaseModel):
    items: list[DelayOutputItem]

    @property
    def results(self) -> list[DelayOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Road ETA


class ETAInputItem(BaseModel):
    city: str
    vehicle: str
    origin: LatLonPoint
    destination: LatLonPoint
    departure_time: str
    distance_km: float = Field(ge=0.0)
    api_eta_min: float | None = None
    weather: WeatherInput | None = None
    is_holiday: bool = False


class ETABatchRequest(BaseModel):
    items: list[ETAInputItem]


class ETAOutputItem(BaseModel):
    eta_p50_min: float = Field(ge=0.0)
    eta_p90_min: float = Field(ge=0.0)
    model_version: str


class ETABatchResponse(BaseModel):
    items: list[ETAOutputItem]

    @property
    def results(self) -> list[ETAOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Safety


class SafetyInputItem(BaseModel):
    city: str
    entity_type: Literal["stop", "route"] = "stop"
    entity_id: str | None = None
    polyline: list[LatLonPoint] | list[list[float]] | None = None
    time: str


class SafetyBatchRequest(BaseModel):
    items: list[SafetyInputItem]


class SafetyOutputItem(BaseModel):
    safety_score: float = Field(ge=0.0, le=1.0)
    factors: dict[str, float]
    model_version: str


class SafetyBatchResponse(BaseModel):
    items: list[SafetyOutputItem]

    @property
    def results(self) -> list[SafetyOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Last-mile


class LastMileInputItem(BaseModel):
    city: str
    point: LatLonPoint
    mode: Literal["auto", "cab"] = "auto"
    time: str
    nearest_auto_stand_m: float | None = None
    weather: WeatherInput | None = None
    is_holiday: bool = False


class LastMileBatchRequest(BaseModel):
    items: list[LastMileInputItem]


class LastMileOutputItem(BaseModel):
    wait_p50_min: float = Field(ge=0.0)
    wait_p90_min: float = Field(ge=0.0)
    availability_prob: float = Field(ge=0.0, le=1.0)
    model_version: str


class LastMileBatchResponse(BaseModel):
    items: list[LastMileOutputItem]

    @property
    def results(self) -> list[LastMileOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Fare


class FareInputItem(BaseModel):
    city: str
    mode: str
    distance_km: float = Field(ge=0.0)
    time: str
    from_stop_id: str | None = None
    to_stop_id: str | None = None
    wait_min: float | None = None


class FareBatchRequest(BaseModel):
    items: list[FareInputItem]


class FareOutputItem(BaseModel):
    fare_inr: float = Field(ge=0.0)
    breakdown: dict[str, float]
    is_estimate: bool
    model_version: str


class FareBatchResponse(BaseModel):
    items: list[FareOutputItem]

    @property
    def results(self) -> list[FareOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Ranker


class JourneyCandidate(BaseModel):
    journey_id: str
    time_min: float = Field(ge=0.0)
    cost_inr: float = Field(ge=0.0)
    crowd_score: float = Field(ge=0.0, le=1.0)
    safety_score: float = Field(ge=0.0, le=1.0)
    walk_m: float = Field(ge=0.0)
    p_on_time: float = Field(ge=0.0, le=1.0)


class RankerContext(BaseModel):
    hour: int = Field(default=9, ge=0, le=23)
    day: int = Field(default=0, ge=0, le=6)


class RankerItem(BaseModel):
    user_id: str | None = "user_default"
    journeys: list[JourneyCandidate] | None = None
    candidates: list[JourneyCandidate] | None = None
    context: RankerContext | None = None

    def candidate_list(self) -> list[JourneyCandidate]:
        return self.journeys if self.journeys is not None else (self.candidates or [])


class RankerBatchRequest(BaseModel):
    items: list[RankerItem]


class RankedEntry(BaseModel):
    journey_id: str
    personal_score: float


class RankerOutputItem(BaseModel):
    ranked: list[RankedEntry]
    model_version: str


class RankerBatchResponse(BaseModel):
    items: list[RankerOutputItem]

    @property
    def results(self) -> list[RankerOutputItem]:
        return self.items


# --------------------------------------------------------------------------- Pretrained Adapters


class ASRRequest(BaseModel):
    audio_base64: str | None = None
    language_hint: str = "auto"


class TranslateRequest(BaseModel):
    text: str
    source_language: str
    target_language: str


class TTSRequest(BaseModel):
    text: str
    language: str = "mr"


class LLMExtractRequest(BaseModel):
    text: str


class AdapterResponse(BaseModel):
    model_config = {"extra": "allow"}
    model_version: str
    data: dict[str, Any] = Field(default_factory=dict)
