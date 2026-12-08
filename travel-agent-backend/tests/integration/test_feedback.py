"""POST /v1/feedback: Bearer token required, 20 calls per hour per user, rows without a user id.

Validation failures never touch the database (the user and the limiter are overridden with fakes
there). The happy paths and the limit run against the real docker Postgres and Redis (migrated
with alembic) with a real login, and are skipped when the services are not reachable."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import FEEDBACK_PER_HOUR, RateLimiter, feedback_rate_limit, get_current_user
from app.core.config import Settings
from app.data import db
from app.data.models import Booking, CrowdFeedback, TripRating, User
from app.main import create_app
from app.schemas.common import IST

SETTINGS = Settings()  # defaults + this machine's services (tests/settings_env.py)

VALID_TAP: dict[str, Any] = {
    "route_id": "PUN:125",
    "stop_id": "PUN:S_2231",
    "time": "2026-11-10T08:12:00+05:30",
    "crowd": "Standing",
    "could_board": True,
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    """No database: a fake user and no rate limit, for the validation tests."""
    app = create_app(SETTINGS)
    app.dependency_overrides[get_current_user] = lambda: User(id="u_fake", phone_hash="x")
    app.dependency_overrides[feedback_rate_limit] = lambda: None
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(scope="module")
def authed() -> Iterator[TestClient]:
    """A real login (demo OTP) on the docker services; the limiter's clock stands still."""
    app = create_app(SETTINGS)
    frozen = datetime(2026, 11, 15, 10, 59, 59, tzinfo=UTC)  # last second of an hour window
    app.dependency_overrides[feedback_rate_limit] = RateLimiter(
        FEEDBACK_PER_HOUR, scope="feedback", clock=lambda: frozen, per="hour", what="feedback"
    )
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        c.headers.update(login(c))
        yield c


def login(c: TestClient) -> dict[str, str]:
    """Authorization header of a fresh demo user."""
    phone = "+919" + str(uuid.uuid4().int)[:9]
    assert c.post("/v1/auth/otp/request", json={"phone": phone}).status_code == 200
    r = c.post("/v1/auth/otp/verify", json={"phone": phone, "otp": SETTINGS.demo_otp})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
async def live_db() -> AsyncIterator[AsyncEngine]:
    """A throwaway (unpooled) engine on the test's own event loop for verification queries."""
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    async with engine.connect() as conn:
        migrated = await conn.scalar(
            text("select to_regclass('public.crowd_feedback') is not null")
        )
    if not migrated:
        await engine.dispose()
        pytest.skip("database not migrated: python -m alembic upgrade head")
    try:
        yield engine
    finally:
        await engine.dispose()


# ------------------------------------------------------------------ validation (no DB)


def test_invalid_crowd_value_is_rejected(client: TestClient) -> None:
    r = client.post("/v1/feedback", json={"feedback": {**VALID_TAP, "crowd": "Full"}})
    assert r.status_code == 422
    body = r.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["message"].startswith("feedback.crowd:")
    assert body["request_id"].startswith("req_")


@pytest.mark.parametrize("bad_id", ["125", "DEL:125", "pun:125", "PUN:"])
def test_wrong_route_prefix_is_rejected(client: TestClient, bad_id: str) -> None:
    r = client.post("/v1/feedback", json={"feedback": {**VALID_TAP, "route_id": bad_id}})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert "feedback.route_id" in r.json()["error"]["message"]


def test_route_and_stop_in_different_cities_is_rejected(client: TestClient) -> None:
    r = client.post("/v1/feedback", json={"feedback": {**VALID_TAP, "stop_id": "MUM:S_1"}})
    assert r.status_code == 422
    assert "different cities" in r.json()["error"]["message"]


def test_empty_body_is_rejected(client: TestClient) -> None:
    r = client.post("/v1/feedback", json={})
    assert r.status_code == 422
    assert "feedback, rating or both" in r.json()["error"]["message"]


def test_rating_out_of_range_is_rejected(client: TestClient) -> None:
    r = client.post("/v1/feedback", json={"rating": {"booking_id": "b_1", "stars": 6}})
    assert r.status_code == 422
    assert "rating.stars" in r.json()["error"]["message"]


