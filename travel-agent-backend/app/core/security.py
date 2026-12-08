"""Tokens, phone hashing and OTP helpers (Backend Guide section 13).

- Phone numbers are never stored: users.phone_hash = HMAC-SHA256(PHONE_HASH_SALT, normalised phone).
- Access tokens are JWTs (HS256) that expire after ACCESS_TOKEN_MIN; refresh tokens after
  REFRESH_TOKEN_DAYS. Both carry sub (user id), type and a jti so refresh tokens can be revoked.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt

from app.core.config import Settings

TokenType = Literal["access", "refresh"]
ALGORITHM = "HS256"
_PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")


class InvalidToken(ValueError):
    """Signature, expiry, type or shape of a token is wrong."""


def normalise_phone(phone: str) -> str:
    """Digits only with country code; a bare 10-digit Indian number gets +91."""
    cleaned = re.sub(r"[\s\-()]", "", phone)
    if not _PHONE_RE.match(cleaned):
        raise ValueError("phone must be 10 to 15 digits, optionally starting with +")
    digits = cleaned.lstrip("+")
    if len(digits) == 10:
        digits = "91" + digits
    return "+" + digits


def phone_hash(phone: str, settings: Settings) -> str:
    key = settings.phone_hash_salt.encode("utf-8")
    return hmac.new(key, normalise_phone(phone).encode("utf-8"), hashlib.sha256).hexdigest()


def new_user_id() -> str:
    return "u_" + uuid.uuid4().hex[:12]


def new_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def otp_matches(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.strip().encode(), expected.strip().encode())


@dataclass(frozen=True)
class TokenClaims:
    user_id: str
    type: TokenType
    jti: str
    expires_at: datetime


def create_token(user_id: str, type_: TokenType, settings: Settings) -> tuple[str, TokenClaims]:
    now = datetime.now(UTC)
    ttl = (
        timedelta(minutes=settings.access_token_min)
        if type_ == "access"
        else timedelta(days=settings.refresh_token_days)
    )
    claims = TokenClaims(user_id=user_id, type=type_, jti=uuid.uuid4().hex, expires_at=now + ttl)
    payload: dict[str, Any] = {
        "sub": user_id,
        "type": type_,
        "jti": claims.jti,
        "iat": int(now.timestamp()),
        "exp": int(claims.expires_at.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM), claims


def decode_token(token: str, expected_type: TokenType, settings: Settings) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "type", "jti", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise InvalidToken("token expired") from exc
    except jwt.PyJWTError as exc:
        raise InvalidToken("invalid token") from exc
    if payload.get("type") != expected_type:
        raise InvalidToken(f"expected a {expected_type} token")
    return TokenClaims(
        user_id=str(payload["sub"]),
        type=expected_type,
        jti=str(payload["jti"]),
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
    )
