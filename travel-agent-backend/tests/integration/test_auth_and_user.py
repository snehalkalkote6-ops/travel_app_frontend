"""Auth flow, /v1/config, preferences and the plan rate limit, against the docker Postgres and
Redis (skipped when they are down). Token helpers are also unit-tested without services."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.deps import CurrentUser, RateLimiter
from app.core.config import Settings
from app.core.errors import RateLimitedError
from app.core.security import (
    ALGORITHM,
    InvalidToken,
    create_token,
    decode_token,
    normalise_phone,
    phone_hash,
)
from app.main import create_app
from app.schemas.common import IST

SETTINGS = Settings()  # defaults (demo mode, OTP 123456) + this machine's services
FAST_SETTINGS = Settings(
    _env_file=None, demo_mode=True, demo_otp="123456", jwt_secret="test-secret-" + "x" * 32
)


def fresh_phone() -> str:
    return "+91" + "9" + uuid.uuid4().int.__str__()[:9]


def login(client: TestClient, phone: str | None = None, otp: str = "123456") -> dict[str, Any]:
    phone = phone or fresh_phone()
    r = client.post("/v1/auth/otp/request", json={"phone": phone})
    assert r.status_code == 200, r.text
    r = client.post("/v1/auth/otp/verify", json={"phone": phone, "otp": otp})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class FrozenClock:
    """Stands still until told to move, so rate-limit windows never roll over mid-test."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


# 23:20:59 UTC: the second at which the real clock once split a burst across two windows
LIMIT_CLOCK = FrozenClock(datetime(2026, 11, 14, 23, 20, 59, tzinfo=UTC))


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    app = create_app(SETTINGS)

    # A protected route guarded by the plan rate limiter, so the limiter can be tested before
    # /v1/plan exists (week 3). Limit 5 keeps the test short; production reads the setting.
    @app.get("/v1/_rate_limited", dependencies=[Depends(RateLimiter(limit=5, clock=LIMIT_CLOCK))])
    def rate_limited(user: CurrentUser) -> dict[str, str]:
        return {"user_id": user.id}

    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        yield c


# ------------------------------------------------------------------ security helpers (no services)


def test_phone_normalisation_and_hash_hides_number() -> None:
    assert normalise_phone("98765 43210") == "+919876543210"
    assert normalise_phone("+91-98765-43210") == "+919876543210"
    h = phone_hash("9876543210", FAST_SETTINGS)
    assert len(h) == 64 and "9876543210" not in h
    assert h == phone_hash("+919876543210", FAST_SETTINGS)  # same number, same hash
    with pytest.raises(ValueError):
        normalise_phone("12345")


def test_tokens_roundtrip_and_type_check() -> None:
    access, _ = create_token("u_1", "access", FAST_SETTINGS)
    refresh, claims = create_token("u_1", "refresh", FAST_SETTINGS)
    assert decode_token(access, "access", FAST_SETTINGS).user_id == "u_1"
    assert decode_token(refresh, "refresh", FAST_SETTINGS).jti == claims.jti
    with pytest.raises(InvalidToken, match="expected a refresh token"):
        decode_token(access, "refresh", FAST_SETTINGS)
    with pytest.raises(InvalidToken, match="invalid token"):
        decode_token(access + "x", "access", FAST_SETTINGS)
    other = Settings(_env_file=None, jwt_secret="another-secret-" + "y" * 32)
    with pytest.raises(InvalidToken, match="invalid token"):
        decode_token(access, "access", other)


def test_expired_token_rejected() -> None:
    past = datetime.now(UTC) - timedelta(minutes=1)
    token = jwt.encode(
        {"sub": "u_1", "type": "access", "jti": "x", "exp": int(past.timestamp())},
        FAST_SETTINGS.jwt_secret,
        algorithm=ALGORITHM,
    )
    with pytest.raises(InvalidToken, match="expired"):
        decode_token(token, "access", FAST_SETTINGS)


def test_access_token_lifetime_is_15_minutes() -> None:
    _, claims = create_token("u_1", "access", FAST_SETTINGS)
    assert (
        timedelta(minutes=14, seconds=55)
        < claims.expires_at - datetime.now(UTC)
        <= timedelta(minutes=15)
    )


# ------------------------------------------------------------------ login flow (docker)


def test_login_with_demo_otp_creates_user_and_tokens(client: TestClient) -> None:
    phone = fresh_phone()
    r = client.post("/v1/auth/otp/request", json={"phone": phone})
    assert r.json() == {"sent": True, "demo": True, "expires_in_s": 300}

    body = login(client, phone)
    assert body["token_type"] == "bearer" and body["expires_in"] == 900
    assert body["user"]["is_new"] is True and body["user"]["id"].startswith("u_")
    assert body["user"]["language"] == "en"

    again = login(client, phone)  # same phone -> same user, not new
    assert again["user"]["id"] == body["user"]["id"] and again["user"]["is_new"] is False

    me = client.get("/v1/me/preferences", headers=auth(body["access_token"]))
    assert me.status_code == 200


