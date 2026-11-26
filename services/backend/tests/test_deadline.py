"""The server-held clock: deadlines, extensions, pauses and submission races."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

from app.core.util import as_utc, utcnow
from app.db import session_factory
from app.models import Examination, ExaminationSession, Submission
from app.services import monitoring
from tests.helpers import HELLO, World, sha, token_id


def _set_deadline(session_id: str, delta: timedelta) -> None:
    with session_factory()() as db:
        session = db.get(ExaminationSession, uuid.UUID(session_id))
        session.deadline_at = utcnow() + delta
        db.commit()


def test_deadline_auto_submits_the_latest_acknowledged_code(world: World) -> None:
    student = world.active_student()
    q1, q2 = (q["id"] for q in world.paper(student))
    student.save(q1, "int main(void){return 0;}\n")
    student.save(q1, HELLO)

    assert monitoring.sweep_deadlines() == 0  # nothing is due yet
    assert monitoring.sweep_deadlines(now=utcnow() + timedelta(minutes=61)) == 1
    assert student.state() == "AUTO_SUBMITTED"

    receipt = student.get(f"/sessions/{student.session_id}/receipt").json()["data"]
    assert receipt["submission_type"] == "AUTO_DEADLINE" and receipt["finalization_reason"] == "Examination time expired"
    assert [(q["label"], q["answered"]) for q in receipt["questions"]] == [("Q1", True), ("Q2", False)]
    assert receipt["questions"][0]["sha256"] == sha(HELLO)
    # Running the sweeper again changes nothing.
    assert monitoring.sweep_deadlines(now=utcnow() + timedelta(minutes=62)) == 0
    del q2


def test_sweeper_respects_the_submission_grace_period(world: World) -> None:
    student = world.active_student()
    _set_deadline(student.session_id, timedelta(seconds=-2))
    assert monitoring.sweep_deadlines() == 0  # two seconds late is inside the grace window
    question = world.paper(student)[0]["id"]
    accepted = student.submit({question: HELLO}).json()["data"]
    assert accepted["submission_type"] == "MANUAL" and accepted["questions"][0]["sha256"] == sha(HELLO)


def test_submission_after_the_grace_period_uses_server_held_code_only(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    _set_deadline(student.session_id, timedelta(seconds=-30))
    late = student.submit({question: "int main(void){/* written after time */return 0;}\n"}).json()["data"]
    assert late["submission_type"] == "AUTO_DEADLINE" and late["status"] == "AUTO_SUBMITTED"
    assert late["questions"][0]["sha256"] == sha(HELLO)


def test_restart_does_not_reset_examination_time(world: World) -> None:
    student = world.active_student()
    world.instructor.put(f"/exams/{world.exam_id}/policy", {"allow_self_resume_same_device": True})
    before = student.get(f"/sessions/{student.session_id}").json()["data"]
    _set_deadline(student.session_id, timedelta(minutes=10))

    student.launch_id = token_id()  # the application was restarted
    after = world.join(student).json()["data"]
    assert after["session_id"] == before["session_id"] and after["state"] == "EXAM_ACTIVE"
    assert 590 <= after["remaining_seconds"] <= 600
    events = world.instructor.get(f"/sessions/{student.session_id}/detail").json()["data"]["events"]
    assert "APPLICATION_CRASHED" in [e["category"] for e in events]


def test_restart_needs_approval_unless_self_resume_is_enabled(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    student.save(question, HELLO)
    student.launch_id = token_id()
    assert world.join(student).json()["data"]["state"] == "RECOVERY_PENDING"
    # Saved work is intact and is offered back to the restarted client.
    assert student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"][0]["source"] == HELLO
    assert world.instructor.post(f"/sessions/{student.session_id}/approve-recovery", {}).status_code == 200
    assert student.state() == "EXAM_ACTIVE"


def test_moving_to_another_device_requires_recovery_approval(world: World) -> None:
    student = world.active_student()
    with session_factory()() as db:  # the first laptop died a while ago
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


def test_extension_moves_one_students_deadline(world: World) -> None:
    world.ready_exam()
    alice = world.active_student("CS001")
    bob = world.enter("CS002")
    def remaining() -> list[int]:
        return [s.get(f"/sessions/{s.session_id}").json()["data"]["remaining_seconds"] for s in (alice, bob)]

    before = remaining()
    granted = world.instructor.post(
        f"/exams/{world.exam_id}/extensions", {"user_id": alice.id, "minutes": 15, "reason": "Approved accommodation"}
    )
    assert granted.status_code == 201 and granted.json()["data"]["sessions_updated"] == 1
    after = remaining()
    assert 895 <= after[0] - before[0] <= 900 and abs(after[1] - before[1]) <= 2

    # At the common deadline only Bob is auto-submitted.
    assert monitoring.sweep_deadlines(now=utcnow() + timedelta(minutes=61)) == 1
    assert (alice.state(), bob.state()) == ("EXAM_ACTIVE", "AUTO_SUBMITTED")
    # The examination stays open for the student with an extension.
    assert monitoring.close_finished_exams(now=utcnow() + timedelta(minutes=62)) == 0
    assert monitoring.sweep_deadlines(now=utcnow() + timedelta(minutes=76)) == 1
    assert monitoring.close_finished_exams(now=utcnow() + timedelta(minutes=77)) == 1
    assert world.instructor.get(f"/exams/{world.exam_id}").json()["data"]["status"] == "ENDED"


def test_roster_extra_time_is_applied(world: World) -> None:
    world.create_exam()
    world.add_question()
    world.import_roster(
        "roll_number,name,email,group,extra_time_minutes\n"
        "CS001,Student One,cs001@college.edu,A,30\nCS002,Student Two,cs002@college.edu,A,\n"
    )
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    alice, bob = world.enter("CS001"), world.enter("CS002")
    world.start()
    remaining = [s.get(f"/sessions/{s.session_id}").json()["data"]["remaining_seconds"] for s in (alice, bob)]
    assert 1795 <= remaining[0] - remaining[1] <= 1800


def test_pause_freezes_the_clock_and_resume_extends_deadlines(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    assert world.instructor.post(f"/exams/{world.exam_id}/pause", {"reason": "fire drill"}).status_code == 200
    paused = student.heartbeat().json()["data"]
    assert paused["exam_status"] == "PAUSED"

    with session_factory()() as db:  # the pause began ten minutes ago
        exam = db.query(Examination).one()
        exam.paused_at = utcnow() - timedelta(minutes=10)
        db.commit()
    frozen = student.heartbeat().json()["data"]["remaining_seconds"]
    assert abs(frozen - (paused["remaining_seconds"] + 600)) <= 3

    # While paused: no auto-submission, no compiling, no submitting; saving still works.
    assert monitoring.sweep_deadlines(now=utcnow() + timedelta(hours=5)) == 0
    world.worker_alive()
    assert student.post("/compile", {"session_id": student.session_id, "question_id": question,
                                     "source": HELLO, "revision_no": 1}).json()["error"]["code"] == "EXAM_PAUSED"
    assert student.submit().json()["error"]["code"] == "EXAM_PAUSED"
    assert student.save(question, HELLO).json()["data"]["acks"][0]["status"] == "STORED"

    assert world.instructor.post(f"/exams/{world.exam_id}/resume").status_code == 200
    resumed = student.heartbeat().json()["data"]
    assert resumed["exam_status"] == "ACTIVE" and abs(resumed["remaining_seconds"] - frozen) <= 3


def test_ending_the_examination_settles_every_session(world: World) -> None:
    world.ready_exam()
    writing = world.active_student("CS001")
    waiting_late = world.student("CS002")
    world.join(waiting_late)  # still in preflight
    suspended = world.enter("CS003")
    world.instructor.post(f"/sessions/{suspended.session_id}/suspend", {"reason": "talking"})
    question = world.paper(writing)[0]["id"]
    writing.save(question, HELLO)

    ended = world.instructor.post(f"/exams/{world.exam_id}/end", {}).json()["data"]
    assert ended["status"] == "ENDED" and ended["settled"] == {"auto_submitted": 2, "expired": 1, "cancelled": 0}
    assert (writing.state(), waiting_late.state(), suspended.state()) == ("AUTO_SUBMITTED", "EXAM_EXPIRED", "AUTO_SUBMITTED")
    assert world.instructor.post(f"/exams/{world.exam_id}/end", {}).status_code == 409


def test_cancelling_requires_a_reason_and_creates_no_submissions(world: World) -> None:
    student = world.active_student()
    assert world.instructor.post(f"/exams/{world.exam_id}/cancel", {}).status_code == 400
    assert world.instructor.post(f"/exams/{world.exam_id}/cancel", {"reason": "Power failure"}).status_code == 200
    assert student.state() == "EXAM_CANCELLED"
    assert world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"] == []


def test_concurrent_identical_submissions_produce_one_submission(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    body = {"idempotency_key": "concurrent-key-0123456789",
            "final_sources": [{"question_id": question, "revision_no": 1, "source": HELLO, "sha256": sha(HELLO)}]}
    results: list[tuple[int, str]] = []

    def fire() -> None:
        response = student.post(f"/sessions/{student.session_id}/submit", body)
        results.append((response.status_code, response.json().get("data", {}).get("submission_id", response.text)))

    threads = [threading.Thread(target=fire) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert {code for code, _ in results} == {200}
    assert len({submission for _, submission in results}) == 1
    with session_factory()() as db:
        assert db.query(Submission).count() == 1


def test_submission_racing_the_deadline_sweeper_finalizes_exactly_once(world: World) -> None:
    """Whichever side takes the row lock first wins; the other sees the result."""
    world.ready_exam()
    world.start()
    outcomes = []
    for roll in ("CS001", "CS002", "CS003", "CS004"):
        student = world.enter(roll)  # admitted directly: the examination is running
        question = world.paper(student)[0]["id"]
        student.save(question, HELLO)
        _set_deadline(student.session_id, timedelta(seconds=-6))  # just past the grace period

        barrier = threading.Barrier(2)
        captured: dict[str, object] = {}

        def submit(actor=student, q=question, gate=barrier, out=captured) -> None:
            gate.wait()
            out["response"] = actor.submit({q: HELLO + "/* last second */\n"})

        def sweep(gate=barrier, out=captured) -> None:
            gate.wait()
            out["swept"] = monitoring.sweep_deadlines()

        threads = [threading.Thread(target=submit), threading.Thread(target=sweep)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        response = captured["response"]
        assert response.status_code == 200, response.text
        with session_factory()() as db:
            rows = db.query(Submission).filter(Submission.session_id == uuid.UUID(student.session_id)).all()
            session = db.get(ExaminationSession, uuid.UUID(student.session_id))
            assert len(rows) == 1 and rows[0].is_current
            assert session.state == "AUTO_SUBMITTED" and as_utc(session.ended_at) is not None
            # Past the grace period the client-supplied last edit is never used.
            assert rows[0].files[0].sha256 == sha(HELLO)
            assert response.json()["data"]["submission_id"] == str(rows[0].id)
        outcomes.append(rows[0].submission_type)
    assert outcomes == ["AUTO_DEADLINE"] * 4
