"""GTFS loading rules: ID prefixing, stop_type classification, modes, records, calendar."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.data.gtfs import (
    bus_type,
    classify_stop_type,
    is_demo_feed,
    iter_table,
    parse_gtfs_time,
    prefix_id,
    route_mode,
    route_record,
    services_by_weekday,
    stop_record,
)

# --------------------------------------------------------------------------- prefixing


@pytest.mark.parametrize(
    ("city", "expected"),
    [("pune", "PUN:SWARGATE"), ("mumbai", "MUM:SWARGATE"), ("nashik", "NSK:SWARGATE")],
)
def test_prefix_per_city(city: str, expected: str) -> None:
    assert prefix_id("SWARGATE", city) == expected


def test_prefix_is_idempotent_and_strips_spaces() -> None:
    assert prefix_id(" 125 ", "pune") == "PUN:125"
    assert prefix_id("PUN:125", "pune") == "PUN:125"  # re-running never gives PUN:PUN:125
    assert prefix_id(prefix_id("S_2231", "pune"), "pune") == "PUN:S_2231"


def test_prefix_keeps_ids_that_merely_contain_a_colon() -> None:
    assert prefix_id("1:23", "pune") == "PUN:1:23"


@pytest.mark.parametrize("raw", ["", "   ", "MUM:125", "PUN:"])
def test_prefix_rejects_empty_and_wrong_city(raw: str) -> None:
    with pytest.raises(ValueError):
        prefix_id(raw, "pune")


def test_prefix_rejects_unknown_city() -> None:
    with pytest.raises(ValueError):
        prefix_id("125", "delhi")


# --------------------------------------------------------------------------- stop_type


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Pune University Chowk", "college"),
        ("S P College", "college"),
        ("COEP College of Engineering", "college"),
        ("Hinjewadi Phase 1", "it_park"),
        ("Rajiv Gandhi IT Park", "it_park"),
        ("Magarpatta IT-Park Gate", "it_park"),  # punctuation is ignored
        ("Pune Station", "station"),
        ("Shivajinagar Railway Stn", "station"),
        ("Pune University Metro Station", "station"),  # station wins over college
        ("Swargate", "other"),
        ("Phaseout Lane", "other"),  # whole words only
        ("Stationery Market", "other"),
        ("", "other"),
    ],
)
def test_classify_stop_type(name: str, expected: str) -> None:
    assert classify_stop_type(name) == expected


# --------------------------------------------------------------------------- routes


@pytest.mark.parametrize(
    ("route_type", "mode"),
    [("3", "bus"), ("700", "bus"), ("1", "metro"), ("401", "metro"), ("2", "train"),
     ("109", "train"), ("4", None), ("x", None)],
)  # fmt: skip
def test_route_mode(route_type: str, mode: str | None) -> None:
    assert route_mode(route_type) == mode


def test_bus_type_from_names() -> None:
    assert bus_type("125", "Hinjewadi - Swargate") == "standard"
    assert bus_type("E-Bus 7") == "electric"
    assert bus_type("Swargate AC Shuttle") == "ac"
    assert bus_type("Mini 12") == "mini"
    assert bus_type("Accra Road", "Coach") == "standard"  # 'ac' only as a whole word


def test_records_are_prefixed_and_shaped_for_the_tables() -> None:
    stop = stop_record(
        {"stop_id": "HINJ_PH1", "stop_name": "Hinjewadi Phase 1", "stop_lat": "18.5918",
         "stop_lon": "73.7383", "location_type": "0"},
        "pune",
    )  # fmt: skip
    assert stop == {
        "stop_id": "PUN:HINJ_PH1",
        "city": "pune",
        "name": "Hinjewadi Phase 1",
        "name_hi": None,
        "name_mr": None,
        "lat": 18.5918,
        "lon": 73.7383,
        "stop_type": "it_park",
    }
    entrance = {"stop_id": "E1", "stop_name": "Gate", "stop_lat": "1", "stop_lon": "1",
                "location_type": "2"}  # fmt: skip
    assert stop_record(entrance, "pune") is None

    route = route_record(
        {"route_id": "125", "route_short_name": "125", "route_long_name": "Hinjewadi - Swargate",
         "route_type": "3"},
        "pune",
    )  # fmt: skip
    assert route == {
        "route_id": "PUN:125",
        "city": "pune",
        "short_name": "125",
        "mode": "bus",
        "bus_type": "standard",
    }
    assert route_record({"route_id": "F", "route_type": "4"}, "pune") is None  # ferry


# --------------------------------------------------------------------------- files and calendar


def test_iter_table_handles_bom_spaces_folders_and_missing_files() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("feed/stops.txt", "﻿stop_id, stop_name\nA , Alpha\n")
    with zipfile.ZipFile(buf) as zf:
        assert list(iter_table(zf, "stops.txt")) == [{"stop_id": "A", "stop_name": "Alpha"}]
        assert list(iter_table(zf, "calendar_dates.txt")) == []


def test_parse_gtfs_time() -> None:
    assert parse_gtfs_time("08:20:00") == 8 * 3600 + 20 * 60
    assert parse_gtfs_time("25:10:00") == 25 * 3600 + 10 * 60  # after midnight, same service day
    assert parse_gtfs_time("") is None


def test_is_demo_feed() -> None:
    assert is_demo_feed([{"feed_version": "x", "is_demo": "true"}])
    assert is_demo_feed([{"feed_version": "DEMO-20260101"}])
    assert not is_demo_feed([{"feed_version": "2026.11"}])
    assert not is_demo_feed([])


def test_services_by_weekday_from_calendar_and_calendar_dates() -> None:
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    calendar = [
        {"service_id": "WK", **{d: "1" if i < 5 else "0" for i, d in enumerate(days)}},
        {"service_id": "SAT", **{d: "1" if d == "saturday" else "0" for d in days}},
    ]
    calendar_dates = [
        {"service_id": "SUNONLY", "date": "20261115", "exception_type": "1"},  # a Sunday
        {"service_id": "WK", "date": "20261116", "exception_type": "2"},  # holiday: ignored
    ]
    services = services_by_weekday(calendar, calendar_dates)
    assert services[0] == {"WK"} and services[4] == {"WK"}
    assert services[5] == {"SAT"}
    assert services[6] == {"SUNONLY"}
