"""/health and /v1/models/status through the real app, with the Postgres and Redis checks
replaced so the tests do not need docker. One extra test hits the real services if they are up."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import MODEL_NAMES, Settings
from app.data import cache, db
from app.data.db import CheckResult
from app.main import create_app
from app.stubs import MODEL_VERSIONS

OK = CheckResult(True, 2)
DOWN = CheckResult(False, 1001, "ConnectionRefusedError: [WinError 10061]")


def fake_check(result: CheckResult) -> Callable[..., Awaitable[CheckResult]]:
    async def _check(url: str | None = None) -> CheckResult:
        return result

    return _check


def make_client(settings: Settings | None = None) -> TestClient:
    return TestClient(
        create_app(settings or Settings(_env_file=None)), raise_server_exceptions=False
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(db, "check_postgres", fake_check(OK))
    monkeypatch.setattr(cache, "check_redis", fake_check(OK))
    with make_client() as c:
        yield c


# ------------------------------------------------------------------ /health


def test_health_ok(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    assert body["checks"]["postgres"]["ok"] is True
    assert body["checks"]["redis"]["ok"] is True
    assert body["time"].endswith("+05:30")


def test_health_degraded_when_redis_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "check_postgres", fake_check(OK))
    monkeypatch.setattr(cache, "check_redis", fake_check(DOWN))
    with make_client() as c:
        r = c.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"]["ok"] is False
    assert "ConnectionRefused" in body["checks"]["redis"]["error"]
    assert body["checks"]["postgres"]["ok"] is True


# ------------------------------------------------------------------ /v1/models/status


def test_models_status_lists_every_model_with_flags(client: TestClient) -> None:
    r = client.get("/v1/models/status")
    assert r.status_code == 200
    body = r.json()
    assert body["model_base_url"] == Settings(_env_file=None).model_base_url
    assert body["timeout_ms"] == 300
    names = [m["name"] for m in body["models"]]
    assert names == list(MODEL_NAMES)
    by_name = {m["name"]: m for m in body["models"]}
    # defaults: everything on the stub except fare (Document 2), rank until the ranker exists
    assert by_name["crowd"]["uses_stub"] is True
    assert by_name["crowd"]["source"] == "stub"
    assert by_name["crowd"]["model_version"] == MODEL_VERSIONS["crowd"] == "crowd-v0.1.0-rules"
    assert by_name["crowd"]["warning_when_stub"] == "crowd_is_estimate"
    assert by_name["fare"]["uses_stub"] is False
    assert by_name["fare"]["source"] == "remote"
    assert by_name["fare"]["stub_version"] == "fare-v1-rto"
    assert by_name["rank"]["uses_stub"] is True


def test_models_status_reads_registry_for_remote_models(tmp_path: Path) -> None:
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps({"crowd": {"current": "v0.2.0-lgbm", "previous": "v0.1.0-rules"}}),
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, use_stub_crowd=False, registry_path=str(registry))
    with make_client(settings) as c:
        body = c.get("/v1/models/status").json()
    assert body["registry_found"] is True
    crowd = next(m for m in body["models"] if m["name"] == "crowd")
    assert crowd["uses_stub"] is False
    assert crowd["registry_version"] == "crowd-v0.2.0-lgbm"
    assert crowd["model_version"] == "crowd-v0.2.0-lgbm"


def test_models_status_without_registry(client: TestClient) -> None:
    body = client.get("/v1/models/status").json()
    fare = next(m for m in body["models"] if m["name"] == "fare")
    assert body["registry_found"] is False
    assert fare["registry_version"] is None
    assert fare["model_version"] is None  # remote, version unknown until the registry is copied


# ------------------------------------------------------------------ request_id and errors


def test_every_response_carries_a_request_id(client: TestClient) -> None:
    r = client.get("/health")
    assert r.headers["x-request-id"].startswith("req_")


def test_client_request_id_is_echoed(client: TestClient) -> None:
    r = client.get("/health", headers={"X-Request-ID": "r_8f21"})
    assert r.headers["x-request-id"] == "r_8f21"


def test_404_uses_the_error_format(client: TestClient) -> None:
    r = client.get("/v1/nothing", headers={"X-Request-ID": "r_404"})
    assert r.status_code == 404
    assert r.json() == {
        "error": {"code": "not_found", "message": "Not Found"},
        "request_id": "r_404",
    }


def test_cors_allows_the_app_origin(client: TestClient) -> None:
    r = client.options(
        "/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


# ------------------------------------------------------------------ real services (optional)


def test_health_against_local_docker_if_running() -> None:
    with make_client(Settings()) as c:  # this machine's services (tests/settings_env.py)
        r = c.get("/health")
    if r.status_code == 503:
        pytest.skip(f"docker services not reachable: {r.json()['checks']}")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["checks"]["postgres"]["latency_ms"] >= 0
