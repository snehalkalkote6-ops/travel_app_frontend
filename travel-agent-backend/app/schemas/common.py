"""Shared primitives for every schema: enums, ID and time validators, coordinates, weights.

Conventions (CLAUDE.md rule 5 / Backend Guide section 7):
- every datetime is timezone-aware and normalised to +05:30 (IST);
- GTFS IDs carry a city prefix PUN:, MUM: or NSK:, and the city is derived from it;
- crowd is Low/Medium/High plus a 0-1 score; safety and probabilities are 0-1;
- weights have exactly six keys and sum to 1 (normalised when within 1e-6, otherwise rejected).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

IST = timezone(timedelta(hours=5, minutes=30), name="IST")
WEIGHT_SUM_TOLERANCE = 1e-6  # larger deviations are rejected
FLOAT_NOISE = 1e-12  # smaller deviations are binary rounding, left untouched (idempotent)


class StrictModel(BaseModel):
    """Base for all contract models: unknown fields are rejected, aliases accepted by name."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, use_enum_values=True)


# --------------------------------------------------------------------------- enums


class Language(StrEnum):
    en = "en"
    hi = "hi"
    mr = "mr"


class City(StrEnum):
    pune = "pune"
    mumbai = "mumbai"
    nashik = "nashik"


class Mode(StrEnum):
    walk = "walk"
    bus = "bus"
    metro = "metro"
    train = "train"
    auto = "auto"
    cab = "cab"


TRANSIT_MODES: frozenset[str] = frozenset({Mode.bus.value, Mode.metro.value, Mode.train.value})
ROAD_MODES: frozenset[str] = frozenset({Mode.auto.value, Mode.cab.value})


class CrowdLevel(StrEnum):
    Low = "Low"
    Medium = "Medium"
    High = "High"


FootpathQuality = Literal["good", "fair", "poor"]
CrowdFeedbackLevel = Literal["Empty", "Seats", "Standing", "Packed"]
ModelName = Literal["crowd", "delay", "eta", "safety", "lastmile", "fare", "rank"]
NightMode = Literal["auto", "on", "off"]  # user_preferences.night_mode

# Codes agreed in open item O5. Kept as plain strings in the contracts so a new code is additive;
# these tuples are the documented lists.
KNOWN_WARNING_CODES: tuple[str, ...] = (
    "crowd_is_estimate",
    "delay_is_estimate",
    "safety_is_estimate",
    "fare_is_estimate",
    "live_bus_missing",
    "traffic_unavailable",
    "llm_parse_failed",
    "fare_unknown",  # added 2026-11-15: a paid leg had no price at all (fare model and stub failed)
    # added 2026-11-16: the LLM's explanation failed (timeout, error, a number not in the facts);
    # explanation_text is the plain template in the user's language. The app shows no banner.
    "llm_explain_failed",
    # added 2026-11-16, language services (Agent 2 steps 1-2, spoken reply):
    "asr_failed",  # the voice note was not understood: status clarify asks to type the trip
    "translate_failed",  # Hindi / Marathi text was parsed untranslated (results may be weaker)
    "tts_failed",  # voice replies are on but no audio_url this time: text only
)
KNOWN_REMOVED_REASONS: tuple[str, ...] = (
    "over_budget",
    "too_late",
    "over_walk_limit",
    "low_on_time_prob",
)
# Reason codes on recommendations; "NNpct_on_time" (e.g. 88pct_on_time) is a pattern.
KNOWN_REASON_CODES: tuple[str, ...] = (
    "cheapest",
    "fastest",
    "low_walk",
    "safest",
    "least_crowded",
    "step_free",
)

# --------------------------------------------------------------------------- IDs and city

CITY_PREFIX: dict[str, City] = {"PUN": City.pune, "MUM": City.mumbai, "NSK": City.nashik}


def city_from_id(value: str) -> City:
    """Return the city for a prefixed GTFS ID such as ``PUN:S_2231``."""
    prefix, sep, rest = value.partition(":")
    if not sep or not rest or prefix not in CITY_PREFIX:
        allowed = sorted(CITY_PREFIX)
        raise ValueError(f"ID must start with one of {allowed} followed by a colon, got {value!r}")
    return CITY_PREFIX[prefix]


