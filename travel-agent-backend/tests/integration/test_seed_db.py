"""scripts/seed_db.py on the docker Postgres: creates the demo user once, keeps loaded tables.

Skipped when Postgres is not reachable. On a seeded database (the usual case here) the gazetteer,
GTFS and headway steps report "kept"; on an empty one they load the seed files. Either way the
script is idempotent: a second run changes nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.security import phone_hash
from app.data import db
from app.data.models import GazetteerEntry, Stop, User, UserPreferences

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import seed_db  # noqa: E402

SETTINGS = Settings()


async def _counts() -> tuple[int, int, int]:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    try:
        async with engine.connect() as conn:
            users = await conn.scalar(select(func.count()).select_from(User))
            stops = await conn.scalar(select(func.count()).select_from(Stop))
            places = await conn.scalar(select(func.count()).select_from(GazetteerEntry))
    finally:
        await engine.dispose()
    return int(users or 0), int(stops or 0), int(places or 0)


async def test_seed_is_idempotent_and_creates_the_demo_user() -> None:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    await engine.dispose()
    if not check.ok:
        pytest.skip(f"docker Postgres not reachable: {check.error}")

    first = await seed_db.seed(SETTINGS)
    after_first = await _counts()
    second = await seed_db.seed(SETTINGS)
    after_second = await _counts()

    assert second.user == "exists"
    assert first.user in ("created", "exists")
    assert after_first == after_second  # nothing added by the second run
    assert after_second[1] > 0 and after_second[2] > 0  # GTFS and gazetteer present
    assert second.gtfs.startswith("kept") and second.gazetteer.startswith("kept")

    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    try:
        async with db.make_sessionmaker(engine)() as session:
            user = await session.scalar(
                select(User).where(User.phone_hash == phone_hash(seed_db.DEMO_PHONE, SETTINGS))
            )
            assert user is not None
            assert await session.get(UserPreferences, user.id) is not None
    finally:
        await engine.dispose()
