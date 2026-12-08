"""Redis access (redis.asyncio). The client lives on app.state like the database engine."""

from __future__ import annotations

import time
from typing import Any

import redis.asyncio as redis

from app.data.db import CheckResult, short_error


def make_redis(url: str) -> Any:
    if url.strip().lower().startswith("memory://"):
        from app.data.memory_redis import AsyncMemoryRedis

        return AsyncMemoryRedis(url)
    client: redis.Redis = redis.Redis.from_url(
        url, socket_connect_timeout=1.0, socket_timeout=1.0, decode_responses=True
    )
    return client


async def check_redis(client: redis.Redis) -> CheckResult:
    """PING; never raises."""
    started = time.perf_counter()
    try:
        await client.ping()
        return CheckResult(True, int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001 - health check reports, never raises
        return CheckResult(False, int((time.perf_counter() - started) * 1000), short_error(exc))
