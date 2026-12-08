"""RoutingClient: the one door to OpenTripPlanner (Backend Guide sections 2, 9 Agent 3 and 11).

plan(origin, destination, modes) sends one GraphQL ``planConnection`` query to OTP's GTFS GraphQL
API (POST {OTP_URL}/otp/gtfs/v1) and returns a PlanResult: itineraries made of legs, already in
the project's units (minutes, metres, ISO 8601 datetimes in +05:30). OTP 2.7+ removed the older
``plan`` query, so this is the only query shape that works on the image in docker-compose.yml.

Modes are OTP names. WALK and CAR are *street* modes answered by the direct street search; BUS,
RAIL and SUBWAY are *transit* modes and need GTFS in the graph. One call uses either kind: pass
["WALK"] or ["CAR"] for a street option, ["BUS"] / ["BUS", "SUBWAY"] for a transit option, or
["TRANSIT"] for any transit mode (OTP walks to and from the stops by itself).

Failure policy (CLAUDE.md rule 4): OTP is the one dependency whose outage is fatal. A connection
error, timeout, HTTP error, malformed body or GraphQL error raises UpstreamDownError, which the
API turns into 503 service_unavailable. "No route found" is not an outage: OTP answers with
routingErrors, so the result simply has no itineraries and carries the codes.

Week 2: the graph holds OSM plus the DEMO GTFS from scripts/make_demo_gtfs.py (feedId PUN, so
route gtfsIds look like "PUN:125"). Without any GTFS, transit modes come back empty with
NO_TRANSIT_CONNECTION. The Route planner agent (app/agents/route_planner/) will turn
PlanResult into Journey objects with prefixed IDs; this module knows nothing about Journey.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import UpstreamDownError
from app.schemas.common import IST, Coordinates

log = logging.getLogger(__name__)

GRAPHQL_PATH = "/otp/gtfs/v1"
SERVER_INFO_PATH = "/otp/"  # REST root: version, serialization id, config versions

STREET_MODES: frozenset[str] = frozenset({"WALK", "CAR"})  # OTP PlanDirectMode
TRANSIT_MODES: frozenset[str] = frozenset({"BUS", "RAIL", "SUBWAY", "TRAM", "MONORAIL"})
ALL_TRANSIT = "TRANSIT"  # pseudo-mode: every transit mode in the graph, walking to/from stops
OTP_MODES: frozenset[str] = STREET_MODES | TRANSIT_MODES | {ALL_TRANSIT}

# warm_up(): Hinjewadi Phase 1 -> Swargate, the demo trip (inside the Pune graph)
WARM_UP_FROM = Coordinates(lat=18.5913, lon=73.7389)
WARM_UP_TO = Coordinates(lat=18.5018, lon=73.8636)

PLAN_QUERY = """
query Plan(
  $origin: PlanLabeledLocationInput!, $destination: PlanLabeledLocationInput!,
  $modes: PlanModesInput, $dateTime: PlanDateTimeInput, $first: Int, $after: String
) {
  planConnection(
    origin: $origin, destination: $destination, modes: $modes, dateTime: $dateTime,
    first: $first, after: $after
  ) {
    routingErrors { code description }
    pageInfo { endCursor hasNextPage }
    edges {
      node {
        start end duration walkDistance
        legs {
          mode duration distance
          start { scheduledTime }
          end { scheduledTime }
          from { name lat lon stop { gtfsId } }
          to { name lat lon stop { gtfsId } }
          route { gtfsId shortName }
          trip { gtfsId stops { gtfsId } }
          legGeometry { points }
        }
      }
    }
  }
}
"""

# The stop order of every pattern (direction / variant) of some routes, and how many trips run
# it: where a stop sits along the route (stop_sequence, stops_total) without a plan query. Used
# by the cache warm-up (app/agents/scoring/warm_cache.py).
ROUTE_PATTERNS_QUERY = """
query RoutePatterns($ids: [String]) {
  routes(ids: $ids) { gtfsId patterns { stops { gtfsId } trips { gtfsId } } }
}
"""


# --------------------------------------------------------------------------- result objects


@dataclass(frozen=True)
class Leg:
    mode: str  # OTP mode: WALK, CAR, BUS, RAIL ...
    start_time: datetime  # +05:30
    end_time: datetime
    duration_min: float
    distance_m: int
    from_name: str
    to_name: str
    from_coords: Coordinates
    to_coords: Coordinates
    route_id: str | None = None  # OTP gtfsId "<feed>:<route>", transit legs only
    route_name: str | None = None
    from_stop_id: str | None = None  # OTP gtfsId of the stop, when the leg starts/ends at one
    to_stop_id: str | None = None
    trip_id: str | None = None  # transit legs only
    trip_stop_ids: tuple[str, ...] = ()  # every stop of the trip in order (stop_sequence source)
    geometry: str | None = None  # OTP legGeometry: encoded polyline (1e-5) of the leg's path


@dataclass(frozen=True)
class Itinerary:
    start_time: datetime
    end_time: datetime
    duration_min: float
    walk_distance_m: int
    legs: tuple[Leg, ...]

    @property
    def distance_m(self) -> int:
        return sum(leg.distance_m for leg in self.legs)

    @property
    def modes(self) -> list[str]:
        """Distinct modes in travel order, e.g. legs WALK, BUS, WALK give ['WALK', 'BUS']."""
        seen: list[str] = []
        for leg in self.legs:
            if leg.mode not in seen:
                seen.append(leg.mode)
        return seen

    @property
    def geometry(self) -> list[str]:
        """Every leg's encoded shape in order (legs OTP drew no shape for are left out)."""
        return [leg.geometry for leg in self.legs if leg.geometry]


