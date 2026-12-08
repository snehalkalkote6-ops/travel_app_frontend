"""Settings read from .env (Backend Guide section 4). Keys mirror .env.example one to one."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

MODEL_NAMES: tuple[str, ...] = ("crowd", "delay", "eta", "safety", "lastmile", "fare", "rank")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", protected_namespaces=()
    )

    # App
    app_name: str = "AI Multimodal Travel Decision Agent"
    app_version: str = "0.1.0"
    app_env: str = "dev"  # dev | staging | prod: outside dev the secrets must be real
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://localhost:8081"
    registry_path: str = "models_cache/registry.json"

    # ML serving
    model_base_url: str = "http://127.0.0.1:9000"  # not "localhost": IPv6 first costs ~300 ms
    model_timeout_ms: int = 300
    use_stub_crowd: bool = True
    use_stub_delay: bool = True
    use_stub_eta: bool = True
    use_stub_safety: bool = True
    use_stub_lastmile: bool = True
    use_stub_fare: bool = False
    use_stub_rank: bool = True

    # Services
    otp_url: str = "http://localhost:8080"
    otp_timeout_ms: int = 5000  # one OTP plan query; routing is slower than a model batch
    redis_url: str = "redis://localhost:6379/0"
    # Redis cache of crowd / safety answers and weather (Backend Guide sections 5 and 12)
    model_cache_enabled: bool = True
    model_cache_timeout_ms: int = 100  # per Redis call; a slower or failed call is a miss
    warm_cache_stops: int = 30  # busiest stops per city warmed before each peak hour
    database_url: str = "postgresql+asyncpg://travel:travel@localhost:5432/travel"

    # External APIs
    llm_api_key: str = ""
    llm_provider: str = "gemini"  # app/clients/llm_client.py; another provider plugs in there
    llm_model: str = "gemini-3.5-flash-lite"  # fastest measured: median ~1.4 s per parse
    llm_thinking_level: str = "minimal"  # "" = the model's default (slower here)
    # asked when LLM_MODEL answered HTTP 503/429 twice (still inside the same call's timeout);
    # "" = no backup model
    llm_fallback_model: str = "gemini-3.1-flash-lite"
    # hard limit on one LLM call (no Gemini model answered under 1 s, so not the 600 ms budget);
    # the conversation node never runs past the global deadline either
    llm_timeout_ms: int = 1500
    # the explanation LLM is not called when less than this is left before DEADLINE_MS: no
    # measured Gemini answer came under ~1.2 s, so a shorter call would only time out
    llm_explain_min_ms: int = 1000
    traffic_api_key: str = ""
    weather_api_key: str = ""
    weather_enabled: bool = False

    # Language services (Document 1 "Pre-trained models"). Empty URL = the default
    # implementation: ASR and translation by the LLM (Gemini), speech by gTTS. A URL switches to
    # that service (Whisper / AI4Bharat, IndicTrans2, a TTS server): app/clients/*_client.py
    asr_url: str = ""
    tts_url: str = ""
    translate_url: str = ""
    asr_timeout_ms: int = 3000  # Gemini transcribed a 6 s Marathi clip in ~2.1-2.4 s (2026-11-16)
    asr_min_confidence: float = 0.4  # below: "please type your trip"
    translate_timeout_ms: int = 1500
    tts_timeout_ms: int = 2500  # gTTS: ~0.6-0.75 s per 100 characters, one request per chunk

    # Auth / demo
    jwt_secret: str = "change-me"
    phone_hash_salt: str = "change-me-too"
    access_token_min: int = 15
    refresh_token_days: int = 30
    otp_ttl_s: int = 300
    demo_mode: bool = True
    demo_otp: str = "123456"
    plan_rate_limit_per_min: int = 30
    voice_enabled: bool = False
    voice_dir: str = "voice_uploads"  # local folder, not in Git; files are deleted after 24 h
    voice_max_bytes: int = 5 * 1024 * 1024
    voice_max_seconds: float = 30.0
    voice_url_ttl_h: int = 24

    # Retention (Backend Guide section 5), enforced by the worker (app/worker.py)
    plan_requests_retention_days: int = 90
    model_call_log_retention_days: int = 30  # monitoring only; the guide sets no period
    # Nightly export for the ML person (Backend Guide 10.5): crowd_feedback_YYYY-MM-DD.csv and
    # route_choices_YYYY-MM-DD.csv land here; rclone copies them to Drive (docs/ML_HANDOVER.md)
    export_dir: str = "exports/feedback"

    # Agent 9: POST /internal/live-events needs this token in X-Service-Token. Empty = the
    # endpoint answers 503 (switched off)
    internal_service_token: str = ""
    alert_min_delay_min: int = 3  # smaller delays make no alert
    rebook_delay_min: int = 10  # from this delay on, an alert suggests "rebook"
    # FCM push (HTTP v1). Off until the frontend person's Firebase project exists
    fcm_enabled: bool = False
    fcm_project_id: str = ""
    fcm_credentials_file: str = ""  # service-account JSON, never in Git

    # Places search: gazetteer first; the outside geocoder only when enabled (off by default)
    geocoder_enabled: bool = False
    geocoder_url: str = "https://nominatim.openstreetmap.org"
    geocoder_timeout_ms: int = 1500
    geocode_cache_ttl_s: int = 24 * 3600

    # Decision parameters
    default_slack_min: int = 15
    calibrated_p_on_time: bool = False
    crowd_weight_threshold: float = 0.15
    max_extra_wait_min: int = 10
    walk_speed_m_per_min: int = 80
    min_p_on_time: float = 0.7  # applied only when the request has arrive_by (Agent 2 step 6)

    # Orchestrator latency budget (Backend Guide section 12): each node's timeout, in ms
    budget_conversation_ms: int = 600
    budget_route_planner_ms: int = 400
    # one retry after a route-planner timeout (cold OTP), inside the global deadline (R3)
    budget_route_planner_retry_ms: int = 1000
    budget_last_mile_scoring_ms: int = 500  # the parallel fork plus finishing the scores
    budget_next_bus_ms: int = 200
    budget_decision_ms: int = 300
    budget_display_ms: int = 200  # stop and route names from Postgres (O3)
    deadline_ms: int = 1800  # after this, optional work is skipped (section 8)
    # ASR and translation time comes on top of deadline_ms; nothing runs past this total (the
    # app gives up after 6 s), so the spoken reply is the first thing dropped
    total_deadline_ms: int = 5500

    def startup_problems(self) -> list[str]:
        """Why the app must not start (section 13): a default or short JWT_SECRET.

        Allowed only for the local demo: DEMO_MODE=true and APP_ENV=dev. app/main.py refuses to
        build the app when this list is not empty.
        """
        if self.demo_mode and self.app_env == "dev":
            return []
        problems: list[str] = []
        if self.jwt_secret == "change-me":
            problems.append(
                "JWT_SECRET is the default 'change-me' (set a random secret of 32+ characters)"
            )
        elif len(self.jwt_secret) < 32:
            problems.append(
                f"JWT_SECRET has {len(self.jwt_secret)} characters; at least 32 characters are "
                "needed"
            )
        return problems

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def use_stub(self, model: str) -> bool:
        """USE_STUB_<MODEL> flag; unknown model names raise so a typo cannot silently hit a stub."""
        if model not in MODEL_NAMES:
            raise ValueError(f"unknown model {model!r}; expected one of {MODEL_NAMES}")
        return bool(getattr(self, f"use_stub_{model}"))

    def stub_flags(self) -> dict[str, bool]:
        return {m: self.use_stub(m) for m in MODEL_NAMES}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
