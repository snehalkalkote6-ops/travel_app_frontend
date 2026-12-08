"""Agent 9 alerts on the docker services: POST /internal/live-events -> GET /v1/alerts.

A real login, plan and booking (tests/integration/test_booking.py helpers) put a user on Bus 125
(PUN:125) at 08:05; the server clock is frozen there. Other tests' bookings at the same frozen time
may get alerts too, so each test checks its own booking_id. Skipped without docker.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.api.deps import get_clock
from app.api.routes_chat import PlanClients, get_plan_clients
from app.main import create_app
from tests.integration.test_booking import SETTINGS, START, Clock, book, login, plan
from tests.plan_story import StoryOtp, stub_models

TOKEN = "test-service-token-0123456789abcdef"
SERVICE = {"X-Service-Token": TOKEN}
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts" / "agents"
CONTRACT = CONTRACTS / "alerts.json"


class FakePusher:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, token: str, *, title: str, body: str, data: dict[str, str]) -> None:
        self.sent.append({"token": token, "title": title, "body": body, "data": data})


@pytest.fixture
def setup() -> Iterator[tuple[TestClient, Clock]]:
    app = create_app(SETTINGS.model_copy(update={"internal_service_token": TOKEN}))
    app.dependency_overrides[get_plan_clients] = lambda: PlanClients(
        otp=StoryOtp().client(), models=stub_models()
    )
    clock = Clock()
    app.dependency_overrides[get_clock] = lambda: clock
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        yield c, clock


def booked(c: TestClient, *, language: str | None = None) -> tuple[dict[str, str], str]:
    user = login(c)
    if language:
        assert c.put("/v1/me/preferences", json={"language": language}, headers=user).is_success
    r = book(c, user, plan(c, user))
    assert r.status_code == 200, r.text
    return user, r.json()["booking_id"]


def delay(c: TestClient, minutes: int, route_id: str = "PUN:125",
          headers: dict[str, str] | None = None) -> Any:  # fmt: skip
    body = {"type": "delay", "route_id": route_id, "delay_min": minutes}
    return c.post(
        "/internal/live-events", json=body, headers=SERVICE if headers is None else headers
    )


def test_a_delay_alerts_the_active_booking_on_that_route(
    setup: tuple[TestClient, Clock],
) -> None:
    c, clock = setup
    user, booking_id = booked(c)
    clock.now = START + timedelta(minutes=2)

    r = delay(c, 12)
    assert r.status_code == 200, r.text
    assert booking_id in r.json()["booking_ids"] and r.json()["pushed"] == 0  # FCM off

    alerts = c.get("/v1/alerts", params={"booking_id": booking_id}, headers=user)
    assert alerts.status_code == 200
    body = alerts.json()
    errors = [e.message for e in Draft202012Validator(
        json.loads(CONTRACT.read_text(encoding="utf-8"))).iter_errors(body)]  # fmt: skip
    assert not errors, errors
    (alert,) = body["alerts"]
    assert alert["type"] == "delay" and alert["suggested_action"] == "rebook"
    assert alert["message"] == "Bus 125 is running 12 min late. You may want another route."
    assert alert["read"] is False

    # the feed repeats the same delay: no second alert
    assert booking_id not in delay(c, 12).json()["booking_ids"]
    assert len(c.get("/v1/alerts", params={"booking_id": booking_id}, headers=user)
               .json()["alerts"]) == 1  # fmt: skip


def test_small_delays_inform_and_tiny_ones_are_ignored(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user, booking_id = booked(c)
    clock.now = START + timedelta(minutes=2)
    assert booking_id not in delay(c, 2).json()["booking_ids"]  # under ALERT_MIN_DELAY_MIN
    assert booking_id in delay(c, 6).json()["booking_ids"]
    (alert,) = c.get("/v1/alerts", params={"booking_id": booking_id}, headers=user).json()["alerts"]
    assert alert["suggested_action"] == "none" and alert["message"] == (
        "Bus 125 is running 6 min late."
    )


def test_the_alert_speaks_the_users_language(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user, booking_id = booked(c, language="mr")
    clock.now = START + timedelta(minutes=2)
    delay(c, 15)
    (alert,) = c.get("/v1/alerts", params={"booking_id": booking_id}, headers=user).json()["alerts"]
    assert alert["message"] == "बस 125 15 मिनिटे उशिरा धावत आहे. तुम्ही दुसरा मार्ग पाहू शकता."


def test_other_routes_and_finished_trips_get_no_alert(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    _, booking_id = booked(c)
    clock.now = START + timedelta(minutes=2)
    assert booking_id not in delay(c, 20, route_id="PUN:110").json()["booking_ids"]
    clock.now = START + timedelta(hours=3)  # the ticket window has ended
    assert booking_id not in delay(c, 20).json()["booking_ids"]


def test_push_goes_to_the_registered_device(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    pusher = FakePusher()
    c.app.state.pusher = pusher  # type: ignore[attr-defined]
    user, booking_id = booked(c)
    assert c.put("/v1/me/device-token", json={"token": "fcm-token-abc123"},
                 headers=user).status_code == 204  # fmt: skip
    clock.now = START + timedelta(minutes=2)

    r = delay(c, 11)
    assert r.json()["pushed"] >= 1
    mine = [m for m in pusher.sent if m["data"]["booking_id"] == booking_id]
    assert len(mine) == 1
    assert mine[0]["token"] == "fcm-token-abc123" and mine[0]["title"] == "Delay on your trip"
    assert mine[0]["data"]["suggested_action"] == "rebook"


def test_only_the_service_token_opens_live_events(setup: tuple[TestClient, Clock]) -> None:
    c, _ = setup
    user = login(c)
    assert delay(c, 12, headers={}).status_code == 401
    assert delay(c, 12, headers={"X-Service-Token": "wrong"}).status_code == 401
    assert delay(c, 12, headers=user).status_code == 401  # a user's token is not enough
    bad = {"type": "strike", "route_id": "PUN:125", "delay_min": 5}
    assert c.post("/internal/live-events", json=bad, headers=SERVICE).status_code == 422


def test_live_events_are_off_without_a_configured_token() -> None:
    app = create_app(SETTINGS.model_copy(update={"internal_service_token": ""}))
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        r = delay(c, 12, headers={"X-Service-Token": ""})
        assert r.status_code == 503 and r.json()["error"]["code"] == "not_configured"


def test_another_users_alerts_are_404(setup: tuple[TestClient, Clock]) -> None:
    c, _ = setup
    _, booking_id = booked(c)
    other = login(c)
    r = c.get("/v1/alerts", params={"booking_id": booking_id}, headers=other)
    assert r.status_code == 404
    assert c.get("/v1/alerts", params={"booking_id": booking_id}).status_code == 401


# --------------------------------------------------------------------------- mark read (R16)


def unread(c: TestClient, booking_id: str, user: dict[str, str]) -> list[dict[str, Any]]:
    r = c.get("/v1/alerts", params={"booking_id": booking_id}, headers=user)
    assert r.status_code == 200, r.text
    alerts: list[dict[str, Any]] = r.json()["alerts"]
    return alerts


def test_a_read_alert_leaves_the_unread_list(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user, booking_id = booked(c)
    clock.now = START + timedelta(minutes=2)
    assert booking_id in delay(c, 12).json()["booking_ids"]
    (alert,) = unread(c, booking_id, user)

    r = c.post(f"/v1/alerts/{alert['id']}/read", headers=user)
    assert r.status_code == 200, r.text
    body = r.json()
    schema = json.loads((CONTRACTS / "alert_read.json").read_text(encoding="utf-8"))
    errors = [e.message for e in Draft202012Validator(schema).iter_errors(body)]
    assert not errors, errors
    assert body == alert | {"read": True}
    assert unread(c, booking_id, user) == []
    # a retried tap answers the same
    assert c.post(f"/v1/alerts/{alert['id']}/read", headers=user).json() == body
    # once read, the same delay may alert again (it is news again after a new event)
    assert booking_id in delay(c, 12).json()["booking_ids"]
    assert len(unread(c, booking_id, user)) == 1


def test_only_the_owner_can_mark_an_alert_read(setup: tuple[TestClient, Clock]) -> None:
    c, clock = setup
    user, booking_id = booked(c)
    clock.now = START + timedelta(minutes=2)
    delay(c, 6)
    (alert,) = unread(c, booking_id, user)
    other = login(c)

    r = c.post(f"/v1/alerts/{alert['id']}/read", headers=other)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert c.post(f"/v1/alerts/{alert['id']}/read").status_code == 401
    assert c.post("/v1/alerts/2147483647/read", headers=user).status_code == 404  # no such id
    assert c.post("/v1/alerts/0/read", headers=user).status_code == 422
    assert c.post("/v1/alerts/abc/read", headers=user).status_code == 422
    assert unread(c, booking_id, user)[0]["read"] is False  # untouched by the stranger
