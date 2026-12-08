"""End-to-end (Backend Guide section 15): "Rs 100, college by 9 AM, don't walk much".

The whole stack: HTTP -> auth -> /v1/plan -> LangGraph orchestrator -> agents 3, 4, 5, 7 -> the
database rows. Fixed stub data: OTP answers from tests/plan_story.py, every model a stub, the
server clock frozen at the story's 08:05. Needs the docker Postgres and Redis (skipped
otherwise); OTP and the ML server are not needed.

Expected: over-budget routes removed (Metro + auto at Rs 120), Bus 125 + walk ranked 1, latency
under 2 s.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_clock
from app.api.routes_chat import PlanClients, get_plan_clients
from app.core.config import Settings
from app.main import create_app
from app.schemas.response import FinalResponse
from tests.plan_story import NOW, StoryOtp, plan_body_json, stub_models

SETTINGS = Settings()


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    app = create_app(SETTINGS)
    app.dependency_overrides[get_plan_clients] = lambda: PlanClients(
        otp=StoryOtp().client(), models=stub_models()
    )
    frozen = datetime.fromisoformat(NOW)
    app.dependency_overrides[get_clock] = lambda: lambda: frozen
    with TestClient(app, raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        phone = "+919" + str(uuid.uuid4().int)[:9]
        assert c.post("/v1/auth/otp/request", json={"phone": phone}).status_code == 200
        r = c.post("/v1/auth/otp/verify", json={"phone": phone, "otp": SETTINGS.demo_otp})
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        yield c


def modes(rec: dict[str, Any]) -> list[str]:
    return [leg["mode"] for leg in rec["journey"]["legs"]]


def test_rs100_college_by_9_dont_walk_much(client: TestClient) -> None:
    started = time.perf_counter()
    r = client.post("/v1/plan", json=plan_body_json(f"r_e2e_{uuid.uuid4().hex[:8]}"))
    wall_s = time.perf_counter() - started
    assert r.status_code == 200, r.text
    body = r.json()
    FinalResponse.model_validate(body)

    assert body["status"] == "ok"
    recs = body["recommendations"]
    # Bus 125 + walk ranked 1
    first = recs[0]
    assert first["rank"] == 1
    assert modes(first) == ["walk", "bus", "walk"]
    assert first["journey"]["legs"][1]["route_id"] == "PUN:125"
    assert first["metrics"]["total_cost_inr"] <= 100
    assert first["metrics"]["walk_m"] <= 500
    # over-budget routes removed: Metro + auto at Rs 120 (and the direct cab and auto)
    removed = {g["journey_id"]: g["reason"] for g in body["removed"]}
    metro_auto = [jid for jid in removed if jid.endswith("-auto_last")]
    assert len(metro_auto) == 1 and removed[metro_auto[0]] == "over_budget"
    assert "Rs 120 is over your Rs 100 limit" in body["explanation_text"]
    assert all(rec["metrics"]["total_cost_inr"] <= 100 for rec in recs)
    assert not any("auto" in modes(rec) or "cab" in modes(rec) for rec in recs)
    # latency under 2 s, as reported and as measured around the HTTP call
    assert body["latency_ms"] < 2000, body["latency_ms"]
    assert wall_s < 2.0, wall_s
