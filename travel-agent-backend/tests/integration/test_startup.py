"""App start-up: the OTP warm-up query (R3) and the refusal to start with a weak JWT secret (R6).

No docker service is needed: the engines are created lazily and OTP is a fake transport.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.clients.routing_client import RoutingClient
from app.core.config import Settings
from app.main import create_app
from tests.otp_fakes import FakeOtp

SETTINGS = Settings(_env_file=None)  # demo mode in a dev environment: the defaults


# ------------------------------------------------------------------ OTP warm-up (R3)


async def test_warm_up_sends_one_transit_query_and_reports_success() -> None:
    fake = FakeOtp()
    assert await fake.client().warm_up() is True
    assert fake.kinds() == ["TRANSIT"]
    assert fake.calls[0]["first"] == 1


async def test_warm_up_never_raises_when_otp_is_down() -> None:
    assert await FakeOtp(down=True).client().warm_up() is False


def test_the_app_warms_otp_up_in_the_background_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeOtp()

    def fake_routing_client(**kwargs: Any) -> RoutingClient:
        return fake.client()

    monkeypatch.setattr(main_module, "RoutingClient", fake_routing_client)
    with TestClient(create_app(SETTINGS)):
        deadline = time.perf_counter() + 5
        while not fake.calls and time.perf_counter() < deadline:
            time.sleep(0.02)
    assert fake.kinds() == ["TRANSIT"]


# ------------------------------------------------------------------ JWT secret guard (R6)

STRONG = "x" * 32


def test_default_secret_is_allowed_only_in_demo_mode_in_dev() -> None:
    create_app(Settings(_env_file=None, jwt_secret="change-me", demo_mode=True, app_env="dev"))
    create_app(Settings(_env_file=None, jwt_secret=STRONG, demo_mode=False, app_env="prod"))


@pytest.mark.parametrize(
    ("secret", "demo_mode", "app_env", "why"),
    [
        ("change-me", False, "dev", "default"),
        ("change-me", True, "prod", "default"),
        ("short-secret", False, "dev", "32 characters"),
        ("short-secret", True, "staging", "32 characters"),
    ],
)
def test_weak_secret_refuses_to_start(secret: str, demo_mode: bool, app_env: str, why: str) -> None:
    settings = Settings(_env_file=None, jwt_secret=secret, demo_mode=demo_mode, app_env=app_env)
    with pytest.raises(RuntimeError, match=why):
        create_app(settings)


def test_settings_list_the_startup_problems() -> None:
    weak = Settings(_env_file=None, jwt_secret="change-me", demo_mode=False)
    assert weak.startup_problems() == [
        "JWT_SECRET is the default 'change-me' (set a random secret of 32+ characters)"
    ]
    assert Settings(_env_file=None).startup_problems() == []  # demo mode in dev
