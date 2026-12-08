"""FastAPI entry point. Run: python -m uvicorn app.main:app --reload --port 8000"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents.conversation.asr import make_asr
from app.agents.conversation.translate import make_translator
from app.agents.conversation.tts import make_tts
from app.api import (
    routes_admin,
    routes_alerts,
    routes_auth,
    routes_booking,
    routes_chat,
    routes_feedback,
    routes_places,
    routes_user,
    routes_voice,
)
from app.clients.geocoder_client import GeocoderClient
from app.clients.llm_client import LLMClient, make_llm_client
from app.clients.model_client import ModelClient
from app.clients.push_client import make_pusher
from app.clients.routing_client import RoutingClient
from app.clients.traffic_client import TrafficClient
from app.clients.weather_client import WeatherClient
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import RequestIdMiddleware, setup_logging
from app.data import cache, db, voice_store
from app.data.model_cache import make_model_cache


def _llm(cfg: Settings) -> LLMClient | None:
    """The LLM client for text requests; None (no-LLM fallback, logged) when it cannot be built."""
    try:
        return make_llm_client(cfg)
    except Exception as exc:  # noqa: BLE001 - a bad LLM setting must not stop the API
        logging.getLogger(__name__).error("LLM client not available: %s", exc)
        return None


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    setup_logging(cfg.log_level)
    problems = cfg.startup_problems()
    if problems:  # a weak JWT secret outside the local demo: refuse to start (section 13)
        raise RuntimeError("refusing to start: " + "; ".join(problems))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One pool per event loop: created at startup, disposed at shutdown.
        app.state.settings = cfg
        app.state.engine = db.make_engine(cfg.database_url)
        app.state.sessionmaker = db.make_sessionmaker(app.state.engine)
        app.state.redis = cache.make_redis(cfg.redis_url)
        # the outside geocoder exists only when switched on (GEOCODER_ENABLED, off by default)
        app.state.geocoder = GeocoderClient(settings=cfg) if cfg.geocoder_enabled else None
        # OTP and ML clients live as long as the app (connection pools; POST /v1/plan)
        app.state.otp = RoutingClient(settings=cfg)
        # crowd / safety answers of the real models are cached in Redis (section 5 keys)
        app.state.model_cache = make_model_cache(cfg)
        app.state.models = ModelClient(settings=cfg, cache=app.state.model_cache)
        app.state.weather = WeatherClient(settings=cfg, cache=app.state.model_cache)
        app.state.traffic = TrafficClient(settings=cfg, cache=app.state.model_cache)
        app.state.llm = _llm(cfg)
        # language services: ASR_URL / TRANSLATE_URL / TTS_URL when set, else Gemini and gTTS
        app.state.asr = make_asr(cfg, app.state.llm)
        app.state.translator = make_translator(cfg, app.state.llm)
        app.state.tts = make_tts(cfg)
        app.state.pusher = make_pusher(cfg)  # None while FCM_ENABLED=false (the default)
        # One query in the background so the first user does not pay OTP's cold start (R3)
        app.state.otp_warm_up = asyncio.create_task(app.state.otp.warm_up())
        # voice uploads and spoken replies are deleted after 24 h (section 13); no worker needed
        app.state.voice_cleanup = asyncio.create_task(voice_store.cleanup_forever(cfg))
        # Open the DB pool before serving (fast, hard deadline): the first request's agents
        # must not spend their budgets connecting to Postgres
        await db.warm_up(app.state.engine)
        try:
            yield
        finally:
            app.state.otp_warm_up.cancel()
            app.state.voice_cleanup.cancel()
            app.state.otp.close()
            app.state.models.close()
            app.state.weather.close()
            app.state.traffic.close()
            if app.state.model_cache is not None:
                app.state.model_cache.close()
            await app.state.engine.dispose()
            await app.state.redis.aclose()
            if app.state.geocoder is not None:
                await app.state.geocoder.aclose()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="Backend API for the travel decision agent. Routes live under /v1 and /health.",
        lifespan=lifespan,
    )
    if settings is not None:  # tests pass their own settings; routes resolve them via Depends
        app.dependency_overrides[get_settings] = lambda: cfg

    # Middleware order: the last one added is outermost, so request_id is set before CORS runs
    # and is available to every error handler.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)

    app.include_router(routes_admin.router)
    app.include_router(routes_feedback.router)
    app.include_router(routes_auth.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_booking.router)
    app.include_router(routes_alerts.router)
    app.include_router(routes_user.router)
    app.include_router(routes_places.router)
    app.include_router(routes_voice.router)
    return app


app = create_app()
