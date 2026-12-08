"""Agent 4: Last-Mile Agent.

Enriches door-to-door candidate journeys with first-mile (origin -> boarding
stop) and last-mile (alighting stop -> destination) details, walking times,
source-backed accessibility status (accessible / inaccessible / unknown), and
auto alternatives when walking exceeds max_walk_m and auto is allowed.

Also exposes a WalkingRouteProvider interface (defaulting to deterministic
haversine simulation, with an optional mocked/configurable OSM adapter).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol

import httpx

from app.model_client import ModelClient
from app.sample_data import STOP_ACCESSIBILITY, STOPS, haversine_m
from app.schemas import (
    AccessibilityInfo,
    Coords,
    FirstLastMile,
    Journey,
    LastMileInput,
    Leg,
    LocationPoint,
)

logger = logging.getLogger("travel_agent.last_mile")

WALK_SPEED_M_PER_MIN = 75.0


# ---------------------------------------------------------------------------
# Optional Walking Route Provider Interface (Simulated Default + OSM Adapter)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WalkingSegment:
    distance_m: int
    duration_min: float
    is_simulated: bool = True
    warning: str | None = None


class WalkingRouteProvider(Protocol):
    def get_walking_segment(
        self,
        origin: Coords,
        destination: Coords,
        existing_distance_m: int | None = None,
    ) -> WalkingSegment: ...


class SimulatedWalkingProvider:
    """Default deterministic straight-line walking estimator (marked simulated)."""

    def get_walking_segment(
        self,
        origin: Coords,
        destination: Coords,
        existing_distance_m: int | None = None,
    ) -> WalkingSegment:
        dist_m = (
            existing_distance_m
            if existing_distance_m is not None and existing_distance_m > 0
            else haversine_m(origin.lat, origin.lon, destination.lat, destination.lon)
        )
        dur_min = max(1.0, round(dist_m / WALK_SPEED_M_PER_MIN, 1)) if dist_m > 0 else 0.0
        return WalkingSegment(
            distance_m=dist_m,
            duration_min=dur_min,
            is_simulated=True,
            warning=None,
        )


class OSMWalkingProvider:
    """Optional external OSM walking-route HTTP adapter with safe simulated fallback.

    Note: OpenStreetMap raw data does not compute routes by itself; this expects
    a dedicated external walking router when USE_STUB_OSM=false. No live OSM
    routing service is connected in this MVP.
    """

    def __init__(
        self,
        osm_url: str | None = None,
        use_stub: bool | None = None,
        timeout_ms: int = 400,
        http_client: httpx.Client | None = None,
        fallback: SimulatedWalkingProvider | None = None,
    ) -> None:
        self.osm_url = (osm_url if osm_url is not None else os.getenv("OSM_WALKING_URL", "")).strip().rstrip("/")
        if use_stub is not None:
            self.use_stub = use_stub
        else:
            raw = os.getenv("USE_STUB_OSM", "true").strip().lower()
            self.use_stub = raw in ("1", "true", "yes", "on") or not self.osm_url
        self.timeout_ms = timeout_ms
        self._http_client = http_client
        self._fallback = fallback or SimulatedWalkingProvider()

    def get_walking_segment(
        self,
        origin: Coords,
        destination: Coords,
        existing_distance_m: int | None = None,
    ) -> WalkingSegment:
        if self.use_stub or not self.osm_url:
            return self._fallback.get_walking_segment(origin, destination, existing_distance_m)

        try:
            timeout_sec = max(0.1, self.timeout_ms / 1000.0)
            payload = {
                "origin": origin.model_dump(),
                "destination": destination.model_dump(),
            }
            if self._http_client is not None:
                resp = self._http_client.post(f"{self.osm_url}/walk", json=payload, timeout=timeout_sec)
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(f"{self.osm_url}/walk", json=payload)
            resp.raise_for_status()
            data = resp.json()
            dist_m = int(data["distance_m"])
            dur_min = float(data["duration_min"])
            if dist_m < 0 or dur_min <= 0:
                raise ValueError("Invalid walking segment metrics from OSM provider")
            return WalkingSegment(
                distance_m=dist_m,
                duration_min=round(dur_min, 1),
                is_simulated=False,
                warning=None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("OSM walking provider failed (%s); falling back to simulated", exc)
            fb = self._fallback.get_walking_segment(origin, destination, existing_distance_m)
            return WalkingSegment(
                distance_m=fb.distance_m,
                duration_min=fb.duration_min,
                is_simulated=True,
                warning="osm_provider_unavailable_fallback_simulated",
            )


# ---------------------------------------------------------------------------
# Helpers: Coordinate Lookup, Accessibility & Auto Variant Builder
# ---------------------------------------------------------------------------


def _resolve_endpoint_coords(loc: LocationPoint, fallback: Coords | None = None) -> Coords | None:
    if loc.lat is not None and loc.lon is not None:
        return Coords(lat=loc.lat, lon=loc.lon)
    if loc.stop_id and loc.stop_id in STOPS:
        stop = STOPS[loc.stop_id]
        return Coords(lat=stop.lat, lon=stop.lon)
    return fallback


def _resolve_accessibility(stop_id: str | None) -> tuple[AccessibilityInfo, bool]:
    """Return AccessibilityInfo strictly from known source metadata; never guess unknown stops."""
    if stop_id and stop_id in STOP_ACCESSIBILITY:
        meta = STOP_ACCESSIBILITY[stop_id]
        status = "accessible" if meta.step_free else "inaccessible"
        return (
            AccessibilityInfo(
                step_free=meta.step_free,
                footpath_quality=meta.footpath_quality,
                accessibility_status=status,  # type: ignore[arg-type]
                wheelchair_accessible=meta.wheelchair_accessible,
                has_footpath=meta.has_footpath,
                has_stairs=meta.has_stairs,
                is_simulated=meta.is_simulated,
            ),
            True,
        )

    return (
        AccessibilityInfo(
            step_free=None,
            footpath_quality="unknown",
            accessibility_status="unknown",
            wheelchair_accessible=None,
            has_footpath=None,
            has_stairs=None,
            is_simulated=True,
        ),
        False,
    )


def _attach_missing_walk_legs(
    journey: Journey,
    req: LastMileInput,
    walk_provider: WalkingRouteProvider,
    warnings: list[str],
) -> Journey:
    """Attach first/last walk legs ONLY if transit journey lacks them and origin/dest are provided."""
    if not journey.legs:
        return journey

    has_transit = any(leg.mode in ("bus", "metro", "train") for leg in journey.legs)
    if not has_transit:
        return journey

    cloned = journey.model_copy(deep=True)

    # Prepend first-mile walk leg if journey starts directly on a transit leg and origin is given
    if cloned.legs[0].mode != "walk" and req.origin is not None:
        stop_coords = _resolve_endpoint_coords(cloned.legs[0].from_loc)
        if stop_coords is None:
            if "missing_last_mile_coordinates" not in warnings:
                warnings.append("missing_last_mile_coordinates")
        else:
            seg = walk_provider.get_walking_segment(req.origin, stop_coords)
            if seg.warning and seg.warning not in warnings:
                warnings.append(seg.warning)
            if seg.distance_m > 0:
                walk_arrive = cloned.legs[0].depart
                walk_depart = walk_arrive - timedelta(minutes=seg.duration_min)
                # Ensure walk does not start earlier than requested trip time
                if walk_depart < req.time:
                    walk_depart = req.time
                    walk_arrive = walk_depart + timedelta(minutes=seg.duration_min)
                if walk_arrive <= cloned.legs[0].depart:
                    cloned.legs.insert(
                        0,
                        Leg(
                            leg_id="l_fm",
                            mode="walk",
                            **{"from": LocationPoint(name="Origin", lat=req.origin.lat, lon=req.origin.lon)},
                            to=cloned.legs[0].from_loc.model_copy(deep=True),
                            depart=walk_depart,
                            arrive=walk_arrive,
                            distance_m=seg.distance_m,
                        ),
                    )

    # Append last-mile walk leg if journey ends on a transit leg and destination is given
    if cloned.legs[-1].mode != "walk" and req.destination is not None:
        stop_coords = _resolve_endpoint_coords(cloned.legs[-1].to_loc)
        if stop_coords is None:
            if "missing_last_mile_coordinates" not in warnings:
                warnings.append("missing_last_mile_coordinates")
        else:
            seg = walk_provider.get_walking_segment(stop_coords, req.destination)
            if seg.warning and seg.warning not in warnings:
                warnings.append(seg.warning)
            if seg.distance_m > 0:
                walk_depart = cloned.legs[-1].arrive
                walk_arrive = walk_depart + timedelta(minutes=seg.duration_min)
                cloned.legs.append(
                    Leg(
                        leg_id="l_lm",
                        mode="walk",
                        **{"from": cloned.legs[-1].to_loc.model_copy(deep=True)},
                        to=LocationPoint(name="Destination", lat=req.destination.lat, lon=req.destination.lon),
                        depart=walk_depart,
                        arrive=walk_arrive,
                        distance_m=seg.distance_m,
                    )
                )

    if cloned.legs:
        cloned.scheduled_total_min = round(
            (cloned.legs[-1].arrive - cloned.legs[0].depart).total_seconds() / 60.0, 1
        )
    return cloned


def _make_auto_variant(
    journey: Journey,
    target_leg_idx: int,
    lm_pred: dict[str, Any],
    auto_fare: dict[str, Any],
    acc_info: AccessibilityInfo,
) -> Journey | None:
    """Clone a journey replacing the target long walk leg with an auto leg."""
    cloned = journey.model_copy(deep=True)
    cloned.journey_id = f"{journey.journey_id}_auto"

    target_leg = cloned.legs[target_leg_idx]
    wait_min = float(lm_pred["auto_wait_p50_min"])
    auto_dur = float(lm_pred["auto_duration_min"])
    total_auto_min = round(wait_min + auto_dur, 1)

    new_arrive = target_leg.depart + timedelta(minutes=total_auto_min)
    # If replacing first-mile leg, never silently shift scheduled transit departure later
    if target_leg_idx == 0 and len(cloned.legs) > 1 and new_arrive > cloned.legs[1].depart:
        return None

    cloned.legs[target_leg_idx] = Leg(
        leg_id=target_leg.leg_id,
        mode="auto",
        **{"from": target_leg.from_loc},
        to=target_leg.to_loc,
        depart=target_leg.depart,
        arrive=new_arrive,
        distance_m=target_leg.distance_m,
    )

    if cloned.legs:
        cloned.scheduled_total_min = round(
            (cloned.legs[-1].arrive - cloned.legs[0].depart).total_seconds() / 60.0, 1
        )

    auto_summary = FirstLastMile(
        mode="auto",
        distance_m=target_leg.distance_m,
        duration_min=auto_dur,
        cost_inr=float(auto_fare["fare_inr"]),
        wait_p50_min=wait_min,
        availability_prob=float(lm_pred["auto_availability_prob"]),
        accessibility=acc_info,
        is_estimate=bool(auto_fare.get("is_estimate", True)),
    )

    if target_leg_idx == 0 and len(cloned.legs) > 1:
        cloned.first_mile = auto_summary
        cloned.variants = ["walk_first_mile", "auto_first_mile"]
    else:
        cloned.last_mile = auto_summary
        cloned.variants = ["walk_last_mile", "auto_last_mile"]

    if "fare" in auto_fare:
        cloned.model_versions["fare"] = str(auto_fare.get("model_version", ""))
    elif "model_version" in auto_fare:
        cloned.model_versions["fare"] = str(auto_fare["model_version"])

    return cloned


def _is_consistent_journey(journey: Journey) -> bool:
    if not journey.legs or journey.scheduled_total_min <= 0:
        return False
    for idx, leg in enumerate(journey.legs):
        if leg.distance_m < 0 or leg.arrive <= leg.depart:
            return False
        if idx > 0 and leg.depart < journey.legs[idx - 1].arrive:
            return False
    return True


def _dedupe_variants(journeys: list[Journey]) -> list[Journey]:
    seen: set[tuple[object, ...]] = set()
    unique: list[Journey] = []
    for j in journeys:
        sig = (
            j.city,
            tuple(
                (leg.mode, leg.route_id, leg.from_loc.stop_id, leg.to_loc.stop_id, leg.depart.isoformat())
                for leg in j.legs
            ),
        )
        if sig not in seen:
            seen.add(sig)
            unique.append(j)
    return unique


def run_with_warnings(
    payload: LastMileInput | dict,
    model_client: ModelClient | None = None,
    walking_provider: WalkingRouteProvider | None = None,
) -> tuple[list[Journey], list[str]]:
    """Enrich journeys with first/last-mile details and create auto alternatives when allowed."""
    req = payload if isinstance(payload, LastMileInput) else LastMileInput.model_validate(payload)
    client = model_client or ModelClient()
    walk_provider = walking_provider or OSMWalkingProvider()
    warnings: list[str] = []

    if not req.candidates:
        return [], warnings

    auto_allowed = req.modes_allowed is None or "auto" in req.modes_allowed
    walk_only = req.modes_allowed is not None and set(req.modes_allowed) == {"walk"}

    prepared = [_attach_missing_walk_legs(j, req, walk_provider, warnings) for j in req.candidates]

    # Collect valid first-mile and last-mile walk endpoints (never invent missing coordinates)
    lm_requests: list[dict[str, Any]] = []
    lm_index_map: list[tuple[int, str, int, AccessibilityInfo]] = []

    for j_idx, journey in enumerate(prepared):
        if len(journey.legs) < 2:
            continue

        if journey.legs[0].mode == "walk":
            leg0 = journey.legs[0]
            from_c = _resolve_endpoint_coords(leg0.from_loc, fallback=req.origin)
            to_c = _resolve_endpoint_coords(leg0.to_loc)
            if from_c is None or to_c is None:
                if "missing_last_mile_coordinates" not in warnings:
                    warnings.append("missing_last_mile_coordinates")
            else:
                seg = walk_provider.get_walking_segment(from_c, to_c, existing_distance_m=leg0.distance_m)
                if seg.warning and seg.warning not in warnings:
                    warnings.append(seg.warning)
                acc_info, acc_known = _resolve_accessibility(leg0.to_loc.stop_id)
                if not acc_known and "accessibility_info_unavailable" not in warnings:
                    warnings.append("accessibility_info_unavailable")
                lm_requests.append(
                    {
                        "city": journey.city,
                        "origin": from_c.model_dump(),
                        "destination": to_c.model_dump(),
                        "stop_id": leg0.to_loc.stop_id,
                        "distance_m": seg.distance_m,
                        "time": req.time.isoformat(),
                        "leg_type": "first_mile",
                    }
                )
                lm_index_map.append((j_idx, "first", 0, acc_info))

        if journey.legs[-1].mode == "walk":
            last_idx = len(journey.legs) - 1
            leg_last = journey.legs[last_idx]
            from_c = _resolve_endpoint_coords(leg_last.from_loc)
            to_c = _resolve_endpoint_coords(leg_last.to_loc, fallback=req.destination)
            if from_c is None or to_c is None:
                if "missing_last_mile_coordinates" not in warnings:
                    warnings.append("missing_last_mile_coordinates")
            else:
                seg = walk_provider.get_walking_segment(
                    from_c, to_c, existing_distance_m=leg_last.distance_m
                )
                if seg.warning and seg.warning not in warnings:
                    warnings.append(seg.warning)
                acc_info, acc_known = _resolve_accessibility(leg_last.from_loc.stop_id)
                if not acc_known and "accessibility_info_unavailable" not in warnings:
                    warnings.append("accessibility_info_unavailable")
                lm_requests.append(
                    {
                        "city": journey.city,
                        "origin": from_c.model_dump(),
                        "destination": to_c.model_dump(),
                        "stop_id": leg_last.from_loc.stop_id,
                        "distance_m": seg.distance_m,
                        "time": req.time.isoformat(),
                        "leg_type": "last_mile",
                    }
                )
                lm_index_map.append((j_idx, "last", last_idx, acc_info))

    lm_preds: list[dict[str, Any]] = []
    if lm_requests:
        try:
            lm_preds, lm_warns = client.predict_with_warnings("lastmile", lm_requests)
            for w in lm_warns:
                if w not in warnings:
                    warnings.append(w)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Last-mile model batch call failed (%s); using walking fallback", exc)
            if "lastmile_model_failed_fallback" not in warnings:
                warnings.append("lastmile_model_failed_fallback")
            lm_preds = [
                {
                    "walk_duration_min": max(1.0, round(item["distance_m"] / WALK_SPEED_M_PER_MIN, 1)),
                    "auto_duration_min": max(2.0, round(item["distance_m"] / 350.0, 1)),
                    "auto_wait_p50_min": 5.0,
                    "auto_availability_prob": 0.75,
                    "step_free": True,
                    "footpath_quality": "good",
                    "is_estimate": True,
                    "model_version": "lastmile-fallback-walk",
                }
                for item in lm_requests
            ]

    pred_by_journey: dict[int, dict[str, tuple[int, dict[str, Any], AccessibilityInfo]]] = {}
    for (j_idx, side, leg_idx, acc_info), pred in zip(lm_index_map, lm_preds, strict=True):
        pred_by_journey.setdefault(j_idx, {})[side] = (leg_idx, pred, acc_info)

    fare_requests: list[dict[str, Any]] = []
    auto_candidates: list[tuple[int, int, dict[str, Any], AccessibilityInfo]] = []

    enriched: list[Journey] = []
    for j_idx, orig_journey in enumerate(prepared):
        journey = orig_journey.model_copy(deep=True)
        side_map = pred_by_journey.get(j_idx, {})

        if "first" in side_map:
            leg_idx, pred, acc_info = side_map["first"]
            leg = journey.legs[leg_idx]
            journey.first_mile = FirstLastMile(
                mode="walk",
                distance_m=leg.distance_m,
                duration_min=float(pred["walk_duration_min"]),
                cost_inr=0.0,
                wait_p50_min=0.0,
                accessibility=acc_info,
                is_estimate=False,
            )
            if "model_version" in pred:
                journey.model_versions["lastmile"] = str(pred["model_version"])

        if "last" in side_map:
            leg_idx, pred, acc_info = side_map["last"]
            leg = journey.legs[leg_idx]
            journey.last_mile = FirstLastMile(
                mode="walk",
                distance_m=leg.distance_m,
                duration_min=float(pred["walk_duration_min"]),
                cost_inr=0.0,
                wait_p50_min=0.0,
                accessibility=acc_info,
                is_estimate=False,
            )
            if "model_version" in pred:
                journey.model_versions["lastmile"] = str(pred["model_version"])

        total_walk_m = sum(leg.distance_m for leg in journey.legs if leg.mode == "walk")
        journey.variants = ["walk_last_mile"] if "last" in side_map else ["direct"]
        enriched.append(journey)

        # Generate auto alternative only if walking exceeds max_walk_m AND auto is allowed
        if auto_allowed and not walk_only and len(journey.legs) >= 2 and total_walk_m > req.max_walk_m and side_map:
            longest_side = max(side_map, key=lambda s: journey.legs[side_map[s][0]].distance_m)
            target_leg_idx, target_pred, target_acc = side_map[longest_side]
            target_leg = journey.legs[target_leg_idx]
            if target_leg.distance_m >= 250:
                fare_requests.append(
                    {
                        "city": journey.city,
                        "mode": "auto",
                        "distance_m": target_leg.distance_m,
                        "passengers": 1,
                    }
                )
                auto_candidates.append((len(enriched) - 1, target_leg_idx, target_pred, target_acc))

    if fare_requests:
        try:
            fare_preds, fare_warns = client.predict_with_warnings("fare", fare_requests)
            for w in fare_warns:
                if w not in warnings:
                    warnings.append(w)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Fare model failed for auto last-mile (%s); skipping auto variants", exc)
            if "fare_model_failed_no_auto_variants" not in warnings:
                warnings.append("fare_model_failed_no_auto_variants")
            fare_preds = []

        for (enriched_idx, leg_idx, lm_pred, acc_info), fare_pred in zip(
            auto_candidates, fare_preds, strict=False
        ):
            base_j = enriched[enriched_idx]
            auto_j = _make_auto_variant(base_j, leg_idx, lm_pred, fare_pred, acc_info)
            if auto_j is not None and _is_consistent_journey(auto_j):
                base_j.variants = ["walk_last_mile", "auto_last_mile"]
                enriched.append(auto_j)

    consistent = [j for j in enriched if _is_consistent_journey(j)]
    return _dedupe_variants(consistent), warnings


def run(
    payload: LastMileInput | dict,
    model_client: ModelClient | None = None,
    walking_provider: WalkingRouteProvider | None = None,
) -> list[Journey]:
    """Agent 4 single entry point returning enriched Journey variants."""
    journeys, _ = run_with_warnings(
        payload,
        model_client=model_client,
        walking_provider=walking_provider,
    )
    return journeys
