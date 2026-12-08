"""Leg shapes from OTP, for the one encoded polyline per journey (Backend Guide 6, O3; STATUS C6).

OTP gives every leg its street or track geometry (legGeometry, an encoded polyline). The Journey
contract has no per-leg shape, and journeys are dumped and rebuilt several times on their way to
the response (dedupe, Last-mile variants), so shapes do not travel inside the Journey. Instead
one LegShapes book per request (orchestrator Deps) is filled by the agents that ask OTP:

    Route planner   every leg of every itinerary it converts (walk, bus, metro, train, car)
    Last-mile       the CAR route of each auto ride (an auto version's auto leg) and any walk
                    it had to route again

and read by the display step, which builds Journey.polyline leg by leg (journey_points):
the OTP shape when the book has one for that leg, else the straight line between the leg's two
endpoints (the fallback, and the only drawing before C6).

A shape is found by what the leg IS, not by which journey it sits in: (kind, from point, to
point), kind = "walk", "road" (auto, cab, OTP CAR) or "route:<route_id>" (transit). So a leg
keeps its shape however often its journey is copied, renamed or moved in time, and an auto
leg that replaced a walk finds the auto's road route, never the footpath.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence

from app.schemas.common import TRANSIT_MODES, Mode
from app.schemas.journey import Journey, Leg, LegEndpoint
from app.utils.polyline import Point, decode_polyline, join_points

log = logging.getLogger(__name__)

ShapeKey = tuple[str, float, float, float, float]
ROAD_MODES = frozenset({Mode.auto.value, Mode.cab.value, "CAR"})


def shape_kind(mode: str, route_id: str | None = None) -> str:
    """'walk', 'road' or 'route:<route_id>' for a project mode (bus, auto...) or an OTP mode."""
    mode = str(mode)
    if mode in TRANSIT_MODES or (route_id is not None and mode not in ROAD_MODES):
        return f"route:{route_id}"
    if mode in ROAD_MODES:
        return "road"
    return "walk"


def _key(kind: str, a: Point, b: Point) -> ShapeKey:
    return (kind, round(a[0], 5), round(a[1], 5), round(b[0], 5), round(b[1], 5))


def _point(end: LegEndpoint) -> Point | None:
    return None if end.lat is None or end.lon is None else (end.lat, end.lon)


class LegShapes:
    """Shapes for one request: {(kind, from, to): points}. Unknown or broken shapes are skipped."""

    def __init__(self) -> None:
        self._shapes: dict[ShapeKey, list[Point]] = {}

    def __len__(self) -> int:
        return len(self._shapes)

    def add(self, kind: str, a: Point, b: Point, encoded: str | Sequence[str] | None) -> None:
        """Record the shape of a leg from a to b; several encoded parts are joined in order."""
        parts = [encoded] if isinstance(encoded, str) else list(encoded or [])
        try:
            points = join_points(decode_polyline(p) for p in parts if p)
        except ValueError as exc:
            log.warning("leg shape skipped (%s): %s", kind, exc)
            return
        if len(points) >= 2:
            self._shapes[_key(kind, a, b)] = points

    def add_journey(self, journey: Journey, encoded: Iterable[str | None]) -> None:
        """One encoded shape per journey leg, in leg order (the OTP itinerary it came from)."""
        for leg, shape in zip(journey.legs, encoded, strict=False):
            a, b = _point(leg.from_), _point(leg.to)
            if a is not None and b is not None and shape:
                self.add(shape_kind(str(leg.mode), leg.route_id), a, b, shape)

    def for_leg(self, leg: Leg) -> list[Point] | None:
        a, b = _point(leg.from_), _point(leg.to)
        if a is None or b is None:
            return None
        return self._shapes.get(_key(shape_kind(str(leg.mode), leg.route_id), a, b))


def journey_points(journey: Journey, shapes: LegShapes | None = None) -> list[Point]:
    """The journey's line in travel order: each leg's OTP shape, else its two endpoints."""
    parts: list[list[Point]] = []
    for leg in journey.legs:
        shape = shapes.for_leg(leg) if shapes is not None else None
        if shape is not None:
            parts.append(shape)
        else:  # fallback: straight line between the endpoints the leg has
            parts.append([p for p in (_point(leg.from_), _point(leg.to)) if p is not None])
    return join_points(parts)
