"""Request dependencies: settings, Redis, current user from the Bearer token, rate limit.

The user id comes from the token only (Backend Guide section 6): any user_id in a request body is
ignored by the routes.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal

import redis.asyncio as redis
from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError, RateLimitedError, UnauthorizedError
from app.core.security import InvalidToken, decode_token
from app.data.db import get_session
from app.data.models import User

log = logging.getLogger(__name__)

bearer = HTTPBearer(auto_error=False)

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_redis(request: Request) -> redis.Redis:
    client: redis.Redis = request.app.state.redis
    return client


RedisDep = Annotated[redis.Redis, Depends(get_redis)]


def get_optional_redis(request: Request) -> redis.Redis | None:
    """For best-effort extras that must never fail the request (e.g. the voice owner record)."""
    client: redis.Redis | None = getattr(request.app.state, "redis", None)
    return client


OptionalRedisDep = Annotated[redis.Redis | None, Depends(get_optional_redis)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: SessionDep,
    settings: SettingsDep,
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("missing bearer token")
    try:
        claims = decode_token(credentials.credentials, "access", settings)
    except InvalidToken as exc:
        raise UnauthorizedError(str(exc)) from exc
    user = await session.get(User, claims.user_id)
    if user is None:
        raise UnauthorizedError("unknown user")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_service_token(
    settings: SettingsDep,
    x_service_token: Annotated[str | None, Header()] = None,
) -> None:
    """/internal/* routes: the X-Service-Token header must equal INTERNAL_SERVICE_TOKEN.

    No user token works here. An empty INTERNAL_SERVICE_TOKEN switches the routes off (503), so
    a forgotten setting never leaves them open.
    """
    expected = settings.internal_service_token
    if not expected:
        raise AppError(
            "internal routes are switched off (INTERNAL_SERVICE_TOKEN is empty)",
            code="not_configured",
            status_code=503,
        )
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise UnauthorizedError("missing or wrong service token")


def utc_now() -> datetime:
    return datetime.now(UTC)


def get_clock() -> Callable[[], datetime]:
    """The server clock as a dependency, so tests can freeze it (POST /v1/plan checks `now`)."""
    return utc_now


ClockDep = Annotated[Callable[[], datetime], Depends(get_clock)]


Window = Literal["minute", "hour"]
WINDOW_FORMAT: dict[Window, tuple[str, int]] = {
    "minute": ("%Y%m%d%H%M", 60),
    "hour": ("%Y%m%d%H", 3600),
}


class RateLimiter:
    """Fixed window per user: key {scope}:{user_id}:{window}, INCR + expiry of the window.

    The plan limit is rate:{user_id}:{UTC minute} with a 60 s expiry (30 per minute by default);
    the feedback limit is feedback:{user_id}:{UTC hour} with a 3600 s expiry (20 per hour).
    If Redis is unreachable the request is allowed and a warning is logged: a cache outage must not
    take the whole API down (golden rule 4). Over the limit -> 429 in the standard error format.
    `clock` gives the current time (UTC wall clock in production); tests pass a frozen one so a
    burst of requests cannot straddle a window boundary.
    """

    def __init__(
        self,
        limit: int | None = None,
        scope: str = "rate",
        clock: Callable[[], datetime] = utc_now,
        *,
        per: Window = "minute",
        what: str = "plan",
    ) -> None:
        self.limit = limit
        self.scope = scope
        self.clock = clock
        self.per = per
        self.what = what

    async def __call__(self, user: CurrentUser, client: RedisDep, settings: SettingsDep) -> None:
        limit = self.limit if self.limit is not None else settings.plan_rate_limit_per_min
        fmt, expiry_s = WINDOW_FORMAT[self.per]
        window = self.clock().astimezone(UTC).strftime(fmt)
        key = f"{self.scope}:{user.id}:{window}"
        try:
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, expiry_s)
        except Exception as exc:  # noqa: BLE001 - fail open, see docstring
            log.warning("rate limiter unavailable (%s); allowing request", exc)
            return
        if count > limit:
            raise RateLimitedError(
                f"limit is {limit} {self.what} calls per {self.per}; try again shortly"
            )


plan_rate_limit = RateLimiter()  # limit from PLAN_RATE_LIMIT_PER_MIN at call time
FEEDBACK_PER_HOUR = 20  # crowd taps and ratings: enough for a commute, too few for a flood
feedback_rate_limit = RateLimiter(FEEDBACK_PER_HOUR, scope="feedback", per="hour", what="feedback")