@dataclass(frozen=True)
class Pattern:
    route_id: str  # OTP gtfsId
    stop_ids: tuple[str, ...]  # OTP gtfsIds in travel order
    trips: int  # trips that run this pattern


@dataclass
class PlanResult:
    modes: tuple[str, ...]
    itineraries: list[Itinerary]
    routing_errors: list[str]  # OTP codes, e.g. NO_TRANSIT_CONNECTION, OUTSIDE_BOUNDS
    latency_ms: int
    next_cursor: str | None = None  # pass as plan(after=...) for the next (later) departures

    @property
    def fastest(self) -> Itinerary | None:
        return min(self.itineraries, key=lambda it: it.duration_min, default=None)


# --------------------------------------------------------------------------- client


class RoutingClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        base_url: str | None = None,
        timeout_ms: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.base_url = (base_url or cfg.otp_url).rstrip("/")
        self.timeout_ms = timeout_ms if timeout_ms is not None else cfg.otp_timeout_ms
        self._is_local = self.base_url.lower() in ("local", "local://", "local://otp")
        self._local_router = None
        if self._is_local:
            from app.clients.local_routing import LocalMultimodalRouter

            self._local_router = LocalMultimodalRouter()
        self._http = httpx.Client(
            base_url="http://localhost:8080" if self._is_local else self.base_url,
            timeout=httpx.Timeout(self.timeout_ms / 1000.0),
            transport=transport,
        )

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> RoutingClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # ------------------------------------------------------------------ API
    def server_version(self) -> str:
        """OTP version string from GET /otp/; raises UpstreamDownError when OTP is not answering."""
        if self._local_router is not None:
            return "local-multimodal-router-1.0"
        try:
            response = self._http.get(SERVER_INFO_PATH)
            response.raise_for_status()
            info = response.json()
        except httpx.HTTPError as exc:
            raise UpstreamDownError(f"OTP unreachable at {self.base_url}: {exc}") from exc
        except ValueError as exc:
            raise UpstreamDownError(f"OTP returned a non-JSON body: {exc}") from exc
        version = (info.get("version") or {}).get("version", "?")
        return f"{version} (ser.ver.id {info.get('otpSerializationVersionId', '?')})"

    def plan(
        self,
        origin: Coordinates,
        destination: Coordinates,
        modes: Sequence[str] = ("WALK",),
        *,
        depart_at: datetime | None = None,
        arrive_by: datetime | None = None,
        num_itineraries: int = 3,
        after: str | None = None,
    ) -> PlanResult:
        """Plan origin -> destination with these OTP modes (all street, or all transit).

        Give either depart_at or arrive_by (timezone-aware); neither means "leave now".
        `after` is a previous result's next_cursor: the same search, continued to later trips.
        """
        modes = tuple(dict.fromkeys(m.upper() for m in modes))
        if depart_at is not None and arrive_by is not None:
            raise ValueError("give depart_at or arrive_by, not both")

        if self._local_router is not None:
            return self._local_router.plan(
                origin,
                destination,
                modes,
                depart_at=depart_at,
                arrive_by=arrive_by,
                num_itineraries=num_itineraries,
                after=after,
            )

        variables: dict[str, Any] = {
            "origin": _location(origin),
            "destination": _location(destination),
            "modes": _modes_input(modes),
            "first": num_itineraries,
            "after": after,
        }
        if arrive_by is not None:
            variables["dateTime"] = {"latestArrival": _iso_ist(arrive_by)}
        elif depart_at is not None:
            variables["dateTime"] = {"earliestDeparture": _iso_ist(depart_at)}

        started = time.perf_counter()
        data = self._graphql(PLAN_QUERY, variables)
        latency_ms = int((time.perf_counter() - started) * 1000)

        connection = data.get("planConnection") or {}
        result = PlanResult(
            modes=modes,
            itineraries=[
                _parse_itinerary(edge["node"])
                for edge in connection.get("edges") or []
                if edge.get("node")
            ],
            routing_errors=[str(e["code"]) for e in connection.get("routingErrors") or []],
            next_cursor=_next_cursor(connection.get("pageInfo")),
            latency_ms=latency_ms,
        )
        log.info(
            "otp plan modes=%s itineraries=%d errors=%s latency_ms=%d",
            "+".join(modes),
            len(result.itineraries),
            result.routing_errors,
            latency_ms,
        )
        return result

    def route_patterns(self, route_ids: Sequence[str]) -> list[Pattern]:
        """Every pattern of these routes (OTP gtfsIds); unknown routes are simply absent."""
        if not route_ids:
            return []
        if self._local_router is not None:
            return self._local_router.route_patterns(route_ids)
        data = self._graphql(ROUTE_PATTERNS_QUERY, {"ids": list(route_ids)})
        patterns: list[Pattern] = []
        for route in data.get("routes") or []:
            if not route:
                continue
            for pattern in route.get("patterns") or []:
                patterns.append(
                    Pattern(
                        route_id=str(route["gtfsId"]),
                        stop_ids=tuple(str(s["gtfsId"]) for s in pattern.get("stops") or [] if s),
                        trips=len(pattern.get("trips") or []),
                    )
                )
        return patterns

    # ------------------------------------------------------------------ warm-up
    async def warm_up(self) -> bool:
        """One small transit query so the first user request does not pay OTP's cold start.

        Run in the background at app start-up (app/main.py). Never raises: OTP being down at
        start-up is logged and the first real request reports it as usual. Returns whether OTP
        answered.
        """
        try:
            result = await asyncio.to_thread(
                self.plan, WARM_UP_FROM, WARM_UP_TO, (ALL_TRANSIT,), num_itineraries=1
            )
        except UpstreamDownError as exc:
            log.warning("otp warm-up skipped: %s", exc)
            return False
        log.info("otp warm-up done in %d ms", result.latency_ms)
        return True

    # ------------------------------------------------------------------ internals
    def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        """POST one GraphQL document; any failure is 'OTP down' (the single fatal case)."""
        try:
            response = self._http.post(GRAPHQL_PATH, json={"query": query, "variables": variables})
            response.raise_for_status()
            body = response.json()
        except httpx.HTTPError as exc:
            raise UpstreamDownError(f"OTP unreachable at {self.base_url}: {exc}") from exc
        except ValueError as exc:
            raise UpstreamDownError(f"OTP returned a non-JSON body: {exc}") from exc
        if not isinstance(body, dict) or body.get("errors"):
            detail = body.get("errors") if isinstance(body, dict) else body
            raise UpstreamDownError(f"OTP GraphQL error: {detail}")
        data = body.get("data")
        if not isinstance(data, dict):
            raise UpstreamDownError("OTP GraphQL response has no data")
        return data


