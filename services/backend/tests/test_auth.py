"""Authentication, token handling and role enforcement."""

from __future__ import annotations

import time

import jwt
import pytest

from app.core.config import get_settings
from app.enums import Role
from app.security import ratelimit
from tests.helpers import API, STAFF_PASSWORD, World, token_id


def test_login_returns_tokens_and_profile(world: World) -> None:
    me = world.instructor.get("/auth/me").json()["data"]
    assert me["email"] == "instructor@college.edu" and me["roles"] == ["instructor"]


def test_wrong_password_and_unknown_account_look_the_same(world: World) -> None:
    wrong = world.client.post(f"{API}/auth/login", json={"email": "instructor@college.edu", "password": "nope-nope-nope"})
    unknown = world.client.post(f"{API}/auth/login", json={"email": "ghost@college.edu", "password": "nope-nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_requests_without_or_with_bad_tokens_are_rejected(world: World) -> None:
    assert world.client.get(f"{API}/auth/me").status_code == 401
    bad = world.client.get(f"{API}/auth/me", headers={"Authorization": "Bearer not.a.token"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "TOKEN_INVALID"


def test_expired_access_token_is_rejected(world: World) -> None:
    settings = get_settings()
    now = int(time.time())
    expired = jwt.encode(
        {"iss": "securec-exam", "sub": world.instructor.id, "typ": "access", "iat": now - 4000, "exp": now - 100},
        settings.secret_key, algorithm="HS256",
    )
    response = world.client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401 and response.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_token_signed_with_another_key_is_rejected(world: World) -> None:
    now = int(time.time())
    forged = jwt.encode(
        {"iss": "securec-exam", "sub": world.admin.id, "typ": "access", "roles": ["system_admin"],
         "iat": now, "exp": now + 600},
        "an-attacker-chosen-signing-key-000000000000", algorithm="HS256",
    )
    assert world.client.get(f"{API}/users", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_roles_in_the_token_body_grant_nothing(world: World) -> None:
    """Roles are read from the database, so a self-issued claim is useless."""
    settings = get_settings()
    now = int(time.time())
    inflated = jwt.encode(
        {"iss": "securec-exam", "sub": world.instructor.id, "typ": "access", "roles": ["system_admin"],
         "iat": now, "exp": now + 600},
        settings.secret_key, algorithm="HS256",
    )
    response = world.client.post(
        f"{API}/courses", headers={"Authorization": f"Bearer {inflated}"}, json={"code": "X1", "name": "X"}
    )
    assert response.status_code == 403


def test_refresh_rotates_and_reuse_revokes_the_family(world: World) -> None:
    actor = world.login("instructor@college.edu")
    first = world.client.post(f"{API}/auth/refresh", json={"refresh_token": actor.refresh_token})
    assert first.status_code == 200
    second_token = first.json()["data"]["refresh_token"]
    assert second_token != actor.refresh_token

    replay = world.client.post(f"{API}/auth/refresh", json={"refresh_token": actor.refresh_token})
    assert replay.status_code == 401 and replay.json()["error"]["code"] == "REFRESH_REUSED"
    # The legitimate successor is revoked too: the family is compromised.
    after = world.client.post(f"{API}/auth/refresh", json={"refresh_token": second_token})
    assert after.status_code == 401


def test_logout_revokes_the_refresh_token(world: World) -> None:
    actor = world.login("instructor@college.edu")
    assert world.client.post(f"{API}/auth/logout", json={"refresh_token": actor.refresh_token}).status_code == 200
    assert world.client.post(f"{API}/auth/refresh", json={"refresh_token": actor.refresh_token}).status_code == 401


def test_deactivated_account_loses_access_immediately(world: World) -> None:
    ta = world.make_staff("ta@college.edu", "Tara TA", [Role.TEACHING_ASSISTANT])
    assert ta.get("/auth/me").status_code == 200
    assert world.admin.patch(f"/users/{ta.id}", {"is_active": False}).status_code == 200
    denied = ta.get("/auth/me")
    assert denied.status_code == 401 and denied.json()["error"]["code"] == "ACCOUNT_DISABLED"


def test_login_is_rate_limited(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "login_rate_per_minute", 3)
    ratelimit.set_limiter(ratelimit.InMemoryRateLimiter())
    codes = [
        world.client.post(f"{API}/auth/login", json={"email": "instructor@college.edu", "password": "wrong-wrong-wrong"}).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
    limited = world.client.post(f"{API}/auth/login", json={"email": "instructor@college.edu", "password": STAFF_PASSWORD})
    assert limited.status_code == 429 and "retry-after" in limited.headers


def test_change_password_enforces_strength_and_revokes_sessions(world: World) -> None:
    actor = world.login("instructor@college.edu")
    weak = actor.post("/auth/change-password", {"current_password": STAFF_PASSWORD, "new_password": "short"})
    assert weak.status_code == 400 and weak.json()["error"]["code"] == "WEAK_PASSWORD"
    changed = actor.post("/auth/change-password", {"current_password": STAFF_PASSWORD, "new_password": "A-New-Passphrase-77"})
    assert changed.status_code == 200
    assert world.client.post(f"{API}/auth/refresh", json={"refresh_token": actor.refresh_token}).status_code == 401
    assert world.client.post(f"{API}/auth/login", json={"email": "instructor@college.edu", "password": "A-New-Passphrase-77"}).status_code == 200


def test_admin_creates_staff_with_one_time_password(world: World) -> None:
    created = world.admin.post("/users", {"email": "inv@college.edu", "full_name": "Ines Invigilator", "roles": ["invigilator"]})
    assert created.status_code == 201
    data = created.json()["data"]
    assert data["must_change_password"] is True and data["temporary_password"]
    assert world.login("inv@college.edu", data["temporary_password"]).user["roles"] == ["invigilator"]
    # Students are never created this way.
    refused = world.admin.post("/users", {"email": "s@college.edu", "full_name": "S", "roles": ["student"]})
    assert refused.status_code == 400 and refused.json()["error"]["code"] == "USE_ROSTER"


def test_only_administrators_manage_users_and_courses(world: World) -> None:
    assert world.instructor.post("/users", {"email": "x@college.edu", "full_name": "X", "roles": ["invigilator"]}).status_code == 403
    assert world.instructor.post("/courses", {"code": "CS999", "name": "Nope"}).status_code == 403
    assert world.instructor.get("/audit-logs").status_code == 403
    assert world.instructor.get("/settings").status_code == 403


# ----- examination credentials ---------------------------------------------


def test_credential_login_accepts_roll_number_or_email(world: World) -> None:
    world.ready_exam()
    by_roll = world.student("CS001")
    assert by_roll.user["profile"]["roll_number"] == "CS001" and by_roll.user["roles"] == ["student"]
    by_email = world.client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "cs001@college.edu", "credential": world.credentials["CS001"],
              "client_instance_id": by_roll.instance_id},
    )
    assert by_email.status_code == 200


def test_credential_is_bound_to_the_first_device(world: World) -> None:
    world.ready_exam()
    first = world.student("CS001")
    again = world.client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "CS001", "credential": world.credentials["CS001"], "client_instance_id": first.instance_id},
    )
    assert again.status_code == 200  # the same installation may sign in again after a restart

    other = world.client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "CS001", "credential": world.credentials["CS001"], "client_instance_id": token_id()},
    )
    assert other.status_code == 403 and other.json()["error"]["code"] == "CREDENTIAL_ALREADY_USED"

    # Staff authorise a device change by issuing a new credential.
    reissued = world.instructor.post(
        f"/exams/{world.exam_id}/roster/credentials", {"user_ids": [first.id], "regenerate": True}
    ).json()["data"]
    assert len(reissued) == 1 and reissued[0]["credential"] != world.credentials["CS001"]
    world.credentials["CS001"] = reissued[0]["credential"]
    assert world.student("CS001").user["id"] == first.id


