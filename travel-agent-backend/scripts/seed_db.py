"""Seed the local database for the demo (Backend Guide section 18: "seed working").

    python -m alembic upgrade head
    python scripts/seed_db.py            # or: .\\tasks.ps1 seed  /  make seed

What it does, each step only when needed (safe to re-run):
1. Demo user: phone +91 99999 99999 (stored as phone_hash only) with default preferences, so
   the demo login (DEMO_MODE=true, OTP 123456) and scripts/run_demo.py work on a fresh database.
2. Gazetteer: data/gazetteer_pune_seed.csv when the gazetteer table is empty
   (scripts/load_gazetteer.py).
3. GTFS: routing/demo_pune_gtfs.zip into stops and routes when the stops table is empty
   (scripts/load_gtfs.py); the zip is generated first with scripts/make_demo_gtfs.py when it is
   missing. The same zip is what the OTP graph is built from (routing/README.md).
4. Headways: computed from that zip when the headways table is empty (scripts/build_headways.py).

Fare rules and holidays are not seeded: the fare stub carries its own tariff table until
scripts/load_fares.py exists. Exit code 0 when everything is in place.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))  # the sibling loaders, as plain modules

import build_headways  # noqa: E402
import load_gazetteer  # noqa: E402
import load_gtfs  # noqa: E402
import make_demo_gtfs  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.security import new_user_id, phone_hash  # noqa: E402
from app.data import db  # noqa: E402
from app.data.models import GazetteerEntry, Headway, Stop, User, UserPreferences  # noqa: E402
from app.schemas.common import City  # noqa: E402

DEMO_PHONE = "+919999999999"
DEMO_USER_ID = "u_demo"
GAZETTEER_SEED = ROOT / "data" / "gazetteer_pune_seed.csv"
DEMO_GTFS = ROOT / "routing" / "demo_pune_gtfs.zip"
CITY = City.pune


@dataclass
class Report:
    user: str  # created | exists
    gazetteer: str  # loaded | kept (n rows)
    gtfs: str
    headways: str


async def ensure_demo_user(settings: Settings) -> str:
    digest = phone_hash(DEMO_PHONE, settings)
    engine = db.make_engine(settings.database_url, pooled=False)
    try:
        async with db.make_sessionmaker(engine)() as session, session.begin():
            user = await session.scalar(select(User).where(User.phone_hash == digest))
            if user is not None:
                if await session.get(UserPreferences, user.id) is None:
                    session.add(UserPreferences(user_id=user.id))
                return "exists"
            taken = await session.get(User, DEMO_USER_ID) is not None
            user_id = new_user_id() if taken else DEMO_USER_ID
            session.add(User(id=user_id, phone_hash=digest, language="en"))
            session.add(UserPreferences(user_id=user_id))
            return "created"
    finally:
        await engine.dispose()


async def row_counts(settings: Settings) -> dict[str, int]:
    engine = db.make_engine(settings.database_url, pooled=False)
    try:
        async with engine.connect() as conn:
            counts = {}
            for name, table in (
                ("gazetteer", GazetteerEntry),
                ("stops", Stop),
                ("headways", Headway),
            ):
                counts[name] = int(await conn.scalar(select(func.count()).select_from(table)) or 0)
            return counts
    finally:
        await engine.dispose()


async def seed(settings: Settings | None = None) -> Report:
    cfg = settings or get_settings()
    user = await ensure_demo_user(cfg)
    counts = await row_counts(cfg)

    if counts["gazetteer"]:
        gazetteer = f"kept ({counts['gazetteer']} rows)"
    else:
        await load_gazetteer.load(GAZETTEER_SEED)
        gazetteer = "loaded"

    if counts["stops"]:
        gtfs = f"kept ({counts['stops']} stops)"
    else:
        if not DEMO_GTFS.exists():
            make_demo_gtfs.main(["--out", str(DEMO_GTFS)])
        await load_gtfs.load(DEMO_GTFS, CITY)
        gtfs = "loaded"

    if counts["headways"]:
        headways = f"kept ({counts['headways']} rows)"
    elif DEMO_GTFS.exists():
        await build_headways.build(DEMO_GTFS, CITY)
        headways = "built"
    else:
        headways = "skipped (no GTFS zip)"
    return Report(user, gazetteer, gtfs, headways)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the demo user, gazetteer, GTFS, headways.")
    parser.parse_args(argv)
    cfg = get_settings()
    report = asyncio.run(seed(cfg))
    print(f"demo user {DEMO_PHONE} (OTP {cfg.demo_otp} with DEMO_MODE=true): {report.user}")
    print(f"gazetteer: {report.gazetteer}")
    print(f"gtfs stops/routes: {report.gtfs}")
    print(f"headways: {report.headways}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
