"""Agent 6: Next-Bus and What-If Analysis Agent.

(a) Compares up to 3-4 upcoming chronological transit departures (>= now),
    reusing Agent 5 crowd/delay predictions when available, and applies the
    deterministic take_now vs wait rule considering wait time, travel duration,
    expected arrival, crowd level, and deadline.
(b) Simulates What-If departure scenarios: Leave now (0), Leave +20 min,
    Peak hour, and After-peak, and computes latest_safe_departure.
(c) Exposes an optional LiveDepartureProvider interface defaulting to
    simulated schedule data with reason_code='estimate_from_schedule' whenever
    live positions are missing.
"""

from __future__ import annotations

import logging
import math
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from app.model_client import ModelClient
from app.sample_data import ensure_ist
from app.schemas import (
    BusOptionAdvice,
    CityName,
    CrowdLevel,
    Journey,
    Leg,
    NextBusAdvice,
    NextBusWhatIfInput,
    NextBusWhatIfOutput,
    ScoredJourney,
    WhatIfOption,
)
from app.stubs import STUBS

logger = logging.getLogger("travel_agent.next_bus")

# Minimum user crowd weight to wait for a less crowded bus (documented threshold)
CROWD_WEIGHT_THRESHOLD = 0.12

CROWD_RANK: dict[CrowdLevel, int] = {"Low": 0, "Medium": 1, "High": 2}

# Simulated peak & after-peak hour starts per city (hour, minute)
CITY_WINDOWS: dict[CityName, tuple[tuple[int, int], tuple[int, int]]] = {
    "pune": ((8, 30), (11, 0)),
    "mumbai": ((9, 0), (11, 30)),
    "nashik": ((9, 0), (11, 0)),
}

TRANSIT_SERVICE_START_HOUR = 5
TRANSIT_SERVICE_END_HOUR = 23


def _in_service_hours(dt: datetime) -> bool:
    return TRANSIT_SERVICE_START_HOUR <= dt.hour < TRANSIT_SERVICE_END_HOUR


def _add_warning(warnings: list[str], msg: str) -> None:
    if msg not in warnings:
        warnings.append(msg)


# ---------------------------------------------------------------------------
# Optional Live Departure Provider Interface (Task 6)
# ---------------------------------------------------------------------------


class LiveDepartureRecord(BaseModel):
    trip_id: str
    arrives_in_min: float | None = Field(default=None, ge=0)
    crowd_level: CrowdLevel | None = None
    seat_chance: float | None = Field(default=None, ge=0.0, le=1.0)
    has_vehicle_position: bool = False


class LiveDepartureBatch(BaseModel):
    departures: list[LiveDepartureRecord] = Field(default_factory=list)


@dataclass(frozen=True)
class LiveProviderResult:
    records: dict[str, LiveDepartureRecord]
    has_live_positions: bool
    warnings: tuple[str, ...] = ()


class LiveDepartureProvider(Protocol):
    def fetch_departures(
        self,
        route_id: str,
        stop_id: str | None,
        after_time: datetime,
    ) -> LiveProviderResult: ...


class SimulatedScheduleDepartureProvider:
    """Default schedule-based provider (never fabricates live vehicle positions)."""

    def fetch_departures(
        self,
        route_id: str,
        stop_id: str | None,
        after_time: datetime,
    ) -> LiveProviderResult:
        _ = (route_id, stop_id, after_time)
        return LiveProviderResult(records={}, has_live_positions=False, warnings=())


