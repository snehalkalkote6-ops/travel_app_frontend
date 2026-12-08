"""Live tests (marker `live`): tell "Google is busy or slow" apart from "our code is wrong".

Live tests call the real internet (Gemini, gTTS). They are excluded from the default run
(pyproject.toml: addopts -m "not live") and run on purpose with `.\\tasks.ps1 test-live`
(= python -m pytest -m live). When Google answers HTTP 503 / 429 or does not answer in time,
the test is SKIPPED with a clear message instead of failing: see busy_reason().
"""

from __future__ import annotations

import httpx
import requests

from app.clients.llm_client import LLMError
from app.clients.service_errors import ServiceError

BUSY_STATUSES = frozenset({429, 503})


def _status(exc: BaseException) -> int | None:
    """The HTTP status an error carries, whichever library raised it."""
    if isinstance(exc, LLMError):
        return exc.status
    # gTTS keeps the response in .rsp, requests / httpx in .response. Not `rsp or response`:
    # a requests.Response with status 4xx/5xx is falsy, exactly the ones we look for.
    response = getattr(exc, "rsp", None)
    if response is None:
        response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        status = getattr(exc, "code", None)  # google.genai APIError
    return status if isinstance(status, int) else None


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, LLMError | ServiceError):
        return exc.code == "timeout"
    return isinstance(exc, TimeoutError | requests.Timeout | httpx.TimeoutException)


def busy_reason(exc: BaseException) -> str | None:
    """Why a live call failed for reasons outside our code (HTTP 503 / 429, timeout), or None.

    Follows the exception chain (__cause__ / __context__): the clients wrap provider errors,
    e.g. gTTS's "429 (Too Many Requests)" arrives as ServiceError("unavailable") caused by it.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        status = _status(current)
        if status in BUSY_STATUSES:
            return f"HTTP {status}"
        if _is_timeout(current):
            return "timeout"
        current = current.__cause__ or current.__context__
    return None


def skip_message(service: str, reason: str, exc: BaseException) -> str:
    return (
        f"{service} busy or slow ({reason}): live test skipped, not failed - "
        f"Google's side, not our code. {exc}"
    )