# --------------------------------------------------------------------------- request building


def _location(point: Coordinates) -> dict[str, Any]:
    return {"location": {"coordinate": {"latitude": point.lat, "longitude": point.lon}}}


def _modes_input(modes: tuple[str, ...]) -> dict[str, Any]:
    """OTP PlanModesInput: street modes use the direct search, transit modes the transit search."""
    unknown = sorted(set(modes) - OTP_MODES)
    if not modes or unknown:
        raise ValueError(f"modes must be non-empty and from {sorted(OTP_MODES)}, got {modes}")
    street = [m for m in modes if m in STREET_MODES]
    transit = [m for m in modes if m not in STREET_MODES]
    if street and transit:
        raise ValueError(f"mix of street and transit modes {modes}; make two calls")
    if street:
        return {"direct": street, "directOnly": True}
    if ALL_TRANSIT in transit:
        # no per-mode list = OTP allows every transit mode; access/egress default to WALK
        return {"transitOnly": True}
    return {"transit": {"transit": [{"mode": m} for m in transit]}, "transitOnly": True}


def _iso_ist(when: datetime) -> str:
    if when.tzinfo is None:
        raise ValueError("depart_at / arrive_by must be timezone-aware (rule 5)")
    return when.astimezone(IST).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- parsing


def _ist(value: str) -> datetime:
    """OTP OffsetDateTime (ISO 8601 with offset) -> aware datetime in +05:30."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(IST)


def _stop_id(place: dict[str, Any]) -> str | None:
    stop = place.get("stop") or {}
    return str(stop["gtfsId"]) if stop.get("gtfsId") else None


def _next_cursor(page_info: dict[str, Any] | None) -> str | None:
    if not page_info or not page_info.get("hasNextPage"):
        return None
    cursor = page_info.get("endCursor")
    return str(cursor) if cursor else None


def _place(raw: dict[str, Any]) -> tuple[str, Coordinates]:
    return str(raw.get("name") or ""), Coordinates(lat=float(raw["lat"]), lon=float(raw["lon"]))


def _parse_leg(raw: dict[str, Any]) -> Leg:
    from_name, from_coords = _place(raw["from"])
    to_name, to_coords = _place(raw["to"])
    route = raw.get("route") or {}
    trip = raw.get("trip") or {}
    return Leg(
        mode=str(raw["mode"]),
        start_time=_ist(raw["start"]["scheduledTime"]),
        end_time=_ist(raw["end"]["scheduledTime"]),
        duration_min=round(float(raw["duration"]) / 60.0, 1),
        distance_m=int(round(float(raw.get("distance") or 0.0))),
        from_name=from_name,
        to_name=to_name,
        from_coords=from_coords,
        to_coords=to_coords,
        route_id=route.get("gtfsId"),
        route_name=route.get("shortName"),
        from_stop_id=_stop_id(raw["from"]),
        to_stop_id=_stop_id(raw["to"]),
        trip_id=trip.get("gtfsId"),
        trip_stop_ids=tuple(str(s["gtfsId"]) for s in trip.get("stops") or [] if s),
        geometry=(raw.get("legGeometry") or {}).get("points") or None,
    )


def _parse_itinerary(raw: dict[str, Any]) -> Itinerary:
    return Itinerary(
        start_time=_ist(raw["start"]),
        end_time=_ist(raw["end"]),
        duration_min=round(float(raw["duration"]) / 60.0, 1),
        walk_distance_m=int(round(float(raw.get("walkDistance") or 0.0))),
        legs=tuple(_parse_leg(leg) for leg in raw.get("legs") or []),
    )
