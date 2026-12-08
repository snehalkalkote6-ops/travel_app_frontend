"""POST /v1/book, GET /v1/bookings, GET /v1/bookings/{id} on the docker Postgres (Agent 8).

A real login (demo OTP) and a real POST /v1/plan (the story's fake OTP and stub models) come
first; the server clock is a dependency the tests move forward (plan expiry, departed journey).
Skipped when the docker services are not reachable.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import get_clock
from app.api.routes_chat import PlanClients, get_plan_clients
from app.core.config import Settings, get_settings
from app.data import db
from app.data.models import Booking, RouteChoice
from app.main import create_app
from tests.plan_story import NOW, SLIDERS, StoryOtp, plan_body_json, stub_models

SETTINGS = Settings()  # defaults + this machine's services (tests/settings_env.py)
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts" / "agents"
START = datetime.fromisoformat(NOW)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def setup() -> Iterator[tuple[TestClient, Clock]]:
    app = create_app(SETTINGS)
    app.dependency_overrides[get_plan_clients] = lambda: PlanClients(
        otp=StoryOtp().client(), models=stub_models()
    )
    clock = Clock()
    app.dependency_overrides[get_clock] = lambda: clock
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        yield c, clock


@pytest.fixture
async def live_db() -> AsyncIterator[AsyncEngine]:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    yield engine
    await engine.dispose()


def login(c: TestClient) -> dict[str, str]:
    phone = "+919" + str(uuid.uuid4().int)[:9]
    assert c.post("/v1/auth/otp/request", json={"phone": phone}).status_code == 200
    r = c.post("/v1/auth/otp/verify", json={"phone": phone, "otp": SETTINGS.demo_otp})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def plan(c: TestClient, user: dict[str, str]) -> dict[str, Any]:
    r = c.post("/v1/plan", json=plan_body_json(f"r_bk_{uuid.uuid4().hex[:8]}"), headers=user)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    assert body["status"] == "ok" and body["recommendations"]
    return body


def book(c: TestClient, user: dict[str, str], planned: dict[str, Any], rank: int = 1,
         **extra: Any) -> Any:  # fmt: skip
    journey_id = planned["recommendations"][rank - 1]["journey"]["journey_id"]
    body = {"request_id": planned["request_id"], "journey_id": journey_id, "passengers": 1,
            "payment_mode": "demo", **extra}  # fmt: skip
    return c.post("/v1/book", json=body, headers=user)


def assert_contract(name: str, data: Any) -> None:
    schema = json.loads((CONTRACTS / name).read_text(encoding="utf-8"))
    errors = [e.message for e in Draft202012Validator(schema).iter_errors(data)]
    assert not errors, errors


# --------------------------------------------------------------------------- book after plan


async def test_book_after_plan(setup: tuple[TestClient, Clock], live_db: AsyncEngine) -> None:
    c, _ = setup
    user = login(c)
    planned = plan(c, user)
    rec = planned["recommendations"][0]  # the story ranks one journey (the rest break limits)
    r = book(c, user, planned, rank=1, passengers=2, user_id="u_someone_else")

    assert r.status_code == 200, r.text
    ticket = r.json()
    assert_contract("booking_response.json", ticket)
    journey = rec["journey"]
    booking_id = ticket["booking_id"]
    assert booking_id.startswith("b_") and ticket["status"] == "confirmed" and ticket["is_demo"]
    assert ticket["ticket"]["qr_payload"] == f"TKT|{booking_id}|{journey['journey_id']}"
    depart = datetime.fromisoformat(journey["legs"][0]["depart"])
    arrive = datetime.fromisoformat(journey["legs"][-1]["arrive"])
    assert datetime.fromisoformat(ticket["ticket"]["valid_from"]) == depart - timedelta(minutes=10)
    assert datetime.fromisoformat(ticket["ticket"]["valid_to"]) == arrive + timedelta(minutes=60)
    assert ticket["request_id"] == planned["request_id"] and "journey" not in ticket

    async with live_db.connect() as conn:
        row = (await conn.execute(select(Booking).where(Booking.booking_id == booking_id))).one()
        choices = (
            await conn.execute(
                select(RouteChoice).where(RouteChoice.request_id == planned["request_id"])
            )
        ).all()
    assert row.user_id is not None and row.passengers == 2  # the token's user, not the body's
    assert row.user_id != "u_someone_else"
    assert row.journey["journey_id"] == journey["journey_id"]  # kept beyond the 24 h plan
    assert len(choices) == 1
    choice = choices[0]
    assert (choice.chosen_journey_id, choice.rank_position) == (journey["journey_id"], 1)
    assert choice.weights == pytest.approx(SLIDERS)


async def test_route_choices_has_no_user_id_column(live_db: AsyncEngine) -> None:
    async with live_db.connect() as conn:
        columns = set(
            await conn.scalars(
                text(
                    "select column_name from information_schema.columns "
                    "where table_name = 'route_choices'"
                )
            )
        )
    assert columns == {"id", "request_id", "chosen_journey_id", "rank_position", "weights",
                       "created_at"}  # fmt: skip
    assert not {c for c in columns if "user" in c}


async def test_a_retried_tap_returns_the_same_booking(
    setup: tuple[TestClient, Clock], live_db: AsyncEngine
) -> None:
    c, _ = setup
    user = login(c)
    planned = plan(c, user)
    first, again = book(c, user, planned), book(c, user, planned)
    assert first.status_code == again.status_code == 200
    assert first.json()["booking_id"] == again.json()["booking_id"]
    async with live_db.connect() as conn:
        count = await conn.scalar(
            select(func.count())
            .select_from(RouteChoice)
            .where(RouteChoice.request_id == planned["request_id"])
        )
    assert count == 1


def test_history_and_ticket_of_the_logged_in_user(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user = login(c)
    planned = plan(c, user)
    booking_id = book(c, user, planned).json()["booking_id"]

    history = c.get("/v1/bookings", headers=user)
    assert history.status_code == 200
    assert_contract("bookings_list.json", history.json())
    (item,) = history.json()["bookings"]
    assert item["booking_id"] == booking_id and item["has_feedback"] is False
    assert item["route_summary"].startswith("Walk ") and " > Bus " in item["route_summary"]

    detail = c.get(f"/v1/bookings/{booking_id}", headers=user)
    assert detail.status_code == 200
    assert_contract("booking_response.json", detail.json())
    assert (
        detail.json()["journey"]["journey_id"]
        == planned["recommendations"][0]["journey"]["journey_id"]
    )

    # after the trip the ticket is shown as completed, and the journey is still there
    clock.now = START + timedelta(days=3)
    later = c.get(f"/v1/bookings/{booking_id}", headers=user).json()
    assert later["status"] == "completed" and later["journey"]


def test_another_users_booking_is_404(setup: tuple[TestClient, Clock]) -> None:
    c, _ = setup
    owner, other = login(c), login(c)
    planned = plan(c, owner)
    booking_id = book(c, owner, planned).json()["booking_id"]

    r = c.get(f"/v1/bookings/{booking_id}", headers=other)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert c.get("/v1/bookings", headers=other).json() == {"bookings": []}
    assert c.get("/v1/bookings/b_does_not_exist", headers=owner).status_code == 404
    # nor can the other user book on the owner's plan
    stolen = book(c, other, planned)
    assert stolen.status_code == 404 and stolen.json()["error"]["code"] == "not_found"


# --------------------------------------------------------------------------- refusals


def test_book_after_expiry_is_404(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user = login(c)
    planned = plan(c, user)
    clock.now = START + timedelta(hours=24, minutes=1)  # plan_results keep a plan for 24 h
    r = book(c, user, planned)
    assert r.status_code == 404 and r.json()["error"]["code"] == "plan_expired"


def test_a_journey_that_has_ended_cannot_be_booked(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user = login(c)
    planned = plan(c, user)
    clock.now = START + timedelta(hours=4)  # the plan is still stored; the 08:xx trip is over
    r = book(c, user, planned)
    assert r.status_code == 410 and r.json()["error"]["code"] == "journey_departed"


def test_unknown_plan_or_journey_is_404(setup: tuple[TestClient, Clock]) -> None:
    c, _ = setup
    user = login(c)
    planned = plan(c, user)
    body = {"request_id": planned["request_id"], "journey_id": "j_not_in_plan"}
    assert c.post("/v1/book", json=body, headers=user).status_code == 404
    body = {"request_id": "r_never_planned", "journey_id": "j_001"}
    assert c.post("/v1/book", json=body, headers=user).status_code == 404


def test_payment_mode_must_be_demo_and_a_token_is_needed(setup: tuple[TestClient, Clock]) -> None:
    c, _ = setup
    user = login(c)
    body = {"request_id": "r_x", "journey_id": "j_001", "payment_mode": "card"}
    assert c.post("/v1/book", json=body, headers=user).status_code == 422
    assert c.post("/v1/book", json={"request_id": "r_x", "journey_id": "j"}).status_code == 401
    assert c.get("/v1/bookings").status_code == 401


def test_without_demo_mode_no_ticket_is_issued(setup: tuple[TestClient, Clock]) -> None:
    c, _ = setup
    user = login(c)
    planned = plan(c, user)
    app = c.app
    app.dependency_overrides[get_settings] = lambda: SETTINGS.model_copy(  # type: ignore[attr-defined]
        update={"demo_mode": False}
    )
    r = book(c, user, planned)
    assert r.status_code == 503 and r.json()["error"]["code"] == "booking_unavailable"
