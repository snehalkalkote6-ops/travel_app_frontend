"""Background worker: arq on Redis (Backend Guide sections 5, 13 and 14; STATUS R5, R8).

Run locally (Windows too: arq skips the signal handlers Windows lacks; Ctrl+C stops it):
    python -m app.worker            the scheduler, until stopped
    python -m app.worker --once     every job once now, then exit (cron jobs need no Redis queue)
In Docker: the `worker` service of docker-compose.yml runs `python -m app.worker`.

Scheduled jobs (times in IST):
    delete_voice_files        hourly at :05   voice uploads and spoken replies older than 24 h
    purge_plan_results        hourly at :10   plan_results past expires_at
    purge_plan_requests       daily 03:15     plan_requests older than
                                              PLAN_REQUESTS_RETENTION_DAYS (90)
    trim_model_call_log       daily 03:30     model_call_log older than
                                              MODEL_CALL_LOG_RETENTION_DAYS (30)
    purge_alerts              hourly at :15   alerts of bookings whose ticket window (valid_to)
                                              has ended
    warm_model_cache          :50 before      crowd and safety answers for the busiest stops,
                              each peak hour  for the hour about to start (Backend Guide 11
                                              step 7; app/agents/scoring/warm_cache.py). Run
                                              before each peak hour, not once a night: crowd
                                              entries live only 1 h (section 5)
    export_feedback           daily 00:30     yesterday's crowd_feedback and anonymised
                                              route_choices as CSV into EXPORT_DIR for the ML
                                              person (app/data/feedback_export.py; no user id)

The API also sweeps voice files hourly by itself (voice_store.cleanup_forever), so the 24 h
promise holds on a laptop where no worker runs; deleting twice is harmless.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from arq import cron
from arq.connections import RedisSettings
from arq.worker import run_worker

from app.agents.scoring import warm_cache
from app.clients.model_client import ModelClient
from app.clients.routing_client import RoutingClient
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.data import db, feedback_export, retention, voice_store
from app.data.model_cache import make_model_cache

log = logging.getLogger(__name__)

Ctx = dict[str, Any]


def _settings(ctx: Ctx) -> Settings:
    cfg = ctx.get("settings")
    return cfg if isinstance(cfg, Settings) else get_settings()


def _now(ctx: Ctx) -> datetime:
    clock = ctx.get("clock")
    return clock() if callable(clock) else datetime.now(UTC)


async def startup(ctx: Ctx) -> None:
    cfg = _settings(ctx)
    ctx["settings"] = cfg
    ctx["engine"] = db.make_engine(cfg.database_url, pooled=False)
    ctx["sessions"] = db.make_sessionmaker(ctx["engine"])
    log.info("worker started")


async def shutdown(ctx: Ctx) -> None:
    engine = ctx.get("engine")
    if engine is not None:
        await engine.dispose()


async def delete_voice_files(ctx: Ctx) -> int:
    removed = await asyncio.to_thread(voice_store.delete_expired, _settings(ctx))
    log.info("job delete_voice_files: %d file(s)", removed)
    return removed


async def purge_plan_results(ctx: Ctx) -> int:
    async with ctx["sessions"]() as session:
        count = await retention.purge_plan_results(session, _now(ctx))
    log.info("job purge_plan_results: %d row(s)", count)
    return count


async def purge_plan_requests(ctx: Ctx) -> int:
    days = _settings(ctx).plan_requests_retention_days
    async with ctx["sessions"]() as session:
        count = await retention.purge_plan_requests(session, _now(ctx), days)
    log.info("job purge_plan_requests (> %d days): %d row(s)", days, count)
    return count


async def trim_model_call_log(ctx: Ctx) -> int:
    days = _settings(ctx).model_call_log_retention_days
    async with ctx["sessions"]() as session:
        count = await retention.trim_model_call_log(session, _now(ctx), days)
    log.info("job trim_model_call_log (> %d days): %d row(s)", days, count)
    return count


async def purge_alerts(ctx: Ctx) -> int:
    async with ctx["sessions"]() as session:
        count = await retention.purge_alerts(session, _now(ctx))
    log.info("job purge_alerts: %d row(s)", count)
    return count


async def warm_model_cache(ctx: Ctx) -> int:
    """Items warmed (0 while crowd and safety run on stubs: stub answers are never cached)."""
    cfg = _settings(ctx)
    cache = make_model_cache(cfg)
    if cache is None:
        log.info("job warm_model_cache: MODEL_CACHE_ENABLED=false")
        return 0
    models = ModelClient(settings=cfg, cache=cache)
    otp = RoutingClient(settings=cfg)
    try:
        async with ctx["sessions"]() as session:
            result = await warm_cache.run(
                session, models, otp, now=_now(ctx), stops=cfg.warm_cache_stops
            )
    finally:
        otp.close()
        models.close()
        cache.close()
    log.info("job warm_model_cache: %d item(s)", result.total)
    return result.total


async def export_feedback(ctx: Ctx) -> int:
    """Rows exported (crowd taps + route choices) for yesterday, IST (Backend Guide 10.5)."""
    day = feedback_export.yesterday(_now(ctx))
    out_dir = Path(_settings(ctx).export_dir)
    async with ctx["sessions"]() as session:
        result = await feedback_export.export_day(session, day, out_dir)
    log.info(
        "job export_feedback %s: %d crowd tap(s), %d route choice(s) -> %s",
        day, result.crowd_rows, result.choice_rows, out_dir,
    )  # fmt: skip
    return result.crowd_rows + result.choice_rows


JOBS = (
    delete_voice_files,
    purge_plan_results,
    purge_plan_requests,
    trim_model_call_log,
    purge_alerts,
    warm_model_cache,
    export_feedback,
)


class WorkerSettings:
    """arq reads this class: `python -m app.worker` passes it to run_worker."""

    functions = list(JOBS)
    cron_jobs = [
        cron(delete_voice_files, minute=5, run_at_startup=True),
        cron(purge_plan_results, minute=10, run_at_startup=True),
        cron(purge_plan_requests, hour=3, minute=15),
        cron(trim_model_call_log, hour=3, minute=30),
        cron(purge_alerts, minute=15, run_at_startup=True),
        cron(warm_model_cache, hour=warm_cache.cron_hours(), minute=50),
        cron(export_feedback, hour=0, minute=30),
    ]
    on_startup = startup
    on_shutdown = shutdown
    _redis_url = get_settings().redis_url
    redis_settings = (
        RedisSettings.from_dsn(_redis_url)
        if _redis_url.startswith(("redis://", "rediss://", "unix://"))
        else RedisSettings()
    )
    timezone = ZoneInfo("Asia/Kolkata")
    max_jobs = 4
    job_timeout = 600


async def run_once(ctx: Ctx | None = None) -> dict[str, int]:
    """Every job once (python -m app.worker --once, and the tests)."""
    ctx = ctx if ctx is not None else {}
    await startup(ctx)
    try:
        return {job.__name__: await job(ctx) for job in JOBS}
    finally:
        await shutdown(ctx)


def main(argv: list[str]) -> None:
    setup_logging(get_settings().log_level)
    if "--once" in argv:
        print(asyncio.run(run_once()))
        return
    run_worker(WorkerSettings)  # type: ignore[arg-type]


if __name__ == "__main__":
    main(sys.argv[1:])
