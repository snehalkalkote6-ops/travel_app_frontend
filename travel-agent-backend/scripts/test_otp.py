"""Smoke test for the OTP service, Hinjewadi -> Swargate.

1. WALK and CAR: print the duration of the best street itinerary.
2. TRANSIT + WALK, departing 08:15 on the next weekday: print every leg of each itinerary
   (mode, route, from stop, to stop, times). Needs a GTFS feed in the graph; until the real PMPML
   feed arrives that is the DEMO feed from scripts/make_demo_gtfs.py, so the routes are invented.

Run (OTP must be serving the Pune graph, see routing/README.md):
    docker compose up -d otp
    python scripts/test_otp.py

Exit code 1 when OTP is down, no street mode produced an itinerary, or no transit trip was found.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clients.routing_client import Itinerary, RoutingClient  # noqa: E402
from app.core.errors import UpstreamDownError  # noqa: E402
from app.schemas.common import IST, Coordinates  # noqa: E402

HINJEWADI = Coordinates(lat=18.5913, lon=73.7389)
SWARGATE = Coordinates(lat=18.5018, lon=73.8636)
TRANSIT_DEPART = time(8, 15)


def next_weekday(today: date) -> date:
    """Today if it is Monday-Friday, otherwise the coming Monday."""
    day = today
    while day.weekday() >= 5:  # 5 = Saturday, 6 = Sunday
        day += timedelta(days=1)
    return day


def print_legs(itinerary: Itinerary) -> None:
    for leg in itinerary.legs:
        route = leg.route_name or leg.route_id or "-"
        print(
            f"      {leg.mode:5} {route:6} {leg.start_time:%H:%M} {leg.from_name[:28]:28} -> "
            f"{leg.end_time:%H:%M} {leg.to_name[:28]:28} {leg.duration_min:5.1f} min "
            f"{leg.distance_m / 1000:5.1f} km"
        )


def street_modes(otp: RoutingClient) -> int:
    found = 0
    for mode in ("WALK", "CAR"):
        result = otp.plan(HINJEWADI, SWARGATE, [mode])
        best = result.fastest
        if best is None:
            codes = ", ".join(result.routing_errors) or "no routing error code"
            print(f"{mode:7} no itinerary ({codes})")
            continue
        found += 1
        print(
            f"{mode:7} {best.duration_min:6.1f} min  {best.distance_m / 1000:5.1f} km  "
            f"{len(best.legs)} leg(s)  {best.start_time:%H:%M} -> {best.end_time:%H:%M}  "
            f"otp {result.latency_ms} ms"
        )
    return found


def transit(otp: RoutingClient) -> int:
    depart = datetime.combine(next_weekday(date.today()), TRANSIT_DEPART, tzinfo=IST)
    result = otp.plan(HINJEWADI, SWARGATE, ["TRANSIT"], depart_at=depart, num_itineraries=3)
    print(f"TRANSIT+WALK departing {depart.isoformat()} ({depart:%A}), otp {result.latency_ms} ms")
    if not result.itineraries:
        codes = ", ".join(result.routing_errors) or "no routing error code"
        print(f"        no itinerary ({codes}); is the GTFS in routing/build-config.json?")
        return 0
    for n, it in enumerate(result.itineraries, start=1):
        print(
            f"  #{n}  {it.start_time:%H:%M} -> {it.end_time:%H:%M}  {it.duration_min:.1f} min, "
            f"walk {it.walk_distance_m} m, modes {'+'.join(it.modes)}"
        )
        print_legs(it)
    return len(result.itineraries)


def main() -> int:
    with RoutingClient() as otp:
        try:
            print(f"OTP {otp.server_version()} at {otp.base_url}")
            street_found = street_modes(otp)
            transit_found = transit(otp)
        except UpstreamDownError as exc:
            print(f"OTP down: {exc}")
            return 1
    return 0 if street_found and transit_found else 1


if __name__ == "__main__":
    raise SystemExit(main())
