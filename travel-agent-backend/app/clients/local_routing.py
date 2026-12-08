"""Built-in local multimodal router for Pune, Mumbai, and Nashik when OTP_URL=local.

Uses the stops, corridors, and schedules from travel-agent/app/sample_data.py (plus key Pune
hubs from data/gazetteer_pune_seed.csv) and produces RoutingClient PlanResult objects complete
with encoded polylines, stop sequences, and paginated departures for Next-Bus & What-If.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from app.schemas.common import IST, Coordinates
from app.utils.geo import city_for_point, haversine_m
from app.utils.polyline import encode_polyline

if TYPE_CHECKING:
    from app.clients.routing_client import Itinerary, Leg, Pattern, PlanResult

DETOUR_FACTOR = 1.25
WALK_SPEED_M_PER_MIN = 80.0
CAR_SPEED_M_PER_MIN = 360.0  # ~21.6 km/h urban average

OTP_TO_LOCAL_MODE = {
    "BUS": "bus",
    "TROLLEYBUS": "bus",
    "COACH": "bus",
    "SUBWAY": "metro",
    "TRAM": "metro",
    "MONORAIL": "metro",
    "RAIL": "train",
}
LOCAL_TO_OTP_MODE = {"bus": "BUS", "metro": "SUBWAY", "train": "RAIL"}


@dataclass(frozen=True)
class LocalStop:
    stop_id: str
    city: str
    name: str
    lat: float
    lon: float
    modes: tuple[str, ...]


@dataclass(frozen=True)
class LocalService:
    route_id: str
    short_name: str
    city: str
    mode: str  # bus | metro | train
    from_stop_id: str
    to_stop_id: str
    duration_min: int
    distance_m: int
    headway_min: int
    first_offset_min: int
    stops_total: int
    stop_sequence: int


STOPS: dict[str, LocalStop] = {
    # Pune
    "PUN:S_2231": LocalStop(
        "PUN:S_2231", "pune", "Hinjewadi Phase 1 Chowk", 18.5905, 73.7412, ("bus",)
    ),
    "PUN:S_3302": LocalStop("PUN:S_3302", "pune", "COEP Gate Bus Stop", 18.5290, 73.8550, ("bus",)),
    "PUN:S_3301": LocalStop(
        "PUN:S_3301", "pune", "Shivajinagar Metro & Bus Hub", 18.5308, 73.8475, ("bus", "metro")
    ),
    "PUN:S_3305": LocalStop(
        "PUN:S_3305", "pune", "Appa Balwant Chowk (Near Dagdusheth)", 18.5180, 73.8535, ("bus",)
    ),
    "PUN:S_3310": LocalStop(
        "PUN:S_3310", "pune", "Pune Railway Station", 18.5289, 73.8744, ("bus", "metro")
    ),
    "PUN:S_3320": LocalStop(
        "PUN:S_3320", "pune", "Swargate Bus & Metro Terminal", 18.5018, 73.8636, ("bus", "metro")
    ),
    "PUN:S_M01": LocalStop(
        "PUN:S_M01", "pune", "Vanaz Metro Station", 18.5112, 73.8054, ("metro", "bus")
    ),
    "PUN:S_SPPU": LocalStop(
        "PUN:S_SPPU", "pune", "Pune University Gate", 18.5529, 73.8247, ("bus",)
    ),
    "PUN:S_BANER": LocalStop("PUN:S_BANER", "pune", "Baner Phata", 18.5590, 73.7868, ("bus",)),
    "PUN:S_VIMAN": LocalStop(
        "PUN:S_VIMAN", "pune", "Viman Nagar Corner", 18.5679, 73.9143, ("bus",)
    ),
    "PUN:S_AIR": LocalStop(
        "PUN:S_AIR", "pune", "Pune Airport Terminal", 18.5821, 73.9197, ("bus",)
    ),
    "PUN:S_KHD": LocalStop("PUN:S_KHD", "pune", "Kharadi Bypass", 18.5515, 73.9348, ("bus",)),
    "PUN:S_HAD": LocalStop("PUN:S_HAD", "pune", "Hadapsar Gadital", 18.5089, 73.9260, ("bus",)),
    "PUN:S_KAT": LocalStop("PUN:S_KAT", "pune", "Katraj Bus Terminal", 18.4560, 73.8620, ("bus",)),
    "PUN:S_PCM": LocalStop(
        "PUN:S_PCM", "pune", "Pimpri Chinchwad Hub", 18.6298, 73.7997, ("bus", "metro")
    ),
    # Mumbai
    "MUM:S_AND": LocalStop(
        "MUM:S_AND",
        "mumbai",
        "Andheri Station & Metro",
        19.1197,
        72.8464,
        ("train", "metro", "bus"),
    ),
    "MUM:S_BND": LocalStop(
        "MUM:S_BND", "mumbai", "Bandra Junction", 19.0544, 72.8402, ("train", "bus")
    ),
    "MUM:S_DAD": LocalStop(
        "MUM:S_DAD", "mumbai", "Dadar TT & Railway Hub", 19.0178, 72.8478, ("train", "bus")
    ),
    "MUM:S_CSMT": LocalStop(
        "MUM:S_CSMT", "mumbai", "CSMT Terminus", 18.9398, 72.8355, ("train", "metro", "bus")
    ),
    "MUM:S_GHK": LocalStop(
        "MUM:S_GHK", "mumbai", "Ghatkopar Metro Hub", 19.0860, 72.9082, ("metro", "train", "bus")
    ),
    # Nashik
    "NSK:S_CBS": LocalStop(
        "NSK:S_CBS", "nashik", "Nashik CBS Bus Terminal", 19.9975, 73.7898, ("bus",)
    ),
    "NSK:S_NRD": LocalStop(
        "NSK:S_NRD", "nashik", "Nashik Road Bus Stand", 19.9537, 73.8396, ("bus",)
    ),
    "NSK:S_PNC": LocalStop("NSK:S_PNC", "nashik", "Panchavati Karanja", 20.0080, 73.7964, ("bus",)),
    "NSK:S_COL": LocalStop("NSK:S_COL", "nashik", "College Road Stop", 20.0046, 73.7586, ("bus",)),
}

SERVICES: tuple[LocalService, ...] = (
    # Pune
    LocalService(
        "PUN:125", "125", "pune", "bus", "PUN:S_2231", "PUN:S_3302", 38, 15200, 9, 4, 30, 12
    ),
    LocalService(
        "PUN:114", "114", "pune", "bus", "PUN:S_2231", "PUN:S_3305", 44, 16800, 12, 7, 34, 14
    ),
    LocalService(
        "PUN:204", "204", "pune", "bus", "PUN:S_2231", "PUN:S_M01", 28, 11200, 10, 4, 22, 8
    ),
    LocalService(
        "PUN:100", "100", "pune", "bus", "PUN:S_2231", "PUN:S_3301", 34, 13800, 10, 5, 24, 6
    ),
    LocalService(
        "PUN:METRO_AQUA",
        "Aqua Line",
        "pune",
        "metro",
        "PUN:S_M01",
        "PUN:S_3301",
        14,
        5800,
        7,
        3,
        8,
        1,
    ),
    LocalService(
        "PUN:METRO_PURPLE",
        "Purple Line",
        "pune",
        "metro",
        "PUN:S_3301",
        "PUN:S_3320",
        12,
        4200,
        7,
        4,
        6,
        1,
    ),
    LocalService(
        "PUN:METRO_PCMC",
        "Purple Line",
        "pune",
        "metro",
        "PUN:S_PCM",
        "PUN:S_3301",
        22,
        12500,
        8,
        4,
        10,
        1,
    ),
    LocalService("PUN:50", "50", "pune", "bus", "PUN:S_3301", "PUN:S_3310", 14, 3400, 10, 5, 10, 3),
    LocalService("PUN:30", "30", "pune", "bus", "PUN:S_3320", "PUN:S_3302", 16, 3800, 8, 3, 12, 2),
    LocalService(
        "PUN:30B", "30B", "pune", "bus", "PUN:S_3320", "PUN:S_3301", 18, 4200, 9, 4, 14, 2
    ),
    LocalService(
        "PUN:158", "158", "pune", "bus", "PUN:S_3310", "PUN:S_AIR", 26, 9200, 12, 5, 18, 3
    ),
    LocalService(
        "PUN:165", "165", "pune", "bus", "PUN:S_3310", "PUN:S_KHD", 28, 10200, 12, 6, 20, 4
    ),
    LocalService(
        "PUN:149", "149", "pune", "bus", "PUN:S_3320", "PUN:S_HAD", 24, 8400, 10, 4, 16, 3
    ),
    LocalService("PUN:24", "24", "pune", "bus", "PUN:S_KAT", "PUN:S_3320", 18, 5600, 8, 3, 14, 2),
    LocalService(
        "PUN:108", "108", "pune", "bus", "PUN:S_SPPU", "PUN:S_3301", 12, 3600, 8, 4, 10, 3
    ),
    LocalService(
        "PUN:43", "43", "pune", "bus", "PUN:S_BANER", "PUN:S_SPPU", 15, 4500, 10, 5, 12, 3
    ),
    # Mumbai
    LocalService(
        "MUM:WR_FAST", "WR Fast", "mumbai", "train", "MUM:S_AND", "MUM:S_DAD", 20, 12500, 6, 3, 6, 1
    ),
    LocalService(
        "MUM:WR_SLOW",
        "WR Slow",
        "mumbai",
        "train",
        "MUM:S_AND",
        "MUM:S_CSMT",
        40,
        22400,
        8,
        5,
        15,
        1,
    ),
    LocalService(
        "MUM:METRO_L1",
        "Metro L1",
        "mumbai",
        "metro",
        "MUM:S_AND",
        "MUM:S_GHK",
        21,
        11400,
        5,
        4,
        12,
        1,
    ),
    LocalService(
        "MUM:BEST_354", "354", "mumbai", "bus", "MUM:S_BND", "MUM:S_DAD", 28, 7200, 10, 6, 18, 5
    ),
    LocalService(
        "MUM:BEST_88", "88", "mumbai", "bus", "MUM:S_DAD", "MUM:S_CSMT", 34, 10800, 11, 5, 22, 6
    ),
    # Nashik
    LocalService(
        "NSK:CITILINC_101", "101", "nashik", "bus", "NSK:S_CBS", "NSK:S_NRD", 26, 9800, 10, 4, 16, 4
    ),
    LocalService(
        "NSK:CITILINC_202", "202", "nashik", "bus", "NSK:S_COL", "NSK:S_CBS", 18, 4600, 10, 5, 12, 3
    ),
    LocalService(
        "NSK:CITILINC_303", "303", "nashik", "bus", "NSK:S_CBS", "NSK:S_PNC", 12, 2400, 8, 4, 8, 2
    ),
)


def _curved_geometry(a: Coordinates, b: Coordinates, salt: str = "") -> str:
    """Create a 3-point slightly curved polyline between two points for MapView."""
    mid_lat = (a.lat + b.lat) / 2.0
    mid_lon = (a.lon + b.lon) / 2.0
    if salt:
        h = int(hashlib.md5(salt.encode()).hexdigest()[:4], 16)
        offset = ((h % 11) - 5) * 0.00035
        mid_lat += offset
        mid_lon -= offset
    return encode_polyline([(a.lat, a.lon), (mid_lat, mid_lon), (b.lat, b.lon)])


def _walk_leg(
    a: Coordinates,
    b: Coordinates,
    start: datetime,
    from_name: str,
    to_name: str,
    from_stop_id: str | None = None,
    to_stop_id: str | None = None,
) -> Leg:
    from app.clients.routing_client import Leg

    raw_m = haversine_m(a.lat, a.lon, b.lat, b.lon)
    dist_m = int(round(raw_m * DETOUR_FACTOR)) if raw_m > 10 else 0
    dur_min = round(max(1.0, dist_m / WALK_SPEED_M_PER_MIN), 1) if dist_m > 0 else 0.0
    end = start + timedelta(seconds=round(dur_min * 60))
    return Leg(
        mode="WALK",
        start_time=start,
        end_time=end,
        duration_min=dur_min,
        distance_m=dist_m,
        from_name=from_name,
        to_name=to_name,
        from_coords=a,
        to_coords=b,
        from_stop_id=from_stop_id,
        to_stop_id=to_stop_id,
        geometry=_curved_geometry(a, b, f"walk:{from_name}:{to_name}") if dist_m > 0 else None,
    )


def _car_leg(a: Coordinates, b: Coordinates, start: datetime) -> Leg:
    from app.clients.routing_client import Leg

    raw_m = haversine_m(a.lat, a.lon, b.lat, b.lon)
    dist_m = max(250, int(round(raw_m * DETOUR_FACTOR)))
    dur_min = round(max(2.0, dist_m / CAR_SPEED_M_PER_MIN), 1)
    end = start + timedelta(seconds=round(dur_min * 60))
    return Leg(
        mode="CAR",
        start_time=start,
        end_time=end,
        duration_min=dur_min,
        distance_m=dist_m,
        from_name="Origin",
        to_name="Destination",
        from_coords=a,
        to_coords=b,
        geometry=_curved_geometry(a, b, "car"),
    )


def _trip_stop_tuple(svc: LocalService) -> tuple[str, ...]:
    stops: list[str] = []
    for i in range(1, svc.stops_total + 1):
        if i == svc.stop_sequence:
            stops.append(svc.from_stop_id)
        elif i == svc.stops_total:
            stops.append(svc.to_stop_id)
        else:
            stops.append(f"{svc.city.upper()[:3]}:S_INT_{svc.short_name}_{i}")
    return tuple(stops)


def _nearest_stops(
    coords: Coordinates, city: str, modes: set[str], limit: int = 3
) -> list[LocalStop]:
    pool = [s for s in STOPS.values() if s.city == city and any(m in modes for m in s.modes)]
    if not pool:
        pool = [s for s in STOPS.values() if s.city == city]
    pool.sort(key=lambda s: haversine_m(coords.lat, coords.lon, s.lat, s.lon))
    return pool[:limit]


def _make_transit_itinerary(
    origin: Coordinates,
    destination: Coordinates,
    legs_services: Sequence[LocalService],
    base_time: datetime,
    dep_index: int,
    *,
    is_arrive_by: bool = False,
) -> Itinerary:
    from app.clients.routing_client import Itinerary, Leg

    first_stop = STOPS[legs_services[0].from_stop_id]
    last_stop = STOPS[legs_services[-1].to_stop_id]
    w1_dist = int(
        round(haversine_m(origin.lat, origin.lon, first_stop.lat, first_stop.lon) * DETOUR_FACTOR)
    )
    w1_min = round(max(1.0, w1_dist / WALK_SPEED_M_PER_MIN), 1) if w1_dist > 25 else 0.0

    svc0 = legs_services[0]
    if is_arrive_by:
        total_svc_min = sum(s.duration_min for s in legs_services) + 4 * max(
            0, len(legs_services) - 1
        )
        w2_dist = int(
            round(
                haversine_m(last_stop.lat, last_stop.lon, destination.lat, destination.lon)
                * DETOUR_FACTOR
            )
        )
        w2_min = round(max(1.0, w2_dist / WALK_SPEED_M_PER_MIN), 1) if w2_dist > 25 else 0.0
        target_alight = base_time - timedelta(minutes=w2_min + dep_index * svc0.headway_min)
        first_depart = target_alight - timedelta(minutes=total_svc_min)
        t0 = first_depart - timedelta(minutes=w1_min)
    else:
        t0 = base_time
        wait = svc0.first_offset_min + dep_index * svc0.headway_min
        first_depart = max(t0 + timedelta(minutes=w1_min), t0 + timedelta(minutes=wait))

    legs: list[Leg] = []
    if w1_min > 0:
        w1 = _walk_leg(
            origin,
            Coordinates(lat=first_stop.lat, lon=first_stop.lon),
            t0,
            "Origin",
            first_stop.name,
            to_stop_id=first_stop.stop_id,
        )
        legs.append(w1)

    cur = first_depart
    for idx, svc in enumerate(legs_services):
        s_from = STOPS[svc.from_stop_id]
        s_to = STOPS[svc.to_stop_id]
        if idx > 0:
            # Align transfer to next headway >= 3 min after previous arrival
            cur = cur + timedelta(minutes=max(3, svc.first_offset_min % max(svc.headway_min, 1)))
        arrive = cur + timedelta(minutes=svc.duration_min)
        trip_id = f"{svc.route_id}_{cur.strftime('%H%M')}_{dep_index + 1:02d}"
        legs.append(
            Leg(
                mode=LOCAL_TO_OTP_MODE[svc.mode],
                start_time=cur,
                end_time=arrive,
                duration_min=float(svc.duration_min),
                distance_m=svc.distance_m,
                from_name=s_from.name,
                to_name=s_to.name,
                from_coords=Coordinates(lat=s_from.lat, lon=s_from.lon),
                to_coords=Coordinates(lat=s_to.lat, lon=s_to.lon),
                route_id=svc.route_id,
                route_name=svc.short_name,
                from_stop_id=s_from.stop_id,
                to_stop_id=s_to.stop_id,
                trip_id=trip_id,
                trip_stop_ids=_trip_stop_tuple(svc),
                geometry=_curved_geometry(
                    Coordinates(lat=s_from.lat, lon=s_from.lon),
                    Coordinates(lat=s_to.lat, lon=s_to.lon),
                    svc.route_id,
                ),
            )
        )
        cur = arrive

    w2_dist = int(
        round(
            haversine_m(last_stop.lat, last_stop.lon, destination.lat, destination.lon)
            * DETOUR_FACTOR
        )
    )
    if w2_dist > 25:
        w2 = _walk_leg(
            Coordinates(lat=last_stop.lat, lon=last_stop.lon),
            destination,
            cur,
            last_stop.name,
            "Destination",
            from_stop_id=last_stop.stop_id,
        )
        legs.append(w2)
        cur = w2.end_time

    walk_dist = sum(leg.distance_m for leg in legs if leg.mode == "WALK")
    start_t = legs[0].start_time
    dur = round((cur - start_t).total_seconds() / 60.0, 1)
    return Itinerary(
        start_time=start_t,
        end_time=cur,
        duration_min=dur,
        walk_distance_m=walk_dist,
        legs=tuple(legs),
    )


def _bidirectional_services(city: str, allowed_modes: set[str]) -> list[LocalService]:
    out: list[LocalService] = []
    for s in SERVICES:
        if s.city == city and s.mode in allowed_modes:
            out.append(s)
            out.append(
                LocalService(
                    route_id=s.route_id,
                    short_name=s.short_name,
                    city=s.city,
                    mode=s.mode,
                    from_stop_id=s.to_stop_id,
                    to_stop_id=s.from_stop_id,
                    duration_min=s.duration_min,
                    distance_m=s.distance_m,
                    headway_min=s.headway_min,
                    first_offset_min=s.first_offset_min,
                    stops_total=s.stops_total,
                    stop_sequence=max(1, s.stops_total - s.stop_sequence),
                )
            )
    return out


class LocalMultimodalRouter:
    """In-process multimodal router implementing RoutingClient.plan() and route_patterns()."""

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
        from app.clients.routing_client import ALL_TRANSIT, Itinerary, PlanResult

        modes_t = tuple(dict.fromkeys(m.upper() for m in modes))
        now = (depart_at or arrive_by or datetime.now(IST)).astimezone(IST)
        o_city = city_for_point(origin.lat, origin.lon)
        d_city = city_for_point(destination.lat, destination.lon)
        if o_city is None or d_city is None or o_city != d_city:
            return PlanResult(
                modes=modes_t, itineraries=[], routing_errors=["OUTSIDE_BOUNDS"], latency_ms=1
            )

        city = o_city.value
        page_offset = int(after) if after and after.isdigit() else 0

        if modes_t == ("WALK",):
            leg = _walk_leg(origin, destination, now, "Origin", "Destination")
            it = Itinerary(
                start_time=leg.start_time,
                end_time=leg.end_time,
                duration_min=leg.duration_min,
                walk_distance_m=leg.distance_m,
                legs=(leg,),
            )
            return PlanResult(modes=modes_t, itineraries=[it], routing_errors=[], latency_ms=1)

        if modes_t == ("CAR",):
            leg = _car_leg(origin, destination, now)
            it = Itinerary(
                start_time=leg.start_time,
                end_time=leg.end_time,
                duration_min=leg.duration_min,
                walk_distance_m=0,
                legs=(leg,),
            )
            return PlanResult(modes=modes_t, itineraries=[it], routing_errors=[], latency_ms=1)

        if ALL_TRANSIT in modes_t:
            allowed_local = {"bus", "metro", "train"}
        else:
            allowed_local = {OTP_TO_LOCAL_MODE[m] for m in modes_t if m in OTP_TO_LOCAL_MODE}

        if not allowed_local:
            return PlanResult(
                modes=modes_t,
                itineraries=[],
                routing_errors=["NO_TRANSIT_CONNECTION"],
                latency_ms=1,
            )

        o_stops = _nearest_stops(origin, city, allowed_local, limit=3)
        d_stops = _nearest_stops(destination, city, allowed_local, limit=3)
        o_ids = {s.stop_id for s in o_stops}
        d_ids = {s.stop_id for s in d_stops}
        pool = _bidirectional_services(city, allowed_local)

        chains: list[tuple[LocalService, ...]] = []
        # 1. Direct services between nearest origin and destination stops
        for s in pool:
            if s.from_stop_id in o_ids and s.to_stop_id in d_ids and s.from_stop_id != s.to_stop_id:
                chains.append((s,))

        # 2. 1-transfer services connecting o_stops -> mid -> d_stops
        for s1 in pool:
            if s1.from_stop_id not in o_ids:
                continue
            for s2 in pool:
                if (
                    s1.to_stop_id == s2.from_stop_id
                    and s2.to_stop_id in d_ids
                    and s1.route_id != s2.route_id
                    and s2.to_stop_id != s1.from_stop_id
                ):
                    chains.append((s1, s2))

        # 3. Connector synthesis when a stop pair has no direct corridor
        if not chains and "bus" in allowed_local and o_stops and d_stops:
            s_from = o_stops[0]
            s_to = d_stops[0]
            if s_from.stop_id != s_to.stop_id:
                dist_m = max(
                    1200,
                    int(
                        round(
                            haversine_m(s_from.lat, s_from.lon, s_to.lat, s_to.lon) * DETOUR_FACTOR
                        )
                    ),
                )
                dur_min = max(8, round(dist_m / 320.0))
                prefix = city.upper()[:3]
                chains.append(
                    (
                        LocalService(
                            route_id=f"{prefix}:LOCAL_EXP",
                            short_name="EXP",
                            city=city,
                            mode="bus",
                            from_stop_id=s_from.stop_id,
                            to_stop_id=s_to.stop_id,
                            duration_min=dur_min,
                            distance_m=dist_m,
                            headway_min=10,
                            first_offset_min=4,
                            stops_total=12,
                            stop_sequence=2,
                        ),
                    )
                )

        # Rank chains by approximate total door-to-door time and take top 2 corridors
        def _approx_score(ch: tuple[LocalService, ...]) -> float:
            s_a = STOPS[ch[0].from_stop_id]
            s_b = STOPS[ch[-1].to_stop_id]
            walk_d = haversine_m(origin.lat, origin.lon, s_a.lat, s_a.lon) + haversine_m(
                s_b.lat, s_b.lon, destination.lat, destination.lon
            )
            return sum(s.duration_min for s in ch) + walk_d / WALK_SPEED_M_PER_MIN

        chains.sort(key=_approx_score)
        selected_chains = chains[:2]

        itineraries: list[Itinerary] = []
        dep_window = max(num_itineraries, 4)
        for ch in selected_chains:
            for dep_i in range(page_offset, page_offset + dep_window):
                it = _make_transit_itinerary(
                    origin,
                    destination,
                    ch,
                    now,
                    dep_i,
                    is_arrive_by=arrive_by is not None,
                )
                if arrive_by is not None and it.end_time > arrive_by:
                    continue
                if depart_at is not None and it.start_time < depart_at:
                    continue
                itineraries.append(it)

        itineraries.sort(key=lambda it: it.start_time)
        itineraries = itineraries[:num_itineraries]
        next_cursor = str(page_offset + dep_window) if selected_chains and page_offset < 8 else None
        return PlanResult(
            modes=modes_t,
            itineraries=itineraries,
            routing_errors=[] if itineraries else ["NO_TRANSIT_CONNECTION"],
            latency_ms=2,
            next_cursor=next_cursor,
        )

    def route_patterns(self, route_ids: Sequence[str]) -> list[Pattern]:
        from app.clients.routing_client import Pattern

        wanted = set(route_ids)
        return [
            Pattern(route_id=s.route_id, stop_ids=_trip_stop_tuple(s), trips=20)
            for s in SERVICES
            if s.route_id in wanted
        ]
