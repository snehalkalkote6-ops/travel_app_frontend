"""Deterministic simulated landmarks, stops, and multimodal schedules.

IMPORTANT — SIMULATED DATA NOTICE:
All landmarks, GTFS-style stop IDs, route IDs, trip schedules, and coordinates
in this module are deterministic, simulated sample data for Pune (PUN:),
Mumbai (MUM:), and Nashik (NSK:) intended solely for local MVP development and
testing. They do NOT represent live transit feeds or real-time schedules.
"""

from __future__ import annotations

import difflib
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from app.schemas import CityName, Coords, TravelMode

IST = timezone(timedelta(hours=5, minutes=30))
SIMULATED_NOTICE = "simulated_sample_data_not_realtime"


@dataclass(frozen=True)
class Landmark:
    name: str
    city: CityName
    lat: float
    lon: float
    aliases: tuple[str, ...]
    nearest_stop_id: str


@dataclass(frozen=True)
class Stop:
    stop_id: str
    city: CityName
    name: str
    lat: float
    lon: float
    modes: tuple[TravelMode, ...]


@dataclass(frozen=True)
class StopAccessibility:
    stop_id: str
    step_free: bool
    wheelchair_accessible: bool
    has_footpath: bool
    has_stairs: bool
    footpath_quality: Literal["good", "moderate", "poor"]
    is_simulated: bool = True


@dataclass(frozen=True)
class SimulatedService:
    route_id: str
    city: CityName
    mode: TravelMode
    from_stop_id: str
    to_stop_id: str
    duration_min: int
    distance_m: int
    headway_min: int
    first_offset_min: int
    stops_total: int
    stop_sequence: int
    access_walk_m: int = 350
    egress_walk_m: int = 250


@dataclass(frozen=True)
class PlaceMatch:
    name: str
    city: CityName
    lat: float
    lon: float
    stop_id: str | None
    source: Literal["landmark", "stop"]
    match_type: Literal["exact", "alias", "fuzzy"]
    score: float
    is_simulated: bool = True


@dataclass(frozen=True)
class GeocodeResult:
    status: Literal["resolved", "ambiguous", "unresolved"]
    place: PlaceMatch | None = None
    candidates: tuple[PlaceMatch, ...] = ()
    is_simulated: bool = True


# ---------------------------------------------------------------------------
# Simulated Landmarks (Gazetteer for Pune, Mumbai, Nashik)
# ---------------------------------------------------------------------------

