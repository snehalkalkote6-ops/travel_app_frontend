"""Builders for OTP planConnection JSON and a fake OTP server, so agent tests need no OTP.

Times are "HH:MM" on Monday 2026-11-16 in +05:30 unless a full ISO string is given.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.clients.routing_client import GRAPHQL_PATH, SERVER_INFO_PATH, RoutingClient
from app.schemas.common import DEFAULT_WEIGHTS, IST, Constraints, Mode, Place
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest

DAY = "2026-11-16"
HINJEWADI = Place(name="Hinjewadi Phase 1", lat=18.5913, lon=73.7389)
SWARGATE = Place(name="Swargate", lat=18.5018, lon=73.8636)
Json = dict[str, Any]


def ts(hm: str) -> str:
    return hm if "T" in hm else f"{DAY}T{hm}:00+05:30"


def dt(hm: str) -> datetime:
    return datetime.fromisoformat(ts(hm)).astimezone(IST)


def shift(hm: str, minutes: int) -> str:
    return (dt(hm) + timedelta(minutes=minutes)).isoformat()


# --------------------------------------------------------------------------- OTP JSON


def place(name: str, lat: float, lon: float, stop_id: str | None = None) -> Json:
    return {"name": name, "lat": lat, "lon": lon, "stop": {"gtfsId": stop_id} if stop_id else None}


ORIGIN = place("Origin", HINJEWADI.lat, HINJEWADI.lon)
DESTINATION = place("Destination", SWARGATE.lat, SWARGATE.lon)


def stop(stop_id: str, lat: float = 18.55, lon: float = 73.80) -> Json:
    return place(stop_id.split(":")[-1].title(), lat, lon, stop_id)


def otp_leg(
    mode: str,
    start: str,
    end: str,
    frm: Json,
    to: Json,
    *,
    distance: float = 500.0,
    route: str | None = None,
    trip: str | None = None,
    trip_stops: tuple[str, ...] = (),
) -> Json:
    seconds = (dt(end) - dt(start)).total_seconds()
    return {
        "mode": mode,
        "duration": seconds,
        "distance": distance,
        "start": {"scheduledTime": ts(start)},
        "end": {"scheduledTime": ts(end)},
        "from": frm,
        "to": to,
        "route": {"gtfsId": route, "shortName": route.split(":")[-1]} if route else None,
        "trip": {"gtfsId": trip, "stops": [{"gtfsId": s} for s in trip_stops]} if trip else None,
    }


def itinerary(*legs: Json) -> Json:
    start, end = legs[0]["start"]["scheduledTime"], legs[-1]["end"]["scheduledTime"]
    return {
        "start": start,
        "end": end,
        "duration": (dt(end) - dt(start)).total_seconds(),
        "walkDistance": sum(leg["distance"] for leg in legs if leg["mode"] == "WALK"),
        "legs": list(legs),
    }


def bus_itinerary(
    depart: str,
    arrive: str,
    *,
    route: str = "PUN:125",
    trip: str | None = None,
    board: str = "PUN:A",
    alight: str = "PUN:B",
    walk_m: float = 100.0,
    mode: str = "BUS",
) -> Json:
    """Walk 3 min to `board`, ride `route`, walk 2 min from `alight` to the destination."""
    trip = trip or f"{route}_{dt(depart):%H%M}"
    stops = ("PUN:X", board, "PUN:Y", alight, "PUN:Z")
    return itinerary(
        otp_leg("WALK", shift(depart, -3), depart, ORIGIN, stop(board), distance=walk_m),
        otp_leg(mode, depart, arrive, stop(board), stop(alight), distance=15000.0, route=route,
                trip=trip, trip_stops=stops),
        otp_leg("WALK", arrive, shift(arrive, 2), stop(alight), DESTINATION, distance=150.0),
    )  # fmt: skip


def street_itinerary(mode: str, depart: str, arrive: str, distance: float = 18000.0) -> Json:
    return itinerary(otp_leg(mode, depart, arrive, ORIGIN, DESTINATION, distance=distance))


def plan_body(
    itineraries: list[Json], cursor: str | None = None, errors: tuple[str, ...] = ()
) -> Json:
    return {
        "data": {
            "planConnection": {
                "routingErrors": [{"code": c, "description": c} for c in errors],
                "pageInfo": {"endCursor": cursor, "hasNextPage": cursor is not None},
                "edges": [{"node": it} for it in itineraries],
            }
        }
    }


# --------------------------------------------------------------------------- fake server


def query_kind(variables: Json) -> str:
    """'WALK', 'CAR', 'BUS', 'BUS+SUBWAY+...', with '@arrive' for latestArrival searches."""
    modes = variables["modes"]
    if "direct" in modes:
        kind = "+".join(modes["direct"])
    else:
        kind = "+".join(m["mode"] for m in modes.get("transit", {}).get("transit", [])) or "TRANSIT"
    if "latestArrival" in (variables.get("dateTime") or {}):
        kind += "@arrive"
    return kind


class FakeOtp:
    """Answers each query from `responses[kind]` (or `responses[(kind, after)]` for pages).

    Unknown kinds get an empty answer. `fail` maps a kind to an HTTP status to return instead;
    `down=True` makes every request a connection error.
    """

    def __init__(
        self,
        responses: dict[Any, Json] | None = None,
        *,
        fail: dict[str, int] | None = None,
        down: bool = False,
    ) -> None:
        self.responses = responses or {}
        self.fail = fail or {}
        self.down = down
        self.calls: list[Json] = []  # GraphQL variables of every plan request

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.method == "GET":
            assert request.url.path == SERVER_INFO_PATH
            return httpx.Response(200, json={"version": {"version": "fake"}})
        assert request.url.path == GRAPHQL_PATH
        variables = json.loads(request.content)["variables"]
        self.calls.append(variables)
        kind = query_kind(variables)
        if kind in self.fail:
            return httpx.Response(self.fail[kind], json={"error": "boom"})
        after = variables.get("after")
        body = self.responses.get((kind, after) if after else kind, plan_body([]))
        return httpx.Response(200, json=body)

    def kinds(self) -> list[str]:
        return [query_kind(v) + (" after" if v.get("after") else "") for v in self.calls]

    def client(self) -> RoutingClient:
        return RoutingClient(
            base_url="http://otp.test", timeout_ms=1000, transport=httpx.MockTransport(self)
        )


# --------------------------------------------------------------------------- requests, journeys


def parsed_request(
    depart_after: str = "08:15",
    *,
    arrive_by: str | None = None,
    modes: list[Mode] | None = None,
    origin: Place = HINJEWADI,
    destination: Place = SWARGATE,
) -> ParsedRequest:
    constraints: dict[str, Any] = {}
    if arrive_by:
        constraints["arrive_by"] = dt(arrive_by)
    if modes:
        constraints["modes_allowed"] = modes
    return ParsedRequest(
        request_id="r_test",
        language="en",
        origin=origin,
        destination=destination,
        depart_after=dt(depart_after),
        constraints=Constraints(**constraints),
        weights=DEFAULT_WEIGHTS,
        confidence=1.0,
    )


def bus_journey(
    depart: str,
    arrive: str,
    *,
    route: str = "PUN:125",
    trip: str | None = None,
    board: str = "PUN:A",
    alight: str = "PUN:B",
    walk_m: int = 100,
    journey_id: str = "j_x",
) -> Journey:
    """A walk + bus Journey, built directly (for dedupe and select tests)."""
    trip = trip or f"{route}_{dt(depart):%H%M}"
    return Journey.model_validate(
        {
            "journey_id": journey_id,
            "legs": [
                {"leg_id": "l1", "mode": "walk", "from": {"name": "Origin", "lat": 18.5913,
                 "lon": 73.7389}, "to": {"stop_id": board}, "depart": shift(depart, -3),
                 "arrive": ts(depart), "distance_m": walk_m},
                {"leg_id": "l2", "mode": "bus", "route_id": route, "trip_id": trip,
                 "from": {"stop_id": board}, "to": {"stop_id": alight}, "depart": ts(depart),
                 "arrive": ts(arrive), "distance_m": 15000},
            ],
            "transfers": 0,
            "scheduled_total_min": (dt(arrive) - dt(shift(depart, -3))).total_seconds() / 60,
        }
    )  # fmt: skip


def street_journey(mode: str, depart: str, arrive: str, journey_id: str = "j_x") -> Journey:
    return Journey.model_validate(
        {
            "journey_id": journey_id,
            "city": "pune",
            "legs": [
                {"leg_id": "l1", "mode": mode, "from": {"name": "Origin", "lat": 18.5913,
                 "lon": 73.7389}, "to": {"name": "Swargate", "lat": 18.5018, "lon": 73.8636},
                 "depart": ts(depart), "arrive": ts(arrive), "distance_m": 18000},
            ],
            "transfers": 0,
            "scheduled_total_min": (dt(arrive) - dt(depart)).total_seconds() / 60,
        }
    )  # fmt: skip
