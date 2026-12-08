"""OTP itinerary -> Journey (Document 2 section 4). Pure functions, no I/O.

- IDs: OTP returns gtfsId "<feedId>:<id>". routing/build-config.json uses the city prefix as the
  feedId, so "PUN:125" passes through unchanged; a feed loaded under another feedId ("1:125")
  gets the city prefix instead. Either way the result equals what scripts/load_gtfs.py stored.
- Times: the routing client already turned OTP's offsets into aware datetimes in +05:30; the
  Journey schema (IstDatetime) normalises once more, so every time leaves as ...+05:30.
- Transit legs get stop_sequence (1-based position of the boarding stop in the trip) and
  stops_total (stops in the trip), both from the trip's stop list: inputs to the crowd model.
- A direct CAR itinerary becomes a cab or an auto journey (the caller says which).
"""

from __future__ import annotations

from typing import Any

from app.clients.routing_client import Itinerary
from app.clients.routing_client import Leg as OtpLeg
from app.data.gtfs import prefix_id
from app.schemas.common import CITY_PREFIX, TRANSIT_MODES, City, Coordinates, Mode, Place
from app.schemas.journey import Journey

OTP_TO_MODE: dict[str, Mode] = {
    "WALK": Mode.walk,
    "BUS": Mode.bus,
    "TROLLEYBUS": Mode.bus,
    "COACH": Mode.bus,
    "SUBWAY": Mode.metro,
    "TRAM": Mode.metro,
    "MONORAIL": Mode.metro,
    "RAIL": Mode.train,
}
CAR = "CAR"


def prefixed(gtfs_id: str, city: City) -> str:
    """OTP gtfsId -> project ID with the city prefix (PUN:, MUM:, NSK:)."""
    feed, sep, raw = gtfs_id.partition(":")
    if sep and feed not in CITY_PREFIX:
        return prefix_id(raw, city)  # feed loaded under a non-city feedId: swap it for the city
    return prefix_id(gtfs_id, city)  # plain id gets the prefix; "PUN:x" is checked and kept


def stop_position(trip_stops: tuple[str, ...], board: str, alight: str) -> tuple[int, int] | None:
    """(stop_sequence, stops_total) for boarding at `board`, or None if the trip lacks it.

    A loop route can pass the same stop twice; the boarding is the visit that is followed by the
    alighting stop.
    """
    for i, stop in enumerate(trip_stops):
        if stop == board and alight in trip_stops[i + 1 :]:
            return i + 1, len(trip_stops)
    return None


def _endpoint(
    stop_id: str | None, name: str, at: Coordinates, city: City, place_name: str | None
) -> dict[str, Any]:
    if stop_id is not None:
        return {"stop_id": prefixed(stop_id, city), "stop_name": name, "lat": at.lat, "lon": at.lon}
    return {"name": place_name or name or "Point", "lat": at.lat, "lon": at.lon}


def _leg(
    n: int, leg: OtpLeg, mode: Mode, city: City, from_name: str | None, to_name: str | None
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "leg_id": f"l{n}",
        "mode": mode.value,
        "from": _endpoint(leg.from_stop_id, leg.from_name, leg.from_coords, city, from_name),
        "to": _endpoint(leg.to_stop_id, leg.to_name, leg.to_coords, city, to_name),
        "depart": leg.start_time,
        "arrive": leg.end_time,
        "distance_m": leg.distance_m,
    }
    if mode.value in TRANSIT_MODES:
        if leg.route_id is None:
            raise ValueError(f"transit leg {n} has no route")
        data["route_id"] = prefixed(leg.route_id, city)
        data["route_short_name"] = leg.route_name
        if leg.trip_id is not None:
            data["trip_id"] = prefixed(leg.trip_id, city)
        if leg.from_stop_id and leg.to_stop_id:
            position = stop_position(leg.trip_stop_ids, leg.from_stop_id, leg.to_stop_id)
            if position is not None:
                data["stop_sequence"], data["stops_total"] = position
    return data


def to_journey(
    itinerary: Itinerary,
    *,
    journey_id: str,
    city: City,
    origin: Place,
    destination: Place,
    vehicle: Mode = Mode.cab,
) -> Journey:
    """Raises ValueError (or pydantic's ValidationError, a ValueError) for an unusable itinerary."""
    legs: list[dict[str, Any]] = []
    last = len(itinerary.legs)
    for n, leg in enumerate(itinerary.legs, start=1):
        mode = vehicle if leg.mode == CAR else OTP_TO_MODE.get(leg.mode)
        if mode is None:
            raise ValueError(f"unsupported OTP mode {leg.mode}")
        from_name = origin.name if n == 1 else None
        to_name = destination.name if n == last else None
        legs.append(_leg(n, leg, mode, city, from_name, to_name))
    if not legs:
        raise ValueError("itinerary has no legs")

    transit_legs = sum(1 for leg in legs if leg["mode"] in TRANSIT_MODES)
    minutes = (itinerary.end_time - itinerary.start_time).total_seconds() / 60.0
    return Journey.model_validate(
        {
            "journey_id": journey_id,
            "city": city.value,
            "legs": legs,
            "transfers": max(0, transit_legs - 1),
            "scheduled_total_min": round(minutes, 1),
        }
    )