LANDMARKS: tuple[Landmark, ...] = (
    # Pune
    Landmark(
        name="Hinjewadi Phase 1",
        city="pune",
        lat=18.5913,
        lon=73.7389,
        aliases=("hinjewadi phase 1", "hinjewadi", "hinjawadi", "हिंजवडी", "हिंजेवाडी"),
        nearest_stop_id="PUN:S_2231",
    ),
    Landmark(
        name="COEP",
        city="pune",
        lat=18.5293,
        lon=73.8568,
        aliases=("coep", "college", "कॉलेज", "सीओईपी", "coep tech"),
        nearest_stop_id="PUN:S_3302",
    ),
    Landmark(
        name="Shivajinagar",
        city="pune",
        lat=18.5308,
        lon=73.8475,
        aliases=("shivajinagar", "shivaji nagar", "शिवाजीनगर"),
        nearest_stop_id="PUN:S_3301",
    ),
    Landmark(
        name="Dagdusheth Halwai Ganpati",
        city="pune",
        lat=18.5164,
        lon=73.8561,
        aliases=("dagdusheth", "dagdusheth halwai", "दगडूशेठ", "दगडूशेठ हलवाई"),
        nearest_stop_id="PUN:S_3305",
    ),
    Landmark(
        name="Pune Station",
        city="pune",
        lat=18.5289,
        lon=73.8744,
        aliases=("pune station", "pune railway station", "पुणे स्टेशन"),
        nearest_stop_id="PUN:S_3310",
    ),
    Landmark(
        name="Swargate",
        city="pune",
        lat=18.5018,
        lon=73.8636,
        aliases=("swargate", "स्वारगेट"),
        nearest_stop_id="PUN:S_3320",
    ),
    Landmark(
        name="Vanaz",
        city="pune",
        lat=18.5112,
        lon=73.8054,
        aliases=("vanaz", "kothrud", "कोथरूड", "वनाझ"),
        nearest_stop_id="PUN:S_M01",
    ),
    # Mumbai
    Landmark(
        name="Andheri",
        city="mumbai",
        lat=19.1197,
        lon=72.8464,
        aliases=("andheri", "andheri west", "अंधेरी"),
        nearest_stop_id="MUM:S_AND",
    ),
    Landmark(
        name="Dadar",
        city="mumbai",
        lat=19.0178,
        lon=72.8478,
        aliases=("dadar", "dadar station", "दादर"),
        nearest_stop_id="MUM:S_DAD",
    ),
    Landmark(
        name="CSMT",
        city="mumbai",
        lat=18.9398,
        lon=72.8355,
        aliases=("csmt", "cst", "vt", "chhatrapati shivaji terminus", "सीएसएमटी"),
        nearest_stop_id="MUM:S_CSMT",
    ),
    Landmark(
        name="Bandra",
        city="mumbai",
        lat=19.0544,
        lon=72.8402,
        aliases=("bandra", "बांद्रा", "वांद्रे"),
        nearest_stop_id="MUM:S_BND",
    ),
    Landmark(
        name="Ghatkopar",
        city="mumbai",
        lat=19.0860,
        lon=72.9082,
        aliases=("ghatkopar", "घाटकोपर"),
        nearest_stop_id="MUM:S_GHK",
    ),
    # Nashik
    Landmark(
        name="CBS Nashik",
        city="nashik",
        lat=19.9975,
        lon=73.7898,
        aliases=("cbs", "cbs nashik", "nashik cbs", "सीबीएस", "नाशिक सीबीएस"),
        nearest_stop_id="NSK:S_CBS",
    ),
    Landmark(
        name="Nashik Road",
        city="nashik",
        lat=19.9537,
        lon=73.8396,
        aliases=("nashik road", "nasik road", "नाशिक रोड", "nashik station"),
        nearest_stop_id="NSK:S_NRD",
    ),
    Landmark(
        name="Panchavati",
        city="nashik",
        lat=20.0080,
        lon=73.7964,
        aliases=("panchavati", "ramkund", "पंचवटी"),
        nearest_stop_id="NSK:S_PNC",
    ),
    Landmark(
        name="College Road Nashik",
        city="nashik",
        lat=20.0046,
        lon=73.7586,
        aliases=("college road", "college road nashik", "कॉलेज रोड"),
        nearest_stop_id="NSK:S_COL",
    ),
)

STOPS: dict[str, Stop] = {
    # Pune stops
    "PUN:S_2231": Stop("PUN:S_2231", "pune", "Hinjewadi Phase 1 Chowk", 18.5905, 73.7412, ("bus",)),
    "PUN:S_3302": Stop("PUN:S_3302", "pune", "COEP Gate Bus Stop", 18.5290, 73.8550, ("bus",)),
    "PUN:S_3301": Stop("PUN:S_3301", "pune", "Shivajinagar Metro & Bus Hub", 18.5308, 73.8475, ("bus", "metro")),
    "PUN:S_3305": Stop("PUN:S_3305", "pune", "Appa Balwant Chowk (Near Dagdusheth)", 18.5180, 73.8535, ("bus",)),
    "PUN:S_3310": Stop("PUN:S_3310", "pune", "Pune Railway Station", 18.5289, 73.8744, ("bus", "metro")),
    "PUN:S_3320": Stop("PUN:S_3320", "pune", "Swargate Bus & Metro Terminal", 18.5018, 73.8636, ("bus", "metro")),
    "PUN:S_M01": Stop("PUN:S_M01", "pune", "Vanaz Metro Station", 18.5112, 73.8054, ("metro", "bus")),
    # Mumbai stops
    "MUM:S_AND": Stop("MUM:S_AND", "mumbai", "Andheri Station & Metro", 19.1197, 72.8464, ("train", "metro", "bus")),
    "MUM:S_BND": Stop("MUM:S_BND", "mumbai", "Bandra Junction", 19.0544, 72.8402, ("train", "bus")),
    "MUM:S_DAD": Stop("MUM:S_DAD", "mumbai", "Dadar TT & Railway Hub", 19.0178, 72.8478, ("train", "bus")),
    "MUM:S_CSMT": Stop("MUM:S_CSMT", "mumbai", "CSMT Terminus", 18.9398, 72.8355, ("train", "metro", "bus")),
    "MUM:S_GHK": Stop("MUM:S_GHK", "mumbai", "Ghatkopar Metro Hub", 19.0860, 72.9082, ("metro", "train", "bus")),
    # Nashik stops
    "NSK:S_CBS": Stop("NSK:S_CBS", "nashik", "Nashik CBS Bus Terminal", 19.9975, 73.7898, ("bus",)),
    "NSK:S_NRD": Stop("NSK:S_NRD", "nashik", "Nashik Road Bus Stand", 19.9537, 73.8396, ("bus",)),
    "NSK:S_PNC": Stop("NSK:S_PNC", "nashik", "Panchavati Karanja", 20.0080, 73.7964, ("bus",)),
    "NSK:S_COL": Stop("NSK:S_COL", "nashik", "College Road Stop", 20.0046, 73.7586, ("bus",)),
}

