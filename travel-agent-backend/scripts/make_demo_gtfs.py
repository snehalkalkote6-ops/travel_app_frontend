"""Generate a small, SYNTHETIC Pune bus GTFS feed so OTP can plan transit before real PMPML data.

    python scripts/make_demo_gtfs.py            -> routing/demo_pune_gtfs.zip
    python scripts/make_demo_gtfs.py --out x.zip

THIS IS DEMO DATA (is_demo = true). The stops are at real Pune places on real roads, but the
route numbers, stop sequences and timetables are invented. It must never be loaded as real data:
feed_info.txt carries feed_version "DEMO-..." and an extra column is_demo=true, the agency and
every route say DEMO, and the zip contains README_DEMO.txt.

How the timetable is made (all deterministic, no randomness):
- Every route runs in both directions (direction_id 0 = outbound, 1 = return, stops reversed).
- First departure 06:00, last departure no later than 22:00 from each end.
- Gap between departures depends on the hour: 10 min in peaks (08-11, 17-21), 15 min in the
  shoulder hours (07, 11, 16, 21), 20 min otherwise. Same peak windows as app/stubs/_base.py.
- Running time between two stops = straight-line distance x ROAD_FACTOR / average speed for
  the hour the trip starts: 13 km/h in the peaks (same windows as above), 16 km/h otherwise.
  These are AVERAGE speeds including time standing at stops, typical of city buses in Pune
  traffic, so there is no separate dwell time. Times are rounded to whole minutes.
- One service_id (DAILY) runs every day of the week.

IDs inside the GTFS are plain (stop "SWARGATE", route "125"). OTP adds the feedId from
routing/build-config.json ("PUN:125"); scripts/load_gtfs.py adds PUN: for the database.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import sys
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.stubs._base import is_peak, is_shoulder  # noqa: E402

DEFAULT_OUT = ROOT / "routing" / "demo_pune_gtfs.zip"

AGENCY_ID = "DEMO_PUNE_BUS"
SERVICE_ID = "DAILY"
TIMEZONE = "Asia/Kolkata"

FIRST_DEPARTURE_MIN = 6 * 60  # 06:00
LAST_DEPARTURE_MIN = 22 * 60  # 22:00
HEADWAY_PEAK_MIN = 10
HEADWAY_SHOULDER_MIN = 15
HEADWAY_OFFPEAK_MIN = 20

ROAD_FACTOR = 1.3  # roads are ~30 % longer than the straight line between stops
# average speeds including stops (no separate dwell time)
SPEED_KMH_PEAK = 13.0
SPEED_KMH_OFFPEAK = 16.0


@dataclass(frozen=True)
class Stop:
    stop_id: str
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Route:
    route_id: str  # plain GTFS id; also the number painted on the bus
    long_name: str
    stop_ids: tuple[str, ...]  # outbound order; the return trip uses the reverse


# Real places on real roads; coordinates are approximate (good to ~100-200 m).
STOPS: tuple[Stop, ...] = (
    # Hinjewadi - Wakad - Aundh - University Road - Shivajinagar - Swargate
    Stop("HINJ_PH1", "Hinjewadi Phase 1", 18.5918, 73.7383),
    Stop("BHUMKAR", "Bhumkar Chowk", 18.5995, 73.7545),
    Stop("WAKAD", "Wakad Chowk", 18.5988, 73.7640),
    Stop("KASPATE", "Kaspate Wasti", 18.5960, 73.7760),
    Stop("JAGTAP", "Jagtap Dairy", 18.5925, 73.7880),
    Stop("SANGVI_PHATA", "Sangvi Phata", 18.5695, 73.8100),
    Stop("AUNDH", "Aundh (Parihar Chowk)", 18.5590, 73.8075),
    Stop("SPPU", "Pune University Chowk", 18.5375, 73.8295),
    Stop("SHIVAJINAGAR", "Shivajinagar", 18.5308, 73.8475),
    Stop("PMC", "PMC Building", 18.5236, 73.8530),
    Stop("MANDAI", "Mandai", 18.5115, 73.8560),
    Stop("SWARGATE", "Swargate", 18.5018, 73.8636),
    # Swargate - Solapur Road - Hadapsar
    Stop("PULGATE", "Pulgate", 18.5035, 73.8800),
    Stop("FATIMA_NAGAR", "Fatima Nagar", 18.5045, 73.9005),
    Stop("RAMTEKDI", "Ramtekdi", 18.5040, 73.9135),
    Stop("MAGARPATTA", "Magarpatta Chowk", 18.5030, 73.9255),
    Stop("HADAPSAR", "Hadapsar Gadital", 18.5000, 73.9380),
    # Swargate - Tilak Road - Deccan - Karve Road - Kothrud
    Stop("SP_COLLEGE", "S P College", 18.5075, 73.8510),
    Stop("ALKA", "Alka Talkies Chowk", 18.5140, 73.8455),
    Stop("DECCAN", "Deccan Gymkhana", 18.5167, 73.8411),
    Stop("NAL_STOP", "Nal Stop", 18.5098, 73.8330),
    Stop("PAUD_PHATA", "Paud Phata", 18.5075, 73.8255),
    Stop("KARVE_PUTALA", "Karve Putala", 18.5040, 73.8125),
    Stop("KOTHRUD_DEPOT", "Kothrud Depot", 18.5010, 73.8055),
    # Shivajinagar - old Mumbai-Pune Highway - Pimpri
    Stop("WAKDEWADI", "Wakdewadi", 18.5385, 73.8490),
    Stop("BOPODI", "Bopodi", 18.5715, 73.8335),
    Stop("DAPODI", "Dapodi", 18.5830, 73.8290),
    Stop("KASARWADI", "Kasarwadi", 18.6040, 73.8195),
    Stop("NASHIK_PHATA", "Nashik Phata", 18.6090, 73.8150),
    Stop("VALLABH_NAGAR", "Vallabh Nagar", 18.6220, 73.8065),
    Stop("PIMPRI", "Pimpri Chowk", 18.6275, 73.8010),
    # Shivajinagar - Pune Station - Nagar Road - Viman Nagar
    Stop("SANGAM_BRIDGE", "Sangam Bridge (RTO)", 18.5290, 73.8580),
    Stop("PUNE_STATION", "Pune Station", 18.5286, 73.8743),
    Stop("BUND_GARDEN", "Bund Garden", 18.5375, 73.8830),
    Stop("YERAWADA", "Yerawada", 18.5525, 73.8880),
    Stop("SHASTRINAGAR", "Shastrinagar", 18.5535, 73.8985),
    Stop("PHOENIX", "Phoenix Marketcity", 18.5620, 73.9165),
    Stop("VIMAN_NAGAR", "Viman Nagar Chowk", 18.5675, 73.9140),
)

ROUTES: tuple[Route, ...] = (
    Route(
        "125",
        "Hinjewadi Phase 1 - Swargate",
        (
            "HINJ_PH1", "BHUMKAR", "WAKAD", "KASPATE", "JAGTAP", "SANGVI_PHATA", "AUNDH",
            "SPPU", "SHIVAJINAGAR", "PMC", "MANDAI", "SWARGATE",
        ),
    ),
    Route(
        "201",
        "Swargate - Hadapsar Gadital",
        ("SWARGATE", "PULGATE", "FATIMA_NAGAR", "RAMTEKDI", "MAGARPATTA", "HADAPSAR"),
    ),
    Route(
        "52",
        "Swargate - Kothrud Depot",
        (
            "SWARGATE", "SP_COLLEGE", "ALKA", "DECCAN", "NAL_STOP", "PAUD_PHATA",
            "KARVE_PUTALA", "KOTHRUD_DEPOT",
        ),
    ),
    Route(
        "101",
        "Shivajinagar - Pimpri Chowk",
        (
            "SHIVAJINAGAR", "WAKDEWADI", "BOPODI", "DAPODI", "KASARWADI", "NASHIK_PHATA",
            "VALLABH_NAGAR", "PIMPRI",
        ),
    ),
    Route(
        "148",
        "Shivajinagar - Viman Nagar",
        (
            "SHIVAJINAGAR", "SANGAM_BRIDGE", "PUNE_STATION", "BUND_GARDEN", "YERAWADA",
            "SHASTRINAGAR", "PHOENIX", "VIMAN_NAGAR",
        ),
    ),
)  # fmt: skip

README_DEMO = """\
DEMO GTFS FEED - is_demo = true

