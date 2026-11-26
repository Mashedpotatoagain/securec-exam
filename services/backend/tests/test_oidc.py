"""Institutional sign-in, exercised against an in-process fake identity provider.

The fake provider implements discovery, a JWKS endpoint and the token endpoint
with a real RSA key, so ID-token signature, issuer, audience and nonce checks
all run for real. What is not covered here is a live Google or institutional
provider; see ``docs/KNOWN_LIMITATIONS.md``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from collections.abc import Iterator
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings
from app.services import oidc
from tests.helpers import API, World

ISSUER = "https://idp.college.edu"
CLIENT_ID = "securec-client"
CLIENT_SECRET = "idp-client-secret"


class FakeProvider:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "key-1"
        self.codes: dict[str, dict] = {}
        self.claims_override: dict = {}
        self.signing_key = self.key
        self.token_requests: list[dict] = []

    def authorize(self, url: str, email: str, sub: str = "subject-1") -> str:
        """Play the user's part: 'sign in' and return the authorization code."""
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        assert query["client_id"] == CLIENT_ID and query["response_type"] == "code"
        assert query["code_challenge_method"] == "S256" and query["redirect_uri"].endswith("/api/v1/auth/oidc/callback")
        code = secrets.token_urlsafe(16)
        self.codes[code] = {"email": email, "sub": sub, "nonce": query["nonce"], "challenge": query["code_challenge"]}
        return code

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks",
            })
        if request.url.path == "/jwks":
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
            return httpx.Response(200, json={"keys": [{**jwk, "kid": self.kid, "use": "sig", "alg": "RS256"}]})
        if request.url.path == "/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.token_requests.append(form)
            grant = self.codes.pop(form.get("code", ""), None)
            if grant is None or form.get("client_secret") != CLIENT_SECRET:
                return httpx.Response(400, json={"error": "invalid_grant"})
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != grant["challenge"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            claims = {"iss": ISSUER, "aud": CLIENT_ID, "sub": grant["sub"], "email": grant["email"],
                      "email_verified": True, "nonce": grant["nonce"], "iat": now, "exp": now + 300,
                      **self.claims_override}
            token = jwt.encode(claims, self.signing_key, algorithm="RS256", headers={"kid": self.kid})
            return httpx.Response(200, json={"id_token": token, "access_token": "unused", "token_type": "Bearer"})
        return httpx.Response(404)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeProvider]:
    settings = get_settings()
    monkeypatch.setattr(settings, "oidc_issuer", ISSUER)
    monkeypatch.setattr(settings, "oidc_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "oidc_client_secret", CLIENT_SECRET)
    fake = FakeProvider()
    oidc.set_transport(httpx.MockTransport(fake.handler))
    yield fake
    oidc.set_transport(None)


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, oidc.s256(verifier)


def _start(world: World, challenge: str, client: str = "desktop", redirect: str = "http://127.0.0.1:53124/callback"):
    return world.client.get(
        f"{API}/auth/oidc/start",
        params={"client": client, "redirect_uri": redirect, "code_challenge": challenge, "state": "client-state-1"},
        follow_redirects=False,
    )


def _sign_in(world: World, provider: FakeProvider, email: str, **kwargs) -> tuple[httpx.Response, str]:
    """Run start -> provider -> callback. Returns the callback response and verifier."""
    verifier, challenge = _pkce()
    started = _start(world, challenge)
    assert started.status_code == 302 and started.headers["location"].startswith(f"{ISSUER}/authorize?")
    code = provider.authorize(started.headers["location"], email, **kwargs)
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    callback = world.client.get(f"{API}/auth/oidc/callback", params={"code": code, "state": state}, follow_redirects=False)
    return callback, verifier


def _handoff(callback: httpx.Response) -> str:
    assert callback.status_code == 302, callback.text
    target = urlparse(callback.headers["location"])
    assert (target.scheme, target.netloc, target.path) == ("http", "127.0.0.1:53124", "/callback")
    query = parse_qs(target.query)
    assert query["state"] == ["client-state-1"]
    return query["code"][0]


def test_rostered_student_signs_in_with_the_institutional_account(world: World, provider: FakeProvider) -> None:
    world.ready_exam()
    callback, verifier = _sign_in(world, provider, "cs001@college.edu")
    exchanged = world.client.post(f"{API}/auth/oidc/exchange", json={"code": _handoff(callback), "code_verifier": verifier})
    assert exchanged.status_code == 200, exchanged.text
    data = exchanged.json()["data"]
    assert data["user"]["email"] == "cs001@college.edu" and data["user"]["profile"]["roll_number"] == "CS001"
    assert data["user"]["roles"] == ["student"]
    me = world.client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.status_code == 200
    # The provider leg used its own PKCE verifier and the confidential client secret.
    assert provider.token_requests[0]["client_secret"] == CLIENT_SECRET and len(provider.token_requests[0]["code_verifier"]) >= 43


def test_handoff_code_needs_the_matching_verifier_and_works_once(world: World, provider: FakeProvider) -> None:
    world.ready_exam()
    callback, verifier = _sign_in(world, provider, "cs001@college.edu")
    code = _handoff(callback)
    other_verifier, _ = _pkce()
    stolen = world.client.post(f"{API}/auth/oidc/exchange", json={"code": code, "code_verifier": other_verifier})
    assert stolen.status_code == 403 and stolen.json()["error"]["code"] == "HANDOFF_INVALID"
    assert world.client.post(f"{API}/auth/oidc/exchange", json={"code": code, "code_verifier": verifier}).status_code == 200
    replay = world.client.post(f"{API}/auth/oidc/exchange", json={"code": code, "code_verifier": verifier})
    assert replay.status_code == 403


def test_accounts_outside_the_roster_or_the_domain_are_refused(world: World, provider: FakeProvider) -> None:
    world.ready_exam()
    stranger, _ = _sign_in(world, provider, "nobody@college.edu")
    assert stranger.status_code == 403 and stranger.json()["error"]["code"] == "ACCOUNT_NOT_REGISTERED"
    outsider, _ = _sign_in(world, provider, "cs001@gmail.com")
    assert outsider.status_code == 403 and outsider.json()["error"]["code"] == "DOMAIN_NOT_ALLOWED"
    provider.claims_override = {"email_verified": False}
    unverified, _ = _sign_in(world, provider, "cs001@college.edu")
    assert unverified.json()["error"]["code"] == "EMAIL_UNVERIFIED"


@pytest.mark.parametrize(
    "override",
    [{"aud": "some-other-client"}, {"iss": "https://evil.example"}, {"nonce": "replayed"}, {"exp": 1_000_000}],
)
def test_id_token_with_wrong_audience_issuer_nonce_or_expiry_is_rejected(
    world: World, provider: FakeProvider, override: dict
) -> None:
    world.ready_exam()
    provider.claims_override = override
    callback, _ = _sign_in(world, provider, "cs001@college.edu")
    assert callback.status_code == 403 and callback.json()["error"]["code"] == "ID_TOKEN_INVALID"


def test_id_token_signed_with_an_unknown_key_is_rejected(world: World, provider: FakeProvider) -> None:
    world.ready_exam()
    provider.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    callback, _ = _sign_in(world, provider, "cs001@college.edu")
    assert callback.status_code == 403 and callback.json()["error"]["code"] == "ID_TOKEN_INVALID"


def test_state_cannot_be_forged_or_replayed(world: World, provider: FakeProvider) -> None:
    world.ready_exam()
    forged = world.client.get(f"{API}/auth/oidc/callback", params={"code": "x", "state": "made-up"}, follow_redirects=False)
    assert forged.status_code == 403 and forged.json()["error"]["code"] == "OIDC_STATE_INVALID"

    verifier, challenge = _pkce()
    started = _start(world, challenge)
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    first_code = provider.authorize(started.headers["location"], "cs001@college.edu")
    second_code = provider.authorize(started.headers["location"], "cs002@college.edu")
    assert world.client.get(f"{API}/auth/oidc/callback", params={"code": first_code, "state": state}, follow_redirects=False).status_code == 302
    again = world.client.get(f"{API}/auth/oidc/callback", params={"code": second_code, "state": state}, follow_redirects=False)
    assert again.status_code == 403
    del verifier


def test_only_loopback_and_configured_redirects_are_accepted(world: World, provider: FakeProvider) -> None:
    _, challenge = _pkce()
    for redirect in ("https://evil.example/callback", "http://127.0.0.1.evil.example:80/callback",
                     "http://localhost:53124/callback", "http://127.0.0.1:53124/other"):
        refused = _start(world, challenge, redirect=redirect)
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "REDIRECT_INVALID", redirect
    assert _start(world, challenge, client="web", redirect="https://evil.example/auth/callback").status_code == 400
    assert _start(world, challenge, client="web", redirect="http://localhost:5173/auth/callback").status_code == 302
    assert _start(world, "too-short").json()["error"]["code"] == "CHALLENGE_INVALID"


def test_an_email_cannot_be_taken_over_by_a_different_identity(world: World, provider: FakeProvider) -> None:
    world.ready_exam()
    first, _ = _sign_in(world, provider, "cs001@college.edu", sub="subject-original")
    assert first.status_code == 302
    second, _ = _sign_in(world, provider, "cs001@college.edu", sub="subject-different")
    assert second.status_code == 403 and second.json()["error"]["code"] == "ACCOUNT_MISMATCH"


def test_oidc_endpoints_report_when_not_configured(world: World) -> None:
    config = world.client.get(f"{API}/auth/config").json()["data"]
    assert config["oidc_enabled"] is False and config["credential_login_enabled"] is True
    _, challenge = _pkce()
    assert _start(world, challenge).json()["error"]["code"] == "OIDC_DISABLED"
