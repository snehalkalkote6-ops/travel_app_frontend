"""Loaded by pytest before the test modules: cut the tests off from the developer's .env."""

from tests.settings_env import isolate_settings

isolate_settings()
