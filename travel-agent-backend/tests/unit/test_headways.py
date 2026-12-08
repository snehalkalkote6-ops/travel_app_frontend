"""Headway rules: gaps booked to the later bus's hour, medians per day type, prev/next lookup."""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.headways import (
    Gaps,
    day_type_of,
    gaps_by_hour,
    gaps_from_table,
    get_gaps,
    median_headways,
)
from app.schemas.common import IST, City

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

ALL_WEEK = {d: {"DAILY"} for d in range(7)}


def hm(h: int, m: int) -> int:
    return h * 3600 + m * 60


def at(h: int, m: int) -> datetime:
    return datetime(2026, 11, 16, h, m, tzinfo=IST)  # a Monday


# --------------------------------------------------------------------------- gaps_by_hour


def test_each_gap_is_booked_to_the_hour_of_the_later_bus() -> None:
    times = [hm(6, 0), hm(6, 20), hm(6, 40), hm(7, 0), hm(7, 15)]
    assert gaps_by_hour(times) == {6: [20.0, 20.0], 7: [20.0, 15.0]}


def test_unsorted_and_duplicate_times_are_cleaned() -> None:
    assert gaps_by_hour([hm(8, 20), hm(8, 0), hm(8, 20), hm(8, 10)]) == {8: [10.0, 10.0]}


def test_one_bus_has_no_gap() -> None:
    assert gaps_by_hour([hm(8, 0)]) == {}
    assert gaps_by_hour([]) == {}


def test_times_after_midnight_fold_into_hours_0_to_23() -> None:
    assert gaps_by_hour([hm(24, 50), hm(25, 10)]) == {1: [20.0]}


# --------------------------------------------------------------------------- median_headways


def test_median_ignores_one_irregular_gap() -> None:
    deps = [(t, "DAILY") for t in (hm(9, 0), hm(9, 10), hm(9, 20), hm(9, 50), hm(10, 0))]
    # gaps in hour 9: 10, 10, 30 -> median 10 (a mean would say 16.7)
    result = median_headways({("PUN:125", "PUN:A", "0"): deps}, ALL_WEEK)
    assert result[("PUN:125", "PUN:A", 9, "weekday")] == 10.0
    assert result[("PUN:125", "PUN:A", 10, "weekday")] == 10.0


def test_directions_are_not_merged() -> None:
    # every 20 min each way through the same stop, offset by 10 min: merging would say 10
    out = [(hm(8, m), "DAILY") for m in (0, 20, 40)]
    back = [(hm(8, m), "DAILY") for m in (10, 30, 50)]
    result = median_headways(
        {("PUN:125", "PUN:SHIVAJINAGAR", "0"): out, ("PUN:125", "PUN:SHIVAJINAGAR", "1"): back},
        ALL_WEEK,
    )
    assert result[("PUN:125", "PUN:SHIVAJINAGAR", 8, "weekday")] == 20.0


def test_each_day_type_uses_only_its_services() -> None:
    weekday = [(hm(8, m), "WK") for m in (0, 10, 20, 30, 40, 50)]
    saturday = [(hm(8, m), "SAT") for m in (0, 30)]
    services = {**{d: {"WK"} for d in range(5)}, 5: {"SAT"}, 6: set()}
    result = median_headways({("PUN:1", "PUN:A", "0"): weekday + saturday}, services)
    assert result == {
        ("PUN:1", "PUN:A", 8, "weekday"): 10.0,
        ("PUN:1", "PUN:A", 8, "saturday"): 30.0,
    }


def test_medians_are_rounded_to_one_decimal() -> None:
    deps = [(t, "DAILY") for t in (0, 400, 800)]  # 6.666... min apart
    assert median_headways({("PUN:1", "PUN:A", "0"): deps}, ALL_WEEK)[
        ("PUN:1", "PUN:A", 0, "sunday")
    ] == pytest.approx(6.7)


# --------------------------------------------------------------------------- lookup


def test_day_type_of() -> None:
    assert day_type_of(date(2026, 11, 16)) == "weekday"  # Monday
    assert day_type_of(date(2026, 11, 14)) == "saturday"
    assert day_type_of(date(2026, 11, 15)) == "sunday"
    assert day_type_of(date(2026, 11, 16), holiday=True) == "sunday"


def test_prev_gap_is_the_departure_hour_and_next_follows_into_the_peak() -> None:
    hourly = {7: 15.0, 8: 10.0, 9: 10.0}
    assert gaps_from_table(hourly, at(7, 55)) == Gaps(15.0, 10.0)  # next bus ~08:10, a peak hour
    assert gaps_from_table(hourly, at(9, 0)) == Gaps(10.0, 10.0)
    assert gaps_from_table(hourly, at(9, 55)) == Gaps(10.0, None)  # no service after 10:00


def test_no_row_for_the_hour_gives_none_and_looks_one_hour_on() -> None:
    assert gaps_from_table({6: 20.0}, at(5, 45)) == Gaps(None, 20.0)
    assert gaps_from_table({}, at(12, 0)) == Gaps(None, None)


def test_lookup_uses_india_time() -> None:
    utc_0230 = datetime.fromisoformat("2026-11-16T02:30:00+00:00")  # 08:00 IST
    assert gaps_from_table({8: 10.0}, utc_0230).prev_bus_gap_min == 10.0


async def test_get_gaps_rejects_naive_times() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        await get_gaps(cast(AsyncSession, None), "PUN:125", "PUN:A", datetime(2026, 11, 16, 8))


# --------------------------------------------------------------------------- whole feed, no DB


def test_build_on_demo_feed_matches_its_timetable(tmp_path: Path) -> None:
    """At the 125's terminus the medians equal the generator's 20 / 15 / 10 min headways; the
    return trips that END there are not counted as departures."""
    from build_headways import compute
    from make_demo_gtfs import build_feed, write_zip

    zip_path = tmp_path / "demo.zip"
    write_zip(build_feed(date(2026, 1, 1), date(2027, 12, 31)), zip_path)
    headways = compute(zip_path, City.pune)

    terminus = {h: g for (r, s, h, d), g in headways.items()
                if (r, s, d) == ("PUN:125", "PUN:HINJ_PH1", "weekday")}  # fmt: skip
    assert terminus[6] == 20.0 and terminus[7] == 15.0 and terminus[9] == 10.0
    assert terminus[13] == 20.0 and terminus[18] == 10.0
    assert all(key[0].startswith("PUN:") and key[1].startswith("PUN:") for key in headways)
    assert {d for _, _, _, d in headways} == {"weekday", "saturday", "sunday"}
