"""Agent 6, Next-bus and What-If (Backend Guide section 9; Document 2, Agent 6).

    result = await run(scored, journeys, parsed_request, models=..., transit=...)
    result.next_bus_advice, result.what_if, result.latest_safe_departure, result.warnings

1. Top journeys. This agent runs before the Decision agent (which words what_if and the advice),
   so it orders the journeys itself with the Decision agent's own steps (filter, Pareto, weighted
   score; whatif.rank) and keeps the first TOP_K. While the rank model is a stub this is exactly
   the order of the recommendations; the first one is "the plan".
2. Build every journey that needs scoring, all at once:
     next bus    the plan taken with each of its next 3 to 4 trips at the boarding stop
                 (departures.py; prev/next bus gaps from the departure list = scheduled headways)
     what-if     each top journey moved to +20, peak and after peak (offset 0 is the plan
                 itself, already scored)
     latest safe the plan moved to each step of whatif.safe_grid (only with arrive_by)
3. Score them with the Scoring agent: ONE batch per model (crowd, delay, eta, safety, fare) for
   all of them together, the same rules as the recommendations, the stub on any failure.
4. Next-bus advice: next_bus_rule.decide on the trips (code, never the LLM). Without live bus
   positions the arrival times are the timetable's: reason_code becomes estimate_from_schedule
   (the explanation then uses softer wording) and the warning live_bus_missing is added; the
   rule's own reason stays in result.rule_code. No transit trip in the plan: no advice (None).
5. What-if rows: per time, the best of the top journeys at that time (whatif.best_option).
6. latest_safe_departure: the latest grid step whose p_on_time meets min_p_on_time.

Never raises for a journey it cannot move or score: that journey is skipped and logged.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.agents import scoring
from app.agents.decision.candidate import Candidate
from app.agents.next_bus_whatif import next_bus_rule as rule
from app.agents.next_bus_whatif.departures import (
    GapKey,
    Trip,
    board_trip,
    trip_gaps,
    trips,
    with_gaps,
)
from app.agents.next_bus_whatif.whatif import (
    DEFAULT_OFFSETS,
    Offset,
    WhatIfTime,
    best_option,
    latest_safe,
    rank,
    resolve_offsets,
    safe_grid,
    shift,
)
from app.agents.route_planner.dedupe import boarding_leg
from app.agents.scoring import TransitAnswers
from app.agents.scoring.inputs import ScoringContext
from app.clients.model_client import ModelClient
from app.clients.traffic_client import TrafficClient
from app.clients.weather_client import WeatherClient
from app.core.config import Settings, get_settings
from app.data.headways import Gaps
from app.schemas.common import IST, TRANSIT_MODES
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest
from app.schemas.response import NextBusAdvice, NextBusOption, WhatIfOption
from app.schemas.scoring import ScoredJourney

log = logging.getLogger(__name__)

TOP_K = 3
ESTIMATE_FROM_SCHEDULE = "estimate_from_schedule"
LIVE_BUS_MISSING = "live_bus_missing"


@dataclass
class NextBusWhatIfResult:
    next_bus_advice: NextBusAdvice | None = None
    what_if: list[WhatIfOption] = field(default_factory=list)
    latest_safe_departure: datetime | None = None
    warnings: list[str] = field(default_factory=list)
    top_journey_ids: list[str] = field(default_factory=list)
    rule_code: str | None = None  # the rule's reason, also when reason_code is the schedule one
    what_if_journey_ids: list[str] = field(default_factory=list)  # which journey each row shows


def _candidates(scored: Sequence[ScoredJourney], journeys: Sequence[Journey]) -> list[Candidate]:
    by_id = {j.journey_id: j for j in journeys}
    return [Candidate(by_id[s.journey_id], s) for s in scored if s.journey_id in by_id]


def _minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60.0, 1)


def _safe_id(journey: Journey, when: datetime) -> str:
    return f"{journey.journey_id}~safe{when.astimezone(IST):%H%M}"


def _what_if_id(journey: Journey, at: WhatIfTime) -> str:
    return f"{journey.journey_id}+{at.shift_min:g}"


@dataclass
class _Plan:
    """Every journey to score in step 3, and where each result belongs."""

    journeys: list[Journey] = field(default_factory=list)
    trips: list[tuple[Trip, str]] = field(default_factory=list)  # (trip, variant journey id)
    gaps: dict[GapKey, Gaps] = field(default_factory=dict)
    safe: list[tuple[datetime, str]] = field(default_factory=list)

    def add(self, journey: Journey) -> str:
        self.journeys.append(journey)
        return journey.journey_id


def _plan(
    top: Sequence[Candidate],
    parsed: ParsedRequest,
    now: datetime,
    times: Sequence[WhatIfTime],
    known_gaps: Mapping[GapKey, Gaps],
) -> _Plan:
    plan = _Plan()
    first = top[0].journey

    transit_owner: Journey | None = None
    found: list[Trip] = []
    for candidate in top:
        candidate_trips = trips(candidate.journey)
        if candidate_trips:
            transit_owner = candidate.journey
            found = candidate_trips
            break
    if transit_owner is not None:
        for trip in found:
            try:
                plan.trips.append((trip, plan.add(board_trip(transit_owner, trip))))
            except ValueError as exc:
                log.warning(
                    "next_bus: cannot board %s on %s: %s",
                    trip.trip_id,
                    transit_owner.journey_id,
                    exc,
                )
        plan.gaps = trip_gaps(transit_owner, found, known_gaps)

    for at in times:
        if at.shift_min == 0:
            continue  # the plan as ranked
        for candidate in top:
            plan.add(shift(candidate.journey, at.shift_min, _what_if_id(candidate.journey, at)))

    arrive_by = parsed.constraints.arrive_by
    if arrive_by is not None:
        for when in safe_grid(first, now, arrive_by):
            minutes = _minutes(when - first.depart)
            plan.safe.append((when, plan.add(shift(first, minutes, _safe_id(first, when)))))
    return plan


def _advice(
    plan: _Plan,
    scored: Mapping[str, ScoredJourney],
    journeys: Mapping[str, Journey],
    parsed: ParsedRequest,
    now: datetime,
    cfg: Settings,
    live_arrivals: Mapping[str, float] | None,
) -> tuple[NextBusAdvice, str, bool] | None:
    """(advice, the rule's own reason code, live) for the plan's trips; None without trips."""
    buses: list[rule.BusOption] = []
    for trip, jid in plan.trips:
        if jid not in scored:
            continue
        m = scored[jid].metrics
        buses.append(
            rule.BusOption(
                trip_id=trip.trip_id,
                depart=trip.depart,
                crowd_level=m.crowd_level,
                seat_chance=m.seat_chance,
                p_on_time=m.p_on_time,
                arrival_p50=journeys[jid].depart + timedelta(minutes=m.time_min_p50),
                cost_inr=m.total_cost_inr,
            )
        )
    if not buses:
        return None

    constraints = parsed.constraints
    params = rule.RuleParams(
        crowd_weight=parsed.weights.crowd,
        crowd_weight_threshold=cfg.crowd_weight_threshold,
        max_extra_wait_min=cfg.max_extra_wait_min,
        # like the Decision filter: the on-time threshold applies only with a deadline
        min_p_on_time=constraints.min_p_on_time if constraints.arrive_by is not None else None,
        arrive_by=constraints.arrive_by,
        max_cost_inr=constraints.max_cost_inr,
    )
    outcome = rule.decide(buses, params)

    live = bool(live_arrivals) and buses[0].trip_id in (live_arrivals or {})
    options: list[NextBusOption] = []
    for b in buses:
        board = next(
            (
                leg
                for _, jid in plan.trips
                if (leg := boarding_leg(journeys[jid])) is not None
                and leg.trip_id == b.trip_id
            ),
            None,
        )
        route_short = (
            board.route_short_name
            if board is not None and board.route_short_name
            else next(
                (
                    leg.route_short_name
                    for _, jid in plan.trips
                    for leg in journeys[jid].legs
                    if leg.mode in TRANSIT_MODES and leg.route_short_name
                ),
                None,
            )
        )
        options.append(
            NextBusOption(
                trip_id=b.trip_id,
                arrives_in_min=(
                    live_arrivals[b.trip_id]
                    if live and live_arrivals and b.trip_id in live_arrivals
                    else max(0.0, _minutes(b.depart - now))
                ),
                crowd_level=b.crowd_level,
                seat_chance=b.seat_chance,
                route_short_name=route_short,
            )
        )
    shown = outcome.considered
    if shown is None and len(buses) > 1:
        shown = 1  # nothing compared (bus1 not crowded...): still show the next bus's chance
    advice = NextBusAdvice(
        decision=outcome.decision,
        extra_wait_min=outcome.extra_wait_min,
        reason_code=outcome.reason_code if live else ESTIMATE_FROM_SCHEDULE,
        buses=options,
        p_on_time_if_wait=buses[shown].p_on_time if shown is not None else None,
    )
    return advice, outcome.reason_code, live


def _what_if_rows(
    times: Sequence[WhatIfTime],
    top: Sequence[Candidate],
    scored: Mapping[str, ScoredJourney],
    journeys: Mapping[str, Journey],
    parsed: ParsedRequest,
) -> tuple[list[WhatIfOption], list[str]]:
    rows: list[WhatIfOption] = []
    shown: list[str] = []
    for at in times:
        if at.shift_min == 0:
            best: Candidate | None = top[0]
        else:
            moved = [
                Candidate(journeys[jid], scored[jid])
                for c in top
                if (jid := _what_if_id(c.journey, at)) in scored
            ]
            best = best_option(moved, parsed)
        if best is None:
            continue
        m = best.m
        rows.append(
            WhatIfOption(
                label=at.label,
                depart=at.depart,
                time_min=m.time_min_p50,
                cost_inr=m.total_cost_inr,
                crowd_level=m.crowd_level,
                p_on_time=m.p_on_time,
            )
        )
        shown.append(best.id)
    return rows, shown


async def run(
    scored_journeys: Sequence[ScoredJourney],
    journeys: Sequence[Journey],
    parsed_request: ParsedRequest,
    *,
    now: datetime | None = None,
    models: ModelClient | None = None,
    weather: WeatherClient | None = None,
    traffic: TrafficClient | None = None,
    settings: Settings | None = None,
    transit: TransitAnswers | None = None,
    live_arrivals: Mapping[str, float] | None = None,
    offsets: Sequence[Offset] = DEFAULT_OFFSETS,
    top_k: int = TOP_K,
) -> NextBusWhatIfResult:
    """See the module docstring.

    now            the planning time; default parsed_request.depart_after ("Leave now")
    transit        the Scoring agent's phase-1 answers: its database context (holidays, bus
                   types, headways) and answers are reused
    live_arrivals  trip_id -> minutes until that bus reaches the stop, from live positions;
                   None until GTFS-Realtime exists (then the timetable is used)
    """
    cfg = settings or get_settings()
    now = (now or parsed_request.depart_after).astimezone(IST)
    result = NextBusWhatIfResult()
    top = rank(_candidates(scored_journeys, journeys), parsed_request)[:top_k]
    if not top:
        return result
    result.top_journey_ids = [c.id for c in top]
    first = top[0].journey
    times = resolve_offsets(now, str(first.city), offsets)
    if offsets == DEFAULT_OFFSETS and now >= datetime.now(IST) - timedelta(minutes=15):
        earlier = WhatIfTime("Leave -20 min", now - timedelta(minutes=20), -20.0)
        if not any(t.depart == earlier.depart for t in times):
            times.insert(1 if times else 0, earlier)

    ctx = transit.context if transit is not None else ScoringContext()
    plan = _plan(top, parsed_request, now, times, ctx.gaps)
    by_id: dict[str, Journey] = {c.id: c.journey for c in top}
    scores: dict[str, ScoredJourney] = {c.id: c.scored for c in top}
    if plan.journeys:
        own = models is None
        client = models or ModelClient(settings=cfg)
        try:
            answers = await scoring.run(
                plan.journeys,
                parsed_request,
                models=client,
                weather=weather,
                traffic=traffic,
                settings=cfg,
                warnings=result.warnings,
                transit=TransitAnswers(
                    answers=transit.answers if transit is not None else {},
                    warnings=[],
                    context=with_gaps(ctx, plan.gaps),
                ),
                # each trip's own gaps decide take-now or wait; the hourly crowd cache would
                # give every bus of the same hour the same answer
                uncached=("crowd",),
            )
        finally:
            if own:
                client.close()
        by_id.update({j.journey_id: j for j in plan.journeys})
        scores.update({s.journey_id: s for s in answers})

    advice = _advice(plan, scores, by_id, parsed_request, now, cfg, live_arrivals)
    if advice is not None:
        result.next_bus_advice, result.rule_code, live = advice
        if not live and LIVE_BUS_MISSING not in result.warnings:
            result.warnings.append(LIVE_BUS_MISSING)

    result.what_if, result.what_if_journey_ids = _what_if_rows(
        times, top, scores, by_id, parsed_request
    )

    if plan.safe:
        threshold = parsed_request.constraints.min_p_on_time
        if threshold is None:
            threshold = cfg.min_p_on_time
        points = [(when, scores[jid].metrics.p_on_time) for when, jid in plan.safe]
        result.latest_safe_departure = latest_safe(points, threshold)

    log.info(
        "next_bus_whatif top=%s trips=%d decision=%s rule=%s what_if=%s latest_safe=%s scored=%d",
        result.top_journey_ids,
        len(plan.trips),
        result.next_bus_advice.decision if result.next_bus_advice else None,
        result.rule_code,
        list(zip([r.label for r in result.what_if], result.what_if_journey_ids, strict=True)),
        result.latest_safe_departure,
        len(plan.journeys),
    )
    return result
