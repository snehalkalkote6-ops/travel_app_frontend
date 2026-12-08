"""Accessibility of the first and last walk: step_free and footpath_quality (Agent 4, step 2).

Source: OSM ways with their tags in PostGIS, table osm_walkways(tags jsonb, geom LineString 4326),
created by migration 0003 and filled later from the D3 OSM extract. While it is empty every walk
comes back as UNKNOWN: step_free false, footpath_quality fair, is_known false. The defaults are
conservative on purpose: the app must never call a walk step-free without evidence.

How it works once tags are loaded
- load_accessibility() runs ONE query for all walk segments of the request: for each segment
  (straight line start -> end), the tags of every way within NEAR_M metres. The GiST index on
  geom narrows the ways first (bounding boxes), the exact metre test runs only on those. While
  the table is empty (today) the query is skipped altogether.
- classify() turns those tags into the two fields with plain rules:
    step_free false if any way is steps (highway=steps), has a raised kerb, step_count > 0,
              or wheelchair=no; true otherwise.
    footpath_quality per way, worst one wins (Backend Guide 10.3: footpath is the worst leg):
      good  footway / pedestrian / path / steps, a mapped sidewalk, or a living street; paved
            (steps already make step_free false; they do not lower the footpath too)
      poor  unpaved surface, or a main road (trunk, primary, secondary) with sidewalk=no
      fair  anything else
  A segment with no ways nearby stays UNKNOWN.

The lookup is async (PostGIS) and done once before run(); run() itself stays synchronous and
receives the finished {segment_key: Accessibility} map.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.common import Accessibility, Coordinates, FootpathQuality

TABLE = "osm_walkways"
NEAR_M = 25.0  # a way this close to the walk line counts as part of the walk

UNKNOWN = Accessibility(step_free=False, footpath_quality="fair", is_known=False)

UNPAVED = frozenset(
    {"unpaved", "gravel", "fine_gravel", "dirt", "earth", "ground", "grass", "mud", "sand"}
)
FOOT_WAYS = frozenset({"footway", "pedestrian", "path", "living_street", "steps"})
MAIN_ROADS = frozenset({"trunk", "primary", "secondary", "trunk_link", "primary_link"})
SIDEWALK_YES = frozenset({"both", "left", "right", "separate", "yes"})
QUALITY_ORDER: dict[FootpathQuality, int] = {"good": 0, "fair": 1, "poor": 2}

Segment = tuple[Coordinates, Coordinates]


def segment_key(start: Coordinates, end: Coordinates) -> str:
    """Stable key for a walk, rounded to ~11 m so the same walk in two journeys matches."""
    return f"{start.lat:.4f},{start.lon:.4f}>{end.lat:.4f},{end.lon:.4f}"


# --------------------------------------------------------------------------- rules


def _has_step(tags: Mapping[str, str]) -> bool:
    try:
        steps = int(tags.get("step_count", "0") or 0)
    except ValueError:
        steps = 0
    return (
        tags.get("highway") == "steps"
        or tags.get("kerb") == "raised"
        or tags.get("wheelchair") == "no"
        or steps > 0
    )


def way_quality(tags: Mapping[str, str]) -> FootpathQuality:
    highway = tags.get("highway", "")
    if tags.get("surface", "") in UNPAVED:
        return "poor"
    if highway in MAIN_ROADS and tags.get("sidewalk") == "no":
        return "poor"
    if (
        highway in FOOT_WAYS
        or tags.get("footway") == "sidewalk"
        or tags.get("sidewalk") in SIDEWALK_YES
    ):
        return "good"
    return "fair"


def classify(ways: Sequence[Mapping[str, str]]) -> Accessibility:
    """Tags of the ways along one walk -> Accessibility; no ways means UNKNOWN."""
    if not ways:
        return UNKNOWN
    worst = max((way_quality(t) for t in ways), key=QUALITY_ORDER.__getitem__)
    return Accessibility(
        step_free=not any(_has_step(t) for t in ways), footpath_quality=worst, is_known=True
    )


# --------------------------------------------------------------------------- PostGIS

# Index pre-filter margin in degrees. ST_DWithin on geography (metres) cannot use the GiST index
# on the geometry column, so the join first keeps only ways whose bounding box touches the walk
# line's box grown by NEAR_DEG (`&&` uses ix_osm_walkways_geom), then applies the exact metre
# test. 1 degree of longitude is >= 80 km up to latitude 44, so NEAR_M / 80 km always covers
# NEAR_M (India is 8-37 N). Without the pre-filter the planner costs a full nested-loop scan at
# ~1e6, past Postgres's JIT thresholds: 100-550 ms of LLVM compiling on an EMPTY table.
NEAR_DEG = NEAR_M / 80_000.0

_QUERY = text(
    f"""
    WITH s AS (
      SELECT key,
             ST_SetSRID(ST_MakeLine(ST_MakePoint(lon1, lat1), ST_MakePoint(lon2, lat2)), 4326)
               AS line
      FROM jsonb_to_recordset(:segments) AS r(key text, lon1 float8, lat1 float8,
                                              lon2 float8, lat2 float8)
    )
    SELECT s.key, w.tags
    FROM s
    JOIN {TABLE} AS w
      ON w.geom && ST_Expand(s.line, :near_deg)
     AND ST_DWithin(w.geom::geography, s.line::geography, :near_m)
    """
).bindparams(bindparam("segments", type_=JSONB))


async def tags_loaded(session: AsyncSession) -> bool:
    """True when the table exists AND holds at least one way (empty = nothing to look up)."""
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        return False
    exists = await session.scalar(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": TABLE})
    if not exists:
        return False
    return bool(await session.scalar(text(f"SELECT EXISTS (SELECT 1 FROM {TABLE})")))


async def load_accessibility(
    session: AsyncSession, segments: Iterable[Segment]
) -> dict[str, Accessibility]:
    """{segment_key: Accessibility} for every segment, in one query. Unknown when no tags."""
    unique = {segment_key(a, b): (a, b) for a, b in segments}
    if not unique or not await tags_loaded(session):
        return dict.fromkeys(unique, UNKNOWN)
    payload = [
        {"key": k, "lon1": a.lon, "lat1": a.lat, "lon2": b.lon, "lat2": b.lat}
        for k, (a, b) in unique.items()
    ]
    rows = await session.execute(
        _QUERY, {"segments": payload, "near_m": NEAR_M, "near_deg": NEAR_DEG}
    )
    ways: dict[str, list[dict[str, Any]]] = {k: [] for k in unique}
    for key, tags in rows:
        ways[key].append({str(k): str(v) for k, v in (tags or {}).items()})
    return {k: classify(w) for k, w in ways.items()}