# Simulated stop accessibility tags (only populated for stops with known sample tags;
# stops omitted from this mapping must be treated as "unknown", never assumed accessible).
STOP_ACCESSIBILITY: dict[str, StopAccessibility] = {
    "PUN:S_2231": StopAccessibility("PUN:S_2231", True, True, True, False, "good"),
    "PUN:S_3302": StopAccessibility("PUN:S_3302", True, True, True, False, "good"),
    "PUN:S_3301": StopAccessibility("PUN:S_3301", True, True, True, False, "good"),
    "PUN:S_3305": StopAccessibility("PUN:S_3305", True, False, True, False, "moderate"),
    "PUN:S_3310": StopAccessibility("PUN:S_3310", True, True, True, False, "good"),
    "PUN:S_3320": StopAccessibility("PUN:S_3320", True, True, True, False, "good"),
    "PUN:S_M01": StopAccessibility("PUN:S_M01", True, True, True, False, "good"),
    "MUM:S_AND": StopAccessibility("MUM:S_AND", True, True, True, False, "good"),
    "MUM:S_DAD": StopAccessibility("MUM:S_DAD", False, False, True, True, "moderate"),
    "MUM:S_CSMT": StopAccessibility("MUM:S_CSMT", True, True, True, False, "good"),
    "MUM:S_GHK": StopAccessibility("MUM:S_GHK", True, True, True, False, "good"),
    "NSK:S_CBS": StopAccessibility("NSK:S_CBS", True, True, True, False, "good"),
    "NSK:S_NRD": StopAccessibility("NSK:S_NRD", True, False, True, False, "moderate"),
}

# Extra generic tokens that match multiple places when used alone
GENERIC_AMBIGUOUS_TOKENS = frozenset(
    {
        "station",
        "railway station",
        "bus stop",
        "stop",
        "metro",
        "metro station",
        "chowk",
        "road",
        "hub",
        "terminal",
        "स्टेशन",
    }
)

