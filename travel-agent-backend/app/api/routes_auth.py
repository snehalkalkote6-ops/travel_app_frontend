"""OTP login (Backend Guide section 6): request -> verify -> access + refresh tokens -> refresh.

DEMO_MODE=true accepts DEMO_OTP for any phone, so the demo never depends on an SMS provider. Real
OTPs are stored in Redis (otp:{phone_hash}, OTP_TTL_S) and would be sent by an SMS client later.
Only phone_hash is ever stored (section 13).
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import RedisDep, SessionDep, SettingsDep
from app.core.errors import AppError, UnauthorizedError
from app.core.security import (
    InvalidToken,
    create_token,
    decode_token,
    new_otp,
    new_user_id,
    normalise_phone,
    otp_matches,
    phone_hash,
)
from app.data.models import User, UserPreferences
from app.schemas.common import Language

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/auth", tags=["auth"])

OTP_REQUESTS_PER_HOUR = 5
OTP_ATTEMPTS_MAX = 5


class PhoneBody(BaseModel):
    phone: str = Field(min_length=10, max_length=20, examples=["+919876543210"])

    @field_validator("phone")
    @classmethod
    def _normalise(cls, v: str) -> str:
        return normalise_phone(v)


class OtpRequestOut(BaseModel):
    sent: bool
    demo: bool
    expires_in_s: int


class OtpVerifyBody(PhoneBody):
    otp: str = Field(min_length=4, max_length=8)
    language: Language | None = None


class TokenUser(BaseModel):
    id: str
    language: str
    is_new: bool


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int  # access token lifetime in seconds
    user: TokenUser


class RefreshBody(BaseModel):
    refresh_token: str = Field(min_length=10)


def _refresh_key(jti: str) -> str:
    return f"refresh:{jti}"


async def _issue_tokens(
    user: User, is_new: bool, redis: RedisDep, settings: SettingsDep
) -> TokenOut:
    access, _ = create_token(user.id, "access", settings)
    refresh, claims = create_token(user.id, "refresh", settings)
    # Whitelist the refresh jti so logout or rotation can revoke it.
    await redis.set(_refresh_key(claims.jti), user.id, ex=settings.refresh_token_days * 86400)
    return TokenOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_min * 60,
        user=TokenUser(id=user.id, language=user.language, is_new=is_new),
    )


@router.post("/otp/request", response_model=OtpRequestOut)
async def otp_request(body: PhoneBody, redis: RedisDep, settings: SettingsDep) -> OtpRequestOut:
    digest = phone_hash(body.phone, settings)
    counter = f"otp_req:{digest}"
    sent = await redis.incr(counter)
    if sent == 1:
        await redis.expire(counter, 3600)
    if sent > OTP_REQUESTS_PER_HOUR:
        raise AppError(
            "too many OTP requests; try again later", code="rate_limited", status_code=429
        )

    if not settings.demo_mode:
        otp = new_otp()
        await redis.set(f"otp:{digest}", otp, ex=settings.otp_ttl_s)
        await redis.delete(f"otp_attempts:{digest}")
        # TODO(week 5): send through an SMS client in app/clients/. Until then the OTP is logged.
        log.info("OTP issued for phone_hash=%s...: %s", digest[:8], otp)
    return OtpRequestOut(sent=True, demo=settings.demo_mode, expires_in_s=settings.otp_ttl_s)


@router.post("/otp/verify", response_model=TokenOut)
async def otp_verify(
    body: OtpVerifyBody, session: SessionDep, redis: RedisDep, settings: SettingsDep
) -> TokenOut:
    digest = phone_hash(body.phone, settings)

    if settings.demo_mode and otp_matches(body.otp, settings.demo_otp):
        pass  # demo login
    else:
        attempts = await redis.incr(f"otp_attempts:{digest}")
        if attempts == 1:
            await redis.expire(f"otp_attempts:{digest}", settings.otp_ttl_s)
        if attempts > OTP_ATTEMPTS_MAX:
            raise AppError(
                "too many wrong attempts; request a new OTP", code="rate_limited", status_code=429
            )
        expected = await redis.get(f"otp:{digest}")
        if expected is None or not otp_matches(body.otp, str(expected)):
            raise UnauthorizedError("wrong or expired OTP")
        await redis.delete(f"otp:{digest}", f"otp_attempts:{digest}")

    async with session.begin():
        user = await session.scalar(select(User).where(User.phone_hash == digest))
        is_new = user is None
        if user is None:
            user = User(
                id=new_user_id(),
                phone_hash=digest,
                language=str(body.language or Language.en),
            )
            session.add(user)
            session.add(UserPreferences(user_id=user.id))
        elif body.language is not None:
            user.language = str(body.language)
        await session.flush()
    return await _issue_tokens(user, is_new, redis, settings)


@router.post("/refresh", response_model=TokenOut)
async def refresh(
    body: RefreshBody, session: SessionDep, redis: RedisDep, settings: SettingsDep
) -> TokenOut:
    try:
        claims = decode_token(body.refresh_token, "refresh", settings)
    except InvalidToken as exc:
        raise UnauthorizedError(str(exc)) from exc
    owner = await redis.get(_refresh_key(claims.jti))
    if owner is None or str(owner) != claims.user_id:
        raise UnauthorizedError("refresh token revoked or unknown")
    user = await session.get(User, claims.user_id)
    if user is None:
        raise UnauthorizedError("unknown user")
    await redis.delete(_refresh_key(claims.jti))  # rotate: the old refresh token dies here
    return await _issue_tokens(user, False, redis, settings)
