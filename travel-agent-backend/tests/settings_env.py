"""The tests run on the app's defaults, whatever the developer's .env says.

Settings() reads two places: the .env file and the environment variables. Docker Compose passes
.env to the containers as environment variables, so Settings(_env_file=None) alone still picks it
up. isolate_settings() closes both, once, before any test module is imported (tests/conftest.py):
it must run that early because test modules build Settings() at import time.

Kept: where this machine runs the services (MACHINE_SETTINGS), so the integration tests find
Postgres, Redis and OTP in Docker, in CI and on Windows. Everything else is the default from
app/core/config.py (plus TEST_VALUES); a test that needs another value passes it to Settings().
Only the live tests use the developer's own settings (the LLM key): developer_settings().
"""

from __future__ import annotations

import os

from app.core.config import Settings, get_settings

MACHINE_SETTINGS = ("database_url", "redis_url", "otp_url")
# the same for everyone: the default JWT_SECRET is so short that PyJWT warns on every token
TEST_VALUES = {"jwt_secret": "tests-only-jwt-secret-not-used-anywhere-else"}

_developer: Settings | None = None


def isolate_settings() -> None:
    """From now on Settings() and get_settings() ignore .env and the app's environment variables."""
    global _developer
    if _developer is not None:
        return
    _developer = Settings()  # read first: afterwards .env is out of reach
    for name in list(os.environ):
        if name.lower() in Settings.model_fields:  # Settings matches names in any case
            del os.environ[name]
    for field in MACHINE_SETTINGS:
        os.environ[field.upper()] = getattr(_developer, field)
    for field, value in TEST_VALUES.items():
        os.environ[field.upper()] = value
    Settings.model_config["env_file"] = None
    get_settings.cache_clear()


def developer_settings() -> Settings:
    """This machine's real settings (.env and environment). Only for `live` tests."""
    if _developer is None:
        raise RuntimeError("isolate_settings() has not run (tests/conftest.py)")
    return _developer.model_copy()