def test_wrong_credential_and_someone_elses_credential_fail(world: World) -> None:
    world.ready_exam()
    for credential in ("AAAA-BBBB-CCCC", world.credentials["CS002"]):
        response = world.client.post(
            f"{API}/auth/student/credential-login",
            json={"identifier": "CS001", "credential": credential, "client_instance_id": token_id()},
        )
        assert response.status_code == 401 and response.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_credentials_are_stored_hashed(world: World, db) -> None:
    from app.models import ExaminationCandidate

    world.ready_exam()
    stored = [c.credential_hash for c in db.query(ExaminationCandidate).all()]
    assert len(stored) == 4 and all(h.startswith("$argon2id$") for h in stored)
    assert not any(plain.replace("-", "") in h for h in stored for plain in world.credentials.values())


def test_students_cannot_use_staff_endpoints(world: World) -> None:
    world.ready_exam()
    student = world.student("CS001")
    for method, path in [
        ("get", "/exams"), ("get", f"/exams/{world.exam_id}"), ("get", f"/exams/{world.exam_id}/questions"),
        ("get", f"/exams/{world.exam_id}/monitor"), ("get", f"/exams/{world.exam_id}/submissions"),
        ("get", "/users"), ("get", "/audit-logs"), ("get", f"/exports/exams/{world.exam_id}/zip"),
        ("post", f"/exams/{world.exam_id}/start"), ("post", f"/exams/{world.exam_id}/extensions"),
    ]:
        response = getattr(student, method)(path)
        assert response.status_code == 403, f"{method} {path} -> {response.status_code}"
