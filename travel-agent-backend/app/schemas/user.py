"""/v1/config, /v1/me/preferences and /v1/me shapes (Backend Guide section 6, open item O7)."""

from __future__ import annotations

from pydantic import Field

from app.schemas.common import City, Language, NightMode, StrictModel, Weights


class BBoxOut(StrictModel):
    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float


class CityOut(StrictModel):
    id: City
    name: str
    id_prefix: str = Field(description="PUN, MUM or NSK: prefix of every GTFS id in this city")
    bbox: BBoxOut
    center: dict[str, float]


class PrivacyOut(StrictModel):
    """Consent and purpose note for the first-run screen (DPDP Act); app/utils/privacy.py."""

    notice_version: str = Field(description="changes with the text: ask for consent again")
    notice: dict[str, str] = Field(description="the note in en, hi and mr")
    delete_endpoint: str = Field(description="DELETE /v1/me removes all the user's data")


class ConfigOut(StrictModel):
    """GET /v1/config: flags, app defaults and supported cities. Public, no token needed."""

    show_p_on_time: bool = Field(description="CALIBRATED_P_ON_TIME; hide on-time % until true")
    voice_enabled: bool
    demo_mode: bool
    default_weights: Weights
    night_weights: Weights
    default_max_walk_m: int
    languages: list[Language]
    cities: list[CityOut]
    max_extra_wait_min: int
    plan_rate_limit_per_min: int
    privacy: PrivacyOut


class PreferencesOut(StrictModel):
    """GET and PUT /v1/me/preferences response."""

    weights: Weights
    max_walk_m: int
    language: Language
    night_mode: NightMode
    voice_replies: bool


class PreferencesIn(StrictModel):
    """PUT /v1/me/preferences body. Partial: only the fields sent change. Weights use the shared
    schema (exactly six keys summing to 1; normalised within 1e-6, otherwise rejected)."""

    weights: Weights | None = None
    max_walk_m: int | None = Field(default=None, ge=0, le=5000)
    language: Language | None = None
    night_mode: NightMode | None = None
    voice_replies: bool | None = None


class DeviceTokenIn(StrictModel):
    """PUT /v1/me/device-token: the phone's FCM registration token (push alerts).

    Answers 204 without a body. One device per user: a new token replaces the old one.
    """

    token: str = Field(min_length=10, max_length=4096, description="FCM registration token")


class DeleteMeOut(StrictModel):
    """DELETE /v1/me: what was removed, per kind (rows, files, Redis sessions)."""

    deleted: bool = True
    removed: dict[str, int] = Field(
        description=(
            "How many were removed, per kind: bookings, alerts, trip_ratings, plan_requests, "
            "plan_results, preferences, device_tokens (rows), voice_files (files), sessions "
            "(refresh tokens revoked). Unknown kinds may be added later; show the total only."
        )
    )
