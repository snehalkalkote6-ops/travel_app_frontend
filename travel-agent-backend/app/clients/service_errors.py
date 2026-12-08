"""One error type for the language services (ASR, translation, TTS), whatever the provider.

Like LLMError: `code` says why, the caller decides the fallback (CLAUDE.md rule 4).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Literal, TypeVar

ServiceErrorCode = Literal["not_configured", "timeout", "unavailable", "bad_output"]

T = TypeVar("T")


class ServiceError(Exception):
    def __init__(self, code: ServiceErrorCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code: ServiceErrorCode = code
        self.message = message


async def within(awaitable: Awaitable[T], timeout_s: float, what: str) -> T:
    """Await with a hard time limit; every failure becomes a ServiceError.

    The hard limit matters on this project's Windows PC, where a connect to a closed 127.0.0.1
    port is never refused and would otherwise wait for the whole client timeout.
    """
    try:
        return await asyncio.wait_for(awaitable, timeout_s)
    except TimeoutError as exc:
        message = f"{what}: no answer within {timeout_s * 1000:.0f} ms"
        raise ServiceError("timeout", message) from exc
    except ServiceError:
        raise
    except Exception as exc:  # noqa: BLE001 - network errors, SDK bugs: one error type out
        raise ServiceError("unavailable", f"{what}: {type(exc).__name__}: {exc}") from exc
