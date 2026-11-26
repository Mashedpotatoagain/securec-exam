"""Access tokens (signed, short-lived) and refresh tokens (opaque, rotating)."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

import jwt

from app.core.config import get_settings
from app.core.errors import unauthorized
from app.core.util import sha256_hex, utcnow

ALGORITHM = "HS256"
ISSUER = "securec-exam"


def create_access_token(user_id: uuid.UUID, roles: set[str]) -> tuple[str, datetime]:
    settings = get_settings()
    now = utcnow()
    expires = now + timedelta(seconds=settings.access_token_ttl_seconds)
    claims = {
        "iss": ISSUER,
        "sub": str(user_id),
        "typ": "access",
        "roles": sorted(roles),
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(claims, settings.secret_key, algorithm=ALGORITHM), expires


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise unauthorized("TOKEN_EXPIRED", "The access token has expired") from exc
    except jwt.PyJWTError as exc:
        raise unauthorized("TOKEN_INVALID", "The access token is not valid") from exc
    if claims.get("typ") != "access":
        raise unauthorized("TOKEN_INVALID", "The access token is not valid")
    return claims


def new_refresh_token() -> tuple[str, str]:
    """Return ``(plain_token, sha256_hash)``. Only the hash is stored."""
    plain = secrets.token_urlsafe(48)
    return plain, sha256_hex(plain)


def hash_refresh_token(plain: str) -> str:
    return sha256_hex(plain)
