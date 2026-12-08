"""POST /v1/plan behaviour (Backend Guide sections 6 and 15, API row): auth, clock check, safe
retry, ownership of a request_id, and the stored plan_requests / plan_results / model_call_log
rows. Docker Postgres and Redis needed (skipped otherwise); OTP and models are the story fakes
from tests/plan_story.py."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.deps import get_clock
from app.api.routes_chat import PlanClients, get_plan_clients
from app.core.config import Settings
from app.core.security import decode_token
from app.data import db
from app.data.models import ModelCallLog
from app.data.models import PlanRequest as PlanRequestRow
from app.data.models import PlanResult as PlanResultRow
from app.main import create_app
from app.schemas.common import NIGHT_WEIGHTS
from app.schemas.response import FinalResponse
from tests.plan_story import NOW, SLIDERS, StoryOtp, plan_body_json, stub_models

SETTINGS = Settings()
FROZEN = datetime.fromisoformat(NOW)


class Fakes:
    """What the app's clients dependency hands out; tests swap the OTP (e.g. down)."""

    def __init__(self) -> None:
        self.otp = StoryOtp()

    def clients(self) -> PlanClients:
        return PlanClients(otp=self.otp.client(), models=stub_models())


@pytest.fixture(scope="module")
def fakes() -> Fakes:
    return Fakes()


@pytest.fixture(scope="module")
def client(fakes: Fakes) -> Iterator[TestClient]:
    app = create_app(SETTINGS)
    app.dependency_overrides[get_plan_clients] = fakes.clients
    app.dependency_overrides[get_clock] = lambda: lambda: FROZEN
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        yield c


@pytest.fixture(autouse=True)
def otp_up(fakes: Fakes) -> None:
    fakes.otp = StoryOtp()


def login(client: TestClient) -> tuple[dict[str, str], str]:
    phone = "+919" + str(uuid.uuid4().int)[:9]
    assert client.post("/v1/auth/otp/request", json={"phone": phone}).status_code == 200
    r = client.post("/v1/auth/otp/verify", json={"phone": phone, "otp": SETTINGS.demo_otp})
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, decode_token(token, "access", SETTINGS).user_id


@pytest.fixture(scope="module")
def user(client: TestClient) -> tuple[dict[str, str], str]:
    return login(client)


def new_id() -> str:
    return f"r_t{uuid.uuid4().hex[:8]}"


def rows(request_id: str) -> tuple[PlanRequestRow | None, PlanResultRow | None, int]:
    async def load() -> tuple[PlanRequestRow | None, PlanResultRow | None, int]:
        engine = db.make_engine(SETTINGS.database_url, pooled=False)
        try:
            async with db.make_sessionmaker(engine)() as session:
                req = await session.get(PlanRequestRow, request_id)
                res = await session.get(PlanResultRow, request_id)
                calls = await session.scalar(
                    select(func.count()).where(ModelCallLog.request_id == request_id)
                )
                return req, res, int(calls or 0)
        finally:
            await engine.dispose()

    return asyncio.run(load())


def plan(client: TestClient, headers: dict[str, str], body: dict[str, Any]) -> Any:
    return client.post("/v1/plan", json=body, headers=headers)


# --------------------------------------------------------------------------- happy path + storage


