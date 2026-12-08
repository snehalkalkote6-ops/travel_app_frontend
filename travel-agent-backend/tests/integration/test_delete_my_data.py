"""DELETE /v1/me ("Delete my data", DPDP) and the consent note in /v1/config, on docker services.

One user gets every kind of data (preferences, device token, plan, booking, alert, rating, crowd
tap, voice upload, refresh token); DELETE /v1/me must remove all of it except what carries no user
id (crowd_feedback, route_choices). Skipped without docker.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import get_clock
from app.api.routes_chat import PlanClients, get_plan_clients
from app.data import db
from app.data.models import (
    Alert,
    Booking,
    CrowdFeedback,
    DeviceToken,
    PlanRequest,
    PlanResult,
    RouteChoice,
    TripRating,
    User,
    UserPreferences,
)
from app.main import create_app
from tests.integration.test_booking import SETTINGS, START, Clock, book, plan
from tests.plan_story import StoryOtp, stub_models
from tests.unit.test_language_services import wav_bytes

ROOT = Path(__file__).resolve().parents[2]

TOKEN = "test-service-token-0123456789abcdef"


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[tuple[TestClient, Clock, Path]]:
    cfg = SETTINGS.model_copy(update={"internal_service_token": TOKEN, "voice_enabled": True,
                                      "voice_dir": str(tmp_path)})  # fmt: skip
    app = create_app(cfg)
    app.dependency_overrides[get_plan_clients] = lambda: PlanClients(
        otp=StoryOtp().client(), models=stub_models()
    )
    clock = Clock()
    app.dependency_overrides[get_clock] = lambda: clock
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        yield c, clock, tmp_path


@pytest.fixture
async def live_db() -> AsyncIterator[AsyncEngine]:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    yield engine
    await engine.dispose()


def signup(c: TestClient) -> tuple[dict[str, str], str, str]:
    """(auth header, refresh token, user id) of a fresh demo user."""
    phone = "+919" + str(uuid.uuid4().int)[:9]
    assert c.post("/v1/auth/otp/request", json={"phone": phone}).status_code == 200
    tokens = c.post("/v1/auth/otp/verify", json={"phone": phone, "otp": SETTINGS.demo_otp}).json()
    header = {"Authorization": f"Bearer {tokens['access_token']}"}
    return header, tokens["refresh_token"], tokens["user"]["id"]


async def count(engine: AsyncEngine, query: Any) -> int:
    async with engine.connect() as conn:
        return int(await conn.scalar(select(func.count()).select_from(query.subquery())) or 0)


async def test_delete_my_data_removes_every_user_row(
    setup: tuple[TestClient, Clock, Path], live_db: AsyncEngine
) -> None:
    c, clock, voice_dir = setup
    user, refresh, user_id = signup(c)

    # --- every kind of data
    assert c.put("/v1/me/preferences", json={"max_walk_m": 600}, headers=user).status_code == 200
    fixture = ROOT / "tests/fixtures/api/device_token_request.json"
    token_body = json.loads(fixture.read_text("utf-8"))
    r = c.put("/v1/me/device-token", json=token_body, headers=user)  # the app's fixture (C9)
    assert r.status_code == 204 and r.content == b""
    planned = plan(c, user)
    request_id = planned["request_id"]
    booking_id = book(c, user, planned).json()["booking_id"]
    clock.now = START + timedelta(minutes=2)
    event = {"type": "delay", "route_id": "PUN:125", "delay_min": 12}
    assert c.post(
        "/internal/live-events", json=event, headers={"X-Service-Token": TOKEN}
    ).is_success
    tap = {"route_id": "PUN:125", "stop_id": "PUN:S_2231", "time": START.isoformat(),
           "crowd": "Standing", "could_board": True}  # fmt: skip
    rating = {"booking_id": booking_id, "stars": 4}
    assert c.post("/v1/feedback", json={"feedback": tap, "rating": rating},
                  headers=user).status_code == 200  # fmt: skip
    upload = c.post("/v1/voice/upload", files={"file": ("a.wav", wav_bytes(), "audio/wav")},
                    headers=user)  # fmt: skip
    assert upload.status_code == 200, upload.text
    voice_files = list(voice_dir.glob("v_*"))
    assert len(voice_files) == 1

    mine = {
        "users": select(User.id).where(User.id == user_id),
        "preferences": select(UserPreferences.user_id).where(UserPreferences.user_id == user_id),
        "device_tokens": select(DeviceToken.user_id).where(DeviceToken.user_id == user_id),
        "plan_requests": select(PlanRequest.request_id).where(PlanRequest.user_id == user_id),
        "plan_results": select(PlanResult.request_id).where(PlanResult.request_id == request_id),
        "bookings": select(Booking.booking_id).where(Booking.user_id == user_id),
        "alerts": select(Alert.id).where(Alert.booking_id == booking_id),
        "trip_ratings": select(TripRating.id).where(TripRating.booking_id == booking_id),
    }
    before = {name: await count(live_db, q) for name, q in mine.items()}
    assert all(n >= 1 for n in before.values()), before
    choices = select(RouteChoice.id).where(RouteChoice.request_id == request_id)
    taps = select(CrowdFeedback.id)
    taps_before = await count(live_db, taps)

    # --- delete
    r = c.delete("/v1/me", headers=user)
    assert r.status_code == 200, r.text
    removed = r.json()["removed"]
    assert r.json()["deleted"] is True
    schema = json.loads((ROOT / "contracts/agents/delete_me_response.json").read_text("utf-8"))
    assert not list(Draft202012Validator(schema).iter_errors(r.json()))  # C9 contract
    assert removed["bookings"] == 1 and removed["plan_requests"] == 1 and removed["alerts"] == 1
    assert removed["voice_files"] == 1 and removed["sessions"] == 1

    after = {name: await count(live_db, q) for name, q in mine.items()}
    assert after == dict.fromkeys(mine, 0), after
    assert not any(f.exists() for f in voice_files)
    # kept: no user id in them
    assert await count(live_db, choices) == 1
    assert await count(live_db, taps) >= taps_before

    # --- the old tokens are dead
    assert c.get("/v1/me/preferences", headers=user).status_code == 401
    assert c.post("/v1/auth/refresh", json={"refresh_token": refresh}).status_code == 401
    assert c.delete("/v1/me", headers=user).status_code == 401


def test_delete_my_data_needs_a_token(setup: tuple[TestClient, Clock, Path]) -> None:
    c, _, _ = setup
    assert c.delete("/v1/me").status_code == 401


def test_config_carries_the_consent_note(setup: tuple[TestClient, Clock, Path]) -> None:
    c, _, _ = setup
    privacy = c.get("/v1/config").json()["privacy"]
    assert privacy["delete_endpoint"] == "DELETE /v1/me" and privacy["notice_version"]
    assert set(privacy["notice"]) == {"en", "hi", "mr"}
    assert "only as a one-way hash" in privacy["notice"]["en"]
    assert "24 hours" in privacy["notice"]["en"] and "90 days" in privacy["notice"]["en"]
