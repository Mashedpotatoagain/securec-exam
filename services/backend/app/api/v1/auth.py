"""Authentication endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, bad_request, unauthorized
from app.core.util import ok
from app.db import get_db
from app.security.deps import Principal, client_ip, get_principal
from app.security.passwords import hash_secret, validate_password_strength, verify_secret
from app.services import audit, auth, institution, oidc

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    client_kind: Literal["web", "desktop"] = "web"


class CredentialLoginIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=320, description="Roll number or institutional email")
    credential: str = Field(min_length=4, max_length=64)
    client_instance_id: str = Field(min_length=8, max_length=64)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)
    # Chosen by the client for one renewal and sent again if it has to repeat that renewal.
    retry_key: str | None = Field(default=None, min_length=16, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class OidcExchangeIn(BaseModel):
    code: str = Field(min_length=20, max_length=200)
    code_verifier: str = Field(min_length=43, max_length=128)


@router.post("/login", summary="Sign in with email and password (staff accounts)")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    return ok(auth.login_password(db, body.email, body.password, client_ip(request), body.client_kind))


@router.post("/student/credential-login", summary="Sign in with an examination credential")
def credential_login(body: CredentialLoginIn, request: Request, db: Session = Depends(get_db)):
    return ok(
        auth.login_credential(db, body.identifier, body.credential, body.client_instance_id, client_ip(request))
    )


@router.post("/refresh", summary="Exchange a refresh token for new tokens")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    return ok(auth.refresh(db, body.refresh_token, body.retry_key))


@router.post("/logout", summary="Revoke a refresh token and its family")
def logout(body: RefreshIn, db: Session = Depends(get_db)):
    auth.logout(db, body.refresh_token)
    return ok({"signed_out": True})


@router.get("/me", summary="The signed-in user")
def me(principal: Principal = Depends(get_principal)):
    return ok(auth.serialize_user(principal.user))


@router.post("/change-password", summary="Change own password")
def change_password(
    body: ChangePasswordIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    user = principal.user
    if not user.password_hash or not verify_secret(user.password_hash, body.current_password):
        raise unauthorized("INVALID_CREDENTIALS", "The current password is incorrect")
    problem = validate_password_strength(body.new_password)
    if problem:
        raise bad_request("WEAK_PASSWORD", problem)
    user.password_hash = hash_secret(body.new_password)
    user.must_change_password = False
    auth.revoke_all_for_user(db, user.id)
    audit.record(db, principal, "auth.password_changed", "user", user.id)
    tokens = auth.issue_tokens(db, user)
    db.commit()
    return ok({k: v for k, v in tokens.items() if not k.startswith("_")})


@router.get("/config", summary="Sign-in methods offered by this server")
def auth_config(db: Session = Depends(get_db)):
    """Also carries what the institution wants students to see: who to contact
    and how to contest a recorded incident."""
    settings = get_settings()
    return ok(
        {
            **institution.public_info(db),
            "oidc_enabled": settings.oidc_enabled,
            "oidc_provider_name": settings.oidc_provider_name,
            "credential_login_enabled": True,
            "min_client_version": settings.min_client_version,
        }
    )


@router.get("/oidc/start", summary="Begin institutional sign-in")
def oidc_start(
    client: Literal["web", "desktop"] = Query(...),
    redirect_uri: str = Query(..., max_length=300),
    code_challenge: str = Query(..., max_length=128),
    state: str = Query("", max_length=128),
    db: Session = Depends(get_db),
):
    return RedirectResponse(oidc.start(db, client, redirect_uri, code_challenge, state), status_code=302)


@router.get("/oidc/callback", summary="Identity provider callback", include_in_schema=False)
def oidc_callback(
    state: str = Query("", max_length=200),
    code: str = Query("", max_length=2000),
    error: str = Query("", max_length=200),
    db: Session = Depends(get_db),
):
    if error or not code or not state:
        raise ApiError(403, "OIDC_DENIED", "Sign-in was cancelled or refused by the identity provider")
    return RedirectResponse(oidc.complete(db, state, code), status_code=302)


@router.post("/oidc/exchange", summary="Redeem a sign-in hand-off code")
def oidc_exchange(body: OidcExchangeIn, db: Session = Depends(get_db)):
    return ok(oidc.exchange(db, body.code, body.code_verifier))
