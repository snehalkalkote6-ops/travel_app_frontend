"""In-process async and sync Redis-compatible memory cache for local standalone runs."""

from __future__ import annotations

import builtins
import fnmatch
import threading
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any


class _Store:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.data: dict[str, tuple[str, float | None]] = {}
        self.sets: dict[str, tuple[set[str], float | None]] = {}

    def _get_raw(self, key: str) -> str | None:
        entry = self.data.get(key)
        if entry is None:
            return None
        val, exp = entry
        if exp is not None and time.monotonic() >= exp:
            self.data.pop(key, None)
            return None
        return val

    def _get_set_raw(self, key: str) -> set[str] | None:
        entry = self.sets.get(key)
        if entry is None:
            return None
        members, exp = entry
        if exp is not None and time.monotonic() >= exp:
            self.sets.pop(key, None)
            return None
        return members

    def get(self, key: str) -> str | None:
        with self.lock:
            return self._get_raw(key)

    def mget(self, keys: Sequence[str]) -> list[str | None]:
        with self.lock:
            return [self._get_raw(k) for k in keys]

    def set(self, key: str, value: Any, ex: int | None = None) -> bool:
        exp = time.monotonic() + ex if ex is not None and ex > 0 else None
        with self.lock:
            self.data[key] = (str(value), exp)
        return True

    def incr(self, key: str) -> int:
        with self.lock:
            raw = self._get_raw(key)
            nxt = (int(raw) if raw is not None else 0) + 1
            exp = self.data[key][1] if key in self.data else None
            self.data[key] = (str(nxt), exp)
            return nxt

    def expire(self, key: str, seconds: int) -> bool:
        with self.lock:
            raw = self._get_raw(key)
            if raw is not None:
                self.data[key] = (raw, time.monotonic() + seconds)
                return True
            members = self._get_set_raw(key)
            if members is not None:
                self.sets[key] = (members, time.monotonic() + seconds)
                return True
            return False

    def sadd(self, key: str, *values: Any) -> int:
        with self.lock:
            members = self._get_set_raw(key)
            exp = self.sets[key][1] if members is not None else None
            if members is None:
                members = set()
                self.sets[key] = (members, exp)
            added = 0
            for v in values:
                sv = str(v)
                if sv not in members:
                    members.add(sv)
                    added += 1
            return added

    def sismember(self, key: str, value: Any) -> bool:
        with self.lock:
            members = self._get_set_raw(key)
            return str(value) in members if members is not None else False

    def smembers(self, key: str) -> builtins.set[str]:
        with self.lock:
            members = self._get_set_raw(key)
            return set(members) if members is not None else set()

    def srem(self, key: str, *values: Any) -> int:
        with self.lock:
            members = self._get_set_raw(key)
            if members is None:
                return 0
            removed = 0
            for v in values:
                sv = str(v)
                if sv in members:
                    members.remove(sv)
                    removed += 1
            return removed

    def delete(self, *keys: str) -> int:
        removed = 0
        with self.lock:
            for k in keys:
                if self.data.pop(k, None) is not None:
                    removed += 1
                elif self.sets.pop(k, None) is not None:
                    removed += 1
        return removed

    def keys(self, pattern: str = "*") -> list[str]:
        with self.lock:
            live = [k for k in list(self.data) if self._get_raw(k) is not None]
            live.extend(k for k in list(self.sets) if self._get_set_raw(k) is not None)
            return [k for k in live if fnmatch.fnmatch(k, pattern)]


_SHARED_STORES: dict[str, _Store] = {}
_STORES_LOCK = threading.Lock()


def _store_for(url: str) -> _Store:
    with _STORES_LOCK:
        store = _SHARED_STORES.get(url)
        if store is None:
            store = _Store()
            _SHARED_STORES[url] = store
        return store


class _SyncPipeline:
    def __init__(self, store: _Store) -> None:
        self._store = store
        self._ops: list[tuple[str, Any, Any]] = []

    def set(self, key: str, value: Any, ex: int | None = None) -> _SyncPipeline:
        self._ops.append((key, value, ex))
        return self

    def execute(self) -> list[bool]:
        return [self._store.set(k, v, ex=ex) for k, v, ex in self._ops]


class SyncMemoryRedis:
    """Synchronous Redis-compatible subset used by ModelCache."""

    def __init__(self, url: str = "memory://") -> None:
        self._store = _store_for(url)

    def mget(self, keys: Sequence[str]) -> list[str | None]:
        return self._store.mget(keys)

    def pipeline(self, transaction: bool = False) -> _SyncPipeline:
        del transaction
        return _SyncPipeline(self._store)

    def scan_iter(self, match: str = "*", count: int = 500) -> Iterator[str]:
        del count
        return iter(self._store.keys(match))

    def unlink(self, *keys: str) -> int:
        return self._store.delete(*keys)

    def close(self) -> None:
        return None


class AsyncMemoryRedis:
    """Async Redis-compatible subset used by routes, auth, rate limiter, and PartialStore."""

    def __init__(self, url: str = "memory://") -> None:
        self._store = _store_for(url)

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self._store.get(key)

    async def set(self, key: str, value: Any, ex: int | None = None) -> bool:
        return self._store.set(key, value, ex=ex)

    async def incr(self, key: str) -> int:
        return self._store.incr(key)

    async def expire(self, key: str, seconds: int) -> bool:
        return self._store.expire(key, seconds)

    async def delete(self, *keys: str) -> int:
        return self._store.delete(*keys)

    async def sadd(self, key: str, *values: Any) -> int:
        return self._store.sadd(key, *values)

    async def sismember(self, key: str, value: Any) -> bool:
        return self._store.sismember(key, value)

    async def smembers(self, key: str) -> builtins.set[str]:
        return self._store.smembers(key)

    async def srem(self, key: str, *values: Any) -> int:
        return self._store.srem(key, *values)

    async def scan_iter(self, match: str = "*", count: int = 500) -> AsyncIterator[str]:
        del count
        for k in self._store.keys(match):
            yield k

    async def aclose(self) -> None:
        return None
