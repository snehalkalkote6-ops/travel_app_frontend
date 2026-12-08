"""ModelClient: flag routing, remote success, and fallback to the stub on every failure kind.

Remote behaviour is simulated with httpx.MockTransport, so no network is needed; one test also
uses a real closed port to prove the connection error path."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.clients import model_client
from app.clients.model_client import STUB_WARNING, ModelClient
from app.core.config import MODEL_NAMES, Settings
from app.stubs import MODEL_VERSIONS, STUBS

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "models"
ALL_REAL = dict.fromkeys(MODEL_NAMES, False)
SETTINGS = Settings(_env_file=None)


def items_for(model: str) -> list[dict[str, Any]]:
    data = json.loads((FIXTURES / f"{model}.input.json").read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = data["items"]
    return items


def client_with(
    handler: Callable[[httpx.Request], httpx.Response],
    use_stub: dict[str, bool] | None = None,
) -> ModelClient:
    return ModelClient(
        settings=SETTINGS,
        base_url="http://ml-serving.test",
        timeout_ms=300,
        use_stub={**ALL_REAL, **(use_stub or {})},
        transport=httpx.MockTransport(handler),
    )


def never_called(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"network must not be used: {request.url}")


# ------------------------------------------------------------------ flags


def test_flag_true_uses_stub_without_network() -> None:
    with client_with(never_called, use_stub={**ALL_REAL, "crowd": True}) as client:
        res = client.predict("crowd", items_for("crowd"))
    assert res.used_stub is True
    assert res.error is None
    assert res.model_version == MODEL_VERSIONS["crowd"]
    assert res.warning == "crowd_is_estimate"


def test_default_flags_come_from_settings() -> None:
    client = ModelClient(settings=SETTINGS, transport=httpx.MockTransport(never_called))
    assert client.use_stub("crowd") is True
    assert client.use_stub("fare") is False  # Document 2: fare is real from the start


def test_unknown_model_raises() -> None:
    with client_with(never_called) as client, pytest.raises(ValueError, match="unknown model"):
        client.predict("weather", [])


def test_empty_batch_short_circuits() -> None:
    with client_with(never_called) as client:
        res = client.predict("delay", [])
    assert res.items == [] and res.used_stub is False and res.warning is None


# ------------------------------------------------------------------ remote success


def test_valid_remote_response_is_used_as_is() -> None:
    items = items_for("delay")
    remote = [
        {
            "delay_p50_min": 2.0,
            "delay_p90_min": 7.0,
            "p_on_time": 0.91,
            "model_version": "delay-v0.2.0-lgbm",
        }
        for _ in items
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/predict/delay"
        assert json.loads(request.content)["items"] == items
        return httpx.Response(200, json={"items": remote, "served_by": "ml-serving"})

    with client_with(handler) as client:
        res = client.predict("delay", items)
    assert res.used_stub is False
    assert res.items == remote
    assert res.model_version == "delay-v0.2.0-lgbm"
    assert res.warning is None and res.error is None


# ------------------------------------------------------------------ fallbacks


def test_falls_back_when_endpoint_is_down() -> None:
    """Real socket to a closed port: connection refused -> stub answers."""
    items = items_for("crowd")
    with ModelClient(
        settings=SETTINGS, base_url="http://127.0.0.1:9", timeout_ms=300, use_stub=ALL_REAL
    ) as client:
        res = client.predict("crowd", items)
    assert res.used_stub is True
    assert res.items == STUBS["crowd"](items)
    assert res.warning == "crowd_is_estimate"
    assert res.error is not None


def test_falls_back_on_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("300 ms budget exceeded", request=request)

    with client_with(handler) as client:
        res = client.predict("safety", items_for("safety"))
    assert res.used_stub is True
    assert res.warning == "safety_is_estimate"
    assert res.error is not None and "ReadTimeout" in res.error


def test_refused_connection_falls_back_within_the_batch_limit() -> None:
    """B1: a refused 127.0.0.1 port answers from the stub in well under 350 ms."""
    items = items_for("fare")
    with ModelClient(
        settings=SETTINGS, base_url="http://127.0.0.1:9", timeout_ms=300, use_stub=ALL_REAL
    ) as client:
        started = time.perf_counter()
        res = client.predict("fare", items)
        elapsed_ms = (time.perf_counter() - started) * 1000
    assert res.used_stub is True and res.error is not None
    assert elapsed_ms < 350, f"fallback took {elapsed_ms:.0f} ms"
    assert res.latency_ms < 350


def test_after_a_connection_failure_the_server_is_left_alone_for_a_while(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One refused connection holds the server: the next calls answer from the stub at once,
    without a connection attempt; after the hold the server is tried again."""
    attempts: list[str] = []

    def refused(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.path)
        raise httpx.ConnectError("connection refused", request=request)

    with client_with(refused) as client:
        first = client.predict("fare", items_for("fare"))
        second = client.predict("crowd", items_for("crowd"))  # another model, same server
        assert first.used_stub and "ConnectError" in (first.error or "")
        assert second.used_stub and "unreachable" in (second.error or "")
        assert attempts == ["/predict/fare"]  # the second call never touched the network
        view = client.for_request()
        assert "unreachable" in (view.predict("safety", items_for("safety")).error or "")
        assert len(attempts) == 1  # the hold is shared with the per-request views
        monkeypatch.setattr(model_client, "UNREACHABLE_HOLD_S", 0.0)
        client._held_until[0] = 0.0  # the hold is over
        client.predict("fare", items_for("fare"))
        assert attempts == ["/predict/fare", "/predict/fare"]