class HTTPLiveDepartureProvider:
    """Optional live transit departure adapter with strict validation and safe fallback."""

    def __init__(
        self,
        live_url: str | None = None,
        use_stub: bool | None = None,
        timeout_ms: int = 300,
        http_client: httpx.Client | None = None,
        fallback: SimulatedScheduleDepartureProvider | None = None,
    ) -> None:
        self.live_url = (
            live_url if live_url is not None else os.getenv("LIVE_TRANSIT_URL", "")
        ).strip().rstrip("/")
        if use_stub is not None:
            self.use_stub = use_stub
        else:
            raw = os.getenv("USE_STUB_LIVE_TRANSIT", "true").strip().lower()
            self.use_stub = raw in ("1", "true", "yes", "on") or not self.live_url
        self.timeout_ms = timeout_ms
        self._http_client = http_client
        self._fallback = fallback or SimulatedScheduleDepartureProvider()

    def fetch_departures(
        self,
        route_id: str,
        stop_id: str | None,
        after_time: datetime,
    ) -> LiveProviderResult:
        if self.use_stub or not self.live_url:
            return self._fallback.fetch_departures(route_id, stop_id, after_time)

        try:
            timeout_sec = max(0.05, self.timeout_ms / 1000.0)
            payload = {
                "route_id": route_id,
                "stop_id": stop_id,
                "after_time": after_time.isoformat(),
            }
            if self._http_client is not None:
                resp = self._http_client.post(
                    f"{self.live_url}/departures", json=payload, timeout=timeout_sec
                )
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(f"{self.live_url}/departures", json=payload)
            resp.raise_for_status()
            parsed = LiveDepartureBatch.model_validate(resp.json())
            if not parsed.departures:
                return LiveProviderResult(
                    records={},
                    has_live_positions=False,
                    warnings=("live_transit_empty_fallback_schedule",),
                )

            valid_records: dict[str, LiveDepartureRecord] = {}
            any_live_pos = False
            for rec in parsed.departures:
                if rec.arrives_in_min is not None and rec.has_vehicle_position:
                    any_live_pos = True
                valid_records[rec.trip_id] = rec

            warns = () if any_live_pos else ("live_positions_missing_using_schedule",)
            return LiveProviderResult(
                records=valid_records,
                has_live_positions=any_live_pos,
                warnings=warns,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Live departure provider failed (%s); using schedule", exc)
            return LiveProviderResult(
                records={},
                has_live_positions=False,
                warnings=("live_transit_unavailable_fallback_schedule",),
            )


# ---------------------------------------------------------------------------
# Deterministic Take-Now vs Wait Decision Rule (Task 3)
# ---------------------------------------------------------------------------


def evaluate_next_bus_rule(
    buses: list[BusOptionAdvice],
    extra_wait_min: float,
    max_extra_wait_min: int,
    p_on_time_if_wait: float,
    min_p_on_time: float,
    crowd_weight: float,
    has_live_positions: bool = False,
    arrive_by: datetime | None = None,
    route_id: str | None = None,
    stop_id: str | None = None,
) -> NextBusAdvice:
    """Deterministic take_now vs wait rule incorporating wait, travel, arrival, deadline & crowd.

    Tie-breaking rule: when options have equal arrival/crowd utility, prefer 'take_now'
    to minimize unnecessary waiting risk.
    """
    if len(buses) < 2:
        reason = "next_bus_insufficient_departures" if has_live_positions else "estimate_from_schedule"
        expl = (
            "Only one upcoming departure found in the schedule; take the available service."
            if buses
            else "Insufficient departures to compare."
        )
        return NextBusAdvice(
            decision="take_now",
            extra_wait_min=0.0,
            reason_code=reason,
            buses=buses,
            p_on_time_if_wait=round(p_on_time_if_wait, 2),
            route_id=route_id,
            stop_id=stop_id,
            explanation=expl,
            is_live=has_live_positions,
            is_simulated=not has_live_positions,
        )

    bus1, bus2 = buses[0], buses[1]

    # Check deadline feasibility when expected arrival timestamps are available
    bus1_misses_deadline = (
        arrive_by is not None
        and bus1.expected_arrival is not None
        and bus1.expected_arrival > ensure_ist(arrive_by)
    )
    bus2_misses_deadline = (
        arrive_by is not None
        and bus2.expected_arrival is not None
        and bus2.expected_arrival > ensure_ist(arrive_by)
    )

    if bus2_misses_deadline and not bus1_misses_deadline:
        return NextBusAdvice(
            decision="take_now",
            extra_wait_min=0.0,
            reason_code="take_first_bus_deadline" if has_live_positions else "estimate_from_schedule",
            buses=buses,
            p_on_time_if_wait=round(p_on_time_if_wait, 2),
            route_id=route_id,
            stop_id=stop_id,
            explanation="Take the first service because waiting for the next one risks missing your deadline.",
            is_live=has_live_positions,
            is_simulated=not has_live_positions,
        )

    # Check if a later service actually arrives earlier (e.g., faster express) within wait limit
    bus2_arrives_earlier = (
        bus1.expected_arrival is not None
        and bus2.expected_arrival is not None
        and bus2.expected_arrival < bus1.expected_arrival
        and extra_wait_min <= max_extra_wait_min
        and not bus2_misses_deadline
    )

    bus2_less_crowded = CROWD_RANK[bus2.crowd_level] < CROWD_RANK[bus1.crowd_level]
    wait_for_crowd = (
        bus1.crowd_level == "High"
        and bus2_less_crowded
        and extra_wait_min <= max_extra_wait_min
        and p_on_time_if_wait >= min_p_on_time
        and crowd_weight >= CROWD_WEIGHT_THRESHOLD
        and not bus2_misses_deadline
    )

    if bus2_arrives_earlier:
        reason = "next_bus_arrives_earlier" if has_live_positions else "estimate_from_schedule"
        return NextBusAdvice(
            decision="wait",
            extra_wait_min=round(extra_wait_min, 1),
            reason_code=reason,
            buses=buses,
            p_on_time_if_wait=round(p_on_time_if_wait, 2),
            route_id=route_id,
            stop_id=stop_id,
            explanation=f"Wait {round(extra_wait_min, 1)} min for the faster follow-up service that arrives earlier.",
            is_live=has_live_positions,
            is_simulated=not has_live_positions,
        )

    if wait_for_crowd:
        reason = "next_bus_less_crowded" if has_live_positions else "estimate_from_schedule"
        return NextBusAdvice(
            decision="wait",
            extra_wait_min=round(extra_wait_min, 1),
            reason_code=reason,
            buses=buses,
            p_on_time_if_wait=round(p_on_time_if_wait, 2),
            route_id=route_id,
            stop_id=stop_id,
            explanation=f"Wait {round(extra_wait_min, 1)} min for a less crowded departure while staying on time.",
            is_live=has_live_positions,
            is_simulated=not has_live_positions,
        )

    # Deterministic tie-breaker & default: take the first service
    reason = "take_first_bus" if has_live_positions else "estimate_from_schedule"
    return NextBusAdvice(
        decision="take_now",
        extra_wait_min=0.0,
        reason_code=reason,
        buses=buses,
        p_on_time_if_wait=round(p_on_time_if_wait, 2),
        route_id=route_id,
        stop_id=stop_id,
        explanation="Take the first available service (no crowd/arrival advantage from waiting).",
        is_live=has_live_positions,
        is_simulated=not has_live_positions,
    )


def _find_transit_group(
    journeys: list[Journey],
    now: datetime,
) -> tuple[str, list[tuple[Journey, Leg]]] | None:
    """Pick the primary transit route and return up to 4 unique chronological departures >= now."""
    now_ist = ensure_ist(now)
    groups: dict[str, list[tuple[Journey, Leg]]] = defaultdict(list)
    seen_trip_keys: set[tuple[str, str | None, str]] = set()

    for j in journeys:
        if j.journey_id.endswith("_auto"):
            continue
        transit_legs = [leg for leg in j.legs if leg.mode in ("bus", "metro", "train")]
        if len(transit_legs) == 1 and transit_legs[0].route_id:
            leg = transit_legs[0]
            dep_ist = ensure_ist(leg.depart)
            # Exclude departures earlier than requested time
            if dep_ist < now_ist:
                continue
            dedupe_key = (leg.route_id, leg.from_loc.stop_id, dep_ist.isoformat())
            if dedupe_key in seen_trip_keys:
                continue
            seen_trip_keys.add(dedupe_key)
            groups[leg.route_id].append((j, leg))

    if not groups:
        return None

    best_route = max(
        groups,
        key=lambda rid: (
            1 if groups[rid][0][1].mode == "bus" else 0,
            len(groups[rid]),
        ),
    )
    items = sorted(groups[best_route], key=lambda pair: ensure_ist(pair[1].depart))
    return best_route, items[:4]


def _resolve_offset_time(now: datetime, offset: Any, city: CityName) -> tuple[str, datetime]:
    now_ist = ensure_ist(now)
    if isinstance(offset, int | float):
        mins = int(offset)
        label = "Leave now" if mins == 0 else f"Leave +{mins} min"
        return label, now_ist + timedelta(minutes=mins)

    peak_hm, after_hm = CITY_WINDOWS.get(city, ((8, 30), (11, 0)))
    if offset == "peak":
        cand = now_ist.replace(hour=peak_hm[0], minute=peak_hm[1], second=0, microsecond=0)
        if cand < now_ist:
            cand = now_ist.replace(hour=18, minute=30, second=0, microsecond=0)
        if cand < now_ist:
            cand = cand + timedelta(days=1)
        return "Peak hour", cand

    cand = now_ist.replace(hour=after_hm[0], minute=after_hm[1], second=0, microsecond=0)
    if cand < now_ist:
        cand = now_ist.replace(hour=21, minute=0, second=0, microsecond=0)
    if cand < now_ist:
        cand = cand + timedelta(days=1)
    return "After-peak", cand


def _safe_model_call(
    client: ModelClient,
    model: str,
    items: list[dict[str, Any]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    if not items:
        return []
    try:
        preds, model_warns = client.predict_with_warnings(model, items)
        for w in model_warns:
            _add_warning(warnings, w)
        return preds
    except Exception as exc:  # noqa: BLE001
        logger.warning("Agent 6 '%s' model call failed (%s); falling back to stub", model, exc)
        _add_warning(warnings, f"{model}_endpoint_fallback_stub")
        return STUBS[model](items)


def run_with_warnings(
    payload: NextBusWhatIfInput | dict,
    model_client: ModelClient | None = None,
    has_live_positions: bool = False,
    live_provider: LiveDepartureProvider | None = None,
) -> tuple[NextBusWhatIfOutput, list[str]]:
    """Run Agent 6 (Next-Bus advice, What-If simulations, latest safe departure)."""
    req = payload if isinstance(payload, NextBusWhatIfInput) else NextBusWhatIfInput.model_validate(payload)
    client = model_client or ModelClient()
    provider = live_provider or HTTPLiveDepartureProvider()
    now_ist = ensure_ist(req.now)
    arrive_by_ist = ensure_ist(req.constraints.arrive_by) if req.constraints.arrive_by else None
    warnings: list[str] = []

    scored_by_id = {sj.journey_id: sj for sj in req.top_journeys}
    merged_versions: dict[str, str] = {}
    for sj in req.top_journeys:
        merged_versions.update(sj.model_versions)

    # 1. Next-Bus Advice (reuse Agent 5 scored predictions wherever present)
    next_bus_advice: NextBusAdvice | None = None
    group = _find_transit_group(req.journeys, now=now_ist)
    unavailable_reasons: list[str] = []

    if group:
        route_id, dep_pairs = group
        stop_id = dep_pairs[0][1].from_loc.stop_id

        # Check optional live departure provider
        live_res = provider.fetch_departures(route_id=route_id, stop_id=stop_id, after_time=now_ist)
        for lw in live_res.warnings:
            _add_warning(warnings, lw)
        effective_live = has_live_positions or live_res.has_live_positions

        # Only call crowd model for departures missing from Agent 5 scored_by_id
        missing_crowd_items: list[dict[str, Any]] = []
        missing_indices: list[int] = []
        for idx, (j, leg) in enumerate(dep_pairs):
            if j.journey_id not in scored_by_id:
                missing_crowd_items.append(
                    {
                        "item_id": f"{j.journey_id}:{leg.leg_id}",
                        "journey_id": j.journey_id,
                        "route_id": leg.route_id or "",
                        "trip_id": leg.trip_id,
                        "stop_id": leg.from_loc.stop_id,
                        "city": j.city,
                        "mode": leg.mode,
                        "depart_time": leg.depart.isoformat(),
                        "stop_sequence": leg.stop_sequence or 1,
                        "stops_total": leg.stops_total or 10,
                        "prev_bus_gap_min": leg.prev_bus_gap_min,
                    }
                )
                missing_indices.append(idx)

        fallback_crowd_by_idx: dict[int, dict[str, Any]] = {}
        if missing_crowd_items:
            c_preds = _safe_model_call(client, "crowd", missing_crowd_items, warnings)
            for idx, pred in zip(missing_indices, c_preds, strict=True):
                fallback_crowd_by_idx[idx] = pred
                if "model_version" in pred:
                    merged_versions["crowd"] = str(pred["model_version"])

        buses: list[BusOptionAdvice] = []
        for idx, (j, leg) in enumerate(dep_pairs):
            dep_ist = ensure_ist(leg.depart)
            trip_key = leg.trip_id or leg.route_id or j.journey_id
            live_rec = live_res.records.get(trip_key)

            if live_rec and live_rec.arrives_in_min is not None:
                arrives_in = round(float(live_rec.arrives_in_min), 1)
                eff_depart = now_ist + timedelta(minutes=arrives_in)
            else:
                arrives_in = round(max(0.0, (dep_ist - now_ist).total_seconds() / 60.0), 1)
                eff_depart = dep_ist

            sj = scored_by_id.get(j.journey_id)
            if live_rec and live_rec.crowd_level is not None:
                c_level = live_rec.crowd_level
                s_chance = float(live_rec.seat_chance if live_rec.seat_chance is not None else 0.5)
            elif sj is not None:
                c_level = sj.metrics.crowd_level
                s_chance = sj.metrics.seat_chance
            else:
                c_pred = fallback_crowd_by_idx[idx]
                c_level = c_pred["crowd_level"]
                s_chance = float(c_pred["seat_chance"])

            # Expected travel duration & arrival time (reusing Agent 5 time_min_p50 when available)
            if sj is not None:
                travel_min = sj.metrics.time_min_p50
            else:
                travel_min = round(max(1.0, (ensure_ist(leg.arrive) - dep_ist).total_seconds() / 60.0), 1)
            expected_arr = eff_depart + timedelta(minutes=travel_min)

            buses.append(
                BusOptionAdvice(
                    trip_id=trip_key,
                    arrives_in_min=arrives_in,
                    crowd_level=c_level,
                    seat_chance=round(s_chance, 2),
                    journey_id=j.journey_id,
                    route_id=leg.route_id,
                    stop_id=leg.from_loc.stop_id,
                    scheduled_depart=dep_ist,
                    expected_arrival=expected_arr,
                    expected_travel_min=travel_min,
                    is_live=bool(live_rec and live_rec.has_vehicle_position),
                    is_simulated=not bool(live_rec and live_rec.has_vehicle_position),
                )
            )

        extra_wait = (
            max(0.0, buses[1].arrives_in_min - buses[0].arrives_in_min)
            if len(buses) >= 2
            else 0.0
        )
        p_on_time_wait = 0.85
        if len(dep_pairs) >= 2 and dep_pairs[1][0].journey_id in scored_by_id:
            p_on_time_wait = scored_by_id[dep_pairs[1][0].journey_id].metrics.p_on_time
        elif dep_pairs[0][0].journey_id in scored_by_id:
            p_on_time_wait = scored_by_id[dep_pairs[0][0].journey_id].metrics.p_on_time

        min_p = req.constraints.min_p_on_time if req.constraints.min_p_on_time is not None else 0.7
        next_bus_advice = evaluate_next_bus_rule(
            buses=buses,
            extra_wait_min=extra_wait,
            max_extra_wait_min=req.max_extra_wait_min,
            p_on_time_if_wait=p_on_time_wait,
            min_p_on_time=min_p,
            crowd_weight=req.weights.crowd,
            has_live_positions=effective_live,
            arrive_by=arrive_by_ist,
            route_id=route_id,
            stop_id=stop_id,
        )
    else:
        unavailable_reasons.append("no_upcoming_transit_departures")
        _add_warning(warnings, "no_upcoming_transit_departures")

    # 2. What-If Departure Scenarios
    what_if_list: list[WhatIfOption] = []
    latest_safe_departure: datetime | None = None

    ref_journey: Journey | None = None
    ref_scored: ScoredJourney | None = None
    for j in req.journeys:
        if any(leg.mode in ("bus", "metro", "train") for leg in j.legs) and j.journey_id in scored_by_id:
            ref_journey = j
            ref_scored = scored_by_id[j.journey_id]
            break
    if ref_journey is None and req.journeys and req.journeys[0].journey_id in scored_by_id:
        ref_journey = req.journeys[0]
        ref_scored = scored_by_id[ref_journey.journey_id]

    if ref_journey is not None and ref_scored is not None and ref_journey.legs:
        primary_leg = next(
            (leg for leg in ref_journey.legs if leg.mode in ("bus", "metro", "train")),
            ref_journey.legs[0],
        )
        sched_leg_min = max(
            1.0,
            (ensure_ist(primary_leg.arrive) - ensure_ist(primary_leg.depart)).total_seconds() / 60.0,
        )
        base_wait_min = max(0.0, (ensure_ist(primary_leg.depart) - ensure_ist(ref_journey.legs[0].depart)).total_seconds() / 60.0)
        non_primary_min = max(0.0, ref_scored.metrics.time_min_p50 - sched_leg_min)

        scenario_times = [_resolve_offset_time(now_ist, off, ref_journey.city) for off in req.offsets]

        # Reuse Agent 5 prediction for "Leave now" (offset == 0) instead of calling models again
        shifted_indices: list[int] = []
        crowd_batch: list[dict[str, Any]] = []
        delay_batch: list[dict[str, Any]] = []

        for idx, (_label, dt) in enumerate(scenario_times):
            is_leave_now = abs((dt - now_ist).total_seconds()) < 1.0
            if is_leave_now:
                continue
            shifted_indices.append(idx)
            crowd_batch.append(
                {
                    "item_id": f"{ref_journey.journey_id}:wi_{idx}",
                    "journey_id": ref_journey.journey_id,
                    "route_id": primary_leg.route_id or f"{ref_journey.city.upper()}:DIRECT",
                    "trip_id": f"{primary_leg.route_id or 'SIM'}_{dt.strftime('%H%M')}",
                    "stop_id": primary_leg.from_loc.stop_id,
                    "city": ref_journey.city,
                    "mode": primary_leg.mode,
                    "depart_time": dt.isoformat(),
                    "stop_sequence": primary_leg.stop_sequence or 1,
                    "stops_total": primary_leg.stops_total or 10,
                    "prev_bus_gap_min": primary_leg.prev_bus_gap_min,
                }
            )
            delay_batch.append(
                {
                    "item_id": f"{ref_journey.journey_id}:wi_{idx}",
                    "journey_id": ref_journey.journey_id,
                    "route_id": primary_leg.route_id or f"{ref_journey.city.upper()}:DIRECT",
                    "trip_id": f"{primary_leg.route_id or 'SIM'}_{dt.strftime('%H%M')}",
                    "city": ref_journey.city,
                    "mode": primary_leg.mode,
                    "scheduled_duration_min": sched_leg_min,
                    "depart_time": dt.isoformat(),
                    "stop_sequence": primary_leg.stop_sequence or 1,
                    "stops_total": primary_leg.stops_total or 10,
                }
            )

        sim_crowd_list = _safe_model_call(client, "crowd", crowd_batch, warnings)
        if primary_leg.mode in ("bus", "metro", "train"):
            sim_delay_list = _safe_model_call(client, "delay", delay_batch, warnings)
        else:
            sim_delay_list = [
                {
                    "duration_p50_min": sched_leg_min,
                    "duration_p90_min": sched_leg_min * 1.2,
                    "delay_p50_min": 0.0,
                }
                for _ in shifted_indices
            ]

        crowd_by_idx = dict(zip(shifted_indices, sim_crowd_list, strict=True))
        delay_by_idx = dict(zip(shifted_indices, sim_delay_list, strict=True))
        if sim_crowd_list and "model_version" in sim_crowd_list[0]:
            merged_versions.setdefault("crowd", str(sim_crowd_list[0]["model_version"]))
        if sim_delay_list and "model_version" in sim_delay_list[0]:
            merged_versions.setdefault("delay", str(sim_delay_list[0]["model_version"]))

        for idx, (label, dt) in enumerate(scenario_times):
            is_transit = primary_leg.mode in ("bus", "metro", "train")
            slot_available = (not is_transit) or _in_service_hours(dt)
            if not slot_available:
                _add_warning(warnings, "what_if_insufficient_schedule_for_slot")

            if idx in crowd_by_idx and idx in delay_by_idx:
                c_out = crowd_by_idx[idx]
                d_out = delay_by_idx[idx]
                total_p50 = round(non_primary_min + float(d_out["duration_p50_min"]), 1)
                total_p90 = round(max(total_p50, non_primary_min + float(d_out["duration_p90_min"])), 1)
                exp_delay = round(float(d_out.get("delay_p50_min", max(0.0, float(d_out["duration_p50_min"]) - sched_leg_min))), 1)
                c_level = c_out["crowd_level"]
            else:
                # Reused directly from Agent 5 ScoredJourney ("Leave now")
                total_p50 = ref_scored.metrics.time_min_p50
                total_p90 = ref_scored.metrics.time_min_p90
                exp_delay = round(max(0.0, total_p50 - non_primary_min - sched_leg_min), 1)
                c_level = ref_scored.metrics.crowd_level

            expected_arr = dt + timedelta(minutes=total_p50)
            if arrive_by_ist is not None:
                slack = (arrive_by_ist - expected_arr).total_seconds() / 60.0
                sigma = max(3.0, (total_p90 - total_p50) / 1.28)
                p_ot = round(max(0.05, min(0.99, 1.0 / (1.0 + math.exp(-1.7 * (slack / sigma))))), 2)
                meets_deadline = expected_arr <= arrive_by_ist
            else:
                p_ot = ref_scored.metrics.p_on_time
                meets_deadline = None

            what_if_list.append(
                WhatIfOption(
                    label=label,
                    depart=dt,
                    time_min=total_p50,
                    cost_inr=ref_scored.metrics.total_cost_inr,
                    crowd_level=c_level,
                    p_on_time=p_ot,
                    journey_id=ref_journey.journey_id,
                    route_id=primary_leg.route_id,
                    wait_min=round(base_wait_min, 1),
                    expected_arrival=expected_arr,
                    expected_delay_min=exp_delay,
                    meets_deadline=meets_deadline,
                    available=slot_available,
                    is_simulated=True,
                )
            )

        if arrive_by_ist is not None:
            latest_safe_departure = arrive_by_ist - timedelta(minutes=round(ref_scored.metrics.time_min_p90))
        else:
            latest_safe_departure = now_ist + timedelta(minutes=20)
    else:
        unavailable_reasons.append("insufficient_journeys_for_what_if")
        _add_warning(warnings, "insufficient_journeys_for_what_if")

    overall_status = "ok" if (next_bus_advice is not None or what_if_list) else "unavailable"
    reason_str = ", ".join(unavailable_reasons) if unavailable_reasons else None

    return (
        NextBusWhatIfOutput(
            next_bus_advice=next_bus_advice,
            what_if=what_if_list,
            latest_safe_departure=latest_safe_departure,
            status=overall_status,  # type: ignore[arg-type]
            unavailable_reason=reason_str,
            model_versions=merged_versions,
            is_simulated=True,
        ),
        warnings,
    )


def run(
    payload: NextBusWhatIfInput | dict,
    model_client: ModelClient | None = None,
    has_live_positions: bool = False,
    live_provider: LiveDepartureProvider | None = None,
) -> NextBusWhatIfOutput:
    """Agent 6 single entry point returning NextBusWhatIfOutput."""
    out, _ = run_with_warnings(
        payload,
        model_client=model_client,
        has_live_positions=has_live_positions,
        live_provider=live_provider,
    )
    return out
