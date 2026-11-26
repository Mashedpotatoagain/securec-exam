"""Authentication dependencies.

Roles are read from the database on every request. The roles carried inside
the token are informational only, so revoking a role or deactivating an account
takes effect immediately rather than when the token expires.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import forbidden, unauthorized
from app.db import get_db
from app.enums import STAFF_ROLES, Role
from app.models import User
from app.security import ratelimit
from app.security.tokens import decode_access_token


@dataclass
class Principal:
    user: User
    roles: set[str] = field(default_factory=set)
    ip: str = ""

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def is_admin(self) -> bool:
        return Role.SYSTEM_ADMIN.value in self.roles

    @property
    def is_staff(self) -> bool:
        return bool(self.roles & {r.value for r in STAFF_ROLES})

    @property
    def is_student(self) -> bool:
        return Role.STUDENT.value in self.roles

    def has(self, *roles: Role) -> bool:
        return bool(self.roles & {r.value for r in roles})


def client_ip(request: Request) -> str:
    """Client address, honouring ``X-Forwarded-For`` only behind trusted proxies."""
    settings = get_settings()
    peer = request.client.host if request.client else ""
    if settings.trusted_proxy_count > 0:
        forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(forwarded) >= settings.trusted_proxy_count:
            return forwarded[-settings.trusted_proxy_count]
    return peer


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise unauthorized()
    return token.strip()


def principal_from_token(db: Session, token: str, ip: str = "") -> Principal:
    claims = decode_access_token(token)
    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError) as exc:
        raise unauthorized("TOKEN_INVALID", "The access token is not valid") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized("ACCOUNT_DISABLED", "This account is not active")
    return Principal(user=user, roles=user.role_names, ip=ip)


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    ip = client_ip(request)
    principal = principal_from_token(db, bearer_token(request), ip)
    # End the transaction before returning. The framework runs this dependency
    # and the endpoint as separate steps, each on a worker thread from a limited
    # pool. A transaction left open here would keep a database connection (on
    # SQLite, the single writer's turn) while the request waits for a worker
    # thread; under load every worker thread is then taken by requests waiting
    # for a connection, and nothing moves until time-outs fire. The loaded
    # account stays usable: sessions do not expire objects on commit.
    db.commit()
    settings = get_settings()
    ratelimit.enforce(f"api:{principal.id}", settings.api_rate_per_minute)
    request.state.principal = principal
    return principal


def require_roles(*roles: Role) -> Callable[..., Principal]:
    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has(*roles):
            raise forbidden()
        return principal

    return dependency


def require_staff(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_staff:
        raise forbidden()
    return principal


def require_student(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_student:
        raise forbidden("STUDENT_ONLY", "Only students can do this")
    return principal


require_admin = require_roles(Role.SYSTEM_ADMIN)
require_instructor = require_roles(Role.SYSTEM_ADMIN, Role.INSTRUCTOR)
