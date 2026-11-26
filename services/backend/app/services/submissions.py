"""Finalisation and receipts.

Every path that ends a session's work (manual submission, the deadline,
policy enforcement, staff action) goes through :func:`finalize_locked`, under
the session row lock, in one transaction. A finalised submission is never
edited; a later authorised submission supersedes it and both are kept.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, conflict, forbidden, not_found
from app.core.util import as_utc, compress_text, iso, random_code, sha256_hex, utcnow
from app.enums import (
    TERMINAL_STATES,
    ActorType,
    CompileOutcome,
    ExamStatus,
    JobKind,
    SessionState,
    SubmissionType,
)
from app.models import (
    CodeRevision,
    CompilationJob,
    Examination,
    ExaminationGroup,
    ExaminationSession,
    Submission,
    SubmissionFile,
    User,
)
from app.services import assignment, revisions, state_machine
from app.services.policy import effective_limits

S = SessionState


def _group_name(db: Session, group_id: uuid.UUID | None) -> str:
    if group_id is None:
        return ""
    group = db.get(ExaminationGroup, group_id)
    return group.name if group else ""


def current_submission(db: Session, session_id: uuid.UUID) -> Submission | None:
    return db.scalar(
        select(Submission).where(Submission.session_id == session_id, Submission.is_current.is_(True))
    )


def _known_compile_status(db: Session, session_id: uuid.UUID, checksum: str) -> str:
    """Compile outcome of the newest finished job for exactly this source."""
    outcome = db.scalar(
        select(CompilationJob.compile_outcome)
        .where(
            CompilationJob.session_id == session_id,
            CompilationJob.source_sha256 == checksum,
            CompilationJob.compile_outcome != CompileOutcome.NOT_COMPILED.value,
        )
        .order_by(CompilationJob.created_at.desc())
        .limit(1)
    )
    return outcome or CompileOutcome.NOT_COMPILED.value


def finalize_locked(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    submission_type: SubmissionType,
    target: SessionState,
    actor: ActorType,
    actor_id: uuid.UUID | None = None,
    reason: str = "",
    incident_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> Submission:
    """Write the submission and move the session to ``target``.

    The caller holds the session row lock and commits. Uses the latest
    non-quarantined revision of each assigned question.
    """
    now = now or utcnow()
    user = db.get(User, session.user_id)
    assert user is not None
    profile = user.profile
    latest = revisions.latest_by_question(db, session.id)

    previous = current_submission(db, session.id)
    if previous is not None:
        previous.is_current = False
        db.flush()

    submission = Submission(
        receipt_code=random_code(12, 4),
        exam_id=exam.id,
        session_id=session.id,
        user_id=session.user_id,
        submission_type=submission_type.value,
        submitted_at=now,
        idempotency_key=idempotency_key,
        termination_reason=reason or None,
        incident_id=incident_id,
        supersedes_id=previous.id if previous else None,
        is_current=True,
        finalized_by=actor_id if actor == ActorType.STAFF else None,
        student_name=user.full_name,
        roll_number=profile.roll_number if profile else "",
        email=user.email,
        group_name=_group_name(db, session.group_id),
        section=(profile.section or "") if profile else "",
    )
    db.add(submission)
    db.flush()

    for row, question in assignment.assigned_questions(db, exam.id, session.user_id):
        revision = latest.get(question.id)
        source = revision.source if revision else ""
        checksum = revision.sha256 if revision else sha256_hex("")
        label = f"Q{row.position}"
        db.add(
            SubmissionFile(
                submission_id=submission.id,
                question_id=question.id,
                position=row.position,
                question_label=label,
                question_title=question.title,
                filename=f"{label}.c",
                source_z=revision.source_z if revision else compress_text(""),
                sha256=checksum,
                size_bytes=revision.size_bytes if revision else 0,
                revision_id=revision.id if revision else None,
                revision_verified=revision.verified if revision else True,
                compile_status=_known_compile_status(db, session.id, checksum) if source else CompileOutcome.NOT_COMPILED.value,
            )
        )
    db.flush()
    db.refresh(submission)

    if target == S.SUBMITTED:
        if session.state == S.EXAM_ACTIVE.value:
            state_machine.transition(db, session, S.SUBMISSION_PENDING, ActorType.STUDENT, actor_id, reason, now=now)
        state_machine.transition(db, session, S.SUBMITTED, ActorType.SYSTEM, None, reason, now=now)
    else:
        state_machine.transition(
            db, session, target, actor, actor_id, reason,
            {"submission_id": str(submission.id), "incident_id": str(incident_id) if incident_id else None},
            now=now,
        )
    _queue_evaluation(db, exam, session, submission)
    return submission


def _queue_evaluation(db: Session, exam: Examination, session: ExaminationSession, submission: Submission) -> None:
    """Queue low-priority jobs that compile each file and run all test cases."""
    for file in submission.files:
        if file.size_bytes == 0:
            continue
        db.add(
            CompilationJob(
                exam_id=exam.id,
                session_id=session.id,
                user_id=session.user_id,
                question_id=file.question_id,
                revision_id=file.revision_id,
                submission_file_id=file.id,
                kind=JobKind.EVALUATE.value,
                priority=50,
                standard=exam.compiler_standard,
                source_z=file.source_z,
                source_sha256=file.sha256,
                limits=effective_limits(exam.policy),
            )
        )


def receipt(db: Session, submission: Submission, exam: Examination, session: ExaminationSession) -> dict[str, Any]:
    return {
        "submission_id": str(submission.id),
        "receipt_code": submission.receipt_code,
        "examination": {"id": str(exam.id), "name": exam.name},
        "session_code": session.public_code,
        "student": {
            "name": submission.student_name,
            "roll_number": submission.roll_number,
            "email": submission.email,
            "group": submission.group_name,
            "section": submission.section,
        },
        "submitted_at": iso(submission.submitted_at),
        "submission_type": submission.submission_type,
        "status": session.state,
        "finalization_reason": submission.termination_reason,
        "supersedes_id": str(submission.supersedes_id) if submission.supersedes_id else None,
        "questions": [
            {
                "label": f.question_label,
                "title": f.question_title,
                "filename": f.filename,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "answered": f.size_bytes > 0,
            }
            for f in submission.files
        ],
    }


def submit_final(
    db: Session,
    exam: Examination,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    idempotency_key: str,
    final_sources: list[dict[str, Any]],
) -> tuple[dict[str, Any], ExaminationSession, bool]:
    """Student-initiated final submission.

    Returns ``(receipt, session, newly_finalized)``. If the session was already
    finalised (for example by the deadline sweeper winning the lock), the
    existing receipt is returned rather than an error.
    """
    replay = db.scalar(select(Submission).where(Submission.idempotency_key == idempotency_key))
    if replay is not None:
        if replay.user_id != user_id or replay.session_id != session_id:
            raise forbidden("IDEMPOTENCY_KEY_MISMATCH", "This submission key belongs to another session")
        session = db.get(ExaminationSession, session_id)
        assert session is not None
        return receipt(db, replay, exam, session), session, False

    session = state_machine.lock_session(db, session_id)
    if session is None or session.user_id != user_id:
        raise not_found("Session")
    if S(session.state) == S.TEMPORARILY_DISCONNECTED:
        # The server had not heard from this client for a while (its heartbeats
        # may simply have been delayed). A submission arriving now proves the
        # client is connected: resume the session rather than refuse the work.
        from app.services import sessions  # local import: avoids a cycle

        sessions.restore_connection(db, exam, session, utcnow(), "server:submission")
    state = S(session.state)
    if state in TERMINAL_STATES:
        existing = current_submission(db, session.id)
        if existing is None:
            raise conflict("SESSION_ENDED", "This examination session has ended without a submission")
        return receipt(db, existing, exam, session), session, False
    if state != S.EXAM_ACTIVE:
        raise conflict(
            "NOT_SUBMITTABLE",
            "This session cannot be submitted in its current state. Ask an invigilator.",
            {"state": state.value},
        )
    if exam.status == ExamStatus.PAUSED.value:
        raise conflict("EXAM_PAUSED", "The examination is paused")

    now = utcnow()
    grace = timedelta(seconds=get_settings().submission_grace_seconds)
    deadline = as_utc(session.deadline_at)
    if deadline is not None and now > deadline + grace:
        # Too late for client-supplied sources: finalise what the server holds.
        submission = finalize_locked(
            db, exam, session, SubmissionType.AUTO_DEADLINE, S.AUTO_SUBMITTED,
            ActorType.SYSTEM, reason="Examination time expired", now=now,
        )
        db.commit()
        return receipt(db, submission, exam, session), session, True

    if final_sources:
        acks = revisions.store_revisions(
            db, exam, session, [{**item, "origin": "SUBMISSION"} for item in final_sources], now
        )
        rejected = [a for a in acks if a["status"] == "REJECTED"]
        if rejected:
            db.rollback()
            raise ApiError(422, "FINAL_SOURCE_REJECTED", "A final answer could not be stored", rejected)

    submission = finalize_locked(
        db, exam, session, SubmissionType.MANUAL, S.SUBMITTED, ActorType.STUDENT,
        actor_id=user_id, reason="Submitted by student", idempotency_key=idempotency_key, now=now,
    )
    db.commit()
    return receipt(db, submission, exam, session), session, True


def recovery_submission(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    staff_id: uuid.UUID,
    revision_ids: list[uuid.UUID],
    reason: str,
) -> Submission:
    """Authorised technical recovery after finalisation.

    Builds a new submission in which the chosen (possibly quarantined)
    revisions replace the corresponding files. The original submission is
    retained and referenced through ``supersedes_id``.
    """
    previous = current_submission(db, session.id)
    if previous is None:
        raise conflict("NO_SUBMISSION", "There is no submission to recover from")
    chosen = {
        r.question_id: r
        for r in db.scalars(
            select(CodeRevision).where(
                CodeRevision.id.in_(revision_ids), CodeRevision.session_id == session.id
            )
        ).all()
    }
    if len(chosen) != len(set(revision_ids)):
        raise ApiError(422, "REVISION_NOT_FOUND", "A selected revision does not belong to this session")

    now = utcnow()
    previous.is_current = False
    db.flush()
    submission = Submission(
        receipt_code=random_code(12, 4),
        exam_id=exam.id,
        session_id=session.id,
        user_id=session.user_id,
        submission_type=SubmissionType.TECHNICAL_RECOVERY.value,
        submitted_at=now,
        termination_reason=reason,
        incident_id=previous.incident_id,
        supersedes_id=previous.id,
        is_current=True,
        finalized_by=staff_id,
        student_name=previous.student_name,
        roll_number=previous.roll_number,
        email=previous.email,
        group_name=previous.group_name,
        section=previous.section,
    )
    db.add(submission)
    db.flush()
    for old in previous.files:
        revision = chosen.get(old.question_id)
        db.add(
            SubmissionFile(
                submission_id=submission.id,
                question_id=old.question_id,
                position=old.position,
                question_label=old.question_label,
                question_title=old.question_title,
                filename=old.filename,
                source_z=revision.source_z if revision else old.source_z,
                sha256=revision.sha256 if revision else old.sha256,
                size_bytes=revision.size_bytes if revision else old.size_bytes,
                revision_id=revision.id if revision else old.revision_id,
                revision_verified=revision.verified if revision else old.revision_verified,
                compile_status=CompileOutcome.NOT_COMPILED.value if revision else old.compile_status,
                tests_passed=None if revision else old.tests_passed,
                tests_total=None if revision else old.tests_total,
            )
        )
    db.flush()
    db.refresh(submission)
    _queue_evaluation(db, exam, session, submission)
    return submission
