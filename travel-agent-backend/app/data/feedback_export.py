"""Nightly data export for the ML person (Backend Guide section 10.5; datasets D10 and D16).

Two CSV files per day, named <name>_<YYYY-MM-DD>.csv like every file on the ML person's Drive
(Document 1 section 7). The day is the IST calendar day the rows were RECEIVED (created_at), so
each row lands in exactly one file, and re-exporting a day gives the same file.

    crowd_feedback_YYYY-MM-DD.csv   city, route_id, stop_id, time, crowd, could_board
        Crowd taps (D10), one row per tap, exactly as stored. crowd stays Empty / Seats /
        Standing / Packed; the ML person maps Empty and Seats to Low, Standing to Medium and
        Packed to High. time is the ride time (ISO 8601, +05:30).

    route_choices_YYYY-MM-DD.csv    date, hour, day_of_week, city, rank_position, modes,
                                    w_time, w_cost, w_safety, w_crowd, w_walk, w_on_time
        Which route users picked (D16, the ranker's data), anonymised: no request_id (it points
        to plan_requests, which holds the user id), no journey or booking id, and the moment of
        the choice cut to date + hour. city and modes (e.g. "walk+bus+auto") come from the
        booked journey's copy when it still exists; the weights are the sliders of that plan.

Privacy (section 13): neither file ever carries a user id. Three guards make sure of it:
1. the queries select named columns only (never whole rows), and never from users;
2. the column lists below are fixed, and write_csv() writes only the listed columns;
3. write_csv() refuses any column whose name looks like an identifier (FORBIDDEN_PARTS).
"""

from __future__ import annotations

import csv
import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import Booking, CrowdFeedback, RouteChoice
from app.schemas.common import IST, WEIGHT_KEYS

log = logging.getLogger(__name__)

CROWD_COLUMNS: tuple[str, ...] = ("city", "route_id", "stop_id", "time", "crowd", "could_board")
WEIGHT_COLUMNS: tuple[str, ...] = tuple(f"w_{k}" for k in WEIGHT_KEYS)
CHOICE_COLUMNS: tuple[str, ...] = (
    "date",
    "hour",
    "day_of_week",  # 0 = Monday ... 6 = Sunday (Python's weekday())
    "city",
    "rank_position",
    "modes",
    *WEIGHT_COLUMNS,
)
# a column whose name contains any of these is never written, whatever the caller asks for
FORBIDDEN_PARTS: tuple[str, ...] = (
    "user",
    "phone",
    "request_id",
    "booking",
    "journey_id",
    "token",
    "device",
    "email",
)

CROWD_PREFIX = "crowd_feedback"
CHOICES_PREFIX = "route_choices"
CITY_PREFIXES = {"PUN": "pune", "MUM": "mumbai", "NSK": "nashik"}


class PrivacyError(ValueError):
    """A column that could identify a user was about to be exported."""


@dataclass(frozen=True)
class ExportResult:
    day: date
    crowd_path: Path
    crowd_rows: int
    choices_path: Path
    choice_rows: int


# --------------------------------------------------------------------------- days


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """[start, end) of an IST calendar day as aware datetimes."""
    start = datetime.combine(day, time(0, 0), tzinfo=IST)
    return start, start + timedelta(days=1)


def yesterday(now: datetime) -> date:
    """The IST day before `now`: the nightly job exports the last complete day."""
    return (now.astimezone(IST) - timedelta(days=1)).date()


def file_name(prefix: str, day: date) -> str:
    return f"{prefix}_{day.isoformat()}.csv"


# --------------------------------------------------------------------------- rows


async def crowd_rows(session: AsyncSession, day: date) -> list[dict[str, Any]]:
    start, end = day_bounds(day)
    result = await session.execute(
        select(
            CrowdFeedback.city,
            CrowdFeedback.route_id,
            CrowdFeedback.stop_id,
            CrowdFeedback.time,
            CrowdFeedback.crowd,
            CrowdFeedback.could_board,
        )
        .where(CrowdFeedback.created_at >= start, CrowdFeedback.created_at < end)
        .order_by(CrowdFeedback.created_at, CrowdFeedback.id)
    )
    return [crowd_row(dict(r._mapping)) for r in result]