def test_user_id_in_body_is_rejected_not_stored(client: TestClient) -> None:
    """The contract has no user field anywhere in a feedback tap; an extra key is a 422."""
    r = client.post("/v1/feedback", json={"feedback": {**VALID_TAP, "user_id": "u_102"}})
    assert r.status_code == 422


# ------------------------------------------------------------------ auth and limit (R4)


def test_feedback_without_a_token_is_401() -> None:
    with TestClient(create_app(SETTINGS), raise_server_exceptions=False) as c:
        r = c.post("/v1/feedback", json={"feedback": VALID_TAP})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_feedback_is_limited_to_20_calls_per_hour_per_user(authed: TestClient) -> None:
    # a rating for a booking that does not exist: counted by the limiter, nothing is written
    body = {"rating": {"booking_id": "b_missing", "stars": 4}}
    me = login(authed)  # own user: the module's user keeps its quota for the other tests
    statuses = [authed.post("/v1/feedback", json=body, headers=me).status_code for _ in range(21)]
    assert statuses == [404] * FEEDBACK_PER_HOUR + [429]
    r = authed.post("/v1/feedback", json=body, headers=me)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited"
    assert "20 feedback calls per hour" in r.json()["error"]["message"]
    assert authed.post("/v1/feedback", json=body).status_code == 404  # another user: not limited


# ------------------------------------------------------------------ writes (docker Postgres)


async def test_valid_feedback_is_stored_without_user_id(
    authed: TestClient, live_db: AsyncEngine
) -> None:
    route_id = f"PUN:T_{uuid.uuid4().hex[:8]}"  # unique route so the row can be found and removed
    r = authed.post("/v1/feedback", json={"feedback": {**VALID_TAP, "route_id": route_id}})
    assert r.status_code == 200
    assert r.json() == {"feedback_saved": True}

    async with db.make_sessionmaker(live_db)() as session:
        row = await session.scalar(select(CrowdFeedback).where(CrowdFeedback.route_id == route_id))
        assert row is not None
        assert row.city == "pune"  # from the PUN: prefix
        assert row.stop_id == "PUN:S_2231"
        assert row.crowd == "Standing" and row.could_board is True
        assert row.time == datetime.fromisoformat("2026-11-10T08:12:00+05:30")
        assert not hasattr(row, "user_id")  # the table has no such column by design
        await session.delete(row)
        await session.commit()


async def test_rating_for_unknown_booking_is_404(authed: TestClient, live_db: AsyncEngine) -> None:
    r = authed.post("/v1/feedback", json={"rating": {"booking_id": "b_missing", "stars": 4}})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


async def test_feedback_with_rating_writes_both(authed: TestClient, live_db: AsyncEngine) -> None:
    booking_id = f"b_{uuid.uuid4().hex[:8]}"
    route_id = f"PUN:T_{uuid.uuid4().hex[:8]}"
    now = datetime.now(IST)
    async with db.make_sessionmaker(live_db)() as session:
        session.add(
            Booking(
                booking_id=booking_id,
                request_id="r_test",
                journey_id="j_001",
                status="confirmed",
                total_cost_inr=35,
                qr_payload=f"TKT|{booking_id}|j_001",
                valid_from=now,
                valid_to=now + timedelta(hours=2),
            )
        )
        await session.commit()

    try:
        r = authed.post(
            "/v1/feedback",
            json={
                "feedback": {**VALID_TAP, "route_id": route_id},
                "rating": {"booking_id": booking_id, "stars": 5},
            },
        )
        assert r.status_code == 200
        assert r.json() == {"feedback_saved": True, "rating_saved": True}
        async with db.make_sessionmaker(live_db)() as session:
            stars = await session.scalar(
                select(TripRating.stars).where(TripRating.booking_id == booking_id)
            )
            assert stars == 5
    finally:
        async with db.make_sessionmaker(live_db)() as session:
            await session.execute(
                text("delete from crowd_feedback where route_id = :r"), {"r": route_id}
            )
            await session.execute(
                text("delete from bookings where booking_id = :b"), {"b": booking_id}
            )
            await session.commit()
