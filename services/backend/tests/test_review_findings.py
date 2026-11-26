"""Regression tests for defects found while writing the user documentation.

Each of these was a place where the system did not do what its own screens or
documents said it did.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import timedelta

import fakeredis
import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.util import utcnow
from app.db import get_engine, session_factory
from app.models import (
    Announcement,
    AssistanceRequest,
    AuditLog,
    Examination,
    ExaminationSession,
    PreflightException,
    SecurityEvent,
    SecurityIncident,
    Submission,
)
from app.security.ratelimit import RedisRateLimiter
from app.services import retention
from tests.helpers import API, HELLO, World

# ----- institution settings are really used ----------------------------------


def test_institution_settings_reach_the_student_application(world: World) -> None:
    before = world.client.get(f"{API}/auth/config").json()["data"]
    assert before["support_contact"] == "" and before["contest_procedure"] == ""

    world.admin.put("/settings/institution_name", {"value": "Riverside College"})
    world.admin.put("/settings/support_contact", {"value": "Raise your hand, or call the lab desk on 4321"})
    world.admin.put("/settings/contest_procedure", {"value": "Write to the examinations office within 7 days"})
    world.admin.put("/settings/privacy_notice_url", {"value": "https://college.example/exam-privacy"})

    after = world.client.get(f"{API}/auth/config").json()["data"]  # no sign-in needed: shown before login
    assert after["institution"] == "Riverside College"
    assert after["support_contact"] == "Raise your hand, or call the lab desk on 4321"
    assert after["contest_procedure"] == "Write to the examinations office within 7 days"
    assert after["privacy_notice_url"] == "https://college.example/exam-privacy"
    # The sign-in fields are still there.
    assert after["credential_login_enabled"] is True and "oidc_enabled" in after

    refused = world.admin.put("/settings/privacy_notice_url", {"value": "javascript:alert(1)"})
    assert refused.status_code == 400 and refused.json()["error"]["code"] == "VALUE_INVALID"
    assert world.admin.put("/settings/privacy_notice_url", {"value": ""}).status_code == 200  # clearing is allowed


def _finished_exam_with_everything(world: World) -> tuple[uuid.UUID, uuid.UUID]:
    student = world.active_student()
    student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    student.event("EXAM_FOCUS_LOST", "MEDIUM")
    student.post(f"/sessions/{student.session_id}/assistance", {"message": "My keyboard is stuck"})
    world.instructor.post(f"/sessions/{student.session_id}/message", {"body": "Someone is coming"})
    world.instructor.post(f"/exams/{world.exam_id}/announcements", {"body": "Ten minutes left"})
    world.instructor.post(
        f"/exams/{world.exam_id}/preflight-exceptions",
        {"user_id": student.id, "check_key": "display_configuration", "reason": "External monitor for low vision"},
    )
    student.submit({world.paper(student)[0]["id"]: HELLO})
    world.instructor.post(f"/exams/{world.exam_id}/end", {})
    return uuid.UUID(world.exam_id), uuid.UUID(student.session_id)


def _age_exam(exam_id: uuid.UUID, days: int) -> None:
    with session_factory()() as db:
        exam = db.get(Examination, exam_id)
        assert exam is not None
        exam.actual_end_at = utcnow() - timedelta(days=days)
        db.commit()


def test_retention_uses_the_administrators_setting(world: World) -> None:
    exam_id, session_id = _finished_exam_with_everything(world)
    _age_exam(exam_id, days=40)

    with session_factory()() as db:
        # Server defaults are 180 and 365 days: nothing is due after 40.
        assert retention.run(db)["examinations"] == []
        db.commit()

    world.admin.put("/settings/incident_retention_days", {"value": 30})
    with session_factory()() as db:
        report = retention.run(db)
        db.commit()
    assert report["defaults"] == {"submission_retention_days": 365, "incident_retention_days": 30}
    assert [entry["exam_id"] for entry in report["examinations"]] == [str(exam_id)]
    assert "incident_data" in report["examinations"][0] and "submission_data" not in report["examinations"][0]

    with session_factory()() as db:
        assert db.scalar(select(SecurityEvent).where(SecurityEvent.session_id == session_id)) is None
        assert db.scalar(select(Submission).where(Submission.session_id == session_id)) is not None  # kept longer

    world.admin.put("/settings/submission_retention_days", {"value": 35})
    with session_factory()() as db:
        retention.run(db)
        db.commit()
        assert db.scalar(select(Submission).where(Submission.session_id == session_id)) is None


def test_an_examinations_own_retention_period_overrides_the_setting(world: World) -> None:
    exam_id, session_id = _finished_exam_with_everything(world)
    _age_exam(exam_id, days=40)
    world.admin.put("/settings/incident_retention_days", {"value": 30})
    with session_factory()() as db:
        exam = db.get(Examination, exam_id)
        assert exam is not None and exam.policy is not None
        exam.policy.incident_retention_days = 90  # this examination keeps its records longer
        db.commit()
        assert retention.run(db)["examinations"] == []
        assert db.scalar(select(SecurityEvent).where(SecurityEvent.session_id == session_id)) is not None


def test_the_monitoring_purge_leaves_nothing_about_the_sitting_behind(world: World) -> None:
    exam_id, session_id = _finished_exam_with_everything(world)
    with session_factory()() as db:
        session = db.get(ExaminationSession, session_id)
        assert session is not None and session.paste_block_count == 1 and session.focus_loss_count == 1
        audit_before = len(db.scalars(select(AuditLog)).all())

        removed = retention.purge_incident_data(db, exam_id)
        db.commit()
    assert removed["security_events"] >= 2 and removed["security_incidents"] >= 1
    assert (removed["personal_messages"], removed["assistance_requests"], removed["preflight_waivers"]) == (1, 1, 1)
    assert removed["sessions_reset"] == 1

    with session_factory()() as db:
        for model in (SecurityEvent, SecurityIncident, AssistanceRequest, PreflightException):
            assert db.scalars(select(model)).all() == [], model.__name__
        # The announcement to everyone is about the examination, not a student: it stays.
        assert [a.body for a in db.scalars(select(Announcement)).all()] == ["Ten minutes left"]
        session = db.get(ExaminationSession, session_id)
        assert session is not None
        assert (session.paste_block_count, session.focus_loss_count, session.open_incident_count) == (0, 0, 0)
        assert session.alert_count == 0 and not session.warn_counts
        # The answers and the audit trail are untouched.
        assert db.scalar(select(Submission).where(Submission.session_id == session_id)) is not None
        assert len(db.scalars(select(AuditLog)).all()) == audit_before

        # A session with nothing but warning counts or an alert total is reset as well.
        session.warn_counts = {"EXAM_FOCUS_LOST": 2}
        session.alert_count = 3
        db.commit()
        assert retention.purge_incident_data(db, exam_id)["sessions_reset"] == 1
        db.commit()
        db.refresh(session)
        assert session.alert_count == 0 and not session.warn_counts
        assert retention.purge_incident_data(db, exam_id)["sessions_reset"] == 0  # nothing left to clear


# ----- a Redis outage must not stop students saving --------------------------


class _BrokenRedis:
    def __init__(self) -> None:
        self.calls = 0

    def pipeline(self):  # type: ignore[no-untyped-def]
        self.calls += 1
        raise ConnectionError("redis is down")

    def scan_iter(self, _pattern: str):  # type: ignore[no-untyped-def]
        return iter(())


def test_rate_limiter_falls_back_to_counting_locally_when_redis_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.security import ratelimit

    logged: list[str] = []
    monkeypatch.setattr(ratelimit.log, "error", lambda message, *args: logged.append(message % args))
    broken = _BrokenRedis()
    limiter = RedisRateLimiter(broken)
    results = [limiter.hit("api:user-1", 3, 60) for _ in range(5)]
    # Nothing raised, and the limit still applied.
    assert [allowed for allowed, _ in results] == [True, True, True, False, False]
    assert limiter.degraded
    assert broken.calls == 1  # Redis is not hammered while it is down
    assert len(logged) == 1 and "cannot reach Redis" in logged[0]  # said once, not once per request


def test_rate_limiter_returns_to_redis_when_it_is_back(monkeypatch: pytest.MonkeyPatch) -> None:
    server = fakeredis.FakeServer()
    client = fakeredis.FakeRedis(server=server)
    limiter = RedisRateLimiter(client)
    monkeypatch.setattr(limiter, "RETRY_AFTER_FAILURE_SECONDS", 0.05)

    server.connected = False
    assert limiter.hit("k", 5, 60)[0] is True and limiter.degraded
    server.connected = True
    time.sleep(0.08)
    assert limiter.hit("k", 5, 60)[0] is True and not limiter.degraded
    assert len(list(client.scan_iter("securec:rl:*"))) == 1


def test_requests_succeed_while_redis_is_down(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.security import ratelimit

    student = world.active_student()
    question = world.paper(student)[0]["id"]
    monkeypatch.setattr(ratelimit, "_limiter", RedisRateLimiter(_BrokenRedis()))
    saved = student.save(question, HELLO)
    assert saved.status_code == 200 and saved.json()["data"]["acks"][0]["status"] == "STORED"
    assert student.heartbeat().status_code == 200
    assert student.submit({question: HELLO}).status_code == 200


# ----- a whole class behind one address can sign in --------------------------


def test_sign_in_limits_distinguish_one_account_from_one_address(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.ready_exam()
    monkeypatch.setattr(get_settings(), "login_rate_per_minute", 3)
    monkeypatch.setattr(get_settings(), "login_rate_per_address_per_minute", 600)

    def attempt(roll: str, credential: str) -> int:
        return world.client.post(
            f"{API}/auth/student/credential-login",
            json={"identifier": roll, "credential": credential, "client_instance_id": uuid.uuid4().hex},
        ).status_code

    # Guessing against one roll number is cut off quickly...
    assert [attempt("CS001", "AAAA-AAAA-AAAA") for _ in range(5)] == [401, 401, 401, 429, 429]
    # ...while other students at the same address sign in normally.
    assert [attempt(roll, world.credentials[roll]) for roll in ("CS002", "CS003", "CS004")] == [200, 200, 200]

    # The per-address limit is a separate, much larger budget.
    monkeypatch.setattr(get_settings(), "login_rate_per_address_per_minute", 2)
    assert attempt("CS004", world.credentials["CS004"]) == 429


# ----- the development database queues instead of failing --------------------


def test_sqlite_transactions_wait_their_turn_instead_of_failing() -> None:
    engine = get_engine()
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite stand-in only; PostgreSQL has real row locks")

    held = threading.Event()
    release = threading.Event()
    order: list[str] = []
    errors: list[BaseException] = []

    def holder() -> None:
        try:
            with session_factory()() as db:
                db.execute(text("SELECT 1"))  # begins the transaction and takes the turn
                held.set()
                release.wait(timeout=10)
                order.append("holder")
                db.commit()
        except BaseException as exc:
            errors.append(exc)

    def waiter(name: str) -> None:
        try:
            with session_factory()() as db:
                db.execute(text("SELECT 1"))
                order.append(name)
                db.commit()
        except BaseException as exc:
            errors.append(exc)

    first = threading.Thread(target=holder)
    first.start()
    assert held.wait(timeout=10)
    others = [threading.Thread(target=waiter, args=(f"waiter-{i}",)) for i in range(8)]
    for thread in others:
        thread.start()
    time.sleep(0.3)
    assert order == []  # everyone is waiting for the holder, nobody has failed
    release.set()
    for thread in [first, *others]:
        thread.join(timeout=20)
    assert not errors, errors
    assert order[0] == "holder" and sorted(order[1:]) == [f"waiter-{i}" for i in range(8)]

    # Nothing is left holding the turn.
    with session_factory()() as db:
        assert db.scalar(text("SELECT 1")) == 1


def test_the_transaction_queue_serves_waiters_in_arrival_order() -> None:
    from app.db import _TransactionQueue

    queue = _TransactionQueue()
    queue.enter(1)
    queue.enter(1)  # the holder asking again is not a second entry
    order: list[int] = []

    def wait_for_turn(key: int) -> None:
        queue.enter(key)
        order.append(key)
        time.sleep(0.01)
        queue.leave(key)

    threads = []
    for key in (2, 3, 4, 5, 6):
        thread = threading.Thread(target=wait_for_turn, args=(key,))
        thread.start()
        threads.append(thread)
        while queue.waiting < key - 1:  # make the arrival order certain
            time.sleep(0.001)
    assert order == []
    queue.leave(99)  # someone who is not the holder cannot release the turn
    assert order == []
    queue.leave(1)
    for thread in threads:
        thread.join(timeout=10)
    assert order == [2, 3, 4, 5, 6]
    queue.enter(7)  # free again afterwards
    queue.leave(7)


def test_a_waiter_that_gives_up_does_not_block_the_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import _TransactionQueue

    queue = _TransactionQueue()
    monkeypatch.setattr(queue, "WAIT_SECONDS", 0.05)
    queue.enter(1)
    with pytest.raises(TimeoutError):
        queue.enter(2)
    assert queue.waiting == 0
    queue.leave(1)
    queue.enter(3)  # the turn was not handed to the waiter that left
    queue.leave(3)
