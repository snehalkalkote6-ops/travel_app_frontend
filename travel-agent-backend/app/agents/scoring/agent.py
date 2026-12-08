"""Agent 5, Scoring: attach every metric to each journey (Backend Guide 9, 10.1-10.3; Document 2).

    await run(journeys, parsed_request, session=..., warnings=[...]) -> list[ScoredJourney]

1. Database facts once per request (context.py): headway gaps for each bus boarding, bus_type,
   holidays and events. Weather from weather_client (a stub that says "unknown" for now).
2. Build ONE batch per model for all journeys (inputs.py, exactly the 10.2 table).
3. Call crowd, delay, eta, safety and fare ONCE each, at the same time (threads), through
   ModelClient: real model when switched on, stub otherwise or on any failure (300 ms limit
   per batch is MODEL_TIMEOUT_MS). Never one call per journey.
4. Combine the answers per journey (aggregate.py, the 10.3 rules) into Metrics, and record the
   model_version of every model that contributed.

Two phases for the orchestrator (Backend Guide section 8, steps 4 and 5):

    transit = await score_transit(candidates, parsed_request, ...)   # in parallel with Last-mile
    await run(door_to_door_journeys, parsed_request, transit=transit, ...)

score_transit sends only the crowd and delay batches for the planner's candidates (the bus,
metro and train legs, which the Last-mile agent never changes). run() then reuses every answer
whose input is identical (same item key) and calls those two models only for the items that are
new, e.g. a delay item whose journey slack changed because an auto replaced the last walk. The
database context is loaded once, by score_transit, and reused.

Never drops a journey (CLAUDE.md rule 4). Whenever a stub, a rule table or a missing input stands
in for a real answer, its warning code is appended to `warnings` (the orchestrator passes the
response's list): crowd_is_estimate, delay_is_estimate, safety_is_estimate, fare_is_estimate,
traffic_unavailable; fare_unknown when a paid leg got no price at all (see aggregate.total_cost).
Output order = input order.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.scoring import aggregate as agg
from app.agents.scoring.context import load_context
from app.agents.scoring.inputs import (
    MODELS,
    BatchPlan,
    Item,
    ScoringContext,
    build_batches,
    item_key,
)
from app.clients.model_client import STUB_WARNING, CacheUse, ModelClient
from app.clients.traffic_client import TrafficClient
from app.clients.weather_client import WeatherClient
from app.core.config import Settings, get_settings
from app.schemas.common import CrowdLevel, Mode
from app.schemas.journey import Journey
from app.schemas.request import ParsedRequest
from app.schemas.scoring import Metrics, ScoredJourney

log = logging.getLogger(__name__)

TRANSIT_MODELS = ("crowd", "delay")  # need only the transit legs: run before Last-mile finishes


@dataclass(frozen=True)
class BatchAnswer:
    items: list[dict[str, Any]] | None  # None = no answer at all (even the stub failed)
    warning: str | None


@dataclass
class TransitAnswers:
    """score_transit output: crowd and delay answers by item key, for run(transit=...)."""

    answers: dict[str, dict[str, Item]]  # model -> item_key -> model output
    warnings: list[str]
    context: ScoringContext


async def _call(
    models: ModelClient,
    model: str,
    items: list[dict[str, Any]],
    known: dict[str, Item] | None = None,
    cache: CacheUse = "use",
) -> BatchAnswer:
    """One batch; ModelClient already falls back to the stub, this only guards the stub too.

    Items whose key is in `known` are answered from it; only the rest is sent to the model.
    """
    keys = [item_key(item) for item in items]
    known = known or {}
    todo = [item for item, key in zip(items, keys, strict=True) if key not in known]
    fresh: list[dict[str, Any]] = []
    warning: str | None = None
    if todo:
        try:
            result = await asyncio.to_thread(models.predict, model, todo, cache=cache)
        except Exception as exc:  # noqa: BLE001 - a broken model must not break scoring
            log.error("scoring: %s batch failed completely: %s", model, exc)
            return BatchAnswer(None, STUB_WARNING[model])
        fresh, warning = result.items, result.warning  # set only for a stub (estimate) answer
    answers = iter(fresh)
    return BatchAnswer([known[k] if k in known else next(answers) for k in keys], warning)


def _num(out: dict[str, Any] | None, key: str) -> float | None:
    return None if out is None else float(out[key])


def _outcomes(
    journey: Journey, plan: BatchPlan, answers: dict[str, BatchAnswer]
) -> tuple[dict[str, agg.LegOutcome], dict[str, str], bool]:
    """Per-leg outcomes, model_versions and whether a rail crowd table was used."""
    outcomes: dict[str, agg.LegOutcome] = {}
    versions: dict[str, str] = {}
    rail_table = False

    def answer(model: str, position: int | None) -> dict[str, Any] | None:
        items = answers[model].items
        if position is None or items is None:
            return None
        out = items[position]
        versions[model] = str(out.get("model_version", "unknown"))
        return out

    for leg in journey.legs:
        refs = plan.legs.get((journey.journey_id, leg.leg_id), {})
        crowd_out, delay_out = (
            answer("crowd", refs.get("crowd")),
            answer("delay", refs.get("delay")),
        )
        eta_out, fare_out = answer("eta", refs.get("eta")), answer("fare", refs.get("fare"))

        crowd: agg.CrowdOutcome | None = None
        if crowd_out is not None:
            load = float(crowd_out["load_pct"])
            crowd = agg.CrowdOutcome(
                load, crowd_out["crowd_level"], float(crowd_out["seat_chance"])
            )
        elif str(leg.mode) in (Mode.metro.value, Mode.train.value):
            crowd, rail_table = agg.rail_crowd(str(leg.mode), leg.depart), True
            versions.setdefault("crowd", agg.RAIL_CROWD_VERSION)

        outcomes[leg.leg_id] = agg.LegOutcome(
            delay_p50=_num(delay_out, "delay_p50_min"),
            delay_p90=_num(delay_out, "delay_p90_min"),
            p_on_time=_num(delay_out, "p_on_time"),
            eta_p50=_num(eta_out, "eta_p50_min"),
            eta_p90=_num(eta_out, "eta_p90_min"),
            crowd=crowd,
            fare_inr=_num(fare_out, "fare_inr"),
            fare_is_estimate=bool(fare_out is not None and fare_out["is_estimate"]),
        )
    return outcomes, versions, rail_table


def score_journey(
    journey: Journey,
    plan: BatchPlan,
    answers: dict[str, BatchAnswer],
    parsed: ParsedRequest,
    cfg: Settings,
) -> tuple[ScoredJourney, bool]:
    outcomes, versions, rail_table = _outcomes(journey, plan, answers)
    arrive_by = parsed.constraints.arrive_by
    p50 = agg.time_min(journey, outcomes, cfg.walk_speed_m_per_min, quantile="p50")
    p90 = max(p50, agg.time_min(journey, outcomes, cfg.walk_speed_m_per_min, quantile="p90"))
    cost = agg.total_cost(journey, outcomes)
    level, crowd_score, seat = agg.crowd(journey, outcomes)

    safety_items = answers["safety"].items
    points = []
    if safety_items is not None:
        for position in plan.safety.get(journey.journey_id, []):
            out = safety_items[position]
            versions["safety"] = str(out.get("model_version", "unknown"))
            points.append(agg.SafetyOutcome(float(out["safety_score"]), out.get("factors") or {}))
    safety_score, factors = agg.safety(points)

    metrics = Metrics(
        time_min_p50=p50,
        time_min_p90=p90,
        p_on_time=agg.p_on_time(journey, outcomes, p50, p90, arrive_by, cfg.default_slack_min),
        total_cost_inr=cost.total_inr,
        cost_is_estimate=cost.is_estimate,
        crowd_level=level,
        crowd_score=crowd_score,
        seat_chance=seat,
        safety_score=safety_score,
        walk_m=agg.walk_m(journey),
        accessibility=agg.accessibility(journey),
        safety_factors=factors,
    )
    scored = ScoredJourney(
        journey_id=journey.journey_id,
        metrics=metrics,
        model_versions=versions,
    )
    leg_details: dict[str, tuple[CrowdLevel | None, float | None]] = {}
    for leg in journey.legs:
        out = outcomes[leg.leg_id]
        leg_crowd = CrowdLevel(out.crowd.crowd_level) if out.crowd is not None else None
        leg_cost = (
            0.0
            if leg.mode == Mode.walk
            else (round(out.fare_inr, 2) if out.fare_inr is not None else None)
        )
        if leg_crowd is not None or leg_cost is not None:
            leg_details[leg.leg_id] = (leg_crowd, leg_cost)
    if leg_details:
        scored.set_leg_details(leg_details)
    if not cost.is_known:
        scored.mark_cost_unknown()
    return scored, rail_table


async def run(
    journeys: Sequence[Journey],
    parsed_request: ParsedRequest,
    *,
    session: AsyncSession | None = None,
    models: ModelClient | None = None,
    weather: WeatherClient | None = None,
    traffic: TrafficClient | None = None,
    settings: Settings | None = None,
    warnings: list[str] | None = None,
    transit: TransitAnswers | None = None,
    uncached: Collection[str] = (),
) -> list[ScoredJourney]:
    """One ScoredJourney per journey, same order; warning codes go into `warnings`.

    With `transit` (from score_transit) its crowd and delay answers and database context are
    reused; `session` is then not used. Models named in `uncached` skip the Redis cache (Agent 6
    scores single trips, finer than the cache's hourly key).
    """
    cfg = settings or get_settings()
    journeys = list(journeys)
    client = models or ModelClient(settings=cfg)
    own_weather = weather is None
    own_traffic = traffic is None
    weather = weather or WeatherClient(settings=cfg, cache=client.cache)
    traffic = traffic or TrafficClient(settings=cfg, cache=client.cache)
    if transit is not None:
        ctx = transit.context
    elif session is not None:
        ctx = await load_context(session, journeys)
    else:
        ctx = ScoringContext()
    plan = build_batches(
        journeys,
        parsed_request.constraints.arrive_by,
        cfg.default_slack_min,
        ctx,
        weather.at,
        traffic_at=traffic.eta_min,
    )
    known = transit.answers if transit is not None else {}

    own_models = models is None
    try:
        results = await asyncio.gather(
            *(
                _call(
                    client,
                    m,
                    plan.batches[m].items,
                    known.get(m),
                    cache="bypass" if m in uncached else "use",
                )
                for m in MODELS
            )
        )
    finally:
        if own_models:
            client.close()
        if own_weather:
            weather.close()
        if own_traffic:
            traffic.close()
    answers = dict(zip(MODELS, results, strict=True))

    codes = list(transit.warnings) if transit is not None else []
    codes += [a.warning for a in answers.values() if a.warning]
    if any(item.get("api_eta_min") is None for item in plan.batches["eta"].items):
        codes.append("traffic_unavailable")
    scored: list[ScoredJourney] = []
    for journey in journeys:
        result, rail_table = score_journey(journey, plan, answers, parsed_request, cfg)
        if rail_table:
            codes.append("crowd_is_estimate")
        if not result.cost_known:
            codes.append("fare_unknown")  # a paid leg without any price (model and stub failed)
        scored.append(result)

    if warnings is not None:
        for code in codes:
            if code not in warnings:
                warnings.append(code)
    log.info(
        "scoring journeys=%d batches=%s warnings=%s",
        len(journeys),
        {m: len(plan.batches[m].items) for m in MODELS},
        sorted(set(codes)),
    )
    return scored


async def score_transit(
    journeys: Sequence[Journey],
    parsed_request: ParsedRequest,
    *,
    session: AsyncSession | None = None,
    models: ModelClient | None = None,
    weather: WeatherClient | None = None,
    settings: Settings | None = None,
) -> TransitAnswers:
    """Phase 1: the crowd and delay batches for the planner's candidates (before Last-mile).

    Loads the database context once (kept for run). A model that fails completely is simply left
    out: run() then asks for those items itself.
    """
    cfg = settings or get_settings()
    journeys = list(journeys)
    own_models = models is None
    client = models or ModelClient(settings=cfg)
    weather = weather or WeatherClient(settings=cfg, cache=client.cache)
    ctx = await load_context(session, journeys) if session is not None else ScoringContext()
    plan = build_batches(
        journeys, parsed_request.constraints.arrive_by, cfg.default_slack_min, ctx, weather.at
    )
    try:
        results = await asyncio.gather(
            *(_call(client, m, plan.batches[m].items) for m in TRANSIT_MODELS)
        )
    finally:
        if own_models:
            client.close()

    answers: dict[str, dict[str, Item]] = {}
    warnings: list[str] = []
    for model, result in zip(TRANSIT_MODELS, results, strict=True):
        if result.items is None:
            continue  # nothing usable: run() retries these items
        items = plan.batches[model].items
        answers[model] = {
            item_key(item): out for item, out in zip(items, result.items, strict=True)
        }
        if result.warning:
            warnings.append(result.warning)
    log.info(
        "scoring transit journeys=%d batches=%s",
        len(journeys),
        {m: len(plan.batches[m].items) for m in TRANSIT_MODELS},
    )
    return TransitAnswers(answers=answers, warnings=warnings, context=ctx)
