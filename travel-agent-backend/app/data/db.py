"""PostgreSQL / PostGIS access (asyncpg).

The engine lives on app.state for the app's lifetime (created in main.py's lifespan, disposed on
shutdown) so that one pool belongs to one event loop. Handlers get a session through get_session.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    latency_ms: int
    error: str | None = None


POOL_SIZE = 5
WARM_UP_S = 1.5  # hard deadline for warm_up(): a down Postgres must not hold start-up longer

# Every query of this app is a short OLTP lookup. Postgres JIT-compiles any query whose planner
# cost passes jit_above_cost (100 000), and the LLVM compile alone takes 100-550 ms: more than
# a whole agent budget, for queries that run in 1-3 ms. So JIT is off on the app's connections.
SERVER_SETTINGS = {"jit": "off"}


def is_sqlite_url(url: str) -> bool:
    return url.strip().lower().startswith("sqlite")


def make_engine(url: str, *, pooled: bool = True) -> AsyncEngine:
    """Pre-ping drops dead pooled connections; pooled=False gives a throwaway engine for scripts."""
    if is_sqlite_url(url):
        # Ensure parent directory exists for file-backed SQLite URLs like sqlite+aiosqlite:///./data/travel.db
        if ":///" in url and ":memory:" not in url:
            raw_path = url.split(":///", 1)[1].split("?", 1)[0]
            if raw_path:
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
        engine = create_async_engine(
            url,
            connect_args={"timeout": 15},
            poolclass=NullPool,
        )

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn: object, _record: object) -> None:
            cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return engine

    kwargs: dict[str, object] = {
        "connect_args": {"timeout": 2, "server_settings": SERVER_SETTINGS},
        "pool_pre_ping": True,
    }
    if pooled:
        kwargs.update(pool_size=POOL_SIZE, max_overflow=5)
    else:
        kwargs["poolclass"] = NullPool
    return create_async_engine(url, **kwargs)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request from the app's sessionmaker."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session


async def check_postgres(engine: AsyncEngine) -> CheckResult:
    """SELECT 1 through the app's engine; never raises."""
    started = time.perf_counter()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return CheckResult(True, int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001 - health check reports, never raises
        return CheckResult(False, int((time.perf_counter() - started) * 1000), short_error(exc))


async def warm_up(
    engine: AsyncEngine, connections: int = POOL_SIZE, *, timeout_s: float = WARM_UP_S
) -> int:
    """Open `connections` pooled connections at start-up; how many opened. Never raises.

    Without it the first request opens them itself: TCP + auth + SQLAlchemy's first-connect
    checks, 20-50 ms per connection, paid inside the agents' budgets (the parallel Last-mile and
    scoring branches each need one). The connections are opened at the same time, so the pool
    really holds that many afterwards. `timeout_s` is a hard deadline (on this PC a connect to a
    closed local port waits its full timeout instead of being refused).
    """
    if engine.dialect.name == "sqlite":
        from app.data.sqlite_compat import ensure_sqlite_schema_and_seed

        await ensure_sqlite_schema_and_seed(engine)
        return 1

    async def one() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    started = time.perf_counter()
    try:
        results = await asyncio.wait_for(
            asyncio.gather(*(one() for _ in range(connections)), return_exceptions=True),
            timeout_s,
        )
    except TimeoutError:
        log.warning("db warm-up gave up after %d ms", int(timeout_s * 1000))
        return 0
    failed = [r for r in results if isinstance(r, BaseException)]
    if failed:
        log.warning(
            "db warm-up: %d of %d failed: %s", len(failed), connections, short_error(failed[0])
        )
    opened = connections - len(failed)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    log.info("db warm-up: %d connections in %d ms", opened, elapsed_ms)
    return opened


def short_error(exc: BaseException) -> str:
    first_line = str(exc).splitlines()[0][:200] if str(exc) else ""
    return f"{type(exc).__name__}: {first_line}".rstrip(": ")
