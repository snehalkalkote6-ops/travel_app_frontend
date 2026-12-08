"""What the nodes need from outside: settings, clients, database and the user's saved defaults.

Passed to the graph per request as config["configurable"]["deps"], so one compiled graph serves
every request. open_deps() creates the OTP and model clients that were not given and closes only
those. The LLM client is never created here: callers pass one (the API its app-lifetime client,
scripts make_llm_client()), so a test can never reach a real LLM by accident (the same for the
ASR, translation and TTS clients); without one, text
requests get the Conversation agent's no-LLM fallback.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.conversation.geocode import PlaceSearch, gazetteer_search
from app.agents.orchestrator.display import DisplayLookup, db_lookup
from app.agents.orchestrator.timing import Budgets
from app.agents.route_planner.shapes import LegShapes
from app.clients.asr_client import ASRClient
from app.clients.geocoder_client import GeocoderClient
from app.clients.llm_client import LLMClient
from app.clients.model_client import ModelClient
from app.clients.routing_client import RoutingClient
from app.clients.traffic_client import TrafficClient
from app.clients.translate_client import Translator
from app.clients.tts_client import TTSClient
from app.clients.weather_client import WeatherClient
from app.core.config import Settings, get_settings
from app.schemas.request import UserDefaults


@dataclass
class Deps:
    settings: Settings
    otp: RoutingClient
    models: ModelClient
    budgets: Budgets
    # One session per node (the parallel branches must not share an AsyncSession). None = no
    # database: no headways, holidays, accessibility tags or display names; nothing fails.
    sessions: async_sessionmaker[AsyncSession] | None = None
    user_defaults: UserDefaults | None = None
    user_id: str | None = None
    display_lookup: DisplayLookup | None = None  # default: the stops / routes tables
    llm: LLMClient | None = None  # None: the Conversation agent's no-LLM fallback
    redis: Redis | None = None  # partial parses (partial:{request_id}), geocoder cache
    geocoder: GeocoderClient | None = None  # used only when GEOCODER_ENABLED
    place_search: PlaceSearch | None = None  # default: the gazetteer table
    # Language services (like the LLM, never created here): None = voice asks to type, Hindi /
    # Marathi text goes to the parser untranslated, no spoken reply
    asr: ASRClient | None = None
    translator: Translator | None = None
    tts: TTSClient | None = None
    weather: WeatherClient | None = None
    traffic: TrafficClient | None = None
    voice_replies: bool = False  # the user's preference; spoken only when VOICE_ENABLED too
    # OTP leg shapes of this request: filled by the Route planner and Last-mile, read by display
    shapes: LegShapes = field(default_factory=LegShapes)

    def __post_init__(self) -> None:
        if self.display_lookup is None and self.sessions is not None:
            self.display_lookup = db_lookup(self.sessions)
        if self.place_search is None and self.sessions is not None:
            self.place_search = gazetteer_search(self.sessions)


@contextmanager
def open_deps(
    *,
    settings: Settings | None = None,
    otp: RoutingClient | None = None,
    models: ModelClient | None = None,
    budgets: Budgets | None = None,
    sessions: async_sessionmaker[AsyncSession] | None = None,
    user_defaults: UserDefaults | None = None,
    user_id: str | None = None,
    display_lookup: DisplayLookup | None = None,
    llm: LLMClient | None = None,
    redis_client: Redis | None = None,
    geocoder: GeocoderClient | None = None,
    place_search: PlaceSearch | None = None,
    asr: ASRClient | None = None,
    translator: Translator | None = None,
    tts: TTSClient | None = None,
    voice_replies: bool = False,
) -> Iterator[Deps]:
    cfg = settings or get_settings()
    own_otp, own_models = otp is None, models is None
    routing = otp or RoutingClient(settings=cfg)
    model_client = models or ModelClient(settings=cfg)
    try:
        yield Deps(
            settings=cfg,
            otp=routing,
            models=model_client,
            budgets=budgets or Budgets.from_settings(cfg),
            sessions=sessions,
            user_defaults=user_defaults,
            user_id=user_id,
            display_lookup=display_lookup,
            llm=llm,
            redis=redis_client,
            geocoder=geocoder,
            place_search=place_search,
            asr=asr,
            translator=translator,
            tts=tts,
            voice_replies=voice_replies,
        )
    finally:
        if own_otp:
            routing.close()
        if own_models:
            model_client.close()
