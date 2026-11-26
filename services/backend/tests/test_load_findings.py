"""Regression tests for defects the load test exposed.

Argon2id is slow on purpose. Doing it inside an open database transaction held
that transaction (on SQLite, the single write lock) for the whole computation,
so a class signing in together queued behind one another.
"""

from __future__ import annotations

import uuid

import pytest

from app.db import get_engine, session_factory
from app.enums import Role
from app.security import passwords
from app.services import monitoring
from tests.helpers import API, STAFF_PASSWORD, World
from tests.test_group_scope import MIXED_ROSTER, _limited_invigilator


@pytest.fixture
def connections_during_hashing(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Record how many database connections are checked out whenever a secret is hashed or verified."""
    seen: list[int] = []
    real_verify, real_hash = passwords.PasswordHasher.verify, passwords.PasswordHasher.hash

    def verify(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(get_engine().pool.checkedout())
        return real_verify(self, *args, **kwargs)

    def hash_(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(get_engine().pool.checkedout())
        return real_hash(self, *args, **kwargs)

    monkeypatch.setattr(passwords.PasswordHasher, "verify", verify)
    monkeypatch.setattr(passwords.PasswordHasher, "hash", hash_)
    return seen


def test_password_sign_in_holds_no_transaction_while_hashing(world: World, connections_during_hashing: list[int]) -> None:
    world.make_staff("pat@college.edu", "Pat", [Role.INVIGILATOR])
    connections_during_hashing.clear()
    for password, expected in ((STAFF_PASSWORD, 200), ("not the password", 401)):
        response = world.client.post(f"{API}/auth/login", json={"email": "pat@college.edu", "password": password})
        assert response.status_code == expected
    unknown = world.client.post(f"{API}/auth/login", json={"email": "nobody@college.edu", "password": "x"})
    assert unknown.status_code == 401
    assert len(connections_during_hashing) >= 3  # the unknown account still costs one verification
    assert set(connections_during_hashing) == {0}


def test_credential_sign_in_holds_no_transaction_while_hashing(world: World, connections_during_hashing: list[int]) -> None:
    world.ready_exam()
    connections_during_hashing.clear()
    good = world.client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "CS001", "credential": world.credentials["CS001"], "client_instance_id": "a" * 24},
    )
    bad = world.client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "CS002", "credential": "WRNG-WRNG-WRNG", "client_instance_id": "b" * 24},
    )
    assert (good.status_code, bad.status_code) == (200, 401)
    assert connections_during_hashing and set(connections_during_hashing) == {0}


def test_issuing_credentials_holds_no_transaction_while_hashing(world: World, connections_during_hashing: list[int]) -> None:
    world.create_exam()
    world.add_question()
    world.instructor.post(
        f"/exams/{world.exam_id}/roster/import",
        files={"file": ("roster.csv", MIXED_ROSTER.encode(), "text/csv")},
    )
    connections_during_hashing.clear()
    issued = world.instructor.post(f"/exams/{world.exam_id}/roster/credentials", {}).json()["data"]
    assert [row["roll_number"] for row in issued] == ["CS001", "CS002", "CS003", "CS004"]
    assert len(connections_during_hashing) == 4 and set(connections_during_hashing) == {0}

    # Each credential works, and only for its own student.
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    by_roll = {row["roll_number"]: row["credential"] for row in issued}

    def sign_in(roll: str, credential: str) -> int:
        return world.client.post(
            f"{API}/auth/student/credential-login",
            json={"identifier": roll, "credential": credential, "client_instance_id": uuid.uuid4().hex},
        ).status_code

    assert sign_in("CS001", by_roll["CS001"]) == 200
    assert sign_in("CS002", by_roll["CS001"]) == 401
    # Issuing again without `regenerate` leaves existing credentials alone.
    assert world.instructor.post(f"/exams/{world.exam_id}/roster/credentials", {}).json()["data"] == []
    assert sign_in("CS003", by_roll["CS003"]) == 200


def test_a_reissued_credential_replaces_the_old_one_and_releases_the_device(world: World) -> None:
    world.ready_exam()
    old = world.credentials["CS001"]
    first_device, second_device = "c" * 24, "d" * 24

    def sign_in(credential: str, device: str):  # type: ignore[no-untyped-def]
        return world.client.post(
            f"{API}/auth/student/credential-login",
            json={"identifier": "CS001", "credential": credential, "client_instance_id": device},
        )

    assert sign_in(old, first_device).status_code == 200
    refused = sign_in(old, second_device)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "CREDENTIAL_ALREADY_USED"

    student_id = next(s["user_id"] for s in world.instructor.get(f"/exams/{world.exam_id}/roster").json()["data"] if s["roll_number"] == "CS001")
    new = world.instructor.post(f"/exams/{world.exam_id}/roster/credentials", {"user_ids": [student_id]}).json()["data"][0]["credential"]
    assert new != old
    assert sign_in(old, second_device).status_code == 401
    assert sign_in(new, second_device).status_code == 200


def test_group_limited_invigilator_cannot_reissue_a_credential_for_another_group(world: World) -> None:
    world.create_exam()
    world.add_question()
    world.import_roster(MIXED_ROSTER)
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    invigilator, _ = _limited_invigilator(world, "A")
    roster = {s["roll_number"]: s["user_id"] for s in world.instructor.get(f"/exams/{world.exam_id}/roster").json()["data"]}

    for outside in ("CS003", "CS004"):  # another group, and no group
        refused = invigilator.post(f"/exams/{world.exam_id}/roster/credentials", {"user_ids": [roster[outside]]})
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "OUTSIDE_ASSIGNED_GROUP"
        # The existing credential still works: nothing was changed.
        assert world.client.post(
            f"{API}/auth/student/credential-login",
            json={"identifier": outside, "credential": world.credentials[outside], "client_instance_id": uuid.uuid4().hex},
        ).status_code == 200
    allowed = invigilator.post(f"/exams/{world.exam_id}/roster/credentials", {"user_ids": [roster["CS001"]]})
    assert allowed.status_code == 200 and len(allowed.json()["data"]) == 1
    # More than one student at a time is the instructor's job.
    assert invigilator.post(f"/exams/{world.exam_id}/roster/credentials", {"user_ids": [roster["CS001"], roster["CS002"]]}).status_code == 403


def test_counters_for_all_groups_in_one_pass_equal_the_per_group_counters(world: World) -> None:
    world.create_exam()
    world.add_question()
    world.import_roster(MIXED_ROSTER)
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    in_a, in_b, ungrouped = world.enter("CS001"), world.enter("CS003"), world.enter("CS004")
    world.start()
    in_b.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    in_a.submit({})
    assert ungrouped.session_id

    exam_id = uuid.UUID(world.exam_id)
    with session_factory()() as db:
        together = monitoring.overviews_by_group(db, exam_id)
        groups = [key for key in together if key is not None]
        assert len(groups) == 2
        assert together[None]["counts"] == monitoring.overview(db, exam_id)["counts"]
        for group_id in groups:
            assert together[group_id]["counts"] == monitoring.overview(db, exam_id, group_id)["counts"]
    whole = together[None]["counts"]
    assert (whole["registered"], whole["joined"], whole["submitted"], whole["pending_incidents"]) == (4, 3, 1, 1)
    # The ungrouped student counts towards the examination and towards no group.
    assert sum(together[g]["counts"]["registered"] for g in groups) == 3


# ----- a transaction must not stay open between authentication and the endpoint ----
#
# The framework runs the authentication dependency and the endpoint as separate
# steps, each on a worker thread from a pool of forty. If authentication leaves
# its transaction open, a request holds a database connection (on SQLite, the
# single writer's turn) while it waits for a worker thread, and under load
# every worker thread is taken by requests waiting for that connection. The
# 500-student load run stalled exactly this way.


def test_authentication_releases_the_database_before_the_endpoint_runs(world: World) -> None:
    from starlette.requests import Request

    from app.security.deps import get_principal

    scope = {
        "type": "http", "method": "GET", "path": "/", "client": ("127.0.0.1", 50000),
        "headers": [(b"authorization", f"Bearer {world.instructor.access_token}".encode())],
    }
    with session_factory()() as db:
        principal = get_principal(Request(scope), db)
        assert get_engine().pool.checkedout() == 0
        assert not db.in_transaction()
        # The loaded account is still usable by the endpoint without another query.
        assert principal.user.email == "instructor@college.edu" and principal.is_staff


def test_many_more_simultaneous_requests_than_worker_threads_all_complete(world: World) -> None:
    import time
    from concurrent.futures import ThreadPoolExecutor

    student = world.active_student()
    path = f"/sessions/{student.session_id}"
    assert student.get(path).status_code == 200

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=150) as pool:
        codes = list(pool.map(lambda _: student.get(path).status_code, range(300)))
    elapsed = time.monotonic() - started
    assert codes.count(200) == 300, {code: codes.count(code) for code in set(codes)}
    # Before the fix this stalled until the 30 s connection time-out and returned errors.
    assert elapsed < 25, f"took {elapsed:.1f} s"


def test_a_submission_from_a_session_marked_disconnected_is_accepted(world: World) -> None:
    """Under load, heartbeats can be delayed until the server marks a session as
    disconnected. The student's final submission must not be refused for that."""
    from datetime import timedelta

    from app.core.util import utcnow
    from tests.helpers import HELLO

    student = world.active_student()
    question = world.paper(student)[0]["id"]
    assert student.save(question, HELLO).status_code == 200
    assert student.heartbeat().status_code == 200
    assert monitoring.sweep_heartbeats(now=utcnow() + timedelta(seconds=45))["disconnected"] == 1
    assert student.state() == "TEMPORARILY_DISCONNECTED"

    response = student.submit({question: HELLO})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["receipt_code"]
    assert student.state() == "SUBMITTED"

    events = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["events"]
    restored = [e for e in events if e["category"] == "NETWORK_RESTORED"]
    assert len(restored) == 1 and restored[0]["detection_source"] == "server:submission"
    # A suspended session is still not submittable by the student: only the disconnected state is lifted.
    other = world.enter("CS002")
    world.instructor.post(f"/sessions/{other.session_id}/suspend", {"reason": "Checking something"})
    refused = other.submit({})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "NOT_SUBMITTABLE"
