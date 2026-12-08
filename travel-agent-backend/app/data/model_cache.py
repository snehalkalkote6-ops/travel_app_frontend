"""Redis cache for model answers and weather (Backend Guide section 5 keys, section 12 speed tip).

Keys and lifetimes, exactly as section 5:

    crowd:{route}:{stop}:{hour}:{daytype}   1 h   e.g. crowd:PUN:125:PUN:SWARGATE:08:weekday
    safety:{entity}:{hour}                  6 h   e.g. safety:PUN:SWARGATE:22
    weather:{city}:{hour}                   1 h   e.g. weather:pune:2026-11-24T08

- {hour} is the hour of day in IST (00-23) of the time the item is about (the bus's departure,
  the time at the stop). Crowd and safety are patterns of the hour of day, so the same key
  serves every day of that day type until it expires. Weather is an observation of one real
  hour, so its {hour} carries the date as well.
- {daytype} is weekday, saturday or sunday (the headways table's day types), or holiday.
- {entity} is the stop ID for a stop; a walk or road segment has no ID, so it is
  "seg:" + a short hash of its city and its points rounded to 4 decimals (~11 m).

What may be cached (cache_key returns None otherwise, and the caller skips the cache):
the key is coarser than the model input, so an item is cacheable only when everything the key
leaves out is "nothing special": no weather, no live delay and no event for crowd. The day an
input like rain or a live delay arrives, those items simply bypass the cache instead of being
served an answer computed for a dry, on-time hour.

ModelCache is synchronous (the model client runs in worker threads) and NEVER raises: any Redis
error, timeout or bad value counts as a miss, is logged, and Redis is then left alone for
HOLD_S seconds, because on this PC a connect to a closed local port waits for the full timeout
rather than being refused. So with Redis down a request pays at most one short timeout every
HOLD_S seconds and otherwise runs exactly as without a cache.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import redis

from app.core.config import Settings
from app.data.headways import day_type_for_weekday
from app.schemas.common import IST

log = logging.getLogger(__name__)

CROWD_TTL_S = 3600
SAFETY_TTL_S = 6 * 3600
WEATHER_TTL_S = 3600
MODEL_TTL_S: dict[str, int] = {"crowd": CROWD_TTL_S, "safety": SAFETY_TTL_S}  # cached models
HOLD_S = 30.0  # after a Redis failure: no Redis calls for this long

Item = Mapping[str, Any]


# --------------------------------------------------------------------------- keys


def _ist(value: str | datetime) -> datetime:
    when = datetime.fromisoformat(value) if isinstance(value, str) else value
    if when.tzinfo is None:
        raise ValueError("cache key times must be timezone-aware")
    return when.astimezone(IST)


def day_type(when: datetime, *, holiday: bool = False) -> str:
    """weekday | saturday | sunday | holiday for the {daytype} part of a crowd key."""
    return "holiday" if holiday else day_type_for_weekday(_ist(when).weekday())


def crowd_key(item: Item) -> str | None:
    if item.get("weather") is not None:
        return None
    if float(item.get("live_delay_min") or 0.0) != 0.0:
        return None
    if (item.get("event_flag") or "none") != "none":
        return None
    when = _ist(item["departure_time"])
    daytype = day_type(when, holiday=bool(item.get("is_holiday")))
    return f"crowd:{item['route_id']}:{item['stop_id']}:{when.hour:02d}:{daytype}"


def segment_entity(city: str, points: Sequence[Mapping[str, float]]) -> str:
    rounded = [[round(float(p["lat"]), 4), round(float(p["lon"]), 4)] for p in points]
    digest = hashlib.sha1(json.dumps([city, rounded]).encode(), usedforsecurity=False)
    return "seg:" + digest.hexdigest()[:16]


def safety_key(item: Item) -> str | None:
    if item.get("entity_type") == "stop" and item.get("entity_id"):
        entity = str(item["entity_id"])
    elif item.get("polyline"):
        entity = segment_entity(str(item["city"]), item["polyline"])
    else:
        return None
    return f"safety:{entity}:{_ist(item['time']).hour:02d}"


KEY_BUILDERS = {"crowd": crowd_key, "safety": safety_key}


def cache_key(model: str, item: Item) -> str | None:
    """The section 5 key for this model input, or None when the model or item is not cached."""
    builder = KEY_BUILDERS.get(model)
    if builder is None:
        return None
    try:
        return builder(item)
    except (KeyError, TypeError, ValueError) as exc:  # malformed input: the model will say so
        log.debug("no cache key for a %s item: %s", model, exc)
        return None


def weather_key(city: str, when: datetime) -> str:
    return f"weather:{city}:{_ist(when):%Y-%m-%dT%H}"


# --------------------------------------------------------------------------- the cache


class ModelCache:
    """JSON values in Redis with a TTL; every method swallows failures (see the module doc)."""

    def __init__(self, client: redis.Redis | None, *, hold_s: float = HOLD_S) -> None:
        self._client = client
        self._hold_s = hold_s
        self._held_until = 0.0  # perf_counter() until which Redis is not called

    @classmethod
    def from_url(cls, url: str, *, timeout_ms: int) -> ModelCache:
        if url.strip().lower().startswith("memory://"):
            from app.data.memory_redis import SyncMemoryRedis

            return cls(SyncMemoryRedis(url))  # type: ignore[arg-type]
        timeout = timeout_ms / 1000.0
        client = redis.Redis.from_url(
            url,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
            retry_on_timeout=False,
            decode_responses=True,
        )
        return cls(client)

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001, S110 - closing is best effort
                pass

    @property
    def available(self) -> bool:
        return self._client is not None and time.perf_counter() >= self._held_until

    def get_many(self, keys: Sequence[str]) -> list[dict[str, Any] | None]:
        """One MGET; a missing, unreadable or non-object value is None. All None on failure."""
        if not keys or not self.available or self._client is None:
            return [None] * len(keys)
        try:
            raw: list[Any] = self._client.mget(list(keys))  # type: ignore[assignment]  # sync
        except Exception as exc:  # noqa: BLE001 - a cache failure is a miss
            self._fail("read", exc)
            return [None] * len(keys)
        if len(raw) != len(keys):
            return [None] * len(keys)
        return [_load(value) for value in raw]

    def get(self, key: str) -> dict[str, Any] | None:
        return self.get_many([key])[0]

    def set_many(self, entries: Sequence[tuple[str, Mapping[str, Any], int]]) -> bool:
        """(key, value, ttl_s) each, in one pipeline round trip. False when nothing was stored."""
        if not entries or not self.available or self._client is None:
            return False
        try:
            pipe = self._client.pipeline(transaction=False)
            for key, value, ttl in entries:
                pipe.set(key, json.dumps(value, separators=(",", ":")), ex=ttl)
            pipe.execute()
        except Exception as exc:  # noqa: BLE001 - a cache failure never fails the caller
            self._fail("write", exc)
            return False
        return True

    def set(self, key: str, value: Mapping[str, Any], ttl_s: int) -> bool:
        return self.set_many([(key, value, ttl_s)])

    def _fail(self, what: str, exc: BaseException) -> None:
        self._held_until = time.perf_counter() + self._hold_s
        log.warning(
            "cache %s failed (%s: %s); no cache for the next %.0f s",
            what,
            type(exc).__name__,
            exc,
            self._hold_s,
        )


def flush_model_answers(
    client: redis.Redis, models: Sequence[str] = tuple(MODEL_TTL_S)
) -> dict[str, int]:
    """Delete every cached answer of `models` (crowd:*, safety:*); {model: keys deleted}.

    Run on a model switch or rollback (scripts/flush_model_cache.py, called by
    scripts/sync_models.ps1). Weather and every other key stay. Unlike ModelCache this RAISES on
    a Redis error: the operator must know the flush did not happen. SCAN, so Redis is never
    blocked; UNLINK in batches of 500.
    """
    deleted: dict[str, int] = {}
    for model in models:
        if model not in MODEL_TTL_S:
            raise ValueError(f"{model!r} is not cached; cached models: {sorted(MODEL_TTL_S)}")
        count, batch = 0, []
        for key in client.scan_iter(match=f"{model}:*", count=500):
            batch.append(key)
            if len(batch) >= 500:
                count += int(client.unlink(*batch))  # type: ignore[arg-type]  # sync client
                batch = []
        if batch:
            count += int(client.unlink(*batch))  # type: ignore[arg-type]
        deleted[model] = count
    return deleted


def make_model_cache(settings: Settings) -> ModelCache | None:
    """The app's or worker's cache; None when MODEL_CACHE_ENABLED=false."""
    if not settings.model_cache_enabled:
        return None
    return ModelCache.from_url(settings.redis_url, timeout_ms=settings.model_cache_timeout_ms)


def _load(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        loaded = json.loads(value)
    except (TypeError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None
