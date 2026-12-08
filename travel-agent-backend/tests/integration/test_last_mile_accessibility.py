"""accessibility.load_accessibility against the docker PostGIS.

Migration 0003 creates osm_walkways, but no OSM tags are loaded yet, so the real path today is
"no ways near the walk -> unknown". The tag path is exercised with a TEMPORARY osm_walkways table
(it shadows the real one for this session only and is gone afterwards). Skipped when Postgres is
not reachable.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.last_mile.accessibility import UNKNOWN, load_accessibility, segment_key
from app.core.config import Settings
from app.data import db
from app.schemas.common import Coordinates

STOP = Coordinates(lat=18.5018, lon=73.8636)
DEST = Coordinates(lat=18.5030, lon=73.8650)  # ~200 m walk
FAR_A = Coordinates(lat=18.6000, lon=73.7000)
FAR_B = Coordinates(lat=18.6010, lon=73.7010)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = db.make_engine(Settings().database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    try:
        async with db.make_sessionmaker(engine)() as s:
            yield s
            await s.rollback()
    finally:
        await engine.dispose()


async def test_without_osm_tags_near_the_walk_it_is_unknown(session: AsyncSession) -> None:
    result = await load_accessibility(session, [(STOP, DEST)])
    assert result == {segment_key(STOP, DEST): UNKNOWN}


async def test_tags_near_the_walk_decide_step_free_and_footpath(session: AsyncSession) -> None:
    await session.execute(
        text("CREATE TEMP TABLE osm_walkways (tags jsonb, geom geometry(LineString, 4326))")
    )
    await session.execute(
        text(
            """
            INSERT INTO osm_walkways VALUES
              ('{"highway": "footway", "surface": "asphalt"}',
               ST_GeomFromText('LINESTRING(73.8636 18.5019, 73.8650 18.5031)', 4326)),
              ('{"highway": "steps"}',
               ST_GeomFromText('LINESTRING(73.8643 18.5024, 73.8644 18.5025)', 4326)),
              ('{"highway": "primary", "sidewalk": "no"}',
               ST_GeomFromText('LINESTRING(73.9000 18.5500, 73.9100 18.5600)', 4326))
            """
        )
    )
    result = await load_accessibility(session, [(STOP, DEST), (FAR_A, FAR_B)])

    near = result[segment_key(STOP, DEST)]
    assert near.is_known and not near.step_free  # the steps are on the way
    assert near.footpath_quality == "good"  # the far primary road does not count
    assert result[segment_key(FAR_A, FAR_B)] == UNKNOWN  # nothing mapped there
