"""First and last walk of a journey, and the auto ride that could replace it (Agent 4, step 1).

Walk distance comes from OTP's walking route on OSM footpaths. Journeys from the Route planner
already carry it: their walk legs ARE OTP walking routes, so they are reused, not asked again.
Only a walk without a distance (a journey built elsewhere, or a 0 m leg between two points that
are clearly apart) is routed with one OTP WALK query. Minutes are always distance_m /
WALK_SPEED_M_PER_MIN (Backend Guide 10.3), so every agent times walking the same way.

An auto ride uses OTP's CAR route between the same two points (road distance and driving time).
Last-mile problems never fail a request: if OTP cannot answer, walking falls back to straight
line x 1.3 and the auto ride to the walk distance at 18 km/h, both marked as estimates.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

from app.clients.routing_client import RoutingClient
from app.core.errors import UpstreamDownError
from app.schemas.common import TRANSIT_MODES, Coordinates, Mode
from app.schemas.journey import Journey, Leg, LegEndpoint
from app.utils.geo import haversine_m

log = logging.getLogger(__name__)

End = Literal["first", "last"]
SAME_POINT_M = 25.0  # a 0 m leg between points closer than this really is 0 m
DETOUR = 1.3  # streets are ~30 % longer than the straight line
AUTO_FALLBACK_M_PER_MIN = 300.0  # 18 km/h, used only when OTP has no car route


@dataclass(frozen=True)
class Walk:
    """The first or last walk of one journey."""

    end: End
    leg_index: int  # position in journey.legs
    start: Coordinates
    stop: Coordinates
    distance_m: int
    duration_min: float
    estimated: bool = False
    geometry: tuple[str, ...] = ()  # OTP's encoded shape, only when this module routed the walk


@dataclass(frozen=True)
class Ride:
    """An auto ride over the same two points as a walk."""

    distance_m: int
    drive_min: float
    estimated: bool = False
    geometry: tuple[str, ...] = ()  # OTP's encoded CAR shape (empty for the fallback estimate)


def walk_minutes(distance_m: float, speed_m_per_min: float) -> float:
    return round(distance_m / speed_m_per_min, 1)


def point(end: LegEndpoint) -> Coordinates | None:
    if end.lat is None or end.lon is None:
        return None
    return Coordinates(lat=end.lat, lon=end.lon)


def _walk_leg_index(journey: Journey, end: End) -> int | None:
    """Index of the walk before the first / after the last transit leg, if there is one."""
    transit = [i for i, leg in enumerate(journey.legs) if str(leg.mode) in TRANSIT_MODES]
    if not transit:
        return None  # walk-only, auto or cab journey: no first/last mile
    i = transit[0] - 1 if end == "first" else transit[-1] + 1
    if 0 <= i < len(journey.legs) and str(journey.legs[i].mode) == Mode.walk.value:
        return i
    return None


def _needs_routing(leg: Leg, a: Coordinates, b: Coordinates) -> bool:
    return leg.distance_m == 0 and haversine_m(a.lat, a.lon, b.lat, b.lon) > SAME_POINT_M


Routed = tuple[int, float, tuple[str, ...]]  # distance_m, minutes, encoded shape parts


def _plan_distance(otp: RoutingClient, a: Coordinates, b: Coordinates, mode: str) -> Routed | None:
    """(distance_m, minutes, shape) of OTP's best street route, or None when OTP cannot answer."""
    try:
        best = otp.plan(a, b, [mode], num_itineraries=1).fastest
    except UpstreamDownError as exc:
        log.warning("last_mile: OTP %s route failed: %s", mode, exc)
        return None
    if best is None:
        return None
    return best.distance_m, best.duration_min, tuple(best.geometry)


def _parallel(
    jobs: Sequence[tuple[Coordinates, Coordinates]], otp: RoutingClient, mode: str
) -> list[Routed | None]:
    if not jobs:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(jobs)), thread_name_prefix="otp") as pool:
        return list(pool.map(lambda ab: _plan_distance(otp, ab[0], ab[1], mode), jobs))


