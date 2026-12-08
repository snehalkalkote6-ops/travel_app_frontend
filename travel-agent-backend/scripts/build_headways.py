"""Build the headways table from a GTFS zip (Backend Guide section 11, step 3).

    python -m scripts.build_headways routing/demo_pune_gtfs.zip pune

Reads trips.txt, stop_times.txt (twice, streaming: first to find each trip's last stop, which is
skipped because nobody boards there), calendar.txt and calendar_dates.txt, computes the median
gap in minutes between consecutive buses per (route, stop, hour, day_type) with
app/data/headways.py median_headways(), and replaces that city's rows in the headways table in
one transaction (delete PUN:% then insert), so a re-run gives exactly the same table.
Run scripts/load_gtfs.py first so the route and stop IDs exist in routes and stops.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import delete, func, insert, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.data import db  # noqa: E402
from app.data.gtfs import (  # noqa: E402
    city_prefix,
    iter_table,
    parse_gtfs_time,
    prefix_id,
    services_by_weekday,
)
from app.data.headways import DepartureKey, HeadwayKey, median_headways  # noqa: E402
from app.data.models import Headway  # noqa: E402
from app.schemas.common import City  # noqa: E402

CHUNK = 2000  # rows per INSERT (5 columns -> 10 000 bind parameters)


def compute(zip_path: Path, city: City) -> dict[HeadwayKey, float]:
    """Stream the timetable into departures per (route, stop, direction), then take medians."""
    with zipfile.ZipFile(zip_path) as zf:
        services = services_by_weekday(
            iter_table(zf, "calendar.txt"), iter_table(zf, "calendar_dates.txt")
        )
        # trip_id -> (route_id, service_id, direction); direction_id is optional in GTFS,
        # so fall back to the headsign, which also tells the two directions apart
        trips = {
            t["trip_id"]: (
                prefix_id(t["route_id"], city),
                t["service_id"],
                t.get("direction_id") or t.get("trip_headsign", ""),
            )
            for t in iter_table(zf, "trips.txt")
        }
        # pass 1: the last stop of each trip; nobody boards there, and counting those arrivals
        # would mix the other direction's terminating buses into a terminus's departures
        last_seq: dict[str, int] = {}
        for st in iter_table(zf, "stop_times.txt"):
            seq = int(st["stop_sequence"])
            if seq > last_seq.get(st["trip_id"], -1):
                last_seq[st["trip_id"]] = seq
        # pass 2: departures per (route, stop, direction)
        departures: dict[DepartureKey, list[tuple[int, str]]] = defaultdict(list)
        for st in iter_table(zf, "stop_times.txt"):
            trip = trips.get(st["trip_id"])
            seconds = parse_gtfs_time(st.get("departure_time") or st.get("arrival_time", ""))
            if trip is None or seconds is None:
                continue  # unknown trip, or a stop without a scheduled time
            if int(st["stop_sequence"]) == last_seq[st["trip_id"]]:
                continue  # final stop: an arrival, not a departure
            route_id, service_id, direction = trip
            departures[(route_id, prefix_id(st["stop_id"], city), direction)].append(
                (seconds, service_id)
            )
    return median_headways(departures, services)


async def write(city: City, headways: dict[HeadwayKey, float]) -> int:
    rows = [
        {"route_id": r, "stop_id": s, "hour": h, "day_type": d, "median_gap_min": gap}
        for (r, s, h, d), gap in sorted(headways.items())
    ]
    pattern = f"{city_prefix(city)}:%"
    engine = db.make_engine(get_settings().database_url, pooled=False)
    try:
        async with engine.begin() as conn:  # one transaction: readers never see a half table
            await conn.execute(delete(Headway).where(Headway.route_id.like(pattern)))
            for i in range(0, len(rows), CHUNK):
                await conn.execute(insert(Headway), rows[i : i + CHUNK])
            count = await conn.scalar(select(func.count()).where(Headway.route_id.like(pattern)))
    finally:
        await engine.dispose()
    return int(count or 0)


async def build(zip_path: Path, city: City) -> int:
    headways = compute(zip_path, city)
    routes = {r for r, _, _, _ in headways}
    stops = {s for _, s, _, _ in headways}
    print(f"computed {len(headways)} headways for {len(routes)} routes at {len(stops)} stops")
    count = await write(city, headways)
    print(f"database ({city.value}): headways {count}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute median bus gaps into headways.")
    parser.add_argument("zip_path", type=Path, help="GTFS zip, e.g. routing/demo_pune_gtfs.zip")
    parser.add_argument("city", choices=[c.value for c in City])
    args = parser.parse_args(argv)
    return asyncio.run(build(args.zip_path, City(args.city)))


if __name__ == "__main__":
    raise SystemExit(main())
