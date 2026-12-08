"""/v1/config, /v1/me/preferences, /v1/me/device-token, DELETE /v1/me (Backend Guide 6, 13).

DELETE /v1/me is "Delete my data" (DPDP Act): see app/data/user_data.py for what goes and what
stays. /v1/config carries the consent and purpose note for the first-run screen.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, RedisDep, SessionDep, SettingsDep
from app.data import user_data
from app.data.models import DeviceToken, UserPreferences
from app.schemas.common import DEFAULT_MAX_WALK_M, DEFAULT_WEIGHTS, NIGHT_WEIGHTS, Language, Weights
from app.schemas.user import (
    BBoxOut,
    CityOut,
    ConfigOut,
    DeleteMeOut,
    DeviceTokenIn,
    PreferencesIn,
    PreferencesOut,
    PrivacyOut,
)
from app.utils import privacy
from app.utils.geo import CITIES

router = APIRouter(prefix="/v1", tags=["user"])


# ------------------------------------------------------------------ /v1/config


@router.get("/config", response_model=ConfigOut)
def get_config(settings: SettingsDep) -> ConfigOut:
    return ConfigOut(
        show_p_on_time=settings.calibrated_p_on_time,
        voice_enabled=settings.voice_enabled,
        demo_mode=settings.demo_mode,
        default_weights=DEFAULT_WEIGHTS,
        night_weights=NIGHT_WEIGHTS,
        default_max_walk_m=DEFAULT_MAX_WALK_M,
        languages=list(Language),
        cities=[
            CityOut(
                id=c.id,
                name=c.name,
                id_prefix=c.prefix,
                bbox=BBoxOut(
                    min_lat=c.bbox.min_lat,
                    min_lon=c.bbox.min_lon,
                    max_lat=c.bbox.max_lat,
                    max_lon=c.bbox.max_lon,
                ),
                center={"lat": c.center_lat, "lon": c.center_lon},
            )
            for c in CITIES.values()
        ],
        max_extra_wait_min=settings.max_extra_wait_min,
        plan_rate_limit_per_min=settings.plan_rate_limit_per_min,
        privacy=PrivacyOut(
            notice_version=privacy.NOTICE_VERSION,
            notice=dict(privacy.NOTICE),
            delete_endpoint=privacy.DELETE_ENDPOINT,
        ),
    )


# ------------------------------------------------------------------ /v1/me/preferences


def _to_out(prefs: UserPreferences | None, language: str) -> PreferencesOut:
    weights = Weights.model_validate(prefs.weights) if prefs and prefs.weights else DEFAULT_WEIGHTS
    return PreferencesOut(
        weights=weights,
        max_walk_m=prefs.max_walk_m if prefs else DEFAULT_MAX_WALK_M,
        language=Language(language),
        night_mode=prefs.night_mode if prefs else "auto",
        voice_replies=prefs.voice_replies if prefs else False,
    )


@router.get("/me/preferences", response_model=PreferencesOut)
async def get_preferences(user: CurrentUser, session: SessionDep) -> PreferencesOut:
    prefs = await session.get(UserPreferences, user.id)
    return _to_out(prefs, user.language)


@router.put("/me/preferences", response_model=PreferencesOut)
async def put_preferences(
    body: PreferencesIn, user: CurrentUser, session: SessionDep
) -> PreferencesOut:
    # The auth dependency already used this session (autobegin), so commit rather than begin().
    prefs = await session.get(UserPreferences, user.id)
    if prefs is None:
        prefs = UserPreferences(user_id=user.id)
        session.add(prefs)
    if body.weights is not None:
        prefs.weights = body.weights.as_dict()
    if body.max_walk_m is not None:
        prefs.max_walk_m = body.max_walk_m
    if body.night_mode is not None:
        prefs.night_mode = body.night_mode
    if body.voice_replies is not None:
        prefs.voice_replies = body.voice_replies
    if body.language is not None:
        user.language = str(body.language)
        session.add(user)
    await session.commit()
    await session.refresh(prefs)
    return _to_out(prefs, user.language)


# ------------------------------------------------------------------ /v1/me/device-token


@router.put("/me/device-token", status_code=204)
async def put_device_token(body: DeviceTokenIn, user: CurrentUser, session: SessionDep) -> None:
    """The phone's FCM token for delay alerts (one device per user; the latest wins)."""
    row = await session.get(DeviceToken, user.id)
    if row is None:
        session.add(DeviceToken(user_id=user.id, token=body.token))
    else:
        row.token = body.token
    await session.commit()


# ------------------------------------------------------------------ DELETE /v1/me


@router.delete("/me", response_model=DeleteMeOut)
async def delete_me(
    user: CurrentUser, session: SessionDep, redis: RedisDep, settings: SettingsDep
) -> DeleteMeOut:
    """Delete my data: the account and everything that points to it, at once."""
    removed = await user_data.delete_user_data(session, redis, user.id, settings)
    return DeleteMeOut(removed=removed)