def measure_walks(
    journeys: Sequence[Journey], otp: RoutingClient | None, speed_m_per_min: float
) -> dict[tuple[str, End], Walk]:
    """{(journey_id, "first"|"last"): Walk} for every transit journey that has such a walk."""
    found: dict[tuple[str, End], tuple[int, Leg, Coordinates, Coordinates]] = {}
    to_route: dict[tuple[float, float, float, float], tuple[Coordinates, Coordinates]] = {}
    for journey in journeys:
        for end in ("first", "last"):
            i = _walk_leg_index(journey, end)
            if i is None:
                continue
            leg = journey.legs[i]
            a, b = point(leg.from_), point(leg.to)
            if a is None or b is None:
                continue  # a stop without coordinates cannot be measured or replaced
            found[(journey.journey_id, end)] = (i, leg, a, b)
            if _needs_routing(leg, a, b):
                to_route[(a.lat, a.lon, b.lat, b.lon)] = (a, b)

    routed: dict[tuple[float, float, float, float], Routed | None] = {}
    if otp is not None and to_route:
        answers = _parallel(list(to_route.values()), otp, "WALK")
        routed = dict(zip(to_route, answers, strict=True))

    walks: dict[tuple[str, End], Walk] = {}
    for (journey_id, end), (i, leg, a, b) in found.items():
        distance, estimated = float(leg.distance_m), False
        geometry: tuple[str, ...] = ()
        if _needs_routing(leg, a, b):
            answer = routed.get((a.lat, a.lon, b.lat, b.lon))
            if answer is not None:
                distance, geometry = float(answer[0]), answer[2]
            else:
                distance, estimated = haversine_m(a.lat, a.lon, b.lat, b.lon) * DETOUR, True
        walks[(journey_id, end)] = Walk(
            end=end,
            leg_index=i,
            start=a,
            stop=b,
            distance_m=int(round(distance)),
            duration_min=walk_minutes(distance, speed_m_per_min),
            estimated=estimated,
            geometry=geometry,
        )
    return walks


def auto_rides(walks: Sequence[Walk], otp: RoutingClient | None) -> dict[tuple[float, ...], Ride]:
    """{ride_key(walk): Ride} for each walk, from one OTP CAR route per distinct pair (parallel)."""
    unique = {ride_key(w): w for w in walks}
    answers = _parallel([(w.start, w.stop) for w in unique.values()], otp, "CAR") if otp else []
    rides: dict[tuple[float, ...], Ride] = {}
    for n, (key, walk) in enumerate(unique.items()):
        answer = answers[n] if n < len(answers) else None
        if answer is not None:
            rides[key] = Ride(
                distance_m=answer[0], drive_min=round(answer[1], 1), geometry=answer[2]
            )
        else:
            minutes = round(walk.distance_m / AUTO_FALLBACK_M_PER_MIN, 1)
            rides[key] = Ride(distance_m=walk.distance_m, drive_min=minutes, estimated=True)
    return rides


def ride_key(walk: Walk) -> tuple[float, ...]:
    return (walk.start.lat, walk.start.lon, walk.stop.lat, walk.stop.lon)


def walk_segments(journeys: Sequence[Journey]) -> list[tuple[Coordinates, Coordinates]]:
    """(start, end) of every first and last walk: what accessibility.load_accessibility needs.

    The orchestrator calls load_accessibility(session, walk_segments(journeys)) once, then passes
    the result to run(..., accessibility=...).
    """
    segments: list[tuple[Coordinates, Coordinates]] = []
    for journey in journeys:
        for end in ("first", "last"):
            i = _walk_leg_index(journey, end)
            if i is None:
                continue
            a, b = point(journey.legs[i].from_), point(journey.legs[i].to)
            if a is not None and b is not None:
                segments.append((a, b))
    return segments
