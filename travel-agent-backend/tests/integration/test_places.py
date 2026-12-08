"""Gazetteer search and GET /v1/places/suggest against the docker PostGIS.

Each test loads the seed CSV inside a transaction that is rolled back afterwards, so the tests
neither need nor change the dev database's gazetteer. The API runs in-process on the same event
loop (httpx ASGITransport) with the session, user, Redis and geocoder overridden.
Skipped when Postgres is not reachable.
"""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_redis
from app.api.routes_places import get_geocoder
from app.clients.geocoder_client import GeocoderClient
from app.core.config import Settings
from app.data import db, gazetteer
from app.data.models import User
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from load_gazetteer import read_csv  # noqa: E402

SEED, _ = read_csv(ROOT / "data" / "gazetteer_pune_seed.csv")


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """A session on one connection whose outer transaction is always rolled back."""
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


async def names(session: AsyncSession, q: str, **kw: Any) -> list[str]:
    return [h.name_en for h in await gazetteer.search(session, q, **kw)]


# --------------------------------------------------------------------------- search


async def test_exact_match_comes_first(session: AsyncSession) -> None:
    hits = await gazetteer.search(session, "swargate")
    assert hits[0].name_en == "Swargate" and hits[0].exact


async def test_typo_match(session: AsyncSession) -> None:
    found = await names(session, "hinjewdi")
    assert found[:3] == ["Hinjewadi Phase 1", "Hinjewadi Phase 2", "Hinjewadi Phase 3"]


async def test_nearby_place_wins_a_tie(session: AsyncSession) -> None:
    near_phase_3 = {"lat": 18.5880, "lon": 73.6880}
    assert (await names(session, "hinjewdi", **near_phase_3))[0] == "Hinjewadi Phase 3"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("बाणेर", "Baner"),  # Marathi name
        ("बानेर", "Baner"),  # Hindi spelling
        ("स्वारगेट", "Swargate"),
        ("शनिवारवाडा", "Shaniwar Wada"),
        ("विद्यापीठ", "Savitribai Phule Pune University"),  # part of the Marathi name
        ("दगडुशेठ", "Shreemant Dagdusheth Halwai Ganpati Temple"),  # Marathi typo
    ],
)
async def test_marathi_and_hindi_names_match(
    session: AsyncSession, query: str, expected: str
) -> None:
    assert (await names(session, query))[0] == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Swargate ST stand", "Swargate"),
        ("pune railway station", "Pune Railway Station"),
        ("PNQ", "Pune Airport"),
        ("SPPU", "Savitribai Phule Pune University"),
    ],
)
async def test_alias_match(session: AsyncSession, query: str, expected: str) -> None:
    hits = await gazetteer.search(session, query)
    assert hits[0].name_en == expected and hits[0].exact


async def test_partial_words_suggest_while_typing(session: AsyncSession) -> None:
    assert (await names(session, "dagdu"))[0] == "Shreemant Dagdusheth Halwai Ganpati Temple"
    assert (await names(session, "swar"))[0] == "Swargate"


async def test_nonsense_and_other_cities_find_nothing(session: AsyncSession) -> None:
    assert await names(session, "xyzzy qwerty") == []
    assert await names(session, "hinjewadi", city="mumbai") == []
    assert await names(session, "   ") == []


async def test_upsert_is_safe_to_rerun(session: AsyncSession) -> None:
    assert await gazetteer.upsert(session, SEED) == (0, len(SEED))  # all updates, no inserts


# --------------------------------------------------------------------------- API


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttl: dict[str, int | None] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key], self.ttl[key] = value, ex


class FakeNominatim:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(dict(request.url.params))
        assert request.headers["user-agent"].startswith("travel-agent-backend")
        return httpx.Response(
            200,
            json=[
                {
                    "name": "Sinhagad Fort Parking",
                    "lat": "18.45",
                    "lon": "73.80",
                    "type": "parking",
                },
                {"name": "Somewhere in Delhi", "lat": "28.61", "lon": "77.21", "type": "city"},
            ],
        )


def make_api(session: AsyncSession, **settings: Any) -> tuple[httpx.AsyncClient, Any]:
    cfg = Settings(**settings)
    app = create_app(cfg)
    redis, nominatim = FakeRedis(), FakeNominatim()
    geocoder = GeocoderClient(settings=cfg, transport=httpx.MockTransport(nominatim))
    app.dependency_overrides.update(
        {
            db.get_session: lambda: session,
            get_current_user: lambda: User(id="u_test", phone_hash="h"),
            get_redis: lambda: redis,
            get_geocoder: lambda: geocoder,
        }
    )
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, (redis, nominatim)


async def test_suggest_returns_names_in_the_requested_language(session: AsyncSession) -> None:
    api, _ = make_api(session)
    async with api:
        r = await api.get("/v1/places/suggest", params={"q": "baner", "lang": "mr"})
    assert r.status_code == 200, r.text
    first = r.json()["suggestions"][0]
    assert first == {"name": "बाणेर", "name_en": "Baner", "lat": 18.559, "lon": 73.7868,
                     "kind": "area", "city": "pune", "source": "gazetteer"}  # fmt: skip


async def test_suggest_without_the_flag_never_calls_the_geocoder(session: AsyncSession) -> None:
    api, (redis, nominatim) = make_api(session, geocoder_enabled=False)
    async with api:
        r = await api.get("/v1/places/suggest", params={"q": "sinhagad fort parking"})
    assert r.json()["suggestions"] == []
    assert nominatim.calls == [] and redis.store == {}


async def test_geocoder_fallback_is_cached_for_24_h(session: AsyncSession) -> None:
    api, (redis, nominatim) = make_api(session, geocoder_enabled=True)
    params = {"q": "Sinhagad  Fort Parking", "lat": "18.52", "lon": "73.85"}
    async with api:
        first = (await api.get("/v1/places/suggest", params=params)).json()
        again = (await api.get("/v1/places/suggest", params=params)).json()
    assert first == again
    assert [(s["name"], s["source"], s["city"]) for s in first["suggestions"]] == [
        ("Sinhagad Fort Parking", "geocoder", "pune")  # the Delhi result is outside the city
    ]
    assert len(nominatim.calls) == 1  # the second answer came from Redis
    assert nominatim.calls[0]["bounded"] == "1"  # searched inside Pune's box only
    (key,) = redis.store
    assert key == "geocode:pune:en:sinhagad fort parking"
    assert redis.ttl[key] == 24 * 3600
    assert json.loads(redis.store[key])[0]["name"] == "Sinhagad Fort Parking"


async def test_gazetteer_hits_skip_the_geocoder(session: AsyncSession) -> None:
    api, (_, nominatim) = make_api(session, geocoder_enabled=True)
    async with api:
        r = await api.get("/v1/places/suggest", params={"q": "swargate"})
    assert r.json()["suggestions"][0]["source"] == "gazetteer"
    assert nominatim.calls == []


async def test_suggest_validates_its_parameters(session: AsyncSession) -> None:
    api, _ = make_api(session)
    async with api:
        short = await api.get("/v1/places/suggest", params={"q": "s"})
        half = await api.get("/v1/places/suggest", params={"q": "swargate", "lat": "18.5"})
        lang = await api.get("/v1/places/suggest", params={"q": "swargate", "lang": "fr"})
    assert short.status_code == 200 and short.json()["suggestions"] == []
    assert half.status_code == 422
    assert lang.status_code == 422