def _check_prefixed_id(value: str) -> str:
    city_from_id(value)
    return value


PrefixedId = Annotated[
    str,
    AfterValidator(_check_prefixed_id),
    Field(
        description="GTFS ID prefixed with the city: PUN:, MUM: or NSK:",
        examples=["PUN:S_2231"],
    ),
]

# --------------------------------------------------------------------------- time


def _to_ist(value: datetime) -> datetime:
    return value.astimezone(IST)


IstDatetime = Annotated[
    AwareDatetime,
    AfterValidator(_to_ist),
    Field(
        description="ISO 8601 with timezone; normalised to +05:30",
        examples=["2026-11-10T07:40:00+05:30"],
    ),
]

# --------------------------------------------------------------------------- numbers

Probability = Annotated[float, Field(ge=0.0, le=1.0)]
UnitScore = Annotated[float, Field(ge=0.0, le=1.0)]
NonNegInt = Annotated[int, Field(ge=0)]
Metres = Annotated[int, Field(ge=0, description="distance in metres")]
Minutes = Annotated[float, Field(ge=0.0, description="duration in minutes")]
Rupees = Annotated[float, Field(ge=0.0, description="amount in INR")]

# --------------------------------------------------------------------------- objects


class Coordinates(StrictModel):
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)


class Place(Coordinates):
    name: str = Field(min_length=1)


class Accessibility(StrictModel):
    step_free: bool
    footpath_quality: FootpathQuality
    is_known: bool = Field(
        default=True,
        description=(
            "false when no OSM accessibility tags cover this walk; step_free and "
            "footpath_quality are then conservative defaults (false, fair). Optional, added "
            "after Document 2."
        ),
    )


WEIGHT_KEYS: tuple[str, ...] = ("time", "cost", "safety", "crowd", "walk", "on_time")


class Weights(StrictModel):
    """Soft preferences. Exactly six keys; they must sum to 1."""

    time: UnitScore
    cost: UnitScore
    safety: UnitScore
    crowd: UnitScore
    walk: UnitScore
    on_time: UnitScore

    @model_validator(mode="after")
    def _sum_to_one(self) -> Weights:
        total = sum(getattr(self, k) for k in WEIGHT_KEYS)
        if abs(total - 1.0) > WEIGHT_SUM_TOLERANCE:
            raise ValueError(f"weights must sum to 1 (got {total:.6f})")
        if abs(total - 1.0) > FLOAT_NOISE:  # within tolerance: normalise so the sum is exactly 1
            for k in WEIGHT_KEYS:
                setattr(self, k, getattr(self, k) / total)
        return self

    def as_dict(self) -> dict[str, float]:
        return {k: float(getattr(self, k)) for k in WEIGHT_KEYS}


# App defaults (Backend Guide section 9, Agent 2 step 5): used when the user stated nothing and has
# no saved preferences. The night profile raises safety after sunset.
DEFAULT_WEIGHTS = Weights(time=0.25, cost=0.20, safety=0.15, crowd=0.15, walk=0.15, on_time=0.10)
NIGHT_WEIGHTS = Weights(time=0.15, cost=0.15, safety=0.35, crowd=0.10, walk=0.15, on_time=0.10)
DEFAULT_MAX_WALK_M = 800


ALL_MODES: tuple[Mode, ...] = tuple(Mode)


class Constraints(StrictModel):
    """Hard limits. Only values the user stated (or saved defaults) are set; nothing is invented."""

    max_cost_inr: Rupees | None = None
    arrive_by: IstDatetime | None = None
    max_walk_m: Metres | None = None
    min_p_on_time: Probability | None = None
    modes_allowed: list[Mode] = Field(default_factory=lambda: list(ALL_MODES), min_length=1)

    @model_validator(mode="after")
    def _modes_unique(self) -> Constraints:
        if len(set(self.modes_allowed)) != len(self.modes_allowed):
            raise ValueError("modes_allowed must not repeat a mode")
        return self
