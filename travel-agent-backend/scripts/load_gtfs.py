"""Load a GTFS zip into the stops and routes tables (Backend Guide section 11, step 2).

    python -m scripts.load_gtfs routing/demo_pune_gtfs.zip pune

- Parses stops.txt, routes.txt, trips.txt and stop_times.txt (the last two to check that every
  reference resolves and to report stops that no bus serves).
- Prefixes every ID with the city: PUN:, MUM: or NSK: (app/data/gtfs.py prefix_id).
- stops: name, PostGIS point (SRID 4326), stop_type from name keywords; name_hi / name_mr stay
  empty (NULL) for now.
- routes: short_name, mode (bus / metro / train from route_type), bus_type from name keywords.
- Safe to re-run: INSERT ... ON CONFLICT (primary key) DO UPDATE, all in one transaction.
  A re-run never blanks name_hi / name_mr once someone fills them in. Rows that disappeared
  from the feed are kept (feedback rows may still point at them).

Then run scripts/build_headways.py with the same arguments.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import zipfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from geoalchemy2 import WKTElement  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncConnection  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.data import db  # noqa: E402
from app.data.gtfs import (  # noqa: E402
    is_demo_feed,
    iter_table,
    prefix_id,
    route_record,
    stop_record,
)
from app.data.models import Route, Stop  # noqa: E402
from app.schemas.common import City  # noqa: E402

CHUNK = 1000  # rows per INSERT; stays far below Postgres' 32 767 bind-parameter limit


def read_feed(zip_path: Path, city: City) -> dict[str, Any]:
    """Parse the four files; returns stop and route records plus counts for the report."""
    with zipfile.ZipFile(zip_path) as zf:
        demo = is_demo_feed(iter_table(zf, "feed_info.txt"))
        # dicts keyed by id: a duplicated id in the feed becomes one row (last wins), which
        # also keeps ON CONFLICT from touching the same row twice in one statement
        stops = {
            r["stop_id"]: r
            for r in (stop_record(x, city) for x in iter_table(zf, "stops.txt"))
            if r
        }
        raw_routes = list(iter_table(zf, "routes.txt"))
        routes = {r["route_id"]: r for r in (route_record(x, city) for x in raw_routes) if r}
        trips = {
            prefix_id(t["trip_id"], city): prefix_id(t["route_id"], city)
            for t in iter_table(zf, "trips.txt")
        }
        served: Counter[str] = Counter()
        n_stop_times = 0
        bad_trip_refs = 0
        for st in iter_table(zf, "stop_times.txt"):
            n_stop_times += 1
            served[prefix_id(st["stop_id"], city)] += 1
            if prefix_id(st["trip_id"], city) not in trips:
                bad_trip_refs += 1
    return {
        "demo": demo,
        "stops": list(stops.values()),
        "routes": list(routes.values()),
        "skipped_routes": len(raw_routes) - len(routes),
        "n_trips": len(trips),
        "n_stop_times": n_stop_times,
        "trips_unknown_route": sum(1 for r in trips.values() if r not in routes),
        "stop_times_unknown_trip": bad_trip_refs,
        "stop_times_unknown_stop": sum(n for s, n in served.items() if s not in stops),
        "stops_never_served": sum(1 for s in stops if s not in served),
    }


async def upsert_stops(conn: AsyncConnection, records: Sequence[dict[str, Any]]) -> None:
    stmt = pg_insert(Stop)
    stmt = stmt.on_conflict_do_update(
        index_elements=["stop_id"],
        set_={c: stmt.excluded[c] for c in ("city", "name", "geom", "stop_type")},
    )
    rows = [
        {
            "stop_id": r["stop_id"],
            "city": r["city"],
            "name": r["name"],
            "name_hi": r["name_hi"],
            "name_mr": r["name_mr"],
            "geom": WKTElement(f"POINT({r['lon']} {r['lat']})", srid=4326),
            "stop_type": r["stop_type"],
        }
        for r in records
    ]
    for i in range(0, len(rows), CHUNK):
        await conn.execute(stmt, rows[i : i + CHUNK])


async def upsert_routes(conn: AsyncConnection, records: Sequence[dict[str, Any]]) -> None:
    stmt = pg_insert(Route)
    stmt = stmt.on_conflict_do_update(
        index_elements=["route_id"],
        set_={c: stmt.excluded[c] for c in ("city", "short_name", "mode", "bus_type")},
    )
    for i in range(0, len(records), CHUNK):
        await conn.execute(stmt, list(records[i : i + CHUNK]))


async def load(zip_path: Path, city: City) -> int:
    feed = read_feed(zip_path, city)
    if feed["demo"]:
        print("WARNING: this is a DEMO feed (is_demo=true); its routes and times are invented.")
    print(
        f"parsed {len(feed['stops'])} stops, {len(feed['routes'])} routes "
        f"({feed['skipped_routes']} skipped: unsupported mode), {feed['n_trips']} trips, "
        f"{feed['n_stop_times']} stop_times"
    )
    for key in (
        "trips_unknown_route",
        "stop_times_unknown_trip",
        "stop_times_unknown_stop",
        "stops_never_served",
    ):
        if feed[key]:
            print(f"  check: {feed[key]} {key.replace('_', ' ')}")
    types = Counter(s["stop_type"] for s in feed["stops"])
    print("  stop_type: " + ", ".join(f"{t} {n}" for t, n in sorted(types.items())))

    engine = db.make_engine(get_settings().database_url, pooled=False)
    try:
        async with engine.begin() as conn:  # one transaction: all or nothing
            await upsert_stops(conn, feed["stops"])
            await upsert_routes(conn, feed["routes"])
            n_stops = await conn.scalar(select(func.count()).where(Stop.city == city.value))
            n_routes = await conn.scalar(select(func.count()).where(Route.city == city.value))
    finally:
        await engine.dispose()
    print(f"database ({city.value}): stops {n_stops}, routes {n_routes}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load GTFS stops and routes into the database.")
    parser.add_argument("zip_path", type=Path, help="GTFS zip, e.g. routing/demo_pune_gtfs.zip")
    parser.add_argument("city", choices=[c.value for c in City])
    args = parser.parse_args(argv)
    return asyncio.run(load(args.zip_path, City(args.city)))


if __name__ == "__main__":
    raise SystemExit(main())
