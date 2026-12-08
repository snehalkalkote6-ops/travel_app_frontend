"""Unit tests for live WeatherClient and TrafficClient with mock HTTP transports."""

from __future__ import annotations

from datetime import datetime

import httpx

from app.clients.traffic_client import TrafficClient
from app.clients.weather_client import WeatherClient
from app.core.config import Settings
from app.data.memory_redis import SyncMemoryRedis
from app.data.model_cache import ModelCache
from app.schemas.common import IST, City


def _when(hour: int = 9) -> datetime:
    return datetime(2026, 12, 3, hour, 0, tzinfo=IST)


def test_weather_client_open_meteo_and_cache() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "api.open-meteo.com" in str(request.url)
        return httpx.Response(
            200,
            json={
                "current": {"temperature_2m": 26.4, "precipitation": 0.0},
                "hourly": {
                    "time": ["2026-12-03T09:00", "2026-12-03T10:00"],
                    "temperature_2m": [24.2, 26.8],
                    "precipitation": [1.5, 0.0],
                },
            },
        )

    cfg = Settings(_env_file=None, weather_enabled=True, weather_api_key="")
    cache = ModelCache(SyncMemoryRedis("memory://test-live-clients"))
    client = WeatherClient(settings=cfg, cache=cache, transport=httpx.MockTransport(handler))
    try:
        assert client.is_stub is False
        w1 = client.at(City.pune, _when(9))
        w2 = client.at(City.pune, _when(9))
        assert w1 == {"rain_mm": 1.5, "temp_c": 24.2}
        assert w2 == w1
        assert calls == 1  # served from cache on second call
    finally:
        client.close()


def test_traffic_client_mapbox_and_cache() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "api.mapbox.com/directions/v5/mapbox/driving-traffic" in str(request.url)
        assert request.url.params["access_token"] == "pk.test-token"
        return httpx.Response(200, json={"routes": [{"duration": 1350.0, "distance": 9200.0}]})

    cfg = Settings(_env_file=None, traffic_api_key="pk.test-token")
    cache = ModelCache(SyncMemoryRedis("memory://test-live-clients"))
    client = TrafficClient(settings=cfg, cache=cache, transport=httpx.MockTransport(handler))
    try:
        assert client.is_stub is False
        eta1 = client.eta_min((18.5913, 73.7389), (18.5293, 73.8565), _when(9))
        eta2 = client.eta_min((18.5913, 73.7389), (18.5293, 73.8565), _when(9))
        assert eta1 == 22.5
        assert eta2 == 22.5
        assert calls == 1
    finally:
        client.close()


def test_traffic_client_disabled_without_key() -> None:
    cfg = Settings(_env_file=None, traffic_api_key="")
    client = TrafficClient(settings=cfg)
    try:
        assert client.is_stub is True
        assert client.eta_min((18.59, 73.73), (18.53, 73.85), _when(9)) is None
    finally:
        client.close()
