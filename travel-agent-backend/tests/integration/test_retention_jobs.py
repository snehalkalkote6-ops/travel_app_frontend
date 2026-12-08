"""The worker's retention jobs on the docker Postgres (app/worker.py, app/data/retention.py).

Each test plants its own old and fresh rows (unique ids) and checks only those: the dev database
holds other tests' rows too, which the jobs may delete as well. Skipped without docker Postgres.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app import worker
from app.core.config import Settings
from app.data import db
from app.data.models import Alert, Booking, ModelCallLog, PlanRequest, PlanResult

SETTINGS = Settings()
NOW = datetime.now(UTC)


@pytest.fixture
async def ctx(tmp_path: Path) -> AsyncIterator[dict[str, Any]]:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    await engine.dispose()
    if not check.ok:
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    context: dict[str, Any] = {
        "settings": SETTINGS.model_copy(update={"voice_dir": str(tmp_path)}),
        "clock": lambda: NOW,
    }
    await worker.startup(context)
    yield context
    await worker.shutdown(context)


def rid(tag: str) -> str:
    return f"r_ret_{tag}_{uuid.uuid4().hex[:8]}"


async def plant_plan(ctx: dict[str, Any], *, created: datetime, expires: datetime) -> str:
    request_id = rid("plan")
    async with ctx["sessions"]() as session:
        session.add(PlanRequest(request_id=request_id, input_type="form", status="ok",
                                created_at=created))  # fmt: skip
        await session.flush()
        session.add(PlanResult(request_id=request_id, response={}, journeys={},
                               expires_at=expires))  # fmt: skip
        await session.commit()
    return request_id


async def exists(engine: AsyncEngine, model: Any, column: Any, value: Any) -> bool:
    async with engine.connect() as conn:
        return (await conn.scalar(select(column).where(column == value))) is not None


async def test_plan_results_past_expires_at_are_deleted(ctx: dict[str, Any]) -> None:
    expired = await plant_plan(ctx, created=NOW - timedelta(hours=25),
                               expires=NOW - timedelta(hours=1))  # fmt: skip
    fresh = await plant_plan(ctx, created=NOW, expires=NOW + timedelta(hours=23))

    assert await worker.purge_plan_results(ctx) >= 1
    engine = ctx["engine"]
    assert not await exists(engine, PlanResult, PlanResult.request_id, expired)
    assert await exists(engine, PlanResult, PlanResult.request_id, fresh)
    # the plan_requests row stays (90 days); only its 24 h result is gone
    assert await exists(engine, PlanRequest, PlanRequest.request_id, expired)


async def test_plan_requests_older_than_90_days_go_with_their_results(
    ctx: dict[str, Any],
) -> None:
    old = await plant_plan(
        ctx, created=NOW - timedelta(days=91), expires=NOW + timedelta(hours=1)
    )  # result kept until the request goes
    recent = await plant_plan(ctx, created=NOW - timedelta(days=89),
                              expires=NOW + timedelta(hours=1))  # fmt: skip

    assert await worker.purge_plan_requests(ctx) >= 1
    engine = ctx["engine"]
    assert not await exists(engine, PlanRequest, PlanRequest.request_id, old)
    assert not await exists(engine, PlanResult, PlanResult.request_id, old)  # CASCADE
    assert await exists(engine, PlanRequest, PlanRequest.request_id, recent)


async def test_model_call_log_is_trimmed_to_30_days(ctx: dict[str, Any]) -> None:
    old, recent = rid("log_old"), rid("log_new")
    async with ctx["sessions"]() as session:
        session.add_all([
            ModelCallLog(request_id=old, model="crowd", used_stub=True, latency_ms=3,
                         created_at=NOW - timedelta(days=31)),
            ModelCallLog(request_id=recent, model="crowd", used_stub=True, latency_ms=3,
                         created_at=NOW - timedelta(days=29)),
        ])  # fmt: skip
        await session.commit()

    assert await worker.trim_model_call_log(ctx) >= 1
    engine = ctx["engine"]
    assert not await exists(engine, ModelCallLog, ModelCallLog.request_id, old)
    assert await exists(engine, ModelCallLog, ModelCallLog.request_id, recent)


async def plant_booking_with_alert(ctx: dict[str, Any], *, valid_to: datetime) -> tuple[str, int]:
    booking_id = f"b_ret_{uuid.uuid4().hex[:8]}"
    async with ctx["sessions"]() as session:
        session.add(
            Booking(
                booking_id=booking_id, request_id=rid("bk"), journey_id="j_001",
                status="confirmed", total_cost_inr=35, qr_payload="TKT|x|j_001",
                valid_from=valid_to - timedelta(hours=2), valid_to=valid_to,
            )
        )  # fmt: skip
        await session.flush()
        alert = Alert(booking_id=booking_id, type="delay", message="Bus 125 is running late.",
                      suggested_action="none", read=False)  # fmt: skip
        session.add(alert)
        await session.commit()
        return booking_id, alert.id


async def test_alerts_go_once_the_tickets_window_has_ended(ctx: dict[str, Any]) -> None:
    """R16: an alert only matters during the trip; the booking itself stays (trip history)."""
    ended_booking, ended = await plant_booking_with_alert(ctx, valid_to=NOW - timedelta(minutes=1))
    _, riding = await plant_booking_with_alert(ctx, valid_to=NOW + timedelta(minutes=30))

    assert await worker.purge_alerts(ctx) >= 1
    engine = ctx["engine"]
    assert not await exists(engine, Alert, Alert.id, ended)
    assert await exists(engine, Alert, Alert.id, riding)
    assert await exists(engine, Booking, Booking.booking_id, ended_booking)


async def test_run_once_runs_every_job(tmp_path: Path) -> None:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    await engine.dispose()
    if not check.ok:
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    settings = SETTINGS.model_copy(update={"export_dir": str(tmp_path)})
    counts = await worker.run_once({"settings": settings, "clock": lambda: NOW})
    assert set(counts) == {"delete_voice_files", "purge_plan_results", "purge_plan_requests",
                           "trim_model_call_log", "purge_alerts", "warm_model_cache",
                           "export_feedback"}  # fmt: skip
    assert all(isinstance(n, int) and n >= 0 for n in counts.values())
