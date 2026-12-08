"""The nightly export on the docker Postgres: the files never carry a user id (Backend Guide 10.5).

The test plants a user with a plan, a booking, a route choice and crowd taps on a day nobody else
uses (2021-03-15 IST), exports that day, checks the files, and removes its rows again. Skipped
without docker Postgres.
"""

from __future__ import annotations

import asyncio
import csv
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete

from app import worker
from app.core.config import Settings
from app.data import db
from app.data.feedback_export import CHOICE_COLUMNS, CROWD_COLUMNS, export_day
from app.data.models import Booking, CrowdFeedback, PlanRequest, RouteChoice, User
from app.schemas.common import IST

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import export_feedback  # noqa: E402

SETTINGS = Settings()
DAY = date(2021, 3, 15)  # a Monday nobody else plants rows on
AT = datetime(2021, 3, 15, 8, 40, 31, tzinfo=IST)


@pytest.fixture
async def ctx(tmp_path: Path) -> AsyncIterator[dict[str, Any]]:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    await engine.dispose()
    if not check.ok:
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    context: dict[str, Any] = {
        "settings": SETTINGS.model_copy(update={"export_dir": str(tmp_path / "feedback")}),
        # the job exports "yesterday": the morning after DAY
        "clock": lambda: datetime(2021, 3, 16, 0, 30, tzinfo=IST),
    }
    await worker.startup(context)
    yield context
    await worker.shutdown(context)


@pytest.fixture
async def planted(ctx: dict[str, Any]) -> AsyncIterator[dict[str, str]]:
    tag = uuid.uuid4().hex[:10]
    ids = {
        "user_id": f"u_exp_{tag}",
        "phone_hash": f"phonehash_{tag}",
        "request_id": f"r_exp_{tag}",
        "booking_id": f"b_exp_{tag}",
        "journey_id": "j_002",
        "route_id": f"PUN:EXP{tag}",
    }
    journey = {
        "journey_id": ids["journey_id"],
        "city": "pune",
        "legs": [{"mode": "walk"}, {"mode": "bus", "route_id": ids["route_id"]}],
        "last_mile": {"mode": "auto"},
    }
    weights = {"time": 0.4, "cost": 0.2, "safety": 0.1, "crowd": 0.1, "walk": 0.1, "on_time": 0.1}
    async with ctx["sessions"]() as session:
        session.add(User(id=ids["user_id"], phone_hash=ids["phone_hash"]))
        await session.flush()
        session.add(PlanRequest(request_id=ids["request_id"], user_id=ids["user_id"],
                                input_type="form", status="ok", created_at=AT,
                                parsed_request={"weights": weights}))  # fmt: skip
        session.add(Booking(booking_id=ids["booking_id"], user_id=ids["user_id"],
                            request_id=ids["request_id"], journey_id=ids["journey_id"],
                            status="confirmed", total_cost_inr=Decimal("42.00"),
                            qr_payload=f"DEMO|{ids['booking_id']}|{ids['user_id']}",
                            valid_from=AT, valid_to=AT + timedelta(hours=2), journey=journey,
                            created_at=AT))  # fmt: skip
        session.add(RouteChoice(request_id=ids["request_id"], chosen_journey_id=ids["journey_id"],
                                rank_position=2, weights=weights, created_at=AT))  # fmt: skip
        for n, crowd in enumerate(("Packed", "Seats")):
            session.add(CrowdFeedback(city="pune", route_id=ids["route_id"], stop_id="PUN:S_2231",
                                      time=AT + timedelta(minutes=n), crowd=crowd,
                                      could_board=crowd != "Packed",
                                      created_at=AT + timedelta(minutes=5 + n)))  # fmt: skip
        # a tap received the next day must not be in DAY's file
        session.add(CrowdFeedback(city="pune", route_id=ids["route_id"], stop_id="PUN:S_9",
                                  time=AT, crowd="Standing", could_board=True,
                                  created_at=AT + timedelta(days=1)))  # fmt: skip
        await session.commit()
    yield ids
    async with ctx["sessions"]() as session:
        await session.execute(
            delete(CrowdFeedback).where(CrowdFeedback.route_id == ids["route_id"])
        )
        await session.execute(
            delete(RouteChoice).where(RouteChoice.request_id == ids["request_id"])
        )
        await session.execute(delete(Booking).where(Booking.booking_id == ids["booking_id"]))
        await session.execute(
            delete(PlanRequest).where(PlanRequest.request_id == ids["request_id"])
        )
        await session.execute(delete(User).where(User.id == ids["user_id"]))
        await session.commit()


def rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


async def test_export_never_contains_a_user_id(
    ctx: dict[str, Any], planted: dict[str, str], tmp_path: Path
) -> None:
    async with ctx["sessions"]() as session:
        result = await export_day(session, DAY, tmp_path)

    for path in (result.crowd_path, result.choices_path):
        text = path.read_text(encoding="utf-8")
        for secret in ("user_id", "phone_hash", "request_id", "booking_id"):
            assert planted[secret] not in text, f"{secret} leaked into {path.name}"
        first_line = text.splitlines()[0].lower()
        assert not any(word in first_line for word in ("user", "request", "booking", "phone"))

    crowd_header, crowd = rows(result.crowd_path)
    assert result.crowd_path.name == "crowd_feedback_2021-03-15.csv"
    assert tuple(crowd_header) == CROWD_COLUMNS
    mine = [r for r in crowd if r["route_id"] == planted["route_id"]]
    assert mine == [
        {"city": "pune", "route_id": planted["route_id"], "stop_id": "PUN:S_2231",
         "time": "2021-03-15T08:40:31+05:30", "crowd": "Packed", "could_board": "false"},
        {"city": "pune", "route_id": planted["route_id"], "stop_id": "PUN:S_2231",
         "time": "2021-03-15T08:41:31+05:30", "crowd": "Seats", "could_board": "true"},
    ]  # fmt: skip

    choice_header, choices = rows(result.choices_path)
    assert result.choices_path.name == "route_choices_2021-03-15.csv"
    assert tuple(choice_header) == CHOICE_COLUMNS
    assert {"date": "2021-03-15", "hour": "8", "day_of_week": "0", "city": "pune",
            "rank_position": "2", "modes": "walk+bus+auto", "w_time": "0.4", "w_cost": "0.2",
            "w_safety": "0.1", "w_crowd": "0.1", "w_walk": "0.1",
            "w_on_time": "0.1"} in choices  # fmt: skip


async def test_the_nightly_job_exports_yesterday_into_export_dir(
    ctx: dict[str, Any], planted: dict[str, str]
) -> None:
    count = await worker.export_feedback(ctx)
    assert count >= 3  # 2 taps + 1 choice of ours
    out = Path(ctx["settings"].export_dir)
    assert sorted(p.name for p in out.iterdir()) == [
        "crowd_feedback_2021-03-15.csv", "route_choices_2021-03-15.csv"
    ]  # fmt: skip
    text = (out / "crowd_feedback_2021-03-15.csv").read_text(encoding="utf-8")
    assert planted["user_id"] not in text


def test_the_script_writes_both_files_for_a_day(tmp_path: Path) -> None:
    """scripts/export_feedback.py end to end (its own engine and asyncio.run)."""
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = asyncio.run(db.check_postgres(engine))
    asyncio.run(engine.dispose())
    if not check.ok:
        pytest.skip(f"docker Postgres not reachable: {check.error}")

    assert export_feedback.main(["--date", "2021-03-14", "--out", str(tmp_path)]) == 0
    crowd = tmp_path / "crowd_feedback_2021-03-14.csv"
    choices = tmp_path / "route_choices_2021-03-14.csv"
    assert crowd.read_text(encoding="utf-8").splitlines()[0] == ",".join(CROWD_COLUMNS)
    assert choices.read_text(encoding="utf-8").splitlines()[0] == ",".join(CHOICE_COLUMNS)
