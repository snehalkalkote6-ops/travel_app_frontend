"""scripts/run_demo.py against a fake API (no server): login, the request body, the printout."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.schemas.request import PlanRequest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import run_demo  # noqa: E402

OK_RESPONSE = json.loads(
    (ROOT / "tests" / "fixtures" / "api" / "plan_response_ok.json").read_text(encoding="utf-8")
)


class FakeApi:
    """Answers the three endpoints run_demo uses; records the plan body it was sent."""

    def __init__(self, plan_status: int = 200, plan_body: dict[str, Any] | None = None) -> None:
        self.plan_status = plan_status
        self.plan_body = plan_body or OK_RESPONSE
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/v1/auth/otp/request":
            return httpx.Response(200, json={"sent": True, "demo": True, "expires_in_s": 300})
        if request.url.path == "/v1/auth/otp/verify":
            assert json.loads(request.content)["otp"] == "123456"
            return httpx.Response(200, json={"access_token": "tok", "refresh_token": "r",
                                             "token_type": "bearer", "expires_in": 900,
                                             "user": {"id": "u_demo", "language": "en",
                                                      "is_new": False}})  # fmt: skip
        assert request.url.path == "/v1/plan"
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(self.plan_status, json=self.plan_body)


def test_run_demo_logs_in_sends_the_story_request_and_prints_the_ranking(
    capsys: pytest.CaptureFixture[str],
) -> None:
    api = FakeApi()
    assert run_demo.run("http://api.test", "en", transport=httpx.MockTransport(api)) == 0

    paths = [r.url.path for r in api.requests]
    assert paths == ["/v1/auth/otp/request", "/v1/auth/otp/verify", "/v1/plan"]
    body = PlanRequest.model_validate(json.loads(api.requests[-1].content))
    assert body.input_type == "form" and body.form is not None
    assert body.form.constraints.max_cost_inr == 100
    assert body.form.constraints.max_walk_m == 500
    assert body.form.constraints.arrive_by is not None
    assert body.form.constraints.arrive_by.strftime("%H:%M") == "09:00"
    assert body.form.depart_after is not None
    assert body.form.depart_after < body.form.constraints.arrive_by
    assert body.ui_overrides is not None and body.ui_overrides.weights is not None

    out = capsys.readouterr().out
    assert "status: ok" in out
    assert "recommendations:" in out and "  1    walk>bus>walk" in out
    assert "explanation_text: Best: Bus 125" in out
    assert "latency_ms" in out


def test_run_demo_reports_an_http_error_and_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    api = FakeApi(plan_status=503, plan_body={"error": {"code": "service_unavailable",
                                                        "message": "OTP down"},
                                              "request_id": "req_x"})  # fmt: skip
    assert run_demo.run("http://api.test", "en", transport=httpx.MockTransport(api)) == 1
    assert "HTTP 503" in capsys.readouterr().out
