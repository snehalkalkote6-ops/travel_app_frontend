"""Weather for the model inputs: {"rain_mm": ..., "temp_c": ...} per city and hour, or None.

Uses Open-Meteo (free, no key needed) when WEATHER_ENABLED=true, or OpenWeatherMap when
WEATHER_API_KEY is set. Cached in Redis/memory under weather:{city}:{hour} for 1 h.
When both WEATHER_ENABLED is false and WEATHER_API_KEY is empty (default offline/test mode),
stays stubbed and returns None.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TypedDict

import httpx

from app.core.config import Settings, get_settings
from app.data.model_cache import WEATHER_TTL_S, ModelCache, weather_key
from app.schemas.common import IST, City
from app.utils.geo import CITIES

log = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
OPENWEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"
WEATHER_TIMEOUT_S = 0.8


class Weather(TypedDict):
    rain_mm: float
    temp_c: float


class WeatherClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        cache: ModelCache | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.cache = cache
        self._api_key = self.settings.weather_api_key.strip()
        self.is_stub = not (self.settings.weather_enabled or bool(self._api_key))
        self._http = httpx.Client(timeout=WEATHER_TIMEOUT_S, transport=transport)

    def close(self) -> None:
        self._http.close()

    def at(self, city: City | str, when: datetime) -> Weather | None:
        """Weather in `city` around `when`; None = unknown."""
        if self.is_stub:
            return None
        name = City(city).value
        key = weather_key(name, when)
        cached = self.cache.get(key) if self.cache is not None else None
        if cached is not None and _is_weather(cached):
            return Weather(rain_mm=float(cached["rain_mm"]), temp_c=float(cached["temp_c"]))
        found = self._fetch(name, when)
        if found is not None and self.cache is not None:
            self.cache.set(key, dict(found), WEATHER_TTL_S)
        return found

    def _fetch(self, city: str, when: datetime) -> Weather | None:
        coords = CITIES.get(City(city))
        if coords is None:
            return None
        try:
            if self._api_key:
                resp = self._http.get(
                    OPENWEATHER_URL,
                    params={
                        "lat": coords.center_lat,
                        "lon": coords.center_lon,
                        "appid": self._api_key,
                        "units": "metric",
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                temp = float(data["main"]["temp"])
                rain_obj = data.get("rain") or {}
                rain = float(rain_obj.get("1h") or rain_obj.get("3h") or 0.0)
                return Weather(rain_mm=max(0.0, round(rain, 2)), temp_c=round(temp, 1))

            resp = self._http.get(
                OPEN_METEO_URL,
                params={
                    "latitude": coords.center_lat,
                    "longitude": coords.center_lon,
                    "hourly": "temperature_2m,precipitation",
                    "current": "temperature_2m,precipitation",
                    "timezone": "Asia/Kolkata",
                    "forecast_days": 3,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            target_hour = when.astimezone(IST).strftime("%Y-%m-%dT%H:00")
            hourly = data.get("hourly") or {}
            times = hourly.get("time") or []
            temps = hourly.get("temperature_2m") or []
            rains = hourly.get("precipitation") or []
            if self.cache is not None:
                for t_iso, temp_val, rain_val in zip(times, temps, rains, strict=False):
                    if isinstance(t_iso, str) and len(t_iso) >= 13:
                        hour_key = f"weather:{city}:{t_iso[:13]}"
                        self.cache.set(
                            hour_key,
                            {
                                "rain_mm": max(0.0, round(float(rain_val), 2)),
                                "temp_c": round(float(temp_val), 1),
                            },
                            WEATHER_TTL_S,
                        )
            if target_hour in times:
                idx = times.index(target_hour)
                if idx < len(temps) and idx < len(rains):
                    return Weather(
                        rain_mm=max(0.0, round(float(rains[idx]), 2)),
                        temp_c=round(float(temps[idx]), 1),
                    )
            cur = data.get("current") or {}
            if "temperature_2m" in cur:
                return Weather(
                    rain_mm=max(0.0, round(float(cur.get("precipitation") or 0.0), 2)),
                    temp_c=round(float(cur["temperature_2m"]), 1),
                )
        except Exception as exc:  # noqa: BLE001 - weather failure never blocks planning
            log.warning("weather fetch failed for %s: %s", city, exc)
        return None


def _is_weather(value: dict[str, object]) -> bool:
    return isinstance(value.get("rain_mm"), int | float) and isinstance(
        value.get("temp_c"), int | float
    )
