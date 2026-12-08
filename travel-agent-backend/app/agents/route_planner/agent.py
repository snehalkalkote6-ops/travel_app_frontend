"""Agent 3, Route planner: ParsedRequest -> candidate journeys from OpenTripPlanner.

Backend Guide section 9 (Agent 3) and Document 2 section 5. No LLM anywhere (CLAUDE.md rule 2).

    run(parsed_request) -> list[Journey]     # 1 to max_results (30) candidates

Steps
1. Work out the city from the origin (app/utils/geo.py); origin and destination must share it.
2. Build one OTP query per mode set allowed by constraints.modes_allowed (plan_queries):
     walk     WALK only (direct street search)
     bus      BUS, walking to and from the stops
     metro    SUBWAY / TRAM / MONORAIL           train   RAIL
     mixed    every allowed transit mode together (only when 2+ are allowed)
     car      CAR (direct), turned into a cab and/or an auto journey
     arrive_by  mixed (or the one transit set) searched backwards from constraints.arrive_by,
                so the latest departures that still arrive on time are candidates too
   Every other query searches forwards from depart_after. A departure found by the arrive_by
   search joins its pattern's next_departures like any other (only the next 3 are kept).
3. Run the queries in parallel (threads; one OTP round trip of wall time).
4. Convert itineraries to Journey objects (convert.py), drop exact duplicates, then group
   departures of the same legs: the earliest stays, the next 3 go into next_departures
   (dedupe.py).
5. If one of the 3 best transit options has fewer than 3 next departures, ask OTP for the next
   page of the query that found it (one extra round, in parallel), then dedupe and group again.
6. Keep at most max_results (select.py) and number them j_001, j_002, ...
7. When given a LegShapes book (the orchestrator's, one per request), record OTP's shape of every
   leg converted in step 4 (shapes.py); the display step draws Journey.polyline from it.

Hard limits (max walk, cost, arrive_by...) are NOT applied here: the Scoring agent filters, so it
can still show the closest options and name the failed constraint. The planner only drops
journeys that leave before depart_after (possible in the arrive_by search).

Failures (CLAUDE.md rule 4): OTP down is the one fatal case. When every query fails with
UpstreamDownError the agent raises UpstreamDownError with a retry message (HTTP 503,
service_unavailable; the orchestrator returns status error). One failed query among several is
logged and skipped. No route at all is not an outage: the result is an empty list.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.agents.route_planner.convert import CAR, to_journey
from app.agents.route_planner.dedupe import dedupe, group_departures, pattern_key
from app.agents.route_planner.select import MAX_RESULTS, select, short_of_departures
from app.agents.route_planner.shapes import LegShapes
from app.clients.routing_client import PlanResult, RoutingClient
from app.core.errors import AppError, UpstreamDownError
from app.schemas.common import City, Mode, Place
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest
from app.utils.geo import city_for_point

log = logging.getLogger(__name__)

RETRY_MESSAGE = "Route planning is temporarily unavailable. Please try again in a minute."
TRANSIT_PAGE = 5  # itineraries per transit query: several departures of the best options
OTP_TRANSIT: dict[Mode, tuple[str, ...]] = {
    Mode.bus: ("BUS",),
    Mode.metro: ("SUBWAY", "TRAM", "MONORAIL"),
    Mode.train: ("RAIL",),
}


@dataclass(frozen=True)
class Query:
    name: str
    otp_modes: tuple[str, ...]
    num_itineraries: int
    arrive_by: bool = False  # search backwards from constraints.arrive_by
    vehicles: tuple[Mode, ...] = ()  # CAR query only: cab and/or auto


@dataclass
class _Answer:
    query: Query
    result: PlanResult | None
    error: UpstreamDownError | None = None


# --------------------------------------------------------------------------- pure parts


def plan_queries(parsed: ParsedRequest) -> list[Query]:
    """One OTP query per allowed mode set (see the module docstring)."""
    allowed = {Mode(m) for m in parsed.constraints.modes_allowed}
    transit = [m for m in (Mode.bus, Mode.metro, Mode.train) if m in allowed]
    queries: list[Query] = []
    if Mode.walk in allowed:
        queries.append(Query("walk", ("WALK",), 1))
    for mode in transit:
        queries.append(Query(mode.value, OTP_TRANSIT[mode], TRANSIT_PAGE))
    broadest = tuple(otp for m in transit for otp in OTP_TRANSIT[m])
    if len(transit) > 1:
        queries.append(Query("mixed", broadest, TRANSIT_PAGE))
    vehicles = tuple(m for m in (Mode.cab, Mode.auto) if m in allowed)
    if vehicles:
        queries.append(Query("car", (CAR,), 1, vehicles=vehicles))
    arrive_by = parsed.constraints.arrive_by
    if transit and arrive_by is not None and arrive_by > parsed.depart_after:
        queries.append(Query("arrive_by", broadest, TRANSIT_PAGE, arrive_by=True))
    return queries


def request_city(parsed: ParsedRequest) -> City:
    origin, destination = _ends(parsed)
    city = city_for_point(origin.lat, origin.lon)
    if city is None:
        raise AppError(
            "The starting point is outside Pune, Mumbai and Nashik.",
            code="outside_service_area",
            status_code=422,
        )
    if city_for_point(destination.lat, destination.lon) != city:
        raise AppError(
            "Origin and destination must be in the same city.",
            code="outside_service_area",
            status_code=422,
        )
    return city


def _ends(parsed: ParsedRequest) -> tuple[Place, Place]:
    if parsed.needs_clarification or parsed.origin is None or parsed.destination is None:
        raise ValueError("the route planner needs a complete request (origin and destination)")
    return parsed.origin, parsed.destination


def to_journeys(
    answers: Sequence[_Answer],
    parsed: ParsedRequest,
    city: City,
    shapes: LegShapes | None = None,
) -> list[Journey]:
    """Every itinerary of every answer as Journey objects; unusable ones are logged and skipped.

    With `shapes`, OTP's shape of every converted leg is recorded there.
    """
    origin, destination = _ends(parsed)
    journeys: list[Journey] = []
    for answer in answers:
        if answer.result is None:
            continue
        for itinerary in answer.result.itineraries:
            for vehicle in answer.query.vehicles or (Mode.cab,):
                try:
                    journey = to_journey(
                        itinerary,
                        journey_id="j_tmp",
                        city=city,
                        origin=origin,
                        destination=destination,
                        vehicle=vehicle,
                    )
                except ValueError as exc:
                    log.warning(
                        "route_planner skipped an itinerary (%s): %s", answer.query.name, exc
                    )
                    continue
                if journey.depart >= parsed.depart_after:
                    journeys.append(journey)
                    if shapes is not None:
                        shapes.add_journey(journey, (leg.geometry for leg in itinerary.legs))
    return journeys


# --------------------------------------------------------------------------- OTP calls


def _ask(
    client: RoutingClient, parsed: ParsedRequest, query: Query, after: str | None = None
) -> _Answer:
    origin, destination = _ends(parsed)
    try:
        result = client.plan(
            origin,
            destination,
            query.otp_modes,
            depart_at=None if query.arrive_by else parsed.depart_after,
            arrive_by=parsed.constraints.arrive_by if query.arrive_by else None,
            num_itineraries=query.num_itineraries,
            after=after,
        )
    except UpstreamDownError as exc:
        return _Answer(query, None, exc)
    return _Answer(query, result)


def _ask_all(
    client: RoutingClient,
    parsed: ParsedRequest,
    jobs: Sequence[tuple[Query, str | None]],
) -> list[_Answer]:
    if not jobs:
        return []
    with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="otp") as pool:
        return list(pool.map(lambda job: _ask(client, parsed, job[0], job[1]), jobs))


def _top_up_jobs(
    answers: Sequence[_Answer], grouped: Sequence[Journey], parsed: ParsedRequest, city: City
) -> list[tuple[Query, str | None]]:
    """Next-page requests for the queries that found a best option with < 3 next departures."""
    short = short_of_departures(grouped)
    jobs: list[tuple[Query, str | None]] = []
    for answer in answers:
        if short and answer.result and answer.result.next_cursor and not answer.query.arrive_by:
            found = {pattern_key(j) for j in to_journeys([answer], parsed, city)}
            if found & short:
                jobs.append((answer.query, answer.result.next_cursor))
    return jobs


# --------------------------------------------------------------------------- entry point


def run(
    parsed_request: ParsedRequest,
    *,
    client: RoutingClient | None = None,
    max_results: int = MAX_RESULTS,
    shapes: LegShapes | None = None,
) -> list[Journey]:
    """Candidate journeys for one request, at most max_results, numbered j_001...

    `shapes` (optional) collects OTP's leg shapes for the journey polylines (step 7).
    """
    city = request_city(parsed_request)
    queries = plan_queries(parsed_request)
    own_client = client is None
    otp = client or RoutingClient()
    try:
        answers = _ask_all(otp, parsed_request, [(q, None) for q in queries])
        failed = [a for a in answers if a.error is not None]
        if answers and len(failed) == len(answers):
            log.error("route_planner: OTP down: %s", failed[0].error)
            raise UpstreamDownError(RETRY_MESSAGE) from failed[0].error
        for answer in failed:
            log.warning("route_planner: query %s failed: %s", answer.query.name, answer.error)

        rides = dedupe(to_journeys(answers, parsed_request, city, shapes))
        grouped = group_departures(rides)
        extra = _ask_all(otp, parsed_request, _top_up_jobs(answers, grouped, parsed_request, city))
        if extra:
            rides = dedupe([*rides, *to_journeys(extra, parsed_request, city, shapes)])
            grouped = group_departures(rides)
    finally:
        if own_client:
            otp.close()

    chosen = select(grouped, max_results=max_results)
    result = [j.model_copy(update={"journey_id": f"j_{n:03d}"}) for n, j in enumerate(chosen, 1)]
    log.info(
        "route_planner city=%s queries=%d rides=%d options=%d returned=%d",
        city.value,
        len(queries),
        len(rides),
        len(grouped),
        len(result),
    )
    return result
