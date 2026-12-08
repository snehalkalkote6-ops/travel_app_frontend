"""Geocoder: the outside fallback for place search when the gazetteer finds nothing.

OFF by default (GEOCODER_ENABLED=false). Speaks the Nominatim /search API (OpenStreetMap), limited
to the city's bounding box. Nominatim's usage policy asks for an identifying User-Agent, at most
one request per second and caching of results; the route caches every answer in Redis for 24 h
(geocode:{normalised_query}). A self-hosted Nominatim only needs GEOCODER_URL.

Failure policy (CLAUDE.md rule 4): any error returns an empty list and logs a warning, so a
geocoder outage can never break place search.

search_cached() is what callers use (GET /v1/places/suggest and the Conversation agent): Redis
first under geocode:{city}:{lang}:{normalised query} for GEOCODE_CACHE_TTL_S, then the geocoder.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote

import httpx
import redis.asyncio as redis

from app.core.config import Settings, get_settings
from app.data.gazetteer import normalise
from app.schemas.common import City, Language
from app.utils.geo import CITIES, city_for_point

log = logging.getLogger(__name__)

USER_AGENT = "travel-agent-backend/0.1 (place search fallback)"


@dataclass(frozen=True)
class GeocodeResult:
    name: str
    lat: float
    lon: float
    kind: str
    city: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


MAPBOX_GEOCODE_URL = "https://api.mapbox.com/geocoding/v5/mapbox.places"


class GeocoderClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self._mapbox_key = cfg.traffic_api_key.strip()
        self._custom_transport = transport is not None
        self._http = httpx.AsyncClient(
            base_url=cfg.geocoder_url.rstrip("/"),
            timeout=httpx.Timeout(cfg.geocoder_timeout_ms / 1000.0),
            headers={"User-Agent": USER_AGENT},
            transport=transport,
        )
        self._mapbox_http = httpx.AsyncClient(
            timeout=httpx.Timeout(cfg.geocoder_timeout_ms / 1000.0),
            headers={"User-Agent": USER_AGENT},
        )

    async def aclose(self) -> None:
        await self._http.aclose()
        await self._mapbox_http.aclose()

    async def _search_mapbox(
        self, query: str, *, city: City | None, lang: str = "en", limit: int = 5
    ) -> list[GeocodeResult]:
        if not self._mapbox_key or self._custom_transport:
            return []
        params: dict[str, Any] = {
            "access_token": self._mapbox_key,
            "country": "in",
            "limit": limit,
            "language": lang,
            "types": "poi,neighborhood,locality,place,address,district",
        }
        if city is not None:
            box = CITIES[city].bbox
            params["bbox"] = f"{box.min_lon},{box.min_lat},{box.max_lon},{box.max_lat}"
            params["proximity"] = f"{CITIES[city].center_lon},{CITIES[city].center_lat}"
        try:
            url = f"{MAPBOX_GEOCODE_URL}/{quote(query, safe='')}.json"
            response = await self._mapbox_http.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("mapbox geocoder failed: %s", exc)
            return []

        results: list[GeocodeResult] = []
        for feat in payload.get("features") or []:
            center = feat.get("center") or []
            if not isinstance(center, list) or len(center) < 2:
                continue
            try:
                lon, lat = float(center[0]), float(center[1])
            except (TypeError, ValueError):
                continue
            found_city = city_for_point(lat, lon)
            if found_city is None or (city is not None and found_city != city):
                continue
            parts = [
                p.strip()
                for p in str(feat.get("place_name") or feat.get("text") or "").split(",")
                if p.strip() and p.strip().lower() not in {"india", "maharashtra"}
            ]
            name = ", ".join(parts[:2]) if parts else str(feat.get("text") or "").strip()
            if not name:
                continue
            place_types = feat.get("place_type") or []
            kind = str(place_types[0] if place_types else "place")
            results.append(GeocodeResult(name, lat, lon, kind, found_city.value))
        return results

    async def search(
        self, query: str, *, city: City | None, lang: str = "en", limit: int = 5
    ) -> list[GeocodeResult]:
        """Places for `query` inside `city` (or any supported city); [] on any failure."""
        mapbox_hits = await self._search_mapbox(query, city=city, lang=lang, limit=limit)
        if mapbox_hits:
            return mapbox_hits

        params: dict[str, Any] = {
            "q": query,
            "format": "jsonv2",
            "limit": limit,
            "accept-language": lang,
            "countrycodes": "in",
        }
        if city is not None:
            box = CITIES[city].bbox
            params.update(viewbox=f"{box.min_lon},{box.max_lat},{box.max_lon},{box.min_lat}",
                          bounded=1)  # fmt: skip
        try:
            response = await self._http.get("/search", params=params)
            response.raise_for_status()
            rows = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("geocoder failed: %s", exc)
            return []
        results: list[GeocodeResult] = []
        for row in rows if isinstance(rows, list) else []:
            try:
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            found_city = city_for_point(lat, lon)
            if found_city is None or (city is not None and found_city != city):
                continue  # outside the cities we route in
            explicit_name = str(row.get("name") or "").strip()
            if explicit_name:
                name = explicit_name
            else:
                parts = [
                    p.strip()
                    for p in str(row.get("display_name") or "").split(",")
                    if p.strip()
                ]
                name = ", ".join(parts[:2])
            if name:
                kind = str(row.get("type") or row.get("category") or "place")
                results.append(GeocodeResult(name, lat, lon, kind, found_city.value))
        return results


def cache_key(query: str, city: City | None, lang: Language) -> str:
    """City, language and the normalised text: all three change the geocoder's answer."""
    return f"geocode:{city.value if city else 'any'}:{lang.value}:{normalise(query)}"


async def search_cached(
    cache: redis.Redis,
    geocoder: GeocoderClient,
    query: str,
    city: City | None,
    lang: Language,
    ttl_s: int,
) -> list[GeocodeResult]:
    """Redis first, then the geocoder; Redis problems only cost the cache (fail open)."""
    key = cache_key(query, city, lang)
    try:
        cached = await cache.get(key)
    except Exception as exc:  # noqa: BLE001 - cache outage must not break search
        log.warning("geocode cache read failed: %s", exc)
        cached = None
    if cached is not None:
        return [GeocodeResult(**row) for row in json.loads(cached)]

    results = await geocoder.search(query, city=city, lang=lang.value)
    try:  # empty answers are cached too, so a nonsense query is not sent again for 24 h
        await cache.set(key, json.dumps([r.as_dict() for r in results]), ex=ttl_s)
    except Exception as exc:  # noqa: BLE001
        log.warning("geocode cache write failed: %s", exc)
    return results
