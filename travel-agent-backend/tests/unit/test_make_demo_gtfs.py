"""Demo GTFS generator: timetable rules, referential integrity, and the is_demo label."""

from __future__ import annotations

import csv
import io
import sys
import zipfile
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from make_demo_gtfs import (  # noqa: E402
    ROAD_FACTOR,
    ROUTES,
    STOPS,
    build_feed,
    departure_minutes,
    haversine_km,
    headway_min,
    stop_offsets_s,
    write_zip,
)

FEED = build_feed(date(2026, 1, 1), date(2027, 12, 31))


def rows(name: str) -> list[dict[str, str]]:
    header, *body = FEED[name]
    return [dict(zip(header, r, strict=True)) for r in body]


def to_s(hhmmss: str) -> int:
    h, m, s = map(int, hhmmss.split(":"))
    return h * 3600 + m * 60 + s


def test_headways_are_10_to_20_min_and_peaks_are_most_frequent() -> None:
    assert {headway_min(h) for h in range(6, 23)} <= {10, 15, 20}
    assert headway_min(9) == 10 and headway_min(18) == 10  # peaks
    assert headway_min(13) == 20 and headway_min(6) == 20  # off-peak


def test_departures_run_from_0600_to_2200() -> None:
    deps = departure_minutes()
    assert deps[0] == 6 * 60
    assert deps[-1] <= 22 * 60
    gaps = {b - a for a, b in zip(deps, deps[1:], strict=False)}
    assert gaps <= {10, 15, 20}


def test_every_reference_resolves() -> None:
    stop_ids = {s["stop_id"] for s in rows("stops.txt")}
    route_ids = {r["route_id"] for r in rows("routes.txt")}
    trip_ids = {t["trip_id"] for t in rows("trips.txt")}
    assert len(stop_ids) == len(STOPS) and len(route_ids) == len(ROUTES)
    assert {t["route_id"] for t in rows("trips.txt")} == route_ids
    assert {st["stop_id"] for st in rows("stop_times.txt")} <= stop_ids
    assert {st["trip_id"] for st in rows("stop_times.txt")} == trip_ids
    assert all(":" not in i for i in stop_ids | route_ids)  # plain ids; PUN: comes later


def test_stop_times_increase_along_each_trip() -> None:
    by_trip: dict[str, list[int]] = {}
    for st in rows("stop_times.txt"):
        assert st["arrival_time"] <= st["departure_time"]
        by_trip.setdefault(st["trip_id"], []).append(to_s(st["departure_time"]))
    for times in by_trip.values():
        assert all(b > a for a, b in zip(times, times[1:], strict=False))


def test_route_125_runs_hinjewadi_to_swargate_and_back() -> None:
    first = rows("trips.txt")[0]
    assert first["route_id"] == "125" and first["trip_headsign"] == "Swargate"
    headsigns = {t["trip_headsign"] for t in rows("trips.txt") if t["route_id"] == "125"}
    assert headsigns == {"Swargate", "Hinjewadi Phase 1"}


def test_feed_is_labelled_demo_and_runs_every_day(tmp_path: Path) -> None:
    (info,) = rows("feed_info.txt")
    assert info["is_demo"] == "true" and info["feed_version"].startswith("DEMO")
    (cal,) = rows("calendar.txt")
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    assert all(cal[d] == "1" for d in days)
    assert rows("agency.txt")[0]["agency_timezone"] == "Asia/Kolkata"

    out = tmp_path / "demo.zip"
    write_zip(FEED, out)
    with zipfile.ZipFile(out) as zf:
        assert "is_demo = true" in zf.read("README_DEMO.txt").decode()
        stops = list(csv.DictReader(io.StringIO(zf.read("stops.txt").decode())))
    assert len(stops) == len(STOPS)


def test_average_bus_speed_is_13_kmh_in_peaks_and_16_otherwise() -> None:
    by_id = {s.stop_id: s for s in STOPS}
    for route in ROUTES:
        stops = [by_id[i] for i in route.stop_ids]
        road_km = sum(haversine_km(a, b) for a, b in zip(stops, stops[1:], strict=False))
        road_km *= ROAD_FACTOR
        for hour, expected in ((9, 13.0), (18, 13.0), (13, 16.0), (7, 16.0), (21, 16.0)):
            hours = stop_offsets_s(stops, hour)[-1] / 3600
            assert road_km / hours == pytest.approx(expected, abs=0.6), (route.route_id, hour)
