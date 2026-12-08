"""Conversation agent against the REAL gazetteer (docker PostGIS), with a fake LLM.

The seed gazetteer is loaded inside a transaction that is rolled back afterwards (as in
test_places.py). Typos, landmark phrases and an ambiguous name go through the real trigram search.
Skipped when Postgres is not reachable.
"""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.conversation import run
from app.agents.conversation.geocode import SEARCH_LIMIT
from app.core.config import Settings
from app.data import db, gazetteer
from app.data.gazetteer import GazetteerHit
from app.schemas.common import City
from tests.unit.test_conversation import FakeLLM, said, text_request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from load_gazetteer import read_csv  # noqa: E402

SEED, _ = read_csv(ROOT / "data" / "gazetteer_pune_seed.csv")
SETTINGS = Settings(_env_file=None)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = db.make_engine(Settings().database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    async with engine.connect() as conn:
        outer = await conn.begin()
        s = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
        await gazetteer.upsert(s, SEED)
        try:
            yield s
        finally:
            await s.close()
            await outer.rollback()
    await engine.dispose()


def real_search(session: AsyncSession) -> Any:
    async def search(
        query: str, city: City | None, lat: float | None, lon: float | None
    ) -> list[GazetteerHit]:
        return await gazetteer.search(session, query, city=city, lat=lat, lon=lon,
                                      limit=SEARCH_LIMIT)  # fmt: skip

    return search


async def parse(session: AsyncSession, text: str, answer: dict[str, Any]) -> Any:
    return await run(text_request(text), settings=SETTINGS, llm=FakeLLM(answer),
                     search=real_search(session))  # fmt: skip


async def test_typo_place_names_resolve(session: AsyncSession) -> None:
    result = await parse(session, "from hinjewdi phase 1 to swargte by 9",
                         said("hinjewdi phase 1", "swargte", arrive_by="09:00"))  # fmt: skip
    p = result.parsed
    assert not p.needs_clarification
    assert (p.origin.name, p.destination.name) == ("Hinjewadi Phase 1", "Swargate")
    assert 0.5 <= p.confidence < 0.9  # fuzzy matches lower the confidence


async def test_landmark_phrase_resolves_to_the_landmark(session: AsyncSession) -> None:
    result = await parse(session, "from near Dagdusheth to COEP", said("near Dagdusheth", "COEP"))
    assert result.parsed.origin.name == "Shreemant Dagdusheth Halwai Ganpati Temple"
    assert result.parsed.destination.name == "COEP"


async def test_a_name_that_fits_three_places_is_asked(session: AsyncSession) -> None:
    result = await parse(session, "hinjewdi to COEP", said("hinjewdi", "COEP"))
    assert result.parsed.needs_clarification
    assert result.parsed.clarification_question.startswith("Did you mean Hinjewadi Phase")
