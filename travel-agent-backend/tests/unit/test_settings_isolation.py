"""Guard for tests/settings_env.py: no test sees the developer's .env."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from tests.settings_env import MACHINE_SETTINGS, TEST_VALUES


def test_settings_are_the_defaults_whatever_env_says() -> None:
    kept = {*MACHINE_SETTINGS, *TEST_VALUES}
    for settings in (Settings(), get_settings()):
        for name, field in Settings.model_fields.items():
            if name not in kept:
                assert getattr(settings, name) == field.default, name
        for name, value in TEST_VALUES.items():
            assert getattr(settings, name) == value, name
