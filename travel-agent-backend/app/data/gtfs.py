"""GTFS parsing helpers shared by scripts/load_gtfs.py and scripts/build_headways.py.

Everything here is pure (no database): read a table out of the zip, prefix IDs with the city
(Backend Guide section 11 step 2), classify stops, map route types to our modes, and work out on
which weekdays each service runs. Plain deterministic rules (CLAUDE.md rule 2), unit tested in
tests/unit/test_gtfs_loading.py.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import Any

from app.schemas.common import CITY_PREFIX, City

PREFIX_BY_CITY: dict[City, str] = {city: prefix for prefix, city in CITY_PREFIX.items()}

STOP_TYPES = ("college", "it_park", "station", "other")

# First matching group wins, in this order. "station" goes first: a stop named "Pune University
# Metro Station" is above all an interchange. Keywords match whole words, case-insensitive, after
# punctuation is turned into spaces ("IT-Park" -> "it park").
STOP_TYPE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("station", ("station", "stn", "railway", "rly", "metro", "terminus", "bus stand")),
    ("college", ("college", "university", "institute", "polytechnic", "vidyapeeth", "vidyapith")),
    ("it_park", ("it park", "tech park", "infotech", "software park", "phase", "sez")),
)

LOADABLE_LOCATION_TYPES = frozenset({"", "0", "1"})  # stop/platform and station; not entrances


# --------------------------------------------------------------------------- IDs


def city_prefix(city: City | str) -> str:
    """'pune' -> 'PUN'. Raises ValueError for an unknown city."""
    return PREFIX_BY_CITY[City(city)]


def prefix_id(raw: str, city: City | str) -> str:
    """Plain GTFS id -> 'PUN:<id>'. Idempotent: an id already carrying this city's prefix is kept.

    An id that already carries *another* city's prefix is an error (wrong feed for this city).
    """
    value = raw.strip()
    if not value:
        raise ValueError("empty GTFS id")
    prefix = city_prefix(city)
    head, sep, rest = value.partition(":")
    if sep and head in CITY_PREFIX:
        if head != prefix:
            raise ValueError(f"id {value!r} has prefix {head}: but the city is {City(city).value}")
        if not rest:
            raise ValueError(f"id {value!r} has a prefix but nothing after it")
        return value
    return f"{prefix}:{value}"


# --------------------------------------------------------------------------- classification


def _words(text: str) -> str:
    """Lower case, punctuation to spaces, single spaces, padded so ' kw ' finds whole words."""
    return " " + " ".join(re.sub(r"[^0-9a-z]+", " ", text.lower()).split()) + " "


def classify_stop_type(name: str) -> str:
    """college, it_park, station or other, from keywords in the stop name."""
    words = _words(name)
    for stop_type, keywords in STOP_TYPE_KEYWORDS:
        if any(f" {kw} " in words for kw in keywords):
            return stop_type
    return "other"


def route_mode(route_type: str) -> str | None:
    """GTFS route_type (basic or extended) -> bus, metro or train; None for modes we do not use."""
    try:
        t = int(route_type)
    except ValueError:
        return None
    if t in (3, 11) or 700 <= t <= 800:  # bus, trolleybus, extended bus types
        return "bus"
    if t in (0, 1, 5, 12) or 400 <= t < 500 or 900 <= t < 1000:  # tram, subway, monorail
        return "metro"
    if t == 2 or 100 <= t < 200:  # rail
        return "train"
    return None


def bus_type(*texts: str) -> str:
    """standard, ac, mini or electric from words in the route names (GTFS has no bus-type field)."""
    words = _words(" ".join(texts))
    if any(f" {kw} " in words for kw in ("electric", "e bus", "ebus", "ev")):
        return "electric"
    if any(f" {kw} " in words for kw in ("ac", "a c", "air conditioned")):
        return "ac"
    if " mini " in words:
        return "mini"
    return "standard"


# --------------------------------------------------------------------------- reading


def iter_table(zf: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
    """Stream the rows of one GTFS file as dicts; nothing if the (optional) file is missing.

    Tolerates a UTF-8 BOM, stray spaces around headers/values, and feeds zipped inside a folder.
    """
    member = next((m for m in zf.namelist() if m.rsplit("/", 1)[-1] == name), None)
    if member is None:
        return
    with zf.open(member) as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
        for row in reader:
            yield {(k or "").strip(): (v or "").strip() for k, v in row.items()}


def parse_gtfs_time(value: str) -> int | None:
    """'08:20:00' -> seconds after the service day's midnight; may exceed 24 h ('25:10:00').

    Empty (a non-timepoint stop with no time) gives None.
    """
    if not value:
        return None
    h, m, s = (int(part) for part in value.split(":"))
    return h * 3600 + m * 60 + s


def is_demo_feed(feed_info: Iterable[dict[str, str]]) -> bool:
    """True when feed_info.txt says is_demo=true or the version starts with DEMO."""
    return any(
        row.get("is_demo", "").lower() == "true" or row.get("feed_version", "").startswith("DEMO")
        for row in feed_info
    )


# --------------------------------------------------------------------------- records


def stop_record(row: dict[str, str], city: City | str) -> dict[str, Any] | None:
    """stops.txt row -> stops table values; None for entrances, nodes or rows without a position."""
    if row.get("location_type", "") not in LOADABLE_LOCATION_TYPES:
        return None
    if not row.get("stop_lat") or not row.get("stop_lon"):
        return None
    name = row.get("stop_name") or row["stop_id"]
    return {
        "stop_id": prefix_id(row["stop_id"], city),
        "city": City(city).value,
        "name": name,
        "name_hi": None,  # filled later from the gazetteer / translations; upserts never erase them
        "name_mr": None,
        "lat": float(row["stop_lat"]),
        "lon": float(row["stop_lon"]),
        "stop_type": classify_stop_type(name),
    }


def route_record(row: dict[str, str], city: City | str) -> dict[str, Any] | None:
    """routes.txt row -> routes table values; None for modes we do not plan (ferry, cable car)."""
    mode = route_mode(row.get("route_type", ""))
    if mode is None:
        return None
    short = row.get("route_short_name") or row.get("route_long_name") or row["route_id"]
    names = (short, row.get("route_long_name", ""), row.get("route_desc", ""))
    return {
        "route_id": prefix_id(row["route_id"], city),
        "city": City(city).value,
        "short_name": short,
        "mode": mode,
        "bus_type": bus_type(*names) if mode == "bus" else None,
    }


# --------------------------------------------------------------------------- calendar


def services_by_weekday(
    calendar: Iterable[dict[str, str]], calendar_dates: Iterable[dict[str, str]] = ()
) -> dict[int, set[str]]:
    """Weekday (0 = Monday .. 6 = Sunday) -> service_ids running on that day of a normal week.

    calendar.txt gives the weekly pattern. Services that appear only in calendar_dates.txt (feeds
    that list every date instead of a pattern) run on the weekdays of their added dates
    (exception_type 1). Removals for single holidays are ignored: we want the typical week.
    """
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    result: dict[int, set[str]] = {d: set() for d in range(7)}
    in_calendar: set[str] = set()
    for row in calendar:
        in_calendar.add(row["service_id"])
        for d, day in enumerate(days):
            if row.get(day) == "1":
                result[d].add(row["service_id"])
    for row in calendar_dates:
        if row["service_id"] in in_calendar or row.get("exception_type") != "1":
            continue
        day_of_week = datetime.strptime(row["date"], "%Y%m%d").date().weekday()
        result[day_of_week].add(row["service_id"])
    return result
