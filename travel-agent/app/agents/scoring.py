"""Agent 5: Scoring Agent.

Calls crowd, delay, eta, fare, and safety models in batch via ModelClient,
deduplicates identical leg feature requests, correlates responses strictly by
item_id/journey_id (independent of return order), validates numeric consistency,
avoids double-counting Agent 4 last-mile fares or transit delays, preserves
model_versions, and isolates per-model failures with stub fallbacks and warnings.

Documented Aggregation Choices (per Document 2 Section 5):
- Crowd: Worst-leg (maximum crowd_score) across transit legs, with seat_chance
  taken as the minimum across transit legs. Non-transit journeys default to Low
  (0.15) and seat_chance 1.0.
- Safety: Weakest-link (minimum safety_score across all legs of the journey),
  with night_mode enabled when explicitly requested or after 19:00 / before 06:00.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import Any

from app.model_client import ModelClient
from app.sample_data import STOPS
from app.schemas import (
    AccessibilityInfo,
    Coords,
    CrowdLevel,
    JourneyMetrics,
    LocationPoint,
    ScoredJourney,
    ScoringInput,
)
from app.stubs import STUBS

logger = logging.getLogger("travel_agent.scoring")

WALK_SPEED_M_PER_MIN = 75.0
QUALITY_RANK = {"poor": 0, "unknown": 1, "moderate": 2, "good": 3}


def _add_warning(warnings: list[str], msg: str) -> None:
    if msg not in warnings:
        warnings.append(msg)


def _resolve_coords(loc: LocationPoint) -> Coords | None:
    if loc.lat is not None and loc.lon is not None:
        return Coords(lat=loc.lat, lon=loc.lon)
    if loc.stop_id and loc.stop_id in STOPS:
        s = STOPS[loc.stop_id]
        return Coords(lat=s.lat, lon=s.lon)
    return None


def _crowd_level_from_score(score: float) -> CrowdLevel:
    if score < 0.40:
        return "Low"
    if score < 0.75:
        return "Medium"
    return "High"


def _compute_p_on_time(
    depart_time: datetime,
    time_min_p50: float,
    time_min_p90: float,
    arrive_by: datetime | None,
) -> float:
    if arrive_by is not None:
        expected_arrival = depart_time + timedelta(minutes=time_min_p50)
        slack_min = (arrive_by - expected_arrival).total_seconds() / 60.0
        sigma = max(3.0, (time_min_p90 - time_min_p50) / 1.28)
        z = slack_min / sigma
        prob = 1.0 / (1.0 + math.exp(-1.7 * z))
        return round(max(0.05, min(0.99, prob)), 2)

    spread_ratio = time_min_p90 / max(1.0, time_min_p50)
    prob = 1.12 - 0.18 * spread_ratio
    return round(max(0.55, min(0.98, prob)), 2)


def _worst_footpath(q1: str, q2: str) -> str:
    return q1 if QUALITY_RANK.get(q1, 2) <= QUALITY_RANK.get(q2, 2) else q2


def _safe_batch_predict(
    client: ModelClient,
    model: str,
    items: list[dict[str, Any]],
    warnings: list[str],
) -> dict[str, dict[str, Any]]:
    """Call one model batch independently, returning predictions keyed by item_id."""
    if not items:
        return {}
    try:
        preds, model_warns = client.predict_with_warnings(model, items)
        for w in model_warns:
            _add_warning(warnings, w)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Scoring model '%s' raised unexpectedly (%s); falling back to stub", model, exc)
        _add_warning(warnings, f"{model}_endpoint_fallback_stub")
        preds = STUBS[model](items)

    return {str(pred["item_id"]): pred for pred in preds if pred.get("item_id") is not None}


def run_with_warnings(
    payload: ScoringInput | dict,
    model_client: ModelClient | None = None,
) -> tuple[list[ScoredJourney], list[str]]:
    """Score all candidate journeys using deduplicated, correlated ModelClient batches."""
    req = payload if isinstance(payload, ScoringInput) else ScoringInput.model_validate(payload)
    client = model_client or ModelClient()
    warnings: list[str] = []

    if not req.journeys:
        return [], warnings

    is_night = req.night_mode or req.now.hour >= 19 or req.now.hour < 6

    # Deduplicate identical leg feature payloads per model while tracking correlation item_ids
    crowd_items: list[dict[str, Any]] = []
    crowd_feat_to_id: dict[tuple[Any, ...], str] = {}
    crowd_key_to_id: dict[tuple[int, int], str] = {}

    delay_items: list[dict[str, Any]] = []
    delay_feat_to_id: dict[tuple[Any, ...], str] = {}
    delay_key_to_id: dict[tuple[int, int], str] = {}

    eta_items: list[dict[str, Any]] = []
    eta_key_to_id: dict[tuple[int, int], str] = {}
    eta_sched_fallback: dict[tuple[int, int], float] = {}

    fare_items: list[dict[str, Any]] = []
    fare_feat_to_id: dict[tuple[Any, ...], str] = {}
    fare_key_to_id: dict[tuple[int, int], str] = {}

    safety_items: list[dict[str, Any]] = []
    safety_feat_to_id: dict[tuple[Any, ...], str] = {}
    safety_key_to_id: dict[tuple[int, int], str] = {}

    for j_idx, journey in enumerate(req.journeys):
        for l_idx, leg in enumerate(journey.legs):
            key = (j_idx, l_idx)
            item_id = f"{journey.journey_id}:{leg.leg_id}"
            sched_min = max(1.0, (leg.arrive - leg.depart).total_seconds() / 60.0)
            from_c = _resolve_coords(leg.from_loc)
            to_c = _resolve_coords(leg.to_loc)

            if leg.mode in ("bus", "metro", "train"):
                route_id = leg.route_id or f"{journey.city.upper()}:ROUTE"
                c_feat = (
                    route_id,
                    leg.trip_id,
                    leg.from_loc.stop_id,
                    journey.city,
                    leg.mode,
                    leg.depart.isoformat(),
                    leg.stop_sequence or 1,
                    leg.stops_total or 10,
                    leg.prev_bus_gap_min,
                )
                if c_feat not in crowd_feat_to_id:
                    crowd_feat_to_id[c_feat] = item_id
                    crowd_items.append(
                        {
                            "item_id": item_id,
                            "journey_id": journey.journey_id,
                            "route_id": route_id,
                            "trip_id": leg.trip_id,
                            "stop_id": leg.from_loc.stop_id,
                            "city": journey.city,
                            "mode": leg.mode,
                            "depart_time": leg.depart.isoformat(),
                            "stop_sequence": leg.stop_sequence or 1,
                            "stops_total": leg.stops_total or 10,
                            "prev_bus_gap_min": leg.prev_bus_gap_min,
                        }
                    )
                crowd_key_to_id[key] = crowd_feat_to_id[c_feat]

                d_feat = (
                    route_id,
                    leg.trip_id,
                    journey.city,
                    leg.mode,
                    round(sched_min, 2),
                    leg.depart.isoformat(),
                    leg.stop_sequence or 1,
                    leg.stops_total or 10,
                )
                if d_feat not in delay_feat_to_id:
                    delay_feat_to_id[d_feat] = item_id
                    delay_items.append(
                        {
                            "item_id": item_id,
                            "journey_id": journey.journey_id,
                            "route_id": route_id,
                            "trip_id": leg.trip_id,
                            "city": journey.city,
                            "mode": leg.mode,
                            "scheduled_duration_min": sched_min,
                            "depart_time": leg.depart.isoformat(),
                            "stop_sequence": leg.stop_sequence or 1,
                            "stops_total": leg.stops_total or 10,
                        }
                    )
                delay_key_to_id[key] = delay_feat_to_id[d_feat]

            elif leg.mode in ("auto", "cab"):
                if from_c is not None and to_c is not None:
                    eta_items.append(
                        {
                            "item_id": item_id,
                            "journey_id": journey.journey_id,
                            "city": journey.city,
                            "mode": leg.mode,
                            "origin": from_c.model_dump(),
                            "destination": to_c.model_dump(),
                            "distance_m": leg.distance_m,
                            "depart_time": leg.depart.isoformat(),
                        }
                    )
                    eta_key_to_id[key] = item_id
                else:
                    _add_warning(warnings, "missing_eta_coordinates_fallback")
                    eta_sched_fallback[key] = sched_min

            # Avoid duplicate fare model calls when Agent 4 already estimated auto first/last-mile fare
            is_a4_first_auto = (
                l_idx == 0 and journey.first_mile is not None and journey.first_mile.mode == "auto"
            )
            is_a4_last_auto = (
                l_idx == len(journey.legs) - 1
                and journey.last_mile is not None
                and journey.last_mile.mode == "auto"
            )
            if leg.mode != "walk" and not (is_a4_first_auto or is_a4_last_auto):
                f_feat = (journey.city, leg.mode, leg.distance_m, leg.route_id)
                if f_feat not in fare_feat_to_id:
                    fare_feat_to_id[f_feat] = item_id
                    fare_items.append(
                        {
                            "item_id": item_id,
                            "journey_id": journey.journey_id,
                            "city": journey.city,
                            "mode": leg.mode,
                            "distance_m": leg.distance_m,
                            "route_id": leg.route_id,
                            "passengers": 1,
                        }
                    )
                fare_key_to_id[key] = fare_feat_to_id[f_feat]

            stop_ids = tuple(sid for sid in (leg.from_loc.stop_id, leg.to_loc.stop_id) if sid)
            poly = (
                [from_c.model_dump(), to_c.model_dump()]
                if (from_c is not None and to_c is not None)
                else []
            )
            s_feat = (
                journey.city,
                leg.mode,
                stop_ids,
                tuple((p["lat"], p["lon"]) for p in poly),
                leg.depart.isoformat(),
                is_night,
            )
            if s_feat not in safety_feat_to_id:
                safety_feat_to_id[s_feat] = item_id
                safety_items.append(
                    {
                        "item_id": item_id,
                        "journey_id": journey.journey_id,
                        "city": journey.city,
                        "mode": leg.mode,
                        "stop_ids": list(stop_ids),
                        "polyline_coords": poly,
                        "time": leg.depart.isoformat(),
                        "night_mode": is_night,
                    }
                )
            safety_key_to_id[key] = safety_feat_to_id[s_feat]

    # Independent per-model batch predictions (1 batch per model)
    crowd_by_id = _safe_batch_predict(client, "crowd", crowd_items, warnings)
    delay_by_id = _safe_batch_predict(client, "delay", delay_items, warnings)
    eta_by_id = _safe_batch_predict(client, "eta", eta_items, warnings)
    fare_by_id = _safe_batch_predict(client, "fare", fare_items, warnings)
    safety_by_id = _safe_batch_predict(client, "safety", safety_items, warnings)

    scored: list[ScoredJourney] = []
    any_crowd_estimate = False

    for j_idx, journey in enumerate(req.journeys):
        time_p50 = 0.0
        time_p90 = 0.0
        total_cost = 0.0
        cost_is_estimate = False
        walk_m = 0

        transit_crowd_scores: list[float] = []
        transit_seat_chances: list[float] = []
        leg_safety_scores: list[float] = []
        j_versions: dict[str, str] = {}

        for l_idx, leg in enumerate(journey.legs):
            key = (j_idx, l_idx)

            # Inter-leg waiting / transfer gap
            if l_idx > 0:
                gap_min = max(0.0, (leg.depart - journey.legs[l_idx - 1].arrive).total_seconds() / 60.0)
                time_p50 += gap_min
                time_p90 += gap_min

            if leg.mode == "walk":
                walk_m += leg.distance_m
                if l_idx == 0 and journey.first_mile and journey.first_mile.mode == "walk":
                    w_min = journey.first_mile.duration_min
                elif l_idx == len(journey.legs) - 1 and journey.last_mile and journey.last_mile.mode == "walk":
                    w_min = journey.last_mile.duration_min
                else:
                    w_min = max(1.0, round(leg.distance_m / WALK_SPEED_M_PER_MIN, 1))
                time_p50 += w_min
                time_p90 += round(w_min * 1.1, 1)

            elif leg.mode in ("bus", "metro", "train"):
                d_pred = delay_by_id[delay_key_to_id[key]]
                c_pred = crowd_by_id[crowd_key_to_id[key]]

                d_p50 = max(0.0, float(d_pred["duration_p50_min"]))
                d_p90 = max(d_p50, float(d_pred["duration_p90_min"]))
                if float(d_pred["duration_p90_min"]) < d_p50:
                    _add_warning(warnings, "delay_inconsistent_p90_adjusted")

                time_p50 += d_p50
                time_p90 += d_p90

                c_score = max(0.0, min(1.0, float(c_pred["crowd_score"])))
                transit_crowd_scores.append(c_score)
                transit_seat_chances.append(max(0.0, min(1.0, float(c_pred["seat_chance"]))))
                if c_pred.get("is_estimate", True) or "stub" in str(c_pred.get("model_version", "")):
                    any_crowd_estimate = True

                j_versions["delay"] = str(d_pred["model_version"])
                j_versions["crowd"] = str(c_pred["model_version"])

            else:  # auto or cab
                if key in eta_key_to_id:
                    e_pred = eta_by_id[eta_key_to_id[key]]
                    e_p50 = max(0.0, float(e_pred["duration_p50_min"]))
                    e_p90 = max(e_p50, float(e_pred["duration_p90_min"]))
                    if float(e_pred["duration_p90_min"]) < e_p50:
                        _add_warning(warnings, "eta_inconsistent_p90_adjusted")
                    j_versions["eta"] = str(e_pred["model_version"])
                else:
                    e_p50 = eta_sched_fallback.get(key, 5.0)
                    e_p90 = round(e_p50 * 1.25, 1)

                extra_wait = 0.0
                if l_idx == 0 and journey.first_mile and journey.first_mile.mode == "auto":
                    extra_wait = journey.first_mile.wait_p50_min
                elif l_idx == len(journey.legs) - 1 and journey.last_mile and journey.last_mile.mode == "auto":
                    extra_wait = journey.last_mile.wait_p50_min

                time_p50 += e_p50 + extra_wait
                time_p90 += e_p90 + round(extra_wait * 1.3, 1)

            # Fare aggregation (reuse Agent 4 last-mile fare without double-counting)
            if l_idx == 0 and journey.first_mile and journey.first_mile.mode == "auto":
                total_cost += float(journey.first_mile.cost_inr)
                cost_is_estimate = cost_is_estimate or bool(journey.first_mile.is_estimate)
            elif l_idx == len(journey.legs) - 1 and journey.last_mile and journey.last_mile.mode == "auto":
                total_cost += float(journey.last_mile.cost_inr)
                cost_is_estimate = cost_is_estimate or bool(journey.last_mile.is_estimate)
            elif key in fare_key_to_id:
                f_pred = fare_by_id[fare_key_to_id[key]]
                total_cost += max(0.0, float(f_pred["fare_inr"]))
                cost_is_estimate = cost_is_estimate or bool(f_pred["is_estimate"])
                j_versions["fare"] = str(f_pred["model_version"])

            s_pred = safety_by_id[safety_key_to_id[key]]
            leg_safety_scores.append(max(0.0, min(1.0, float(s_pred["safety_score"]))))
            j_versions["safety"] = str(s_pred["model_version"])

        time_p50 = round(time_p50, 1)
        time_p90 = round(max(time_p50, time_p90), 1)
        depart_anchor = journey.legs[0].depart if journey.legs else req.now
        p_on_time = _compute_p_on_time(
            depart_time=depart_anchor,
            time_min_p50=time_p50,
            time_min_p90=time_p90,
            arrive_by=req.constraints.arrive_by,
        )

        # Documented crowd aggregation: worst transit leg
        if transit_crowd_scores:
            crowd_score = round(max(transit_crowd_scores), 2)
            seat_chance = round(min(transit_seat_chances), 2)
        else:
            crowd_score = 0.15
            seat_chance = 1.0
        crowd_level = _crowd_level_from_score(crowd_score)

        # Documented safety aggregation: weakest-link leg
        safety_score = round(min(leg_safety_scores), 2) if leg_safety_scores else 0.75

        # Accessibility summary (preserving unknown vs accessible vs inaccessible)
        step_free: bool | None = True
        footpath_quality = "good"
        acc_statuses: list[str] = []
        for lm_info in (journey.first_mile, journey.last_mile):
            if lm_info and lm_info.accessibility:
                acc = lm_info.accessibility
                acc_statuses.append(acc.accessibility_status)
                if acc.step_free is False:
                    step_free = False
                elif acc.step_free is None and step_free is not False:
                    step_free = None
                footpath_quality = _worst_footpath(footpath_quality, acc.footpath_quality)

        if "inaccessible" in acc_statuses:
            overall_status = "inaccessible"
        elif "unknown" in acc_statuses:
            overall_status = "unknown"
        else:
            overall_status = "accessible"

        merged_versions = {**journey.model_versions, **j_versions}

        scored.append(
            ScoredJourney(
                journey_id=journey.journey_id,
                metrics=JourneyMetrics(
                    time_min_p50=time_p50,
                    time_min_p90=time_p90,
                    p_on_time=p_on_time,
                    total_cost_inr=round(total_cost, 2),
                    cost_is_estimate=cost_is_estimate,
                    crowd_level=crowd_level,
                    crowd_score=crowd_score,
                    seat_chance=seat_chance,
                    safety_score=safety_score,
                    walk_m=walk_m,
                    accessibility=AccessibilityInfo(
                        step_free=step_free,
                        footpath_quality=footpath_quality,  # type: ignore[arg-type]
                        accessibility_status=overall_status,  # type: ignore[arg-type]
                    ),
                ),
                model_versions=merged_versions,
            )
        )

    if any_crowd_estimate:
        _add_warning(warnings, "crowd_is_estimate")

    return scored, warnings


def run(
    payload: ScoringInput | dict,
    model_client: ModelClient | None = None,
) -> list[ScoredJourney]:
    """Agent 5 single entry point returning list[ScoredJourney]."""
    scored, _ = run_with_warnings(payload, model_client=model_client)
    return scored