def crowd_row(raw: Mapping[str, Any]) -> dict[str, Any]:
    """One CSV row: ISO time in IST, could_board as true/false."""
    ride_time = raw["time"]
    return {
        "city": raw["city"],
        "route_id": raw["route_id"],
        "stop_id": raw["stop_id"],
        "time": ride_time.astimezone(IST).isoformat() if ride_time is not None else "",
        "crowd": raw["crowd"],
        "could_board": "true" if raw["could_board"] else "false",
    }


async def choice_rows(session: AsyncSession, day: date) -> list[dict[str, Any]]:
    start, end = day_bounds(day)
    # the booked journey's copy (city and modes); the booking row is only looked up, never
    # exported, and it is gone after DELETE /v1/me (city and modes are then empty)
    journey = (
        select(Booking.journey)
        .where(
            and_(
                Booking.request_id == RouteChoice.request_id,
                Booking.journey_id == RouteChoice.chosen_journey_id,
            )
        )
        .limit(1)
        .scalar_subquery()
    )
    result = await session.execute(
        select(
            RouteChoice.created_at,
            RouteChoice.rank_position,
            RouteChoice.weights,
            journey.label("journey"),
        )
        .where(RouteChoice.created_at >= start, RouteChoice.created_at < end)
        .order_by(RouteChoice.created_at, RouteChoice.id)
    )
    return [choice_row(dict(r._mapping)) for r in result]


def choice_row(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Anonymised choice: the moment cut to date + hour, weights flattened to w_<key>."""
    at = raw["created_at"].astimezone(IST)
    journey = raw.get("journey") if isinstance(raw.get("journey"), dict) else None
    weights = raw.get("weights") if isinstance(raw.get("weights"), dict) else {}
    row: dict[str, Any] = {
        "date": at.date().isoformat(),
        "hour": at.hour,
        "day_of_week": at.weekday(),
        "city": journey_city(journey) if journey else "",
        "rank_position": raw["rank_position"],
        "modes": journey_modes(journey) if journey else "",
    }
    for key, column in zip(WEIGHT_KEYS, WEIGHT_COLUMNS, strict=True):
        value = weights.get(key) if weights else None
        row[column] = round(float(value), 3) if isinstance(value, int | float) else ""
    return row


def journey_city(journey: Mapping[str, Any]) -> str:
    city = journey.get("city")
    if isinstance(city, str) and city:
        return city
    for leg in journey.get("legs") or []:
        route_id = leg.get("route_id") if isinstance(leg, dict) else None
        if isinstance(route_id, str) and ":" in route_id:
            return CITY_PREFIXES.get(route_id.split(":", 1)[0], "")
    return ""


def journey_modes(journey: Mapping[str, Any]) -> str:
    """Modes in travel order, first and last mile included, e.g. "walk+bus+auto"."""
    modes: list[str] = []
    blocks = [journey.get("first_mile"), *(journey.get("legs") or []), journey.get("last_mile")]
    for block in blocks:
        mode = block.get("mode") if isinstance(block, dict) else None
        if isinstance(mode, str) and (not modes or modes[-1] != mode):
            modes.append(mode)
    return "+".join(modes)


# --------------------------------------------------------------------------- files


def check_columns(columns: Sequence[str]) -> None:
    bad = [c for c in columns if any(part in c.lower() for part in FORBIDDEN_PARTS)]
    if bad:
        raise PrivacyError(f"refusing to export identifying column(s): {bad}")


def write_csv(path: Path, columns: Sequence[str], rows: Iterable[Mapping[str, Any]]) -> int:
    """Write only `columns` (other keys in a row are dropped). Atomic: tmp file, then rename.

    The header is written even for a day without rows, so every night leaves a file and the
    ML person can tell "no feedback" from "the job did not run".
    """
    check_columns(columns)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    count = 0
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})
            count += 1
    os.replace(tmp, path)
    return count


async def export_day(session: AsyncSession, day: date, out_dir: Path) -> ExportResult:
    crowd_path = out_dir / file_name(CROWD_PREFIX, day)
    choices_path = out_dir / file_name(CHOICES_PREFIX, day)
    n_crowd = write_csv(crowd_path, CROWD_COLUMNS, await crowd_rows(session, day))
    n_choices = write_csv(choices_path, CHOICE_COLUMNS, await choice_rows(session, day))
    log.info(
        "feedback export %s: %d crowd tap(s) -> %s, %d route choice(s) -> %s",
        day, n_crowd, crowd_path, n_choices, choices_path,
    )  # fmt: skip
    return ExportResult(day, crowd_path, n_crowd, choices_path, n_choices)
