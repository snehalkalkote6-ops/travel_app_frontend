"""Alembic migrations: one linear chain to a single head (no database), and on the docker
Postgres the schema of the latest revisions (fare_rules columns C5, osm_walkways B3)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.core.config import Settings
from app.data import db

ROOT = Path(__file__).resolve().parents[2]


def test_migrations_form_one_chain_with_a_single_head() -> None:
    scripts = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert scripts.get_heads() == ["0005"]
    chain = [rev.revision for rev in scripts.walk_revisions("base", "0005")]
    assert chain == ["0005", "0004", "0003", "0002", "0001"]


async def test_head_schema_has_the_fare_fields_and_the_walkways_table() -> None:
    engine = db.make_engine(Settings().database_url, pooled=False)
    try:
        check = await db.check_postgres(engine)
        if not check.ok:
            pytest.skip(f"docker Postgres not reachable: {check.error}")
        async with engine.connect() as conn:
            version = await conn.scalar(text("select version_num from alembic_version"))
            if version != "0005":
                pytest.skip(f"database at revision {version}: python -m alembic upgrade head")
            columns = {
                row[0]: row[1]
                for row in await conn.execute(
                    text(
                        "select column_name, is_nullable from information_schema.columns "
                        "where table_name = 'fare_rules'"
                    )
                )
            }
            assert columns["included_km"] == "YES" and columns["max_fare"] == "YES"
            walkways = {
                row[0]: row[1]
                for row in await conn.execute(
                    text(
                        "select column_name, udt_name from information_schema.columns "
                        "where table_name = 'osm_walkways'"
                    )
                )
            }
            assert walkways == {"id": "int8", "osm_id": "int8", "tags": "jsonb", "geom": "geometry"}
            journey_type = await conn.scalar(
                text(
                    "select udt_name from information_schema.columns "
                    "where table_name = 'bookings' and column_name = 'journey'"
                )
            )
            assert journey_type == "jsonb"  # 0004: the booked journey outlives the 24 h plan
            indexes = {
                row[0]
                for row in await conn.execute(
                    text("select indexname from pg_indexes where tablename = 'osm_walkways'")
                )
            }
            assert {"ix_osm_walkways_geom", "ix_osm_walkways_osm_id"} <= indexes
    finally:
        await engine.dispose()
