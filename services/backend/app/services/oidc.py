"""OpenID Connect sign-in with a PKCE-bound hand-off (ADR-009).

The server is the confidential client. A desktop or web client starts the flow
with its own PKCE challenge; after the provider authenticates the user the
server redirects back to the client with a one-time code that only the holder
of the matching verifier can exchange for tokens.

Accounts are never created here. The authenticated email must already belong
to an active user (a rostered student or a staff account).
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import time
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, bad_request, forbidden
from app.core.util import as_utc, sha256_hex, utcnow
from app.models import OidcLoginRequest, User
from app.services import auth

REQUEST_TTL_SECONDS = 600
_CACHE_TTL = 3600
_cache: dict[str, tuple[float, Any]] = {}
_LOOPBACK = re.compile(r"^http://127\.0\.0\.1:\d{2,5}/callback$")
_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")

# Overridable in tests to point at a fake identity provider.
_transport: httpx.BaseTransport | None = None


def set_transport(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport
    _cache.clear()


def _client() -> httpx.Client:
    return httpx.Client(timeout=10.0, transport=_transport)


def _cached(key: str, loader) -> Any:  # type: ignore[no-untyped-def]
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < _CACHE_TTL:
        return hit[1]
    value = loader()
    _cache[key] = (now, value)
    return value


def discovery() -> dict[str, Any]:
    settings = get_settings()
    issuer = (settings.oidc_issuer or "").rstrip("/")

    def load() -> dict[str, Any]:
        with _client() as client:
            response = client.get(f"{issuer}/.well-known/openid-configuration")
            response.raise_for_status()
            return response.json()

    return _cached(f"discovery:{issuer}", load)


def _jwks() -> dict[str, Any]:
    uri = discovery()["jwks_uri"]

    def load() -> dict[str, Any]:
        with _client() as client:
            response = client.get(uri)
            response.raise_for_status()
            return response.json()

    return _cached(f"jwks:{uri}", load)


def s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def callback_url() -> str:
    return get_settings().public_base_url.rstrip("/") + "/api/v1/auth/oidc/callback"


def _require_enabled() -> None:
    if not get_settings().oidc_enabled:
        raise ApiError(404, "OIDC_DISABLED", "Institutional sign-in is not configured on this server")


def validate_client_redirect(client_kind: str, redirect_uri: str) -> None:
    settings = get_settings()
    if client_kind == "desktop":
        if not _LOOPBACK.match(redirect_uri):
            raise bad_request("REDIRECT_INVALID", "Desktop sign-in must return to a 127.0.0.1 loopback address")
    elif client_kind == "web":
        expected = settings.admin_web_url.rstrip("/") + "/auth/callback"
        if redirect_uri != expected:
            raise bad_request("REDIRECT_INVALID", "Unexpected redirect address")
    else:
        raise bad_request("CLIENT_INVALID", "Unknown client kind")


def start(db: Session, client_kind: str, redirect_uri: str, code_challenge: str, client_state: str) -> str:
    """Record a sign-in attempt and return the provider URL to redirect to."""
    _require_enabled()
    validate_client_redirect(client_kind, redirect_uri)
    if not _CHALLENGE.match(code_challenge):
        raise bad_request("CHALLENGE_INVALID", "A PKCE S256 code challenge is required")
    settings = get_settings()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    provider_verifier = secrets.token_urlsafe(64)
    db.add(
        OidcLoginRequest(
            state=state,
            nonce=nonce,
            provider_verifier=provider_verifier,
            client_challenge=code_challenge,
            client_kind=client_kind,
            client_redirect=redirect_uri,
            client_state=client_state[:128],
            expires_at=utcnow() + timedelta(seconds=REQUEST_TTL_SECONDS),
        )
    )
    db.commit()
    params = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": callback_url(),
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": s256(provider_verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    domains = settings.email_domain_list
    if len(domains) == 1:
        params["hd"] = domains[0]
    return discovery()["authorization_endpoint"] + "?" + urlencode(params)


def _verify_id_token(id_token: str, nonce: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(id_token)
        keys = jwt.PyJWKSet.from_dict(_jwks())
        key = next((k for k in keys.keys if k.key_id == header.get("kid")), None)
        if key is None:
            _cache.clear()  # keys may have rotated
            keys = jwt.PyJWKSet.from_dict(_jwks())
            key = next((k for k in keys.keys if k.key_id == header.get("kid")), None)
        if key is None:
            raise jwt.InvalidTokenError("signing key not found")
        claims = jwt.decode(
            id_token,
            key=key.key,
            algorithms=["RS256", "ES256"],
            audience=settings.oidc_client_id,
            issuer=discovery()["issuer"],
            options={"require": ["exp", "iat", "sub"]},
        )
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise forbidden("ID_TOKEN_INVALID", "The identity provider's response could not be verified") from exc
    if claims.get("nonce") != nonce:
        raise forbidden("ID_TOKEN_INVALID", "The identity provider's response could not be verified")
    return claims


def complete(db: Session, state: str, code: str) -> str:
    """Handle the provider callback. Returns the client URL to redirect to."""
    _require_enabled()
    settings = get_settings()
    request = db.scalar(select(OidcLoginRequest).where(OidcLoginRequest.state == state).with_for_update())
    now = utcnow()
    if request is None or request.handoff_hash is not None or (as_utc(request.expires_at) or now) < now:
        raise forbidden("OIDC_STATE_INVALID", "This sign-in attempt has expired. Start again.")

    with _client() as client:
        response = client.post(
            discovery()["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": callback_url(),
                "client_id": settings.oidc_client_id,
                "client_secret": settings.oidc_client_secret,
                "code_verifier": request.provider_verifier,
            },
        )
    if response.status_code != 200:
        raise forbidden("OIDC_EXCHANGE_FAILED", "The identity provider rejected the sign-in")
    claims = _verify_id_token(response.json().get("id_token", ""), request.nonce)

    email = str(claims.get("email", "")).lower()
    if not email or claims.get("email_verified") is False:
        raise forbidden("EMAIL_UNVERIFIED", "Your institutional email address is not verified")
    if not auth.email_domain_allowed(email):
        raise forbidden("DOMAIN_NOT_ALLOWED", "Sign in with your institutional account")

    subject = f"{claims['iss']}|{claims['sub']}"
    user = db.scalar(select(User).where(User.oidc_subject == subject))
    if user is None:
        user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active:
        raise forbidden(
            "ACCOUNT_NOT_REGISTERED",
            "This account is not registered for any examination. Contact your instructor.",
        )
    if user.oidc_subject and user.oidc_subject != subject:
        raise forbidden("ACCOUNT_MISMATCH", "This email is linked to a different institutional identity")
    user.oidc_subject = subject

    handoff = secrets.token_urlsafe(32)
    request.handoff_hash = sha256_hex(handoff)
    request.user_id = user.id
    request.expires_at = now + timedelta(seconds=120)
    db.commit()
    separator = "&" if urlparse(request.client_redirect).query else "?"
    return request.client_redirect + separator + urlencode({"code": handoff, "state": request.client_state})


def exchange(db: Session, handoff_code: str, code_verifier: str) -> dict[str, Any]:
    """Redeem a hand-off code. Requires the PKCE verifier that started the flow."""
    _require_enabled()
    request = db.scalar(
        select(OidcLoginRequest)
        .where(OidcLoginRequest.handoff_hash == sha256_hex(handoff_code))
        .with_for_update()
    )
    now = utcnow()
    invalid = forbidden("HANDOFF_INVALID", "This sign-in code is not valid. Start again.")
    if request is None or request.consumed_at is not None or request.user_id is None:
        raise invalid
    if (as_utc(request.expires_at) or now) < now:
        raise invalid
    if not secrets.compare_digest(s256(code_verifier), request.client_challenge):
        raise invalid
    request.consumed_at = now
    user = db.get(User, request.user_id)
    if user is None or not user.is_active:
        raise invalid
    user.last_login_at = now
    tokens = auth.issue_tokens(db, user, request.client_kind)
    db.commit()
    return {k: v for k, v in tokens.items() if not k.startswith("_")}