This feed is SYNTHETIC. It was generated by scripts/make_demo_gtfs.py so that OpenTripPlanner
can plan bus journeys before the real PMPML GTFS (dataset D1) is available.

- Stop names and coordinates are real Pune places (approximate).
- Route numbers, stop sequences, frequencies and times are INVENTED.
- Do not use it for real travel advice or load it as real data; replace it with the real feed.
"""


# --------------------------------------------------------------------------- timetable rules


def headway_min(hour: int) -> int:
    """Minutes until the next departure for a bus leaving in this hour."""
    if is_peak(hour):
        return HEADWAY_PEAK_MIN
    if is_shoulder(hour):
        return HEADWAY_SHOULDER_MIN
    return HEADWAY_OFFPEAK_MIN


def speed_kmh(hour: int) -> float:
    """Average speed (stops included) for a trip starting in this hour."""
    return SPEED_KMH_PEAK if is_peak(hour) else SPEED_KMH_OFFPEAK


def departure_minutes() -> list[int]:
    """Departure times from the first stop, in minutes after midnight, 06:00 to 22:00."""
    times: list[int] = []
    t = FIRST_DEPARTURE_MIN
    while t <= LAST_DEPARTURE_MIN:
        times.append(t)
        t += headway_min(t // 60)
    return times


def haversine_km(a: Stop, b: Stop) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def stop_offsets_s(stops: list[Stop], hour: int) -> list[int]:
    """Seconds from the first stop to each stop, rounded to whole minutes (first is 0)."""
    elapsed = 0.0
    offsets = [0]
    for prev, cur in zip(stops, stops[1:], strict=False):
        elapsed += haversine_km(prev, cur) * ROAD_FACTOR / speed_kmh(hour) * 3600
        offsets.append(round(elapsed / 60) * 60)
    return offsets


def gtfs_time(seconds: int) -> str:
    """GTFS HH:MM:SS; hours may pass 24 for trips running after midnight."""
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


# --------------------------------------------------------------------------- feed building

Table = list[list[str]]


def _trips(stops_by_id: dict[str, Stop]) -> Iterator[tuple[list[str], Table]]:
    """Yield (trips.txt row, its stop_times.txt rows) for every route, direction and departure."""
    for route in ROUTES:
        for direction in (0, 1):
            ids = list(route.stop_ids if direction == 0 else reversed(route.stop_ids))
            stops = [stops_by_id[i] for i in ids]
            for dep in departure_minutes():
                trip_id = f"{route.route_id}_{direction}_{dep // 60:02d}{dep % 60:02d}"
                trip = [route.route_id, SERVICE_ID, trip_id, stops[-1].name, str(direction)]
                start_s = dep * 60
                times = [
                    [trip_id, gtfs_time(start_s + off), gtfs_time(start_s + off), s.stop_id,
                     str(seq), "1"]
                    for seq, (s, off) in enumerate(
                        zip(stops, stop_offsets_s(stops, dep // 60), strict=True), start=1
                    )
                ]  # fmt: skip
                yield trip, times


def build_feed(start: date, end: date) -> dict[str, Table]:
    """Every GTFS file as header + rows, keyed by file name."""
    stops_by_id = {s.stop_id: s for s in STOPS}
    window = [start.strftime("%Y%m%d"), end.strftime("%Y%m%d")]

    trips: Table = [["route_id", "service_id", "trip_id", "trip_headsign", "direction_id"]]
    stop_times: Table = [
        ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "timepoint"]
    ]
    for trip, times in _trips(stops_by_id):
        trips.append(trip)
        stop_times.extend(times)

    return {
        "agency.txt": [
            ["agency_id", "agency_name", "agency_url", "agency_timezone", "agency_lang"],
            [
                AGENCY_ID,
                "DEMO Pune Bus (synthetic, not PMPML)",
                "https://example.com/demo-gtfs",
                TIMEZONE,
                "en",
            ],
        ],
        "stops.txt": [
            ["stop_id", "stop_name", "stop_lat", "stop_lon", "location_type"],
            *[[s.stop_id, s.name, f"{s.lat:.6f}", f"{s.lon:.6f}", "0"] for s in STOPS],
        ],
        "routes.txt": [
            [
                "route_id",
                "agency_id",
                "route_short_name",
                "route_long_name",
                "route_desc",
                "route_type",
            ],
            *[
                [
                    r.route_id,
                    AGENCY_ID,
                    r.route_id,
                    f"{r.long_name} (DEMO)",
                    "DEMO route: invented timetable, not real PMPML service",
                    "3",
                ]
                for r in ROUTES
            ],
        ],
        "trips.txt": trips,
        "stop_times.txt": stop_times,
        "calendar.txt": [
            [
                "service_id",
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
                "start_date",
                "end_date",
            ],
            [SERVICE_ID, "1", "1", "1", "1", "1", "1", "1", *window],
        ],
        "feed_info.txt": [
            [
                "feed_publisher_name",
                "feed_publisher_url",
                "feed_lang",
                "feed_start_date",
                "feed_end_date",
                "feed_version",
                "is_demo",
            ],
            [
                "DEMO - synthetic data (scripts/make_demo_gtfs.py)",
                "https://example.com/demo-gtfs",
                "en",
                *window,
                f"DEMO-{start:%Y%m%d}",
                "true",
            ],
        ],
    }


def _csv(rows: Table) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def write_zip(feed: dict[str, Table], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    stamp = (2026, 1, 1, 0, 0, 0)  # fixed timestamp: same input gives a byte-identical zip
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(zipfile.ZipInfo("README_DEMO.txt", stamp), README_DEMO.encode("utf-8"))
        for name, rows in feed.items():
            info = zipfile.ZipInfo(name, stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, _csv(rows))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    year = date.today().year  # service valid Jan 1 this year .. Dec 31 next year
    feed = build_feed(date(year, 1, 1), date(year + 1, 12, 31))
    write_zip(feed, args.out)

    n_trips = len(feed["trips.txt"]) - 1
    n_times = len(feed["stop_times.txt"]) - 1
    print(f"DEMO GTFS (is_demo=true) written to {args.out}")
    print(f"  {len(STOPS)} stops, {len(ROUTES)} routes, {n_trips} trips, {n_times} stop_times")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
