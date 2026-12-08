"""Live road traffic ETA client (Mapbox driving-traffic via TRAFFIC_API_KEY).

When TRAFFIC_API_KEY is empty (offline tests / unconfigured), returns None immediately without
network calls. When configured, queries Mapbox Directions API with driving-traffic profile and
caches results in ModelCache for 10 minutes per (origin, destination, IST hour).
"""

from __future__ import annotations

import logging
from datetime import datetime

import httpx

from app.core.config import Settings, get_settings
from app.data.model_cache import ModelCache
from app.schemas.common import IST

log = logging.getLogger(__name__)

MAPBOX_DIRECTIONS_URL = (
    "https://api.mapbox.com/directions/v5/mapbox/driving-traffic/"
    "{lon1},{lat1};{lon2},{lat2}"
)
TRAFFIC_TTL_S = 600
TRAFFIC_TIMEOUT_S = 0.8


def traffic_key(
    o_lat: float, o_lon: float, d_lat: float, d_lon: float, when: datetime
) -> str:
    hour = when.astimezone(IST).strftime("%Y-%m-%dT%H")
    return f"traffic:{o_lat:.3f},{o_lon:.3f}:{d_lat:.3f},{d_lon:.3f}:{hour}"


class TrafficClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        cache: ModelCache | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.cache = cache
        self._api_key = self.settings.traffic_api_key.strip()
        self.is_stub = not bool(self._api_key)
        self._http = httpx.Client(timeout=TRAFFIC_TIMEOUT_S, transport=transport)

    def close(self) -> None:
        self._http.close()

    def eta_min(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
        when: datetime,
    ) -> float | None:
        """Live traffic travel duration in minutes, or None when unavailable."""
        if self.is_stub:
            return None
        o_lat, o_lon = origin
        d_lat, d_lon = destination
        key = traffic_key(o_lat, o_lon, d_lat, d_lon, when)
        if self.cache is not None:
            cached = self.cache.get(key)
            if isinstance(cached, dict) and isinstance(cached.get("eta_min"), int | float):
                return float(cached["eta_min"])

        eta = self._fetch(o_lat, o_lon, d_lat, d_lon)
        if eta is not None and self.cache is not None:
            self.cache.set(key, {"eta_min": eta}, TRAFFIC_TTL_S)
        return eta

    def _fetch(self, o_lat: float, o_lon: float, d_lat: float, d_lon: float) -> float | None:
        try:
            url = MAPBOX_DIRECTIONS_URL.format(
                lon1=f"{o_lon:.6f}",
                lat1=f"{o_lat:.6f}",
                lon2=f"{d_lon:.6f}",
                lat2=f"{d_lat:.6f}",
            )
            resp = self._http.get(
                url,
                params={"access_token": self._api_key, "overview": "false"},
            )
            resp.raise_for_status()
            data = resp.json()
            routes = data.get("routes") or []
            if routes and isinstance(routes[0].get("duration"), int | float):
                return max(1.0, round(float(routes[0]["duration"]) / 60.0, 2))
        except Exception as exc:  # noqa: BLE001 - traffic failure falls back to model distance estimate
            log.warning("traffic ETA fetch failed: %s", exc)
        return None