# Simulated corridors with multiple departures for Next-Bus testing
SIMULATED_SERVICES: tuple[SimulatedService, ...] = (
    # Pune simulated routes
    SimulatedService("PUN:125", "pune", "bus", "PUN:S_2231", "PUN:S_3302", 38, 15200, 9, 5, 30, 12, 350, 200),
    SimulatedService("PUN:114", "pune", "bus", "PUN:S_2231", "PUN:S_3305", 44, 16800, 12, 8, 34, 14, 350, 1100),
    SimulatedService("PUN:204", "pune", "bus", "PUN:S_2231", "PUN:S_M01", 28, 11200, 10, 4, 22, 8, 350, 150),
    SimulatedService("PUN:METRO_AQUA", "pune", "metro", "PUN:S_M01", "PUN:S_3301", 14, 5800, 7, 3, 8, 1, 150, 450),
    SimulatedService("PUN:METRO_PURPLE", "pune", "metro", "PUN:S_3301", "PUN:S_3320", 12, 4200, 7, 4, 6, 1, 200, 300),
    SimulatedService("PUN:50", "pune", "bus", "PUN:S_3301", "PUN:S_3310", 14, 3400, 10, 5, 10, 3, 250, 200),
    # Mumbai simulated routes
    SimulatedService("MUM:WR_FAST", "mumbai", "train", "MUM:S_AND", "MUM:S_DAD", 20, 12500, 6, 3, 6, 1, 300, 250),
    SimulatedService("MUM:WR_SLOW", "mumbai", "train", "MUM:S_AND", "MUM:S_CSMT", 40, 22400, 8, 5, 15, 1, 300, 300),
    SimulatedService("MUM:METRO_L1", "mumbai", "metro", "MUM:S_AND", "MUM:S_GHK", 21, 11400, 5, 4, 12, 1, 250, 250),
    SimulatedService("MUM:BEST_354", "mumbai", "bus", "MUM:S_BND", "MUM:S_DAD", 28, 7200, 10, 6, 18, 5, 300, 950),
    SimulatedService("MUM:BEST_88", "mumbai", "bus", "MUM:S_DAD", "MUM:S_CSMT", 34, 10800, 11, 5, 22, 6, 250, 300),
    # Nashik simulated routes
    SimulatedService("NSK:CITILINC_101", "nashik", "bus", "NSK:S_CBS", "NSK:S_NRD", 26, 9800, 10, 4, 16, 4, 250, 300),
    SimulatedService("NSK:CITILINC_202", "nashik", "bus", "NSK:S_COL", "NSK:S_CBS", 18, 4600, 10, 5, 12, 3, 250, 200),
    SimulatedService("NSK:CITILINC_303", "nashik", "bus", "NSK:S_CBS", "NSK:S_PNC", 12, 2400, 8, 4, 8, 2, 200, 900),
)


