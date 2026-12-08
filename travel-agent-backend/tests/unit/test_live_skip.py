"""tests/live.py: which live-test failures are "Google is busy or slow" (skip) and which are real
failures. No network: the errors are built by hand, shaped like the ones Gemini and gTTS raise."""

from __future__ import annotations

import pytest
import requests
from google.genai import errors
from gtts.tts import gTTSError

from app.clients.llm_client import LLMError
from app.clients.service_errors import ServiceError
from tests.live import busy_reason


def http_response(status: int) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.reason = "Too Many Requests" if status == 429 else "Service Unavailable"
    return response


def wrapped(cause: BaseException, outer: Exception) -> Exception:
    """`outer` raised `from cause`, like the clients wrap provider errors."""
    try:
        raise outer from cause
    except Exception as exc:  # noqa: BLE001
        return exc


def gtts_failure(cause: BaseException) -> gTTSError:
    """gTTS raises its own error INSIDE `except`, so the cause is only in __context__."""
    try:
        try:
            raise cause
        except BaseException:  # noqa: BLE001
            raise gTTSError("Failed to connect. Probable cause: Unknown") from None
    except gTTSError as exc:
        exc.__suppress_context__ = False
        return exc


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (LLMError("unavailable", "HTTP 503: high demand", status=503), "HTTP 503"),
        (LLMError("unavailable", "HTTP 429: quota", status=429), "HTTP 429"),
        (LLMError("timeout", "no answer within 10000 ms"), "timeout"),
        (ServiceError("timeout", "gTTS: no answer within 10000 ms"), "timeout"),
        (
            wrapped(
                gTTSError(msg="429 (Too Many Requests) from TTS API", response=http_response(429)),
                ServiceError("unavailable", "gTTS: 429"),
            ),
            "HTTP 429",
        ),
        (
            wrapped(
                gTTSError(msg="503", response=http_response(503)), ServiceError("unavailable", "x")
            ),
            "HTTP 503",
        ),
        (
            wrapped(
                gtts_failure(requests.ReadTimeout("read timed out")),
                ServiceError("unavailable", "gTTS: Failed to connect"),
            ),
            "timeout",
        ),
        (
            wrapped(
                errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE"}}),
                LLMError("unavailable", "wrapped without status"),
            ),
            "HTTP 503",
        ),
    ],
)
def test_busy_or_slow_google_is_a_skip(error: BaseException, reason: str) -> None:
    assert busy_reason(error) == reason


@pytest.mark.parametrize(
    "error",
    [
        LLMError("bad_output", "not JSON"),
        LLMError("unavailable", "HTTP 400: bad request", status=400),
        LLMError("unavailable", "ConnectionError: no route to host"),
        ServiceError("bad_output", "gTTS did not return MP3 audio"),
        wrapped(
            gTTSError(msg="403 (Forbidden)", response=http_response(403)),
            ServiceError("unavailable", "gTTS: 403"),
        ),
        AssertionError("wrong destination"),
    ],
)
def test_real_failures_still_fail(error: BaseException) -> None:
    assert busy_reason(error) is None
