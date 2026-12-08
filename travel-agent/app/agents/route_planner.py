"""Agent 3: Route Planner Agent (Simulated GTFS/RAPTOR MVP + Optional Provider Interface).

Generates, validates, and deduplicates candidate multimodal journeys across
Pune, Mumbai, and Nashik using deterministic sample schedules as the default
provider, while exposing a clean RoutingProvider interface for a future
OpenTripPlanner / RAPTOR service.

IMPORTANT: Sample routes, stops, fares, and schedules are deterministic
simulated data (is_simulated=True) and do NOT represent live transit feeds.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import Protocol

import httpx

from app.sample_data import (
    SIMULATED_SERVICES,
    STOPS,
    SimulatedService,
    ensure_ist,
    haversine_m,
    infer_city,
    nearest_stop,
)
from app.schemas import (
    CityName,
    Coords,
    Journey,
    Leg,
    LocationPoint,
    RoutePlannerInput,
    RoutePlannerOutput,
)
from app.stubs import predict_fare_stub

logger = logging.getLogger("travel_agent.route_planner")

ENGINE_NAME = "simulated_gtfs_raptor"
ENGINE_VERSION = "sim-0.1.0"

CITY_CENTERS: dict[CityName, tuple[float, float]] = {
    "pune": (18.5204, 73.8567),
    "mumbai": (19.0760, 72.8777),
    "nashik": (19.9975, 73.7898),
}
MAX_CITY_RADIUS_M = 60_000
SAME_POINT_THRESHOLD_M = 50
MAX_WALK_ONLY_DEFAULT_M = 2_500
TRANSIT_SERVICE_START_HOUR = 5
TRANSIT_SERVICE_END_HOUR = 23


def _walk_minutes(distance_m: int) -> int:
    return max(1, round(distance_m / 75.0))


def _coords_for_point(loc: LocationPoint) -> Coords | None:
    if loc.lat is not None and loc.lon is not None:
        return Coords(lat=loc.lat, lon=loc.lon)
    if loc.stop_id and loc.stop_id in STOPS:
        s = STOPS[loc.stop_id]
        return Coords(lat=s.lat, lon=s.lon)
    return None


def _endpoints_match(a: LocationPoint, b: LocationPoint) -> bool:
    if a.stop_id and b.stop_id:
        return a.stop_id == b.stop_id
    ca, cb = _coords_for_point(a), _coords_for_point(b)
    if ca is not None and cb is not None:
        return haversine_m(ca.lat, ca.lon, cb.lat, cb.lon) <= SAME_POINT_THRESHOLD_M
    return False


def _estimate_journey_fare_inr(journey: Journey) -> float:
    paid_items = [
        {
            "city": journey.city,
            "mode": leg.mode,
            "distance_m": leg.distance_m,
            "route_id": leg.route_id,
            "passengers": 1,
        }
        for leg in journey.legs
        if leg.mode != "walk"
    ]
    if not paid_items:
        return 0.0
    fares = predict_fare_stub(paid_items)
    return round(sum(float(item["fare_inr"]) for item in fares), 2)


def validate_journey(journey: Journey, depart_after: datetime | None = None) -> list[str]:
    """Validate leg continuity, times, distances, stops, transfers, and non-negative fares."""
    errors: list[str] = []
    if not journey.legs:
        return ["empty_legs"]

    if journey.scheduled_total_min <= 0:
        errors.append("non_positive_scheduled_total_min")

    if depart_after is not None and journey.legs[0].depart < depart_after:
        errors.append("departure_before_requested_time")

    transit_count = 0
    for idx, leg in enumerate(journey.legs):
        if leg.distance_m < 0:
            errors.append(f"negative_distance:{leg.leg_id}")
        if leg.arrive <= leg.depart:
            errors.append(f"non_positive_duration:{leg.leg_id}")
        if leg.mode in ("bus", "metro", "train"):
            transit_count += 1
            if not leg.route_id or not leg.trip_id:
                errors.append(f"missing_transit_ids:{leg.leg_id}")
            if not leg.from_loc.stop_id or leg.from_loc.stop_id not in STOPS:
                errors.append(f"unknown_from_stop:{leg.leg_id}")
            if not leg.to_loc.stop_id or leg.to_loc.stop_id not in STOPS:
                errors.append(f"unknown_to_stop:{leg.leg_id}")

        if idx > 0:
            prev = journey.legs[idx - 1]
            if leg.depart < prev.arrive:
                errors.append(f"leg_time_overlap:{prev.leg_id}->{leg.leg_id}")
            if not _endpoints_match(prev.to_loc, leg.from_loc):
                errors.append(f"disconnected_transfer:{prev.leg_id}->{leg.leg_id}")

    expected_transfers = max(0, transit_count - 1)
    if journey.transfers != expected_transfers:
        errors.append("transfer_count_mismatch")

    span_min = round((journey.legs[-1].arrive - journey.legs[0].depart).total_seconds() / 60.0, 1)
    if abs(span_min - journey.scheduled_total_min) > 1.5:
        errors.append("scheduled_total_min_mismatch")

    return errors


def _in_transit_operating_hours(dt: datetime) -> bool:
    return TRANSIT_SERVICE_START_HOUR <= dt.hour < TRANSIT_SERVICE_END_HOUR


def _build_transit_journey(
    journey_id: str,
    city: CityName,
    origin: Coords,
    destination: Coords,
    service: SimulatedService,
    depart_after: datetime,
    departure_index: int,
) -> Journey:
    from_stop = STOPS[service.from_stop_id]
    to_stop = STOPS[service.to_stop_id]

    access_m = max(
        120,
        min(
            service.access_walk_m,
            haversine_m(origin.lat, origin.lon, from_stop.lat, from_stop.lon) or service.access_walk_m,
        ),
    )
    egress_m = max(
        120,
        min(
            service.egress_walk_m,
            haversine_m(to_stop.lat, to_stop.lon, destination.lat, destination.lon) or service.egress_walk_m,
        ),
    )
    if service.egress_walk_m >= 900:
        egress_m = service.egress_walk_m

    access_min = _walk_minutes(access_m)
    egress_min = _walk_minutes(egress_m)

    wait_min = service.first_offset_min + departure_index * service.headway_min
    walk1_depart = depart_after
    walk1_arrive = walk1_depart + timedelta(minutes=access_min)
    transit_depart = max(walk1_arrive, depart_after + timedelta(minutes=wait_min))
    transit_arrive = transit_depart + timedelta(minutes=service.duration_min)
    walk2_depart = transit_arrive
    walk2_arrive = walk2_depart + timedelta(minutes=egress_min)

    trip_suffix = f"{transit_depart.strftime('%H%M')}_{departure_index + 1:02d}"
    trip_id = f"{service.route_id}_{trip_suffix}"

    legs = [
        Leg(
            leg_id="l1",
            mode="walk",
            **{"from": LocationPoint(name="Origin", lat=origin.lat, lon=origin.lon)},
            to=LocationPoint(stop_id=from_stop.stop_id, name=from_stop.name, lat=from_stop.lat, lon=from_stop.lon),
            depart=walk1_depart,
            arrive=walk1_arrive,
            distance_m=access_m,
        ),
        Leg(
            leg_id="l2",
            mode=service.mode,
            route_id=service.route_id,
            trip_id=trip_id,
            **{"from": LocationPoint(stop_id=from_stop.stop_id, name=from_stop.name, lat=from_stop.lat, lon=from_stop.lon)},
            to=LocationPoint(stop_id=to_stop.stop_id, name=to_stop.name, lat=to_stop.lat, lon=to_stop.lon),
            depart=transit_depart,
            arrive=transit_arrive,
            distance_m=service.distance_m,
            stop_sequence=service.stop_sequence,
            stops_total=service.stops_total,
            prev_bus_gap_min=float(service.headway_min),
        ),
        Leg(
            leg_id="l3",
            mode="walk",
            **{"from": LocationPoint(stop_id=to_stop.stop_id, name=to_stop.name, lat=to_stop.lat, lon=to_stop.lon)},
            to=LocationPoint(name="Destination", lat=destination.lat, lon=destination.lon),
            depart=walk2_depart,
            arrive=walk2_arrive,
            distance_m=egress_m,
        ),
    ]
    total_min = round((walk2_arrive - walk1_depart).total_seconds() / 60.0, 1)
    return Journey(
        journey_id=journey_id,
        city=city,
        legs=legs,
        transfers=0,
        scheduled_total_min=total_min,
        is_simulated=True,
    )


def _build_mixed_journey(
    journey_id: str,
    city: CityName,
    origin: Coords,
    destination: Coords,
    leg_a: SimulatedService,
    leg_b: SimulatedService,
    depart_after: datetime,
) -> Journey:
    stop1 = STOPS[leg_a.from_stop_id]
    stop2 = STOPS[leg_a.to_stop_id]
    stop3 = STOPS[leg_b.to_stop_id]

    access_m = max(
        120,
        min(
            leg_a.access_walk_m,
            haversine_m(origin.lat, origin.lon, stop1.lat, stop1.lon) or leg_a.access_walk_m,
        ),
    )
    egress_m = max(
        120,
        min(
            leg_b.egress_walk_m,
            haversine_m(stop3.lat, stop3.lon, destination.lat, destination.lon) or leg_b.egress_walk_m,
        ),
    )
    if leg_b.egress_walk_m >= 900:
        egress_m = leg_b.egress_walk_m

    access_min = _walk_minutes(access_m)
    egress_min = _walk_minutes(egress_m)

    t0 = depart_after
    t1 = t0 + timedelta(minutes=access_min)
    t2 = max(t1, depart_after + timedelta(minutes=leg_a.first_offset_min))
    t3 = t2 + timedelta(minutes=leg_a.duration_min)

    # Align second transit leg with leg_b's simulated headway schedule >= 3 min after leg_a arrival
    min_transfer_depart = t3 + timedelta(minutes=3)
    k = 0
    cand_t4 = depart_after + timedelta(minutes=leg_b.first_offset_min)
    while cand_t4 < min_transfer_depart:
        k += 1
        cand_t4 = depart_after + timedelta(minutes=leg_b.first_offset_min + k * leg_b.headway_min)
    t4 = cand_t4
    t5 = t4 + timedelta(minutes=leg_b.duration_min)
    t6 = t5 + timedelta(minutes=egress_min)

    legs = [
        Leg(
            leg_id="l1",
            mode="walk",
            **{"from": LocationPoint(name="Origin", lat=origin.lat, lon=origin.lon)},
            to=LocationPoint(stop_id=stop1.stop_id, name=stop1.name, lat=stop1.lat, lon=stop1.lon),
            depart=t0,
            arrive=t1,
            distance_m=access_m,
        ),
        Leg(
            leg_id="l2",
            mode=leg_a.mode,
            route_id=leg_a.route_id,
            trip_id=f"{leg_a.route_id}_{t2.strftime('%H%M')}_01",
            **{"from": LocationPoint(stop_id=stop1.stop_id, name=stop1.name, lat=stop1.lat, lon=stop1.lon)},
            to=LocationPoint(stop_id=stop2.stop_id, name=stop2.name, lat=stop2.lat, lon=stop2.lon),
            depart=t2,
            arrive=t3,
            distance_m=leg_a.distance_m,
            stop_sequence=leg_a.stop_sequence,
            stops_total=leg_a.stops_total,
            prev_bus_gap_min=float(leg_a.headway_min),
        ),
        Leg(
            leg_id="l3",
            mode=leg_b.mode,
            route_id=leg_b.route_id,
            trip_id=f"{leg_b.route_id}_{t4.strftime('%H%M')}_01",
            **{"from": LocationPoint(stop_id=stop2.stop_id, name=stop2.name, lat=stop2.lat, lon=stop2.lon)},
            to=LocationPoint(stop_id=stop3.stop_id, name=stop3.name, lat=stop3.lat, lon=stop3.lon),
            depart=t4,
            arrive=t5,
            distance_m=leg_b.distance_m,
            stop_sequence=leg_b.stop_sequence,
            stops_total=leg_b.stops_total,
            prev_bus_gap_min=float(leg_b.headway_min),
        ),
        Leg(
            leg_id="l4",
            mode="walk",
            **{"from": LocationPoint(stop_id=stop3.stop_id, name=stop3.name, lat=stop3.lat, lon=stop3.lon)},
            to=LocationPoint(name="Destination", lat=destination.lat, lon=destination.lon),
            depart=t5,
            arrive=t6,
            distance_m=egress_m,
        ),
    ]
    return Journey(
        journey_id=journey_id,
        city=city,
        legs=legs,
        transfers=1,
        scheduled_total_min=round((t6 - t0).total_seconds() / 60.0, 1),
        is_simulated=True,
    )


def _build_direct_journey(
    journey_id: str,
    city: CityName,
    mode: str,
    origin: Coords,
    destination: Coords,
    depart_after: datetime,
) -> Journey:
    dist_m = max(60, haversine_m(origin.lat, origin.lon, destination.lat, destination.lon))
    speed_m_per_min = {"walk": 75.0, "auto": 330.0, "cab": 380.0}[mode]
    dur_min = max(1, round(dist_m / speed_m_per_min))
    arrive = depart_after + timedelta(minutes=dur_min)
    return Journey(
        journey_id=journey_id,
        city=city,
        legs=[
            Leg(
                leg_id="l1",
                mode=mode,  # type: ignore[arg-type]
                **{"from": LocationPoint(name="Origin", lat=origin.lat, lon=origin.lon)},
                to=LocationPoint(name="Destination", lat=destination.lat, lon=destination.lon),
                depart=depart_after,
                arrive=arrive,
                distance_m=dist_m,
            )
        ],
        transfers=0,
        scheduled_total_min=float(dur_min),
        is_simulated=True,
    )


def dedupe_journeys(journeys: list[Journey]) -> list[Journey]:
    """Remove duplicate journeys sharing structural leg modes, routes, endpoints, and departures."""
    seen: set[tuple[object, ...]] = set()
    unique: list[Journey] = []
    for journey in journeys:
        leg_sigs = []
        for leg in journey.legs:
            from_c = _coords_for_point(leg.from_loc)
            to_c = _coords_for_point(leg.to_loc)
            from_key = leg.from_loc.stop_id or (
                (round(from_c.lat, 4), round(from_c.lon, 4)) if from_c else None
            )
            to_key = leg.to_loc.stop_id or (
                (round(to_c.lat, 4), round(to_c.lon, 4)) if to_c else None
            )
            leg_sigs.append(
                (leg.mode, leg.route_id, from_key, to_key, leg.depart.isoformat())
            )
        signature = (journey.city, tuple(leg_sigs))
        if signature not in seen:
            seen.add(signature)
            unique.append(journey)
    return unique


def _passes_route_constraints(journey: Journey, req: RoutePlannerInput) -> bool:
    if req.arrive_by is not None:
        arrive_by = ensure_ist(req.arrive_by)
        if journey.legs[-1].arrive > arrive_by:
            return False

    if req.max_walk_m is not None:
        walk_m = sum(leg.distance_m for leg in journey.legs if leg.mode == "walk")
        if walk_m > req.max_walk_m:
            return False

    return not (
        req.max_cost_inr is not None and _estimate_journey_fare_inr(journey) > req.max_cost_inr
    )


# ---------------------------------------------------------------------------
# Routing Provider Interface (Sample Default + Optional OTP/RAPTOR Adapter)
# ---------------------------------------------------------------------------


class RoutingProvider(Protocol):
    def plan(self, req: RoutePlannerInput) -> RoutePlannerOutput: ...


class SimulatedSampleRoutingProvider:
    """Default deterministic simulated routing provider using sample_data.py."""

    def plan(self, req: RoutePlannerInput) -> RoutePlannerOutput:
        if req.origin is None or req.destination is None:
            return RoutePlannerOutput(
                candidates=[],
                status="unavailable",
                engine=ENGINE_NAME,
                engine_version=ENGINE_VERSION,
                is_simulated=True,
                warnings=["missing_origin_or_destination"],
            )

        depart_after = ensure_ist(req.depart_after)

        # Reject coordinates outside Pune, Mumbai, or Nashik service areas
        origin_city = infer_city(req.origin)
        dest_city = infer_city(req.destination)
        o_center = CITY_CENTERS[origin_city]
        d_center = CITY_CENTERS[dest_city]
        if (
            haversine_m(req.origin.lat, req.origin.lon, o_center[0], o_center[1]) > MAX_CITY_RADIUS_M
            or haversine_m(req.destination.lat, req.destination.lon, d_center[0], d_center[1]) > MAX_CITY_RADIUS_M
        ):
            return RoutePlannerOutput(
                candidates=[],
                status="unavailable",
                engine=ENGINE_NAME,
                engine_version=ENGINE_VERSION,
                is_simulated=True,
                warnings=["location_outside_supported_cities"],
            )

        if origin_city != dest_city and req.city is None:
            return RoutePlannerOutput(
                candidates=[],
                status="unavailable",
                engine=ENGINE_NAME,
                engine_version=ENGINE_VERSION,
                is_simulated=True,
                warnings=["intercity_routing_not_supported"],
            )

        city = req.city or origin_city
        if haversine_m(req.origin.lat, req.origin.lon, req.destination.lat, req.destination.lon) < SAME_POINT_THRESHOLD_M:
            return RoutePlannerOutput(
                candidates=[],
                status="unavailable",
                engine=ENGINE_NAME,
                engine_version=ENGINE_VERSION,
                is_simulated=True,
                warnings=["same_origin_and_destination"],
            )

        allowed = set(req.modes_allowed)
        origin_stop = nearest_stop(req.origin, city)
        dest_stop = nearest_stop(req.destination, city)
        city_services = [s for s in SIMULATED_SERVICES if s.city == city and s.mode in allowed]

        candidates: list[Journey] = []
        warnings: list[str] = ["routing_provider_simulated_sample"]
        idx = 1

        # 1. Transit services (only during simulated operating hours)
        if _in_transit_operating_hours(depart_after):
            exact_matches = [
                s for s in city_services if s.from_stop_id == origin_stop.stop_id and s.to_stop_id == dest_stop.stop_id
            ]
            origin_matches = [
                s for s in city_services if s.from_stop_id == origin_stop.stop_id and s not in exact_matches
            ]
            dest_matches = [
                s
                for s in city_services
                if s.to_stop_id == dest_stop.stop_id and s not in exact_matches and s not in origin_matches
            ]
            other_city_services = [
                s
                for s in city_services
                if s not in exact_matches and s not in origin_matches and s not in dest_matches
            ]

            ordered_services = exact_matches + origin_matches + dest_matches + other_city_services
            for s_pos, service in enumerate(ordered_services):
                # Return up to 3 upcoming departures per primary transit corridor
                departures_count = 3 if s_pos < 2 else 2
                for dep_i in range(departures_count):
                    candidates.append(
                        _build_transit_journey(
                            journey_id=f"j_{idx:03d}",
                            city=city,
                            origin=req.origin,
                            destination=req.destination,
                            service=service,
                            depart_after=depart_after,
                            departure_index=dep_i,
                        )
                    )
                    idx += 1

            # 2. Mixed-mode 1-transfer journeys using valid connected stops
            for leg_a in city_services:
                for leg_b in city_services:
                    if leg_a.to_stop_id == leg_b.from_stop_id and leg_a.route_id != leg_b.route_id:
                        candidates.append(
                            _build_mixed_journey(
                                journey_id=f"j_{idx:03d}",
                                city=city,
                                origin=req.origin,
                                destination=req.destination,
                                leg_a=leg_a,
                                leg_b=leg_b,
                                depart_after=depart_after,
                            )
                        )
                        idx += 1
        elif any(m in allowed for m in ("bus", "metro", "train")):
            warnings.append("insufficient_schedule_data_for_time")

        # 3. Direct auto / cab options
        for direct_mode in ("auto", "cab"):
            if direct_mode in allowed:
                candidates.append(
                    _build_direct_journey(
                        journey_id=f"j_{idx:03d}",
                        city=city,
                        mode=direct_mode,
                        origin=req.origin,
                        destination=req.destination,
                        depart_after=depart_after,
                    )
                )
                idx += 1

        # 4. Walk-only option: include when explicitly requested or within practical walking distance
        walk_dist_m = haversine_m(req.origin.lat, req.origin.lon, req.destination.lat, req.destination.lon)
        walk_limit = req.max_walk_m if req.max_walk_m is not None else MAX_WALK_ONLY_DEFAULT_M
        if "walk" in allowed or walk_dist_m <= walk_limit:
            candidates.append(
                _build_direct_journey(
                    journey_id=f"j_{idx:03d}",
                    city=city,
                    mode="walk",
                    origin=req.origin,
                    destination=req.destination,
                    depart_after=depart_after,
                )
            )

        # Validate structure, enforce constraints, and deduplicate
        validated = [j for j in candidates if not validate_journey(j, depart_after=depart_after)]
        constrained = [j for j in validated if _passes_route_constraints(j, req)]
        deduped = dedupe_journeys(constrained)[: req.max_results]

        if not deduped:
            warnings.append("no_candidates_matched_constraints")
            return RoutePlannerOutput(
                candidates=[],
                status="unavailable",
                engine=ENGINE_NAME,
                engine_version=ENGINE_VERSION,
                is_simulated=True,
                warnings=warnings,
            )

        return RoutePlannerOutput(
            candidates=deduped,
            status="ok",
            engine=ENGINE_NAME,
            engine_version=ENGINE_VERSION,
            is_simulated=True,
            warnings=warnings,
        )


class OTPRoutingProvider:
    """Optional external OTP/RAPTOR adapter provider with safe sample fallback.

    Note: No live OTP server or GTFS dataset is included or connected here.
    When USE_STUB_ROUTING=true (default), this delegates immediately to
    SimulatedSampleRoutingProvider. When enabled, it expects an HTTP adapter
    at OTP_URL returning the RoutePlannerOutput contract and falls back safely
    to sample routing on any connection, timeout, or validation failure.
    """

    def __init__(
        self,
        otp_url: str | None = None,
        use_stub: bool | None = None,
        timeout_ms: int | None = None,
        http_client: httpx.Client | None = None,
        fallback: SimulatedSampleRoutingProvider | None = None,
    ) -> None:
        self.otp_url = (otp_url if otp_url is not None else os.getenv("OTP_URL", "")).strip().rstrip("/")
        if use_stub is not None:
            self.use_stub = use_stub
        else:
            raw = os.getenv("USE_STUB_ROUTING", "true").strip().lower()
            self.use_stub = raw in ("1", "true", "yes", "on") or not self.otp_url
        self.timeout_ms = (
            timeout_ms if timeout_ms is not None else int(os.getenv("ROUTING_TIMEOUT_MS", "400"))
        )
        self._http_client = http_client
        self._fallback = fallback or SimulatedSampleRoutingProvider()

    def plan(self, req: RoutePlannerInput) -> RoutePlannerOutput:
        if self.use_stub or not self.otp_url:
            return self._fallback.plan(req)

        if req.origin is None or req.destination is None:
            return self._fallback.plan(req)

        try:
            timeout_sec = max(0.1, self.timeout_ms / 1000.0)
            payload = req.model_dump(mode="json")
            if self._http_client is not None:
                resp = self._http_client.post(f"{self.otp_url}/plan", json=payload, timeout=timeout_sec)
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(f"{self.otp_url}/plan", json=payload)
            resp.raise_for_status()
            parsed = RoutePlannerOutput.model_validate(resp.json())
            valid_candidates = [j for j in parsed.candidates if not validate_journey(j)]
            if not valid_candidates:
                raise ValueError("External routing provider returned zero valid journeys")
            return RoutePlannerOutput(
                candidates=dedupe_journeys(valid_candidates)[: req.max_results],
                status=parsed.status,
                engine=parsed.engine or "otp",
                engine_version=parsed.engine_version,
                is_simulated=parsed.is_simulated,
                warnings=[*parsed.warnings, "routing_provider_external"],
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("External routing provider failed (%s); falling back to sample router", exc)
            fb_out = self._fallback.plan(req)
            fb_warnings = ["otp_unavailable_fallback_simulated", *fb_out.warnings]
            return fb_out.model_copy(update={"warnings": list(dict.fromkeys(fb_warnings))})


def run(
    payload: RoutePlannerInput | dict,
    provider: RoutingProvider | None = None,
) -> RoutePlannerOutput:
    """Agent 3 entry point: generate validated, deduplicated candidate journeys."""
    req = payload if isinstance(payload, RoutePlannerInput) else RoutePlannerInput.model_validate(payload)
    active_provider = provider or OTPRoutingProvider()
    return active_provider.plan(req)