def test_the_timeout_is_a_hard_limit_on_the_whole_call() -> None:
    """A server that answers too slowly (here: a 1 s handler) loses to the stub at 100 ms."""

    finished = threading.Event()

    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(0.5)
        finished.set()
        return httpx.Response(200, json={"items": STUBS["crowd"](items_for("crowd"))})

    with ModelClient(
        settings=SETTINGS,
        base_url="http://ml-serving.test",
        timeout_ms=100,
        use_stub=ALL_REAL,
        transport=httpx.MockTransport(slow),
    ) as client:
        started = time.perf_counter()
        res = client.predict("crowd", items_for("crowd"))
        elapsed_ms = (time.perf_counter() - started) * 1000
    assert res.used_stub is True
    assert res.error is not None and "100 ms" in res.error
    assert elapsed_ms < 350, f"fallback took {elapsed_ms:.0f} ms"
    assert finished.wait(2.0)  # the abandoned call ends in its thread; its answer was dropped


def test_falls_back_on_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="model loading")

    with client_with(handler) as client:
        res = client.predict("fare", items_for("fare"))
    assert res.used_stub is True
    assert res.warning == "fare_is_estimate"
    assert res.error is not None and "503" in res.error


def test_falls_back_on_schema_violation() -> None:
    items = items_for("crowd")

    def handler(request: httpx.Request) -> httpx.Response:
        bad = [{"crowd_level": "Packed", "load_pct": 92, "seat_chance": 0.05} for _ in items]
        return httpx.Response(200, json={"items": bad})  # wrong enum, missing fields

    with client_with(handler) as client:
        res = client.predict("crowd", items)
    assert res.used_stub is True
    assert res.error is not None and "contract violated" in res.error
    assert res.model_version == MODEL_VERSIONS["crowd"]


def test_falls_back_on_wrong_item_count() -> None:
    items = items_for("eta")

    def handler(request: httpx.Request) -> httpx.Response:
        one = {"eta_p50_min": 40.0, "eta_p90_min": 55.0, "model_version": "eta-v0.2.0"}
        return httpx.Response(200, json={"items": [one]})  # two requested, one returned

    with client_with(handler) as client:
        res = client.predict("eta", items)
    assert res.used_stub is True
    assert res.warning == "traffic_unavailable"
    assert res.error is not None and "expected 2 outputs" in res.error


def test_falls_back_on_invalid_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>gateway</html>")

    with client_with(handler) as client:
        res = client.predict("lastmile", items_for("lastmile"))
    assert res.used_stub is True
    assert res.warning is None  # lastmile shows the estimate via is_estimate, not a code


def test_stub_warning_codes_match_open_item_o5() -> None:
    assert STUB_WARNING["crowd"] == "crowd_is_estimate"
    assert STUB_WARNING["delay"] == "delay_is_estimate"
    assert STUB_WARNING["safety"] == "safety_is_estimate"
    assert STUB_WARNING["fare"] == "fare_is_estimate"
    assert STUB_WARNING["eta"] == "traffic_unavailable"


def test_every_call_is_recorded_for_model_call_log() -> None:
    with client_with(never_called, use_stub=dict.fromkeys(MODEL_NAMES, True)) as client:
        for model in MODEL_NAMES:
            client.predict(model, items_for(model))
    assert [c.model for c in client.calls] == list(MODEL_NAMES)
    assert all(c.used_stub and c.latency_ms >= 0 for c in client.calls)
