"""The model cache with the real docker Redis, the whole orchestrator, and the warm-up job.

Redis: the docker Redis, but database 15 (flushed per test) so the dev cache in database 0
is never touched. The ML server is a MockTransport running the stub maths under a "real"
model_version. The warm-up test also needs docker Postgres (demo headways) and OTP.
Each test skips when its service is not running.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import redis

from app.agents.orchestrator import Budgets, Deps, run
from app.agents.scoring import warm_cache
from app.clients.model_client import ModelClient
from app.clients.routing_client import RoutingClient
from app.core.config import MODEL_NAMES, Settings
from app.data import db
from app.data.model_cache import CROWD_TTL_S, ModelCache, crowd_key, flush_model_answers
from app.schemas.common import IST
from app.schemas.request import PlanRequest
from app.stubs import STUBS
from app.utils.polyline import decode_polyline, encode_polyline
from tests.otp_fakes import HINJEWADI, SWARGATE, FakeOtp, plan_body, street_itinerary, ts

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import flush_model_cache  # noqa: E402

OTP_FIXTURE = ROOT / "tests" / "fixtures" / "otp" / "plan_bus_hinjewadi_swargate.json"
SETTINGS = Settings()
TEST_DB = 15
REAL = {"crowd": "crowd-v1.0.0-lgbm", "safety": "safety-v1.0.0-gbm"}
GENEROUS = Budgets(
    conversation_s=10, route_planner_s=10, last_mile_scoring_s=10, next_bus_s=10, decision_s=10,
    display_s=10, deadline_s=60, total_s=120,
)  # fmt: skip


def cache_url() -> str:
    base = SETTINGS.redis_url.rsplit("/", 1)[0]
    return f"{base}/{TEST_DB}"


@pytest.fixture
def redis_db() -> Iterator[redis.Redis]:
    client = redis.Redis.from_url(cache_url(), socket_connect_timeout=1, decode_responses=True)
    try:
        client.ping()
    except redis.RedisError as exc:
        pytest.skip(f"docker Redis not reachable: {exc}")
    client.flushdb()
    yield client
    client.flushdb()
    client.close()


class FakeMl:
    def __init__(self) -> None:
        self.asked: dict[str, int] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        model = request.url.path.rsplit("/", 1)[-1]
        items = json.loads(request.content)["items"]
        self.asked[model] = self.asked.get(model, 0) + len(items)
        out = STUBS[model](items)
        for o in out:
            o["model_version"] = REAL.get(model, o["model_version"])
        return httpx.Response(200, json={"items": out})


def real_models(ml: FakeMl, cache: ModelCache | None) -> ModelClient:
    return ModelClient(
        settings=SETTINGS,
        base_url="http://ml.test",
        timeout_ms=2000,
        use_stub=dict.fromkeys(MODEL_NAMES, False),
        transport=httpx.MockTransport(ml),
        cache=cache,
        registry_path="",  # no registry.json: the version the server answers with is trusted
    )


def crowd_item(hm: str) -> dict[str, Any]:
    return {
        "city": "pune", "route_id": "PUN:125", "trip_id": None, "stop_id": "PUN:SWARGATE",
        "stop_sequence": 1, "stops_total": 12, "departure_time": f"2026-11-24T{hm}:00+05:30",
        "prev_bus_gap_min": 15.0, "next_bus_gap_min": 15.0, "live_delay_min": 0.0,
        "bus_type": None, "weather": None, "is_holiday": False, "event_flag": "none",
    }  # fmt: skip


# --------------------------------------------------------------------------- real Redis


def test_real_redis_hit_skips_the_model_call(redis_db: redis.Redis) -> None:
    ml = FakeMl()
    cache = ModelCache.from_url(cache_url(), timeout_ms=200)
    with real_models(ml, cache) as models:
        cold = models.predict("crowd", [crowd_item("08:05")])
        warm = models.predict("crowd", [crowd_item("08:50")])
    cache.close()
    assert ml.asked == {"crowd": 1}
    assert warm.cache_hits == 1 and warm.items == cold.items
    key = "crowd:PUN:125:PUN:SWARGATE:08:weekday"
    # cast: redis-py types every command as sync-or-async; this client is the sync one
    assert 0 < cast(int, redis_db.ttl(key)) <= CROWD_TTL_S
    stored = cast("str | None", redis_db.get(key))
    assert json.loads(stored or "{}")["model_version"] == REAL["crowd"]


# --------------------------------------------------------------------------- orchestrator


def bus_answer_with_geometry() -> tuple[dict[str, Any], list[list[tuple[float, float]]]]:
    """The recorded OTP BUS answer with a made-up street shape on every leg."""
    body = json.loads(OTP_FIXTURE.read_text(encoding="utf-8"))
    lines: list[list[tuple[float, float]]] = []
    for edge in body["data"]["planConnection"]["edges"]:
        for leg in edge["node"]["legs"]:
            a = (leg["from"]["lat"], leg["from"]["lon"])
            b = (leg["to"]["lat"], leg["to"]["lon"])
            mid = ((a[0] + b[0]) / 2 + 0.001, (a[1] + b[1]) / 2 - 0.001)
            leg["legGeometry"] = {"points": encode_polyline([a, mid, b])}
            lines.append([a, mid, b])
    return body, lines


def plan_request() -> PlanRequest:
    return PlanRequest.model_validate(
        {
            "request_id": "r_cache01",
            "input_type": "form",
            "now": ts("08:15"),
            "language_hint": "en",
            "form": {
                "origin": HINJEWADI.model_dump(),
                "destination": SWARGATE.model_dump(),
                "constraints": {"max_cost_inr": 100},
            },
        }
    )


async def plan_once(models: ModelClient, otp: FakeOtp) -> Any:
    deps = Deps(settings=SETTINGS, otp=otp.client(), models=models.for_request(), budgets=GENEROUS)
    try:
        return await run(plan_request(), deps=deps)
    finally:
        deps.otp.close()


async def test_second_plan_is_served_from_the_cache(redis_db: redis.Redis) -> None:
    bus, _ = bus_answer_with_geometry()
    otp = FakeOtp({"BUS": bus, "CAR": plan_body([street_itinerary("CAR", "08:16", "08:58")])})
    ml = FakeMl()
    cache = ModelCache.from_url(cache_url(), timeout_ms=200)
    models = real_models(ml, cache)
    try:
        cold = await plan_once(models, otp)
        asked_cold = dict(ml.asked)
        warm = await plan_once(models, otp)
    finally:
        models.close()
        cache.close()
    asked_warm = {m: ml.asked.get(m, 0) - asked_cold.get(m, 0) for m in ml.asked}

    assert cold.status == warm.status == "ok"
    assert asked_cold["crowd"] > 0 and asked_cold["safety"] > 0
    assert asked_warm.get("safety", 0) == 0  # every safety item came from Redis
    # Agent 6's per-trip crowd items bypass the cache by design; Agent 5's are all cached
    assert asked_warm.get("crowd", 0) < asked_cold["crowd"]
    assert redis_db.keys("crowd:*") and redis_db.keys("safety:*")
    # same answers, same model versions, same ranking
    for a, b in zip(cold.recommendations, warm.recommendations, strict=True):
        assert a.journey.journey_id == b.journey.journey_id
        assert a.metrics == b.metrics and a.model_versions == b.model_versions
    assert warm.recommendations[0].model_versions["crowd"] == REAL["crowd"]


async def test_redis_down_the_plan_still_succeeds() -> None:
    bus, _ = bus_answer_with_geometry()
    otp = FakeOtp({"BUS": bus})
    cache = ModelCache.from_url("redis://127.0.0.1:6390/0", timeout_ms=50)  # nobody listens
    models = real_models(FakeMl(), cache)
    try:
        response = await plan_once(models, otp)
    finally:
        models.close()
        cache.close()
    assert response.status == "ok" and response.recommendations
    assert "crowd_is_estimate" not in response.warnings  # the real model answered


async def test_response_polyline_follows_otp_geometry() -> None:
    bus, lines = bus_answer_with_geometry()
    otp = FakeOtp({"BUS": bus})
    models = real_models(FakeMl(), None)
    try:
        response = await plan_once(models, otp)
    finally:
        models.close()
    journey = response.recommendations[0].journey
    drawn = decode_polyline(journey.polyline or "")
    mids = {line[1] for line in lines}
    assert any(p in mids for p in drawn)  # OTP's shape points, not only stop-to-stop lines


# --------------------------------------------------------------------------- warm-up


async def test_warm_up_fills_crowd_and_safety_for_the_busiest_stops(redis_db: redis.Redis) -> None:
    engine = db.make_engine(SETTINGS.database_url, pooled=False)
    check = await db.check_postgres(engine)
    if not check.ok:
        await engine.dispose()
        pytest.skip(f"docker Postgres not reachable: {check.error}")
    otp = RoutingClient(settings=SETTINGS, timeout_ms=10000)
    try:
        otp.server_version()
    except Exception as exc:  # noqa: BLE001
        otp.close()
        await engine.dispose()
        pytest.skip(f"docker OTP not reachable: {exc}")

    ml = FakeMl()
    cache = ModelCache.from_url(cache_url(), timeout_ms=200)
    models = real_models(ml, cache)
    now = datetime(2026, 11, 24, 7, 50, tzinfo=IST)  # a Tuesday, before the 08:00 peak hour
    try:
        async with db.make_sessionmaker(engine)() as session:
            result = await warm_cache.run(session, models, otp, now=now, stops=5)
    finally:
        otp.close()
        await engine.dispose()
    if not result.crowd.get("pune"):
        models.close()
        cache.close()
        pytest.skip("no Pune headways loaded (run scripts/seed_db.py)")

    assert result.hour == datetime(2026, 11, 24, 8, 0, tzinfo=IST)
    safety_keys = cast(list[str], redis_db.keys("safety:*"))
    crowd_keys = cast(list[str], redis_db.keys("crowd:*"))
    assert len(safety_keys) == result.safety["pune"] <= 5
    assert all(k.endswith(":08") for k in safety_keys)
    assert len(crowd_keys) == result.crowd["pune"]
    assert all(k.endswith(":08:weekday") for k in crowd_keys)
    # B6: written "at 07:50" for 08:00-09:00, so they live 70 min, not 60
    assert all(CROWD_TTL_S < cast(int, redis_db.ttl(k)) <= 70 * 60 for k in crowd_keys)

    # a request in that hour for one of the warmed (route, stop) pairs is a cache hit
    _, route, route_n, stop, stop_n, _, _ = crowd_keys[0].split(":")
    item = crowd_item("08:40") | {"route_id": f"{route}:{route_n}", "stop_id": f"{stop}:{stop_n}"}
    assert crowd_key(item) == crowd_keys[0]
    asked = ml.asked.get("crowd", 0)
    res = models.predict("crowd", [item])
    models.close()
    cache.close()
    assert res.cache_hits == 1 and ml.asked.get("crowd", 0) == asked


async def test_warm_up_does_nothing_on_stubs(redis_db: redis.Redis) -> None:
    cache = ModelCache.from_url(cache_url(), timeout_ms=200)
    models = ModelClient(settings=SETTINGS, use_stub=dict.fromkeys(MODEL_NAMES, True), cache=cache)
    try:
        result = await warm_cache.run(
            None,  # type: ignore[arg-type]  # never reached: nothing to warm
            models,
            None,  # type: ignore[arg-type]
            now=datetime(2026, 11, 24, 7, 50, tzinfo=IST),
            stops=5,
        )
    finally:
        models.close()
        cache.close()
    assert result.total == 0 and redis_db.keys("*") == []


# --------------------------------------------------------------------------- flush (B7)


def test_flush_removes_only_crowd_and_safety_answers(redis_db: redis.Redis) -> None:
    for n in range(1200):  # more than one UNLINK batch
        redis_db.set(f"crowd:PUN:{n}:PUN:A:08:weekday", "{}")
    redis_db.set("safety:PUN:A:22", "{}")
    redis_db.set("weather:pune:2026-11-24T08", "{}")
    redis_db.set("partial:r_1", "{}")
    assert flush_model_answers(redis_db, ["safety"]) == {"safety": 1}
    assert flush_model_cache.main(["--redis-url", cache_url()]) == 0
    assert sorted(cast(list[str], redis_db.keys("*"))) == [
        "partial:r_1",
        "weather:pune:2026-11-24T08",
    ]
    with pytest.raises(ValueError, match="not cached"):
        flush_model_answers(redis_db, ["weather"])


def test_flush_says_so_when_redis_is_down(capsys: pytest.CaptureFixture[str]) -> None:
    assert flush_model_cache.main(["--redis-url", "redis://127.0.0.1:6390/0"]) == 1
    assert "flush failed" in capsys.readouterr().err