def test_plan_stores_request_result_and_model_calls(
    client: TestClient, user: tuple[dict[str, str], str]
) -> None:
    headers, user_id = user
    rid = new_id()
    body = plan_body_json(rid, user_id="u_somebody_else")  # ignored: the token decides
    r = plan(client, headers, body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "ok" and data["request_id"] == rid

    req, res, calls = rows(rid)
    assert req is not None and res is not None
    assert req.user_id == user_id
    assert req.status == "ok" and req.input_type == "form" and req.language == "en"
    assert req.latency_ms == data["latency_ms"] and req.warnings == data["warnings"]
    assert req.parsed_request is not None
    assert req.parsed_request["weights"] == SLIDERS  # the sliders, not the app defaults
    assert req.parsed_request["constraints"]["max_walk_m"] == 500
    assert res.response == data
    best = data["recommendations"][0]["journey"]["journey_id"]
    assert best in res.journeys and any(j.endswith("-auto_last") for j in res.journeys)
    assert res.expires_at - FROZEN == timedelta(hours=24)
    assert calls >= 5  # crowd, delay, eta, safety, fare, lastmile, rank ... (no empty batches)


def test_response_is_exactly_the_contract_serialisation(
    client: TestClient, user: tuple[dict[str, str], str]
) -> None:
    """The shape the app receives = FinalResponse dumped by alias with nulls (as the fixtures)."""
    data = plan(client, user[0], plan_body_json(new_id())).json()
    assert data == FinalResponse.model_validate(data).model_dump(mode="json", by_alias=True)


def test_the_saved_night_mode_reaches_the_plan(client: TestClient) -> None:
    """user_preferences.night_mode on: the night profile at 08:05, without the request asking."""
    headers, _ = login(client)
    r = client.put("/v1/me/preferences", json={"night_mode": "on"}, headers=headers)
    assert r.status_code == 200, r.text
    rid = new_id()
    no_sliders = {"weights": None, "night_mode": False}  # what the app sends with its toggle off
    assert plan(client, headers, plan_body_json(rid, ui_overrides=no_sliders)).status_code == 200
    req, _, _ = rows(rid)
    assert req is not None and req.parsed_request is not None
    assert req.parsed_request["weights"] == NIGHT_WEIGHTS.model_dump()


# --------------------------------------------------------------------------- safe retry


def test_retry_of_a_finished_plan_returns_the_stored_response(
    client: TestClient, user: tuple[dict[str, str], str], fakes: Fakes
) -> None:
    headers, _ = user
    rid = new_id()
    first = plan(client, headers, plan_body_json(rid)).json()
    _, _, calls_before = rows(rid)
    otp_calls = len(fakes.otp.calls)

    again = plan(client, headers, plan_body_json(rid))
    assert again.status_code == 200
    assert again.json() == first  # same body, same latency_ms: nothing ran
    assert len(fakes.otp.calls) == otp_calls
    assert rows(rid)[2] == calls_before


def test_an_error_is_not_replayed_so_retry_works_once_otp_is_back(
    client: TestClient, user: tuple[dict[str, str], str], fakes: Fakes
) -> None:
    headers, _ = user
    rid = new_id()
    fakes.otp = StoryOtp(down=True)
    down = plan(client, headers, plan_body_json(rid)).json()
    assert down["status"] == "error" and down["error"]["code"] == "routing_unavailable"
    assert rows(rid)[0] is not None  # the failed attempt is recorded too

    fakes.otp = StoryOtp()
    back = plan(client, headers, plan_body_json(rid)).json()
    assert back["status"] == "ok" and back["recommendations"]
    req, _, _ = rows(rid)
    assert req is not None and req.status == "ok"  # the row was overwritten


def test_a_clarify_answer_with_the_same_request_id_runs_again(
    client: TestClient, user: tuple[dict[str, str], str]
) -> None:
    headers, _ = user
    rid = new_id()
    text = {"request_id": rid, "input_type": "text", "now": NOW, "text": "college by 9, Rs 100"}
    assert plan(client, headers, text).json()["status"] == "clarify"
    assert plan(client, headers, plan_body_json(rid)).json()["status"] == "ok"


def test_another_users_request_id_is_refused(
    client: TestClient, user: tuple[dict[str, str], str]
) -> None:
    rid = new_id()
    assert plan(client, user[0], plan_body_json(rid)).status_code == 200
    other, _ = login(client)
    r = plan(client, other, plan_body_json(rid))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


# --------------------------------------------------------------------------- refusals


@pytest.mark.parametrize("minutes", [-6, 6])
def test_now_far_from_the_server_clock_is_refused(
    client: TestClient, user: tuple[dict[str, str], str], minutes: int
) -> None:
    skewed = (FROZEN + timedelta(minutes=minutes)).isoformat()
    r = plan(client, user[0], plan_body_json(new_id(), now=skewed))
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "clock_skew"


def test_now_within_five_minutes_is_accepted(
    client: TestClient, user: tuple[dict[str, str], str]
) -> None:
    near = (FROZEN + timedelta(minutes=4)).isoformat()
    assert plan(client, user[0], plan_body_json(new_id(), now=near)).status_code == 200


def test_a_token_is_required(client: TestClient) -> None:
    r = client.post("/v1/plan", json=plan_body_json(new_id()))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_an_invalid_body_is_a_422_in_the_error_format(
    client: TestClient, user: tuple[dict[str, str], str]
) -> None:
    body = plan_body_json(new_id())
    del body["form"]  # input_type form needs form
    r = plan(client, user[0], body)
    assert r.status_code == 422
    assert "error" in r.json()
