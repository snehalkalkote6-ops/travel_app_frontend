"""Rule-based deterministic stubs for all 7 ML models.

Golden rule from Document 2:
Every model call has a stub with the exact same input and output contract so the
entire backend and agent workflow can run and be tested offline without waiting
for trained ML endpoints. Do not delete these stubs—they are also the runtime
fallback when a live ML endpoint fails or times out.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.schemas import (
    CrowdLevel,
    CrowdModelInputItem,
    CrowdModelOutputItem,
    DelayModelInputItem,
    DelayModelOutputItem,
    EtaModelInputItem,
    EtaModelOutputItem,
    FareModelInputItem,
    FareModelOutputItem,
    LastMileModelInputItem,
    LastMileModelOutputItem,
    RankModelInputItem,
    RankModelOutputItem,
    SafetyModelInputItem,
    SafetyModelOutputItem,
)

StubFn = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]


def _is_peak_hour(dt: datetime, city: str) -> bool:
    hour = dt.hour + dt.minute / 60.0
    if city == "mumbai":
        return (8.0 <= hour <= 11.0) or (17.5 <= hour <= 21.0)
    if city == "nashik":
        return (8.5 <= hour <= 10.5) or (17.5 <= hour <= 19.5)
    # Pune default
    return (8.0 <= hour <= 10.5) or (17.5 <= hour <= 20.5)


def _is_night(dt: datetime) -> bool:
    return dt.hour >= 19 or dt.hour < 6


def _crowd_bucket(load_pct: float) -> CrowdLevel:
    if load_pct < 40.0:
        return "Low"
    if load_pct < 75.0:
        return "Medium"
    return "High"


# ---------------------------------------------------------------------------
# 1. Crowd Stub
# ---------------------------------------------------------------------------


def predict_crowd_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = CrowdModelInputItem.model_validate(raw)
        if item.mode in ("walk", "auto", "cab"):
            out = CrowdModelOutputItem(
                item_id=item.item_id,
                journey_id=item.journey_id,
                load_pct=15.0,
                crowd_level="Low",
                crowd_score=0.15,
                seat_chance=1.0,
                is_estimate=True,
                model_version="crowd-v0.1.0-stub",
            )
            results.append(out.model_dump(mode="json"))
            continue

        base = 42.0
        if _is_peak_hour(item.depart_time, item.city):
            base += 28.0
        if item.city == "mumbai" and item.mode == "train":
            base += 14.0
        elif item.mode == "metro":
            base -= 8.0

        # Deterministic route/trip variation so consecutive buses differ realistically
        route_hash = sum(ord(ch) for ch in (item.trip_id or item.route_id)) % 19
        # E.g. later departures in a tight headway can be slightly less packed, or vice versa
        if item.trip_id and item.trip_id.endswith("_02"):
            base -= 22.0
        elif item.trip_id and item.trip_id.endswith("_01"):
            base += 12.0
        else:
            base += (route_hash - 9) * 1.1

        if item.prev_bus_gap_min is not None and item.prev_bus_gap_min > 12:
            base += 8.0

        load_pct = round(max(10.0, min(98.0, base)), 1)
        crowd_score = round(load_pct / 100.0, 2)
        level = _crowd_bucket(load_pct)
        seat_chance = round(max(0.02, min(0.98, 1.05 - crowd_score)), 2)

        out = CrowdModelOutputItem(
            item_id=item.item_id,
            journey_id=item.journey_id,
            load_pct=load_pct,
            crowd_level=level,
            crowd_score=crowd_score,
            seat_chance=seat_chance,
            is_estimate=True,
            model_version="crowd-v0.1.0-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


# ---------------------------------------------------------------------------
# 2. Delay Stub (Transit Legs)
# ---------------------------------------------------------------------------


def predict_delay_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = DelayModelInputItem.model_validate(raw)
        peak = _is_peak_hour(item.depart_time, item.city)

        if item.mode == "metro":
            p50_delay = 1.0 if peak else 0.0
            p90_delay = 3.0 if peak else 2.0
        elif item.mode == "train":
            p50_delay = 3.0 if peak else 1.5
            p90_delay = 9.0 if peak else 5.0
        else:  # bus
            factor = 0.14 if peak else 0.05
            p50_delay = round(max(1.0, item.scheduled_duration_min * factor), 1)
            p90_delay = round(max(4.0, item.scheduled_duration_min * (factor + 0.16)), 1)

        out = DelayModelOutputItem(
            item_id=item.item_id,
            journey_id=item.journey_id,
            duration_p50_min=round(item.scheduled_duration_min + p50_delay, 1),
            duration_p90_min=round(item.scheduled_duration_min + p90_delay, 1),
            delay_p50_min=p50_delay,
            delay_p90_min=p90_delay,
            is_estimate=True,
            model_version="delay-v0.1.0-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


# ---------------------------------------------------------------------------
# 3. ETA Stub (Auto / Cab Legs)
# ---------------------------------------------------------------------------


def predict_eta_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = EtaModelInputItem.model_validate(raw)
        peak = _is_peak_hour(item.depart_time, item.city)
        speed_kmph = 20.0 if peak else 28.0
        if item.city == "mumbai" and peak:
            speed_kmph = 17.0
        if item.mode == "auto":
            speed_kmph *= 0.92

        dist_km = max(0.3, item.distance_m / 1000.0)
        p50 = round(max(3.0, (dist_km / speed_kmph) * 60.0), 1)
        p90 = round(p50 * (1.35 if peak else 1.2), 1)

        out = EtaModelOutputItem(
            item_id=item.item_id,
            journey_id=item.journey_id,
            duration_p50_min=p50,
            duration_p90_min=p90,
            is_estimate=True,
            model_version="eta-v0.1.0-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


# ---------------------------------------------------------------------------
# 4. Safety Stub
# ---------------------------------------------------------------------------


def predict_safety_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = SafetyModelInputItem.model_validate(raw)
        night = item.night_mode or _is_night(item.time)

        mode_base = {
            "metro": 0.90,
            "cab": 0.84,
            "train": 0.78,
            "bus": 0.76,
            "auto": 0.72,
            "walk": 0.68,
        }[item.mode]

        if night:
            penalty = 0.14 if item.mode in ("walk", "auto") else 0.06
            mode_base -= penalty

        score = round(max(0.2, min(0.99, mode_base)), 2)
        seg_count = max(1, len(item.polyline_coords) - 1)
        segment_scores = [score for _ in range(seg_count)]
        stop_scores = {sid: score for sid in item.stop_ids}

        out = SafetyModelOutputItem(
            item_id=item.item_id,
            journey_id=item.journey_id,
            safety_score=score,
            segment_scores=segment_scores,
            stop_scores=stop_scores,
            model_version="safety-v0.1.0-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


# ---------------------------------------------------------------------------
# 5. Last-Mile Stub
# ---------------------------------------------------------------------------


def predict_lastmile_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = LastMileModelInputItem.model_validate(raw)
        walk_min = round(max(1.0, item.distance_m / 75.0), 1)  # ~4.5 km/h
        auto_min = round(max(2.0, item.distance_m / 350.0), 1)  # ~21 km/h

        peak = _is_peak_hour(item.time, item.city)
        night = _is_night(item.time)

        wait_p50 = 6.0 if peak else 4.0
        avail_prob = 0.78 if peak else 0.88
        if night:
            wait_p50 += 3.0
            avail_prob -= 0.15

        step_free = item.city != "mumbai" or (item.stop_id or "").endswith("M")
        footpath = "good" if item.distance_m <= 600 else "moderate"

        out = LastMileModelOutputItem(
            walk_duration_min=walk_min,
            auto_duration_min=auto_min,
            auto_wait_p50_min=wait_p50,
            auto_availability_prob=round(max(0.2, min(0.98, avail_prob)), 2),
            step_free=step_free,
            footpath_quality=footpath,
            is_estimate=True,
            model_version="lastmile-v0.1.0-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


# ---------------------------------------------------------------------------
# 6. Fare Stub (Maharashtra / Pune-Mumbai-Nashik Rule-Based Estimates)
# ---------------------------------------------------------------------------


def predict_fare_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = FareModelInputItem.model_validate(raw)
        dist_km = item.distance_m / 1000.0
        fare = 0.0
        is_estimate = False

        if item.mode == "walk":
            fare = 0.0
        elif item.mode == "bus":
            # Simulated city bus slabs (PMPML / BEST / Citilinc style)
            if dist_km <= 4:
                fare = 10.0
            elif dist_km <= 10:
                fare = 20.0
            elif dist_km <= 18:
                fare = 30.0
            else:
                fare = 40.0
        elif item.mode == "metro":
            if dist_km <= 3:
                fare = 15.0
            elif dist_km <= 8:
                fare = 25.0
            elif dist_km <= 15:
                fare = 35.0
            else:
                fare = 45.0
        elif item.mode == "train":
            # Mumbai suburban rail style
            fare = 10.0 if dist_km <= 15 else 15.0
        elif item.mode == "auto":
            # Simulated RTO meter estimate: Rs 25 min for first 1.5 km + Rs 17/km
            extra_km = max(0.0, dist_km - 1.5)
            fare = round(25.0 + extra_km * 17.0, 0)
            is_estimate = True
        elif item.mode == "cab":
            # Simulated aggregator estimate: Rs 60 base + Rs 18/km
            fare = round(max(80.0, 60.0 + dist_km * 18.0), 0)
            is_estimate = True

        total_fare = round(fare * item.passengers, 2)
        out = FareModelOutputItem(
            item_id=item.item_id,
            journey_id=item.journey_id,
            fare_inr=total_fare,
            is_estimate=is_estimate,
            model_version="fare-v1-rto-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


# ---------------------------------------------------------------------------
# 7. Personalised Rank Stub
# ---------------------------------------------------------------------------


def predict_rank_stub(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for raw in items:
        item = RankModelInputItem.model_validate(raw)
        # Stub preserves deterministic base score (future ML ranker can reorder)
        out = RankModelOutputItem(
            journey_id=item.journey_id,
            personalized_score=round(max(0.0, min(1.0, item.base_score)), 4),
            model_version="rank-v0.1.0-stub",
        )
        results.append(out.model_dump(mode="json"))
    return results


STUBS: dict[str, StubFn] = {
    "crowd": predict_crowd_stub,
    "delay": predict_delay_stub,
    "eta": predict_eta_stub,
    "safety": predict_safety_stub,
    "lastmile": predict_lastmile_stub,
    "fare": predict_fare_stub,
    "rank": predict_rank_stub,
}
