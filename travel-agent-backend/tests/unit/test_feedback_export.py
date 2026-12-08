"""The nightly export's pure parts (app/data/feedback_export.py): rows, days, the privacy guards."""

from __future__ import annotations

import csv
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.data import feedback_export as fx
from app.schemas.common import IST

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import export_feedback  # noqa: E402

JOURNEY = {
    "journey_id": "j_002",
    "city": "pune",
    "first_mile": {"mode": "walk"},
    "legs": [
        {"mode": "walk"},
        {"mode": "bus", "route_id": "PUN:125"},
        {"mode": "bus", "route_id": "PUN:7"},
    ],
    "last_mile": {"mode": "auto"},
}
WEIGHTS = {"time": 0.3, "cost": 0.2, "safety": 0.15, "crowd": 0.15, "walk": 0.1, "on_time": 0.1}


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_no_export_column_can_identify_a_user() -> None:
    for columns in (fx.CROWD_COLUMNS, fx.CHOICE_COLUMNS):
        fx.check_columns(columns)  # does not raise
        assert not {"user_id", "request_id", "booking_id", "journey_id"} & set(columns)
    assert fx.CROWD_COLUMNS == ("city", "route_id", "stop_id", "time", "crowd", "could_board")


@pytest.mark.parametrize(
    "column", ["user_id", "USER", "phone_hash", "request_id", "booking_id", "device_token"]
)
def test_identifying_columns_are_refused(tmp_path: Path, column: str) -> None:
    with pytest.raises(fx.PrivacyError):
        fx.write_csv(tmp_path / "x.csv", ["city", column], [])
    assert not (tmp_path / "x.csv").exists()


def test_write_csv_drops_every_key_that_is_not_a_listed_column(tmp_path: Path) -> None:
    row = {
        "city": "pune",
        "route_id": "PUN:125",
        "stop_id": "PUN:S_2231",
        "time": "2026-11-23T08:45:00+05:30",
        "crowd": "Packed",
        "could_board": "false",
        "user_id": "u_secret",
        "request_id": "r_secret",
    }
    path = tmp_path / "crowd_feedback_2026-11-23.csv"
    assert fx.write_csv(path, fx.CROWD_COLUMNS, [row]) == 1
    text = path.read_text(encoding="utf-8")
    assert "u_secret" not in text and "r_secret" not in text and "user" not in text
    assert read(path) == [{k: v for k, v in row.items() if k in fx.CROWD_COLUMNS}]
    assert not list(tmp_path.glob("*.tmp"))  # written atomically


def test_an_empty_day_still_writes_the_header(tmp_path: Path) -> None:
    path = tmp_path / "route_choices_2026-11-23.csv"
    assert fx.write_csv(path, fx.CHOICE_COLUMNS, []) == 0
    assert path.read_text(encoding="utf-8").strip() == ",".join(fx.CHOICE_COLUMNS)


def test_crowd_row_keeps_the_tap_and_writes_ist_time() -> None:
    raw = {
        "city": "pune",
        "route_id": "PUN:125",
        "stop_id": "PUN:S_2231",
        "time": datetime(2026, 11, 23, 3, 15, tzinfo=UTC),
        "crowd": "Seats",
        "could_board": True,
    }
    assert fx.crowd_row(raw) == {
        "city": "pune",
        "route_id": "PUN:125",
        "stop_id": "PUN:S_2231",
        "time": "2026-11-23T08:45:00+05:30",
        "crowd": "Seats",  # mapping to Low/Medium/High is the ML person's step
        "could_board": "true",
    }


def test_choice_row_is_cut_to_date_and_hour() -> None:
    raw = {
        "created_at": datetime(2026, 11, 23, 3, 47, 12, tzinfo=UTC),  # 09:17 IST, a Monday
        "rank_position": 2,
        "weights": WEIGHTS,
        "journey": JOURNEY,
    }
    row = fx.choice_row(raw)
    assert row == {
        "date": "2026-11-23",
        "hour": 9,
        "day_of_week": 0,
        "city": "pune",
        "rank_position": 2,
        "modes": "walk+bus+auto",
        "w_time": 0.3,
        "w_cost": 0.2,
        "w_safety": 0.15,
        "w_crowd": 0.15,
        "w_walk": 0.1,
        "w_on_time": 0.1,
    }
    assert set(row) == set(fx.CHOICE_COLUMNS)


def test_choice_row_without_booking_or_weights_leaves_those_cells_empty() -> None:
    raw = {"created_at": datetime(2026, 11, 23, 20, 0, tzinfo=IST), "rank_position": 1,
           "weights": None, "journey": None}  # fmt: skip
    row = fx.choice_row(raw)
    assert row["city"] == "" and row["modes"] == ""
    assert all(row[c] == "" for c in fx.WEIGHT_COLUMNS)


def test_journey_city_falls_back_to_the_route_prefix() -> None:
    assert fx.journey_city({"legs": [{"mode": "walk"}, {"route_id": "NSK:12"}]}) == "nashik"
    assert fx.journey_city({"legs": [{"mode": "cab"}]}) == ""


def test_days_are_ist_calendar_days() -> None:
    # 2026-11-24 00:30 IST is still 2026-11-23 in UTC; the export is for the 23rd
    now = datetime(2026, 11, 23, 19, 0, tzinfo=UTC)
    assert fx.yesterday(now) == date(2026, 11, 23)
    start, end = fx.day_bounds(date(2026, 11, 23))
    assert start.isoformat() == "2026-11-23T00:00:00+05:30"
    assert end - start == timedelta(days=1)
    assert fx.file_name(fx.CROWD_PREFIX, date(2026, 11, 3)) == "crowd_feedback_2026-11-03.csv"


def test_script_days_to_export() -> None:
    now = datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
    assert export_feedback.days_to_export(None, 1, now) == [date(2026, 11, 23)]
    assert export_feedback.days_to_export(None, 3, now) == [
        date(2026, 11, 21), date(2026, 11, 22), date(2026, 11, 23)
    ]  # fmt: skip
    assert export_feedback.days_to_export(date(2026, 1, 5), 3, now) == [date(2026, 1, 5)]
