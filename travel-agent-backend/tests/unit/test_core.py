"""Core helpers: Settings mirror .env.example, request_id logging, error payloads."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.config import MODEL_NAMES, Settings
from app.core.errors import AppError, NotFoundError, error_body, register_error_handlers
from app.core.logging import (
    PrivacyFilter,
    RequestIdFilter,
    RequestIdMiddleware,
    bind_request_id,
    current_request_id,
    hide_search_text,
    request_id_var,
    round_coordinates,
    setup_logging,
)

ROOT = Path(__file__).resolve().parents[2]


class Body(BaseModel):
    n: int


# ------------------------------------------------------------------ config


def env_example_keys() -> list[str]:
    keys = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
        if m:
            keys.append(m.group(1))
    return keys


def test_every_env_example_key_is_a_setting() -> None:
    fields = set(Settings.model_fields)
    missing = [k for k in env_example_keys() if k.lower() not in fields]
    assert not missing, f".env.example keys without a Settings field: {missing}"


def test_every_setting_is_documented_in_env_example() -> None:
    documented = {k.lower() for k in env_example_keys()}
    undocumented = [
        f for f in Settings.model_fields if f not in documented and not f.startswith("app_")
    ]
    assert not undocumented, f"Settings fields missing from .env.example: {undocumented}"


def test_settings_defaults_and_flags() -> None:
    s = Settings(_env_file=None)
    assert s.model_timeout_ms == 300
    assert s.stub_flags() == {**dict.fromkeys(MODEL_NAMES, True), "fare": False}
    assert s.cors_origins_list == [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8081",
    ]
    assert s.database_url.startswith("postgresql+asyncpg://")
    with pytest.raises(ValueError, match="unknown model"):
        s.use_stub("weather")


def test_settings_read_env_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_STUB_FARE", "true")
    monkeypatch.setenv("MODEL_TIMEOUT_MS", "150")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    s = Settings(_env_file=None)
    assert s.use_stub("fare") is True
    assert s.model_timeout_ms == 150
    assert s.cors_origins_list == ["https://app.example.com"]


# ------------------------------------------------------------------ logging


def test_filter_adds_request_id_to_records() -> None:
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
    token = bind_request_id("r_log")
    try:
        assert RequestIdFilter().filter(record) is True
        assert record.request_id == "r_log"  # type: ignore[attr-defined]
    finally:
        request_id_var.reset(token)
    assert current_request_id() == "-"


def test_coordinates_in_log_lines_are_rounded_to_3_decimals() -> None:
    """R2 / section 13: the uvicorn access line of GET /v1/places/suggest, and other shapes."""
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/v1/places/suggest?q=dagdu&lat=18.591312&lon=73.738901", "1.1",
         200),
        None,
    )  # fmt: skip
    assert PrivacyFilter().filter(record) is True
    assert record.getMessage() == (
        '127.0.0.1:5000 - "GET /v1/places/suggest?q=<5 chars>&lat=18.591&lon=73.739 HTTP/1.1" 200'
    )
    assert round_coordinates('origin {"lat": 18.59131, "lon": -73.73889}') == (
        'origin {"lat": 18.591, "lon": -73.739}'
    )
    assert round_coordinates("latitude: 18.5913123 Longitude=73.7389001") == (
        "latitude: 18.591 Longitude=73.739"
    )
    assert round_coordinates("lat=18.52&lon=73.85") == "lat=18.52&lon=73.85"  # already coarse
    assert round_coordinates("latency_ms=1234 slack=18.1234") == "latency_ms=1234 slack=18.1234"


def test_place_search_text_is_logged_only_as_its_length() -> None:
    """R2: q= in any URL of any log line (access log, httpx's geocoder request, errors)."""
    marathi = "%E0%A4%A6%E0%A4%97%E0%A4%A1%E0%A5%82"  # "दगडू", URL-encoded: 4 characters
    assert hide_search_text(f"/v1/places/suggest?q={marathi}&lang=mr") == (
        "/v1/places/suggest?q=<4 chars>&lang=mr"
    )
    nominatim = 'HTTP Request: GET https://geo.test/search?format=jsonv2&q=Shaniwar+Wada "200 OK"'
    assert hide_search_text(nominatim) == (
        'HTTP Request: GET https://geo.test/search?format=jsonv2&q=<13 chars> "200 OK"'
    )
    assert (
        hide_search_text("/v1/places/suggest?q=&lang=en")
        == "/v1/places/suggest?q=<0 chars>&lang=en"
    )
    untouched = "freq=5 faq=1 seq=3 request_id=r_1 ?query=x"
    assert hide_search_text(untouched) == untouched

    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "HTTP Request: GET %s",
                               ("https://geo.test/search?q=Koregaon+Park&lat=18.5362123",),
                               None)  # fmt: skip
    PrivacyFilter().filter(record)
    assert (
        record.getMessage() == "HTTP Request: GET https://geo.test/search?q=<13 chars>&lat=18.536"
    )


def test_setup_logging_installs_both_filters_on_the_root_handler() -> None:
    setup_logging("INFO")
    handler = next(h for h in logging.getLogger().handlers if getattr(h, "_travel_agent", False))
    assert {type(f) for f in handler.filters} == {RequestIdFilter, PrivacyFilter}
    assert logging.getLogger("uvicorn.access").propagate is True  # the access log goes through it


def test_middleware_sets_and_resets_request_id() -> None:
    seen: list[str] = []
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/x")
    def x() -> dict[str, str]:
        seen.append(current_request_id())
        return {"ok": "y"}

    with TestClient(app) as c:
        r1 = c.get("/x")
        r2 = c.get("/x", headers={"X-Request-ID": "  r_given  "})
    assert r1.headers["x-request-id"] == seen[0] and seen[0].startswith("req_")
    assert r2.headers["x-request-id"] == "r_given" == seen[1]
    assert current_request_id() == "-"  # reset after the request


# ------------------------------------------------------------------ errors


def test_error_body_shape() -> None:
    assert error_body("over_budget", "Rs 120 is over your Rs 100 limit", "r_1") == {
        "error": {"code": "over_budget", "message": "Rs 120 is over your Rs 100 limit"},
        "request_id": "r_1",
    }


def test_error_handlers_cover_app_validation_http_and_unexpected() -> None:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)

    @app.get("/app-error")
    def app_error() -> None:
        raise NotFoundError("journey expired")

    @app.get("/custom")
    def custom() -> None:
        raise AppError("too many", code="rate_limited", status_code=429)

    @app.post("/validate")
    def validate(body: Body) -> Body:
        return body

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("unexpected")

    with TestClient(app, raise_server_exceptions=False) as c:
        h = {"X-Request-ID": "r_e"}
        a = c.get("/app-error", headers=h)
        b = c.get("/custom", headers=h)
        v = c.post("/validate", json={"n": "x"}, headers=h)
        u = c.get("/boom", headers=h)
        n = c.get("/missing", headers=h)

    assert (a.status_code, a.json()) == (
        404,
        {"error": {"code": "not_found", "message": "journey expired"}, "request_id": "r_e"},
    )
    assert (b.status_code, b.json()["error"]["code"]) == (429, "rate_limited")
    assert v.status_code == 422
    assert v.json()["error"]["code"] == "validation_error"
    assert v.json()["error"]["message"].startswith("n: ")
    assert (u.status_code, u.json()["error"]["code"]) == (500, "internal_error")
    assert u.json()["request_id"] == "r_e"
    assert u.headers["x-request-id"] == "r_e"
    assert (n.status_code, n.json()["error"]["code"]) == (404, "not_found")