def test_wrong_otp_rejected(client: TestClient) -> None:
    phone = fresh_phone()
    client.post("/v1/auth/otp/request", json={"phone": phone})
    r = client.post("/v1/auth/otp/verify", json={"phone": phone, "otp": "000000"})
    assert r.status_code == 401
    assert r.json()["error"] == {"code": "unauthorized", "message": "wrong or expired OTP"}


def test_bad_phone_rejected(client: TestClient) -> None:
    r = client.post("/v1/auth/otp/request", json={"phone": "12345abcde"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_invalid_token_rejected(client: TestClient) -> None:
    r = client.get("/v1/me/preferences")
    assert r.status_code == 401
    assert r.json()["error"] == {"code": "unauthorized", "message": "missing bearer token"}
    r = client.get("/v1/me/preferences", headers=auth("not.a.token"))
    assert r.status_code == 401 and r.json()["error"]["message"] == "invalid token"
    forged, _ = create_token("u_forged", "access", FAST_SETTINGS)  # other secret
    r = client.get("/v1/me/preferences", headers=auth(forged))
    assert r.status_code == 401
    refresh_as_access = login(client)["refresh_token"]
    r = client.get("/v1/me/preferences", headers=auth(refresh_as_access))
    assert r.status_code == 401 and "expected a access token" in r.json()["error"]["message"]


def test_refresh_rotates_and_revokes_old_token(client: TestClient) -> None:
    body = login(client)
    r = client.post("/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
    assert r.status_code == 200
    new = r.json()
    assert new["user"]["id"] == body["user"]["id"] and new["user"]["is_new"] is False
    assert new["refresh_token"] != body["refresh_token"]
    # old refresh token is dead, new one works
    r = client.post("/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
    assert r.status_code == 401 and "revoked" in r.json()["error"]["message"]
    assert client.get("/v1/me/preferences", headers=auth(new["access_token"])).status_code == 200


# ------------------------------------------------------------------ config and preferences


def test_config_is_public_and_complete(client: TestClient) -> None:
    r = client.get("/v1/config")
    assert r.status_code == 200
    cfg = r.json()
    assert cfg["show_p_on_time"] is False  # CALIBRATED_P_ON_TIME=false
    assert cfg["voice_enabled"] is False and cfg["demo_mode"] is True
    assert set(cfg["default_weights"]) == {"time", "cost", "safety", "crowd", "walk", "on_time"}
    assert sum(cfg["default_weights"].values()) == pytest.approx(1.0)
    assert cfg["default_max_walk_m"] == 800
    assert cfg["languages"] == ["en", "hi", "mr"]
    cities = {c["id"]: c for c in cfg["cities"]}
    assert set(cities) == {"pune", "mumbai", "nashik"}
    pune = cities["pune"]
    assert pune["id_prefix"] == "PUN"
    assert pune["bbox"]["min_lat"] < 18.52 < pune["bbox"]["max_lat"]
    assert pune["bbox"]["min_lon"] < 73.85 < pune["bbox"]["max_lon"]


def test_preferences_defaults_then_update(client: TestClient) -> None:
    token = login(client)["access_token"]
    r = client.get("/v1/me/preferences", headers=auth(token))
    assert r.json() == {
        "weights": {
            "time": 0.25,
            "cost": 0.2,
            "safety": 0.15,
            "crowd": 0.15,
            "walk": 0.15,
            "on_time": 0.1,
        },
        "max_walk_m": 800,
        "language": "en",
        "night_mode": "auto",
        "voice_replies": False,
    }
    update = {
        "weights": {
            "time": 0.1,
            "cost": 0.1,
            "safety": 0.4,
            "crowd": 0.1,
            "walk": 0.2,
            "on_time": 0.1,
        },
        "max_walk_m": 500,
        "language": "mr",
        "night_mode": "on",
        "voice_replies": True,
    }
    r = client.put("/v1/me/preferences", headers=auth(token), json=update)
    assert r.status_code == 200, r.text
    assert r.json() == update
    assert client.get("/v1/me/preferences", headers=auth(token)).json() == update
    # partial update keeps the rest
    r = client.put("/v1/me/preferences", headers=auth(token), json={"max_walk_m": 300})
    assert r.json() == {**update, "max_walk_m": 300}


def test_preferences_weights_validation(client: TestClient) -> None:
    token = login(client)["access_token"]
    base = {"time": 0.2, "cost": 0.2, "safety": 0.2, "crowd": 0.2, "walk": 0.1, "on_time": 0.1}

    r = client.put(
        "/v1/me/preferences", headers=auth(token), json={"weights": {**base, "comfort": 0.0}}
    )
    assert r.status_code == 422 and "comfort" in r.json()["error"]["message"]

    missing = {k: v for k, v in base.items() if k != "on_time"}
    r = client.put("/v1/me/preferences", headers=auth(token), json={"weights": missing})
    assert r.status_code == 422 and "on_time" in r.json()["error"]["message"]

    r = client.put(
        "/v1/me/preferences", headers=auth(token), json={"weights": {**base, "on_time": 0.3}}
    )
    assert r.status_code == 422 and "sum to 1" in r.json()["error"]["message"]

    nearly = {**base, "on_time": 0.1 + 5e-7}  # within 1e-6: normalised, accepted
    r = client.put("/v1/me/preferences", headers=auth(token), json={"weights": nearly})
    assert r.status_code == 200 and sum(r.json()["weights"].values()) == pytest.approx(
        1.0, abs=1e-9
    )

    r = client.put("/v1/me/preferences", headers=auth(token), json={"night_mode": "dark"})
    assert r.status_code == 422
    r = client.put("/v1/me/preferences", headers=auth(token), json={"language": "fr"})
    assert r.status_code == 422
    r = client.put("/v1/me/preferences", headers=auth(token), json={"theme": "x"})
    assert r.status_code == 422  # unknown field


def test_preferences_require_auth(client: TestClient) -> None:
    assert client.put("/v1/me/preferences", json={"max_walk_m": 300}).status_code == 401


# ------------------------------------------------------------------ rate limit


def test_rate_limit_returns_429_in_error_format(client: TestClient) -> None:
    LIMIT_CLOCK.now = datetime(2026, 11, 14, 23, 20, 59, tzinfo=UTC)  # all 7 calls: same minute
    token = login(client)["access_token"]
    statuses = [client.get("/v1/_rate_limited", headers=auth(token)).status_code for _ in range(6)]
    assert statuses == [200, 200, 200, 200, 200, 429]
    r = client.get("/v1/_rate_limited", headers=auth(token))
    assert r.status_code == 429
    body = r.json()
    assert body["error"]["code"] == "rate_limited"
    assert "per minute" in body["error"]["message"]
    assert body["request_id"].startswith("req_")
    # another user is not affected
    other = login(client)["access_token"]
    assert client.get("/v1/_rate_limited", headers=auth(other)).status_code == 200


def test_rate_limit_window_resets_in_the_next_minute(client: TestClient) -> None:
    LIMIT_CLOCK.now = datetime(2026, 11, 14, 23, 20, 59, tzinfo=UTC)
    token = login(client)["access_token"]
    statuses = [client.get("/v1/_rate_limited", headers=auth(token)).status_code for _ in range(6)]
    assert statuses[-1] == 429
    LIMIT_CLOCK.now = datetime(2026, 11, 14, 23, 21, 0, tzinfo=UTC)  # one second later
    assert client.get("/v1/_rate_limited", headers=auth(token)).status_code == 200


def test_rate_limiter_keys_on_the_clocks_minute() -> None:
    """No services: an in-memory Redis shows the key and the 60 s expiry."""
    import asyncio

    class MemoryRedis:
        def __init__(self) -> None:
            self.counts: dict[str, int] = {}
            self.expiry: dict[str, int] = {}

        async def incr(self, key: str) -> int:
            self.counts[key] = self.counts.get(key, 0) + 1
            return self.counts[key]

        async def expire(self, key: str, seconds: int) -> None:
            self.expiry[key] = seconds

    class U:
        id = "u_x"

    memory = MemoryRedis()
    clock = FrozenClock(datetime(2026, 11, 14, 17, 50, 59, tzinfo=IST))  # 12:20:59 UTC
    limiter = RateLimiter(limit=1, clock=clock)
    asyncio.run(limiter(U(), memory, FAST_SETTINGS))  # type: ignore[arg-type]
    with pytest.raises(RateLimitedError):
        asyncio.run(limiter(U(), memory, FAST_SETTINGS))  # type: ignore[arg-type]
    assert memory.counts == {"rate:u_x:202611141220": 2}  # UTC minute, whatever the clock's zone
    assert memory.expiry == {"rate:u_x:202611141220": 60}


def test_rate_limiter_fails_open_when_redis_is_down() -> None:
    app = FastAPI()

    class BrokenRedis:
        async def incr(self, key: str) -> int:
            raise ConnectionError("redis down")

    app.state.redis = BrokenRedis()
    limiter = RateLimiter(limit=1)
    # Call the dependency body directly with a stand-in user; it must not raise.
    import asyncio

    class U:
        id = "u_x"

    asyncio.run(limiter(U(), app.state.redis, FAST_SETTINGS))  # type: ignore[arg-type]
