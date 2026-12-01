"""Regression tests for defects found during the production-readiness cycle.

Each test fails without the fix it describes. Defects that only occur when
requests are truly simultaneous are covered in ``tests/production`` instead,
because they cannot be provoked on SQLite.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy.exc import OperationalError

from app.core.util import utcnow
from app.db import session_factory
from app.models import ExaminationSession
from app.services import sessions as sessions_service
from tests.helpers import World, sha, token_id


def _ack(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()["data"]["acks"][0]


def _await_recovery(world: World, student) -> None:
    left = student.post(f"/sessions/{student.session_id}/emergency-exit", {"reason": "the application had to be restarted"})
    assert left.status_code == 200 and student.state() == "RECOVERY_PENDING"


def _authorise(world: World, student) -> None:
    approved = world.instructor.post(f"/sessions/{student.session_id}/approve-recovery", {"reason": "seen in the room"})
    assert approved.status_code == 200 and student.state() == "EXAM_ACTIVE"


def _submitted_source_hashes(world: World, student) -> dict[str, str]:
    receipt = student.get(f"/sessions/{student.session_id}/receipt").json()["data"]
    return {q["label"]: q["sha256"] for q in receipt["questions"]}


# ----- work recovered after a crash ---------------------------------------------


def test_work_recovered_while_awaiting_recovery_is_in_the_submission_once_recovery_is_authorised(world: World) -> None:
    """The application uploads recovered work before an invigilator has authorised the session.

    The server rightly keeps that copy for review and does not use it. But when
    the session is authorised and the student submits without touching that
    question again, the client sends the same text under the same revision
    number. That used to be answered "already held" and the submission was
    then built from the older revision: the recovered work was left out.
    """
    student = world.active_student("CS001")
    question = world.questions[0]["id"]
    assert _ack(student.save(question, "int before_the_crash;"))["status"] == "STORED"

    _await_recovery(world, student)
    recovered = "int before_the_crash; int typed_just_before_it;"
    held = _ack(student.save(question, recovered, origin="OFFLINE_BUFFERED"))
    assert held["status"] == "QUARANTINED"
    number = student.revision[question]

    _authorise(world, student)
    # The client's final submission: the current text of the question under its newest local number.
    submitted = student.post(f"/sessions/{student.session_id}/submit", {
        "idempotency_key": "k" * 32,
        "final_sources": [{"question_id": question, "revision_no": number, "source": recovered, "sha256": sha(recovered)}],
    })
    assert submitted.status_code == 200, submitted.text
    assert _submitted_source_hashes(world, student)["Q1"] == sha(recovered)


def test_a_held_copy_is_released_by_the_same_text_only_once_the_session_accepts_changes(world: World) -> None:
    student = world.active_student("CS001")
    question = world.questions[0]["id"]
    _ack(student.save(question, "first"))
    _await_recovery(world, student)
    assert _ack(student.save(question, "held text"))["status"] == "QUARANTINED"
    number = student.revision[question]

    def resend(source: str):
        return _ack(student.post(f"/sessions/{student.session_id}/revisions", {"items": [
            {"question_id": question, "revision_no": number, "source": source, "sha256": sha(source)}]}))

    # Still awaiting recovery: sending it again changes nothing.
    assert resend("held text")["status"] == "DUPLICATE"
    latest = {r["question_id"]: r for r in student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"]}
    assert latest[question]["sha256"] == sha("first")

    _authorise(world, student)
    # Different text under the number of the held copy is a conflict, as for any taken number.
    assert resend("something else")["reason"] == "REVISION_CONFLICT"
    # The same text is now accepted, and recorded as work that was not synchronised when written.
    released = resend("held text")
    assert released["status"] == "STORED" and released["verified"] is False
    latest = {r["question_id"]: r for r in student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"]}
    assert latest[question]["sha256"] == sha("held text") and latest[question]["revision_no"] == number
    events = world.instructor.get(f"/exams/{world.exam_id}/events").json()["data"]
    assert "OFFLINE_REVISIONS_SYNCED" in [e["category"] for e in events]
    # And only once.
    assert resend("held text")["status"] == "DUPLICATE"


# ----- preflight -----------------------------------------------------------------


def test_a_preflight_pass_does_not_carry_over_to_another_launch_before_the_start(world: World) -> None:
    """A pass belongs to the launch that produced it.

    A student who had passed the checks but not yet entered the waiting room
    could join again from a new launch (or another installation, before the
    first one had sent a heartbeat) and enter on the earlier pass.
    """
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    assert world.preflight(student).json()["data"]["passed"]
    assert student.post(f"/sessions/{student.session_id}/acknowledge-policy").status_code == 200

    # The same join repeated (a retry) keeps the pass.
    world.join(student)
    assert student.get(f"/sessions/{student.session_id}").json()["data"]["preflight_passed"] is True

    world.join(student, client_launch_id="another-launch-000000001")
    assert student.get(f"/sessions/{student.session_id}").json()["data"]["preflight_passed"] is False
    refused = student.post(f"/sessions/{student.session_id}/enter-waiting-room")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "PREFLIGHT_REQUIRED"

    assert world.preflight(student).json()["data"]["passed"]
    assert student.post(f"/sessions/{student.session_id}/enter-waiting-room").status_code == 200


# ----- a suspended session comes back ---------------------------------------------


def _suspend(world: World, student) -> None:
    student.event("REMOTE_ACCESS_INDICATOR", "MEDIUM")
    assert student.state() == "EXAM_SUSPENDED"


def _events(world: World, student) -> list[str]:
    detail = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]
    return [event["category"] for event in detail["events"]]


def test_a_suspended_session_that_moves_to_another_device_waits_for_recovery_approval(world: World) -> None:
    """It used to be rebound to the new device without a trace, and "Resume" then resumed it there."""
    student = world.active_student("CS001")
    _suspend(world, student)
    with session_factory()() as db:  # the first laptop has been silent for a while
        row = db.get(ExaminationSession, uuid.UUID(student.session_id))
        row.last_heartbeat_at = utcnow() - timedelta(minutes=5)
        db.commit()
    reissued = world.instructor.post(
        f"/exams/{world.exam_id}/roster/credentials", {"user_ids": [student.id], "regenerate": True}
    ).json()["data"][0]["credential"]
    world.credentials["CS001"] = reissued
    replacement = world.student("CS001")
    joined = world.join(replacement).json()["data"]
    assert joined["session_id"] == student.session_id and joined["state"] == "RECOVERY_PENDING"
    assert "SESSION_RECOVERY_REQUESTED" in _events(world, replacement)


def test_a_restart_while_suspended_is_recorded_and_changes_nothing_else(world: World) -> None:
    student = world.active_student("CS001")
    _suspend(world, student)
    assert world.join(student).json()["data"]["state"] == "EXAM_SUSPENDED"  # the same launch asking again: no event
    assert "APPLICATION_CRASHED" not in _events(world, student)

    student.launch_id = token_id()  # the application was restarted
    assert world.join(student).json()["data"]["state"] == "EXAM_SUSPENDED"
    assert _events(world, student).count("APPLICATION_CRASHED") == 1


# ----- event reports ---------------------------------------------------------------


def test_a_repeated_event_report_is_answered_with_its_category(world: World) -> None:
    """The client matches answers to what it sent by category; a repeat used to come back without one."""
    student = world.active_student("CS001")
    event = {"client_event_id": "e" * 24, "category": "EXAM_FOCUS_LOST", "occurred_at": "2026-01-01T00:00:00Z",
             "confidence": "MEDIUM", "detection_source": "test", "details": {}}
    first = student.post(f"/sessions/{student.session_id}/events", {"events": [event]}).json()["data"]["results"][0]
    again = student.post(f"/sessions/{student.session_id}/events", {"events": [event]}).json()["data"]["results"][0]
    assert first["duplicate"] is False and again["duplicate"] is True
    assert again["category"] == first["category"] == "EXAM_FOCUS_LOST"
    assert again["event_id"] == first["event_id"]


# ----- the database is unavailable -----------------------------------------------


def test_a_database_failure_is_answered_as_temporary_not_as_a_broken_request(world: World, monkeypatch) -> None:
    """503 with Retry-After tells the client to keep its work and try again; 500 does not."""
    student = world.active_student("CS001")

    def unreachable(*_args, **_kwargs):
        raise OperationalError("SELECT 1", {}, ConnectionError("connection refused"))

    monkeypatch.setattr(sessions_service, "heartbeat", unreachable)
    response = student.heartbeat()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert int(response.headers["Retry-After"]) >= 1
    assert "connection refused" not in response.text  # nothing about the cause is told to the client
