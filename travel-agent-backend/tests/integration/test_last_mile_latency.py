"""The Last-mile node stays well inside its 500 ms budget, also on the first request after start-up.

Regression for: last_mile took 559-598 ms on the e2e story and fell back (no auto variants).
Cause: the accessibility query on osm_walkways (empty since migration 0003) cast geom to
geography, so the GiST index could not be used; the planner costed a full nested loop at ~1e6,
past Postgres's JIT thresholds, and the LLVM compile took 100-550 ms per request. Fixed by an
index pre-filter (cost far below jit_above_cost), skipping the query on an empty table, JIT off on
the app's connections and a warm DB pool at start-up.

Needs the docker Postgres and Redis (skipped otherwise); OTP and models are the story fakes.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import orchestrator
from app.agents.last_mile.accessibility import (
    _QUERY,
    NEAR_DEG,
    NEAR_M,
    UNKNOWN,
    load_accessibility,
    segment_key,
)
from app.api.deps import get_clock
from app.api.routes_chat import PlanClients, get_plan_clients
from app.core.config import Settings
from app.data import db
from app.main import create_app
from app.schemas.common import Coordinates
from tests.plan_story import NOW, StoryOtp, plan_body_json, stub_models

SETTINGS = Settings()
LAST_MILE_LIMIT_MS = 250  # half the 500 ms budget: "well under", with room for a slow CI box
EMPTY_TABLE_LIMIT_MS = 100  # a fifth of the 500 ms budget for one warm query on an empty table
JIT_ABOVE_COST = 100_000  # Postgres default jit_above_cost

STOP = Coordinates(lat=18.5018, lon=73.8636)
DEST = Coordinates(lat=18.5030, lon=73.8650)


# --------------------------------------------------------------------------- database pieces


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    try:
        async with db.make_sessionmaker(engine)() as s:
            yield s
            await s.rollback()
    finally:
        await engine.dispose()


async def test_accessibility_on_the_empty_table_is_fast(session: AsyncSession) -> None:
    """Times a call on an open connection; connect cost is covered by the first-request test."""
    warm_up = await load_accessibility(session, [(STOP, DEST)])  # opens the connection
    assert warm_up == {segment_key(STOP, DEST): UNKNOWN}
    started = time.perf_counter()
    result = await load_accessibility(session, [(STOP, DEST)])
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert result == {segment_key(STOP, DEST): UNKNOWN}
    assert elapsed_ms < EMPTY_TABLE_LIMIT_MS, elapsed_ms


async def test_accessibility_query_uses_the_gist_index_and_stays_below_jit(
    session: AsyncSession,
) -> None:
    """With ways loaded, the plan must use the spatial index and cost far less than JIT needs."""
    await session.execute(
        text("CREATE TEMP TABLE osm_walkways (tags jsonb, geom geometry(LineString, 4326))")
    )
    await session.execute(
        text(
            """
            INSERT INTO osm_walkways
            SELECT '{"highway": "footway"}',
                   ST_SetSRID(ST_MakeLine(ST_MakePoint(73.70 + g * 1e-4, 18.45 + g * 1e-4),
                                          ST_MakePoint(73.70 + g * 1e-4 + 5e-4,
                                                       18.45 + g * 1e-4)), 4326)
            FROM generate_series(1, 5000) AS g
            """
        )
    )
    await session.execute(text("CREATE INDEX ON osm_walkways USING gist (geom)"))
    await session.execute(text("ANALYZE osm_walkways"))
    segments = [
        {"key": f"s{i}", "lon1": STOP.lon, "lat1": STOP.lat, "lon2": DEST.lon, "lat2": DEST.lat}
        for i in range(4)
    ]
    explain = text("EXPLAIN (FORMAT JSON) " + _QUERY.text).bindparams(
        bindparam("segments", type_=JSONB)
    )
    raw: Any = await session.scalar(
        explain, {"segments": segments, "near_m": NEAR_M, "near_deg": NEAR_DEG}
    )
    plan = (json.loads(raw) if isinstance(raw, str) else raw)[0]["Plan"]
    flat = json.dumps(plan)
    assert "osm_walkways_geom_idx" in flat, flat  # the GiST index is used
    assert plan["Total Cost"] < JIT_ABOVE_COST / 10, plan["Total Cost"]


async def test_warm_up_fills_the_pool() -> None:
    engine = db.make_engine(SETTINGS.database_url)
    try:
        opened = await db.warm_up(engine, 3)
        if opened == 0:
            pytest.skip("docker Postgres not reachable")
        assert opened == 3
        assert engine.pool.checkedin() == 3  # type: ignore[attr-defined]
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- first request


def _app() -> FastAPI:
    app = create_app(SETTINGS)
    app.dependency_overrides[get_plan_clients] = lambda: PlanClients(
        otp=StoryOtp().client(), models=stub_models()
    )
    frozen = datetime.fromisoformat(NOW)
    app.dependency_overrides[get_clock] = lambda: lambda: frozen
    return app


@pytest.fixture(scope="module")
def token() -> str:
    """A user made by a throwaway app, so the measured app's first request is /v1/plan."""
    with TestClient(_app(), raise_server_exceptions=False) as c:
        if c.get("/health").status_code != 200:
            pytest.skip("docker Postgres/Redis not reachable")
        phone = "+919" + str(uuid.uuid4().int)[:9]
        assert c.post("/v1/auth/otp/request", json={"phone": phone}).status_code == 200
        r = c.post("/v1/auth/otp/verify", json={"phone": phone, "otp": SETTINGS.demo_otp})
        return str(r.json()["access_token"])


@pytest.fixture
def outcomes(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[orchestrator.Outcome]]:
    """Every orchestrator Outcome of the test (node timings are not in the HTTP response)."""
    seen: list[orchestrator.Outcome] = []
    real = orchestrator.execute

    async def spy(*args: Any, **kwargs: Any) -> orchestrator.Outcome:
        outcome = await real(*args, **kwargs)
        seen.append(outcome)
        return outcome

    monkeypatch.setattr(orchestrator, "execute", spy)
    yield seen


def test_last_mile_well_under_budget_on_the_first_request_after_start_up(
    token: str, outcomes: list[orchestrator.Outcome]
) -> None:
    with TestClient(_app(), raise_server_exceptions=False) as c:  # fresh engine, fresh pool
        c.headers["Authorization"] = f"Bearer {token}"
        for n in range(2):  # the first request after start-up, then a warm one
            r = c.post("/v1/plan", json=plan_body_json(f"r_lm_{uuid.uuid4().hex[:8]}"))
            assert r.status_code == 200, r.text
            body = r.json()
            timings = outcomes[n].timings
            assert "last_mile_fallback" not in body["warnings"], (n, timings)
            assert timings["last_mile"] < LAST_MILE_LIMIT_MS, (n, timings)
            # the auto version was built (and removed by the Rs 100 budget, as in the story)
            assert any(g["journey_id"].endswith("-auto_last") for g in body["removed"]), body