# ---------------------------------------------------------------------------
# Geographic, Gazetteer & Simulated Geocoding Helpers
# ---------------------------------------------------------------------------


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Great-circle distance in whole meters."""
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def infer_city(coords: Coords) -> CityName:
    """Infer Pune, Mumbai, or Nashik from coordinates (nearest city center)."""
    centers: dict[CityName, tuple[float, float]] = {
        "pune": (18.5204, 73.8567),
        "mumbai": (19.0760, 72.8777),
        "nashik": (19.9975, 73.7898),
    }
    return min(
        centers,
        key=lambda city: haversine_m(coords.lat, coords.lon, centers[city][0], centers[city][1]),
    )


def _strip_location_affixes(query: str) -> str:
    cleaned = query.strip().lower()
    for prefix in ("near ", "around ", "at ", "to ", "from ", "के पास ", "जवळ "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    for suffix in (" जवळ", " के पास", " pass", " nearby"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
    return cleaned


def _all_searchable_places() -> list[tuple[PlaceMatch, tuple[str, ...]]]:
    entries: list[tuple[PlaceMatch, tuple[str, ...]]] = []
    for lm in LANDMARKS:
        entries.append(
            (
                PlaceMatch(
                    name=lm.name,
                    city=lm.city,
                    lat=lm.lat,
                    lon=lm.lon,
                    stop_id=lm.nearest_stop_id,
                    source="landmark",
                    match_type="exact",
                    score=1.0,
                    is_simulated=True,
                ),
                (lm.name.lower(), *(a.lower() for a in lm.aliases)),
            )
        )
    for stop in STOPS.values():
        # Include clean stop name without parenthetical suffixes as an alias too
        short_name = stop.name.split("(", 1)[0].strip().lower()
        stop_aliases = (stop.name.lower(), short_name, stop.stop_id.lower())
        entries.append(
            (
                PlaceMatch(
                    name=stop.name,
                    city=stop.city,
                    lat=stop.lat,
                    lon=stop.lon,
                    stop_id=stop.stop_id,
                    source="stop",
                    match_type="exact",
                    score=1.0,
                    is_simulated=True,
                ),
                stop_aliases,
            )
        )
    return entries


def geocode_place(query: str, city_hint: CityName | None = None) -> GeocodeResult:
    """Resolve a place query against simulated LANDMARKS and STOPS with fuzzy and ambiguity checks."""
    cleaned = _strip_location_affixes(query)
    if not cleaned:
        return GeocodeResult(status="unresolved", is_simulated=True)

    entries = _all_searchable_places()

    def _filter_pool(items: list[tuple[PlaceMatch, tuple[str, ...]]]) -> list[tuple[PlaceMatch, tuple[str, ...]]]:
        if city_hint is None:
            return items
        hinted = [entry for entry in items if entry[0].city == city_hint]
        return hinted or items

    pool = _filter_pool(entries)

    # 1. Ambiguous generic terms (e.g. "station", "metro", "chowk") without a specific name
    if cleaned in GENERIC_AMBIGUOUS_TOKENS:
        matches = [
            PlaceMatch(
                name=pm.name,
                city=pm.city,
                lat=pm.lat,
                lon=pm.lon,
                stop_id=pm.stop_id,
                source=pm.source,
                match_type="alias",
                score=0.6,
                is_simulated=True,
            )
            for pm, aliases in pool
            if any(cleaned in a for a in aliases)
        ]
        if len(matches) >= 2:
            return GeocodeResult(status="ambiguous", candidates=tuple(matches[:4]), is_simulated=True)

    # 2. Exact name or exact alias match (landmarks checked before stops)
    for check_pool in (pool, entries):
        exact_hits: list[PlaceMatch] = []
        for pm, aliases in check_pool:
            if cleaned == pm.name.lower():
                exact_hits.append(pm)
            elif cleaned in aliases:
                exact_hits.append(
                    PlaceMatch(
                        name=pm.name,
                        city=pm.city,
                        lat=pm.lat,
                        lon=pm.lon,
                        stop_id=pm.stop_id,
                        source=pm.source,
                        match_type="alias",
                        score=0.98,
                        is_simulated=True,
                    )
                )
        if exact_hits:
            # Prefer landmarks over stops on same location, and check distinct names
            distinct_names = {h.name for h in exact_hits}
            if len(distinct_names) == 1 or exact_hits[0].source == "landmark":
                return GeocodeResult(status="resolved", place=exact_hits[0], is_simulated=True)
            return GeocodeResult(status="ambiguous", candidates=tuple(exact_hits[:4]), is_simulated=True)

    # 3. Multi-word substring alias/stop containment (longest match wins)
    sub_hits: list[tuple[int, PlaceMatch]] = []
    for pm, aliases in pool:
        for alias in aliases:
            if len(alias) >= 4 and alias in cleaned:
                sub_hits.append(
                    (
                        len(alias),
                        PlaceMatch(
                            name=pm.name,
                            city=pm.city,
                            lat=pm.lat,
                            lon=pm.lon,
                            stop_id=pm.stop_id,
                            source=pm.source,
                            match_type="alias",
                            score=0.92,
                            is_simulated=True,
                        ),
                    )
                )
    if sub_hits:
        sub_hits.sort(key=lambda pair: pair[0], reverse=True)
        top_len = sub_hits[0][0]
        top_matches = [pm for ln, pm in sub_hits if ln == top_len]
        distinct = {m.name: m for m in top_matches}
        if len(distinct) == 1:
            return GeocodeResult(status="resolved", place=next(iter(distinct.values())), is_simulated=True)
        # If landmark & stop represent different places at equal match length, mark ambiguous
        return GeocodeResult(
            status="ambiguous",
            candidates=tuple(list(distinct.values())[:4]),
            is_simulated=True,
        )

    # 4. Partial containment check for short generic words (e.g. "gate", "hub")
    partial_hits = [
        PlaceMatch(
            name=pm.name,
            city=pm.city,
            lat=pm.lat,
            lon=pm.lon,
            stop_id=pm.stop_id,
            source=pm.source,
            match_type="alias",
            score=0.65,
            is_simulated=True,
        )
        for pm, aliases in pool
        if len(cleaned) >= 4 and any(cleaned in a for a in aliases)
    ]
    distinct_partial = {m.name: m for m in partial_hits}
    if len(distinct_partial) >= 2:
        return GeocodeResult(
            status="ambiguous",
            candidates=tuple(list(distinct_partial.values())[:4]),
            is_simulated=True,
        )
    if len(distinct_partial) == 1:
        return GeocodeResult(status="resolved", place=next(iter(distinct_partial.values())), is_simulated=True)

    # 5. Fuzzy matching for minor spelling variations (e.g., "Hinjewdi", "Shvajinagar", "Andhri")
    fuzzy_scored: list[tuple[float, PlaceMatch]] = []
    for pm, aliases in pool:
        best_ratio = 0.0
        for alias in aliases:
            if len(alias) < 3:
                continue
            ratio = difflib.SequenceMatcher(None, cleaned, alias).ratio()
            best_ratio = max(best_ratio, ratio)
        if best_ratio >= 0.78:
            fuzzy_scored.append(
                (
                    best_ratio,
                    PlaceMatch(
                        name=pm.name,
                        city=pm.city,
                        lat=pm.lat,
                        lon=pm.lon,
                        stop_id=pm.stop_id,
                        source=pm.source,
                        match_type="fuzzy",
                        score=round(best_ratio, 3),
                        is_simulated=True,
                    ),
                )
            )

    if fuzzy_scored:
        fuzzy_scored.sort(key=lambda pair: pair[0], reverse=True)
        best_score, best_match = fuzzy_scored[0]
        close_others = [
            pm
            for sc, pm in fuzzy_scored[1:]
            if pm.name != best_match.name and (best_score - sc) <= 0.04 and sc >= 0.78
        ]
        if close_others:
            return GeocodeResult(
                status="ambiguous",
                candidates=(best_match, *close_others[:3]),
                is_simulated=True,
            )
        return GeocodeResult(status="resolved", place=best_match, is_simulated=True)

    return GeocodeResult(status="unresolved", is_simulated=True)


def find_places_in_text(text: str, city_hint: CityName | None = None) -> list[tuple[int, PlaceMatch]]:
    """Find matching landmarks and stops in text ordered by appearance index."""
    lowered = text.lower()
    raw_matches: list[tuple[int, int, int, int, PlaceMatch]] = []
    for pm, aliases in _all_searchable_places():
        best_idx: int | None = None
        best_len = 0
        for alias in aliases:
            if len(alias) < 2:
                continue
            idx = lowered.find(alias)
            if idx != -1 and (
                best_idx is None or idx < best_idx or (idx == best_idx and len(alias) > best_len)
            ):
                best_idx = idx
                best_len = len(alias)
        if best_idx is not None:
            city_prio = 0 if (city_hint is None or pm.city == city_hint) else 1
            src_prio = 0 if pm.source == "landmark" else 1
            raw_matches.append((best_idx, city_prio, src_prio, -best_len, pm))

    raw_matches.sort(key=lambda item: (item[0], item[1], item[2], item[3]))

    filtered: list[tuple[int, PlaceMatch]] = []
    occupied_spans: list[tuple[int, int]] = []
    for idx, _c_prio, _s_prio, neg_len, pm in raw_matches:
        end = idx + (-neg_len)
        if any(idx >= s and end <= e for s, e in occupied_spans):
            continue
        occupied_spans.append((idx, end))
        filtered.append((idx, pm))
    return filtered


def find_landmark_in_text(text: str, city_hint: CityName | None = None) -> list[tuple[int, Landmark]]:
    """Find matching landmarks ordered by appearance index (backward-compatible helper)."""
    lm_by_name = {lm.name: lm for lm in LANDMARKS}
    results: list[tuple[int, Landmark]] = []
    for idx, pm in find_places_in_text(text, city_hint=city_hint):
        if pm.source == "landmark" and pm.name in lm_by_name:
            results.append((idx, lm_by_name[pm.name]))
    return results


def resolve_landmark(query: str, city_hint: CityName | None = None) -> Landmark | None:
    """Resolve a place name or 'near <landmark>' phrase to a simulated Landmark."""
    res = geocode_place(query, city_hint=city_hint)
    if res.status == "resolved" and res.place is not None:
        for lm in LANDMARKS:
            if lm.name == res.place.name:
                return lm
    return None


def nearest_stop(coords: Coords, city: CityName, allowed_modes: set[TravelMode] | None = None) -> Stop:
    """Return nearest simulated stop in the specified city."""
    city_stops = [s for s in STOPS.values() if s.city == city]
    if allowed_modes:
        filtered = [s for s in city_stops if any(m in allowed_modes for m in s.modes)]
        if filtered:
            city_stops = filtered
    return min(city_stops, key=lambda s: haversine_m(coords.lat, coords.lon, s.lat, s.lon))


def ensure_ist(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=IST)
