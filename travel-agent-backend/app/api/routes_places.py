"""GET /v1/places/suggest: place search for the origin / destination box (Backend Guide section 6).

    GET /v1/places/suggest?q=dagdu&lang=mr&lat=18.52&lon=73.85

1. Gazetteer first (app/data/gazetteer.py): exact, then trigram matches in English, Hindi,
   Marathi and aliases, nearer places first when lat/lon are given. The city comes from lat/lon;
   without them every supported city is searched.
2. Only when the gazetteer has nothing AND GEOCODER_ENABLED=true: the outside geocoder,
   cached in Redis under geocode:{normalised_query} for 24 h (normalised_query = city, language
   and the normalised text, because all three change the answer). Gazetteer answers are not
   cached: they are local and fast, and a cache would hide gazetteer updates for a day.
`name` is in the requested language (lang), falling back to English; name_en is always given.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import CurrentUser, RedisDep, SessionDep, SettingsDep
from app.clients.geocoder_client import GeocoderClient, search_cached
from app.core.errors import AppError
from app.data import gazetteer
from app.schemas.common import City, Language
from app.schemas.response import PlacesSuggestResponse, PlaceSuggestion
from app.utils.geo import city_for_point

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/places", tags=["places"])

MIN_QUERY_CHARS = 2


def get_geocoder(request: Request) -> GeocoderClient | None:
    geocoder: GeocoderClient | None = getattr(request.app.state, "geocoder", None)
    return geocoder


GeocoderDep = Annotated[GeocoderClient | None, Depends(get_geocoder)]


@router.get("/suggest", response_model=PlacesSuggestResponse, response_model_exclude_none=True)
async def suggest(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    redis: RedisDep,
    geocoder: GeocoderDep,
    q: Annotated[str, Query(max_length=100, description="what the user typed")],
    lang: Language = Language.en,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    limit: Annotated[int, Query(ge=1, le=gazetteer.MAX_LIMIT)] = 8,
) -> PlacesSuggestResponse:
    if (lat is None) != (lon is None):
        raise AppError("give lat and lon together", code="validation_error", status_code=422)
    if len(gazetteer.normalise(q)) < MIN_QUERY_CHARS:
        return PlacesSuggestResponse(query=q, suggestions=[])
    city = city_for_point(lat, lon) if lat is not None and lon is not None else None

    hits = await gazetteer.search(session, q, city=city, lat=lat, lon=lon, limit=limit)
    suggestions = [
        PlaceSuggestion(
            name=h.name(lang),
            name_en=h.name_en,
            lat=h.lat,
            lon=h.lon,
            kind=h.kind,
            city=City(h.city),
            source="gazetteer",
        )
        for h in hits
    ]
    if not suggestions and settings.geocoder_enabled and geocoder is not None:
        results = await search_cached(redis, geocoder, q, city, lang, settings.geocode_cache_ttl_s)
        suggestions = [
            PlaceSuggestion(
                name=r.name, lat=r.lat, lon=r.lon, kind=r.kind, city=City(r.city), source="geocoder"
            )
            for r in results[:limit]
        ]
    return PlacesSuggestResponse(query=q, suggestions=suggestions)
