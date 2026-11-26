"""Staff actions on individual sessions, and incident review.

Every action is authorised against the caller's rights on the examination and
their assigned group, and is written to the audit log in the same transaction.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.common import paginate
from app.core.errors import bad_request, conflict, not_found
from app.core.util import as_utc, iso, ok, utcnow
from app.db import get_db
from app.enums import (
    STARTED_STATES,
    TERMINAL_STATES,
    ActorType,
    AnnouncementKind,
    ExamStatus,
    IncidentStatus,
    ReviewDecision,
    SessionState,
    SubmissionType,
)
from app.models import (
    Announcement,
    CodeRevision,
    CompilationJob,
    ExaminationCandidate,
    ExaminationSession,
    IncidentReview,
    PlatformCapability,
    SecurityEvent,
    SecurityIncident,
    SessionHeartbeat,
    SessionStateTransition,
    StudentProfile,
    Submission,
    User,
)
from app.security.deps import Principal, require_staff
from app.security.permissions import Cap, ExamAccess, exam_access
from app.services import assignment, audit, incidents, jobs, monitoring, revisions, sessions, state_machine, submissions
from app.services.realtime import hub, monitor_topic, session_topic

router = APIRouter(tags=["staff"])
S = SessionState


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class OptionalReasonIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    warning: bool = False


class ReviewIn(BaseModel):
    decision: ReviewDecision
    notes: str = Field(default="", max_length=4000)


class RecoverySubmissionIn(BaseModel):
    revision_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=3, max_length=500)


def _session_access(
    db: Session, principal: Principal, session_id: uuid.UUID, cap: Cap, lock: bool = False
) -> tuple[ExaminationSession, ExamAccess]:
    """Load a session and check the caller's capability and group scope."""
    probe = db.get(ExaminationSession, session_id)
    if probe is None:
        raise not_found("Session")
    access = exam_access(db, principal, probe.exam_id, cap)
    access.require_group(probe.group_id)
    if lock:
        locked = state_machine.lock_session(db, session_id)
        assert locked is not None
        return locked, access
    return probe, access


def _done(db: Session, session: ExaminationSession) -> dict[str, Any]:
    db.commit()
    state_machine.notify(session)
    rows = monitoring.session_rows(db, session.exam_id, [session.id])
    return ok(rows[0] if rows else {"id": str(session.id), "state": session.state})


# ----- session detail -------------------------------------------------------


@router.get("/sessions/{session_id}/detail", summary="Full monitoring record of one session")
def session_detail(session_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    session, access = _session_access(db, principal, session_id, Cap.MONITOR)
    rows = monitoring.session_rows(db, session.exam_id, [session.id])
    user = db.get(User, session.user_id)
    profile = db.get(StudentProfile, session.user_id)
    transitions = db.scalars(
        select(SessionStateTransition).where(SessionStateTransition.session_id == session.id).order_by(SessionStateTransition.id)
    ).all()
    heartbeats = db.scalars(
        select(SessionHeartbeat)
        .where(SessionHeartbeat.session_id == session.id, SessionHeartbeat.note == "status-change")
        .order_by(SessionHeartbeat.id.desc())
        .limit(100)
    ).all()
    events = db.scalars(
        select(SecurityEvent).where(SecurityEvent.session_id == session.id).order_by(SecurityEvent.received_at.desc()).limit(300)
    ).all()
    session_incidents = db.scalars(
        select(SecurityIncident).where(SecurityIncident.session_id == session.id).order_by(SecurityIncident.opened_at.desc())
    ).all()
    capabilities = db.scalars(
        select(PlatformCapability).where(PlatformCapability.session_id == session.id).order_by(PlatformCapability.id.desc()).limit(60)
    ).all()
    seen: set[str] = set()
    latest_capabilities = []
    for capability in capabilities:
        if capability.check_key in seen:
            continue
        seen.add(capability.check_key)
        latest_capabilities.append(
            {"key": capability.check_key, "status": capability.status, "mandatory": capability.mandatory,
             "passed": capability.passed, "waived": capability.waived, "detail": capability.detail,
             "reported_at": iso(capability.reported_at)}
        )
    recent_jobs = db.scalars(
        select(CompilationJob)
        .where(CompilationJob.session_id == session.id, CompilationJob.kind.in_(jobs.INTERACTIVE_KINDS))
        .order_by(CompilationJob.created_at.desc())
        .limit(50)
    ).all()
    subs = db.scalars(
        select(Submission).where(Submission.session_id == session.id).order_by(Submission.submitted_at.desc())
    ).all()
    questions = assignment.assigned_questions(db, session.exam_id, session.user_id)
    return ok(
        {
            "session": rows[0] if rows else None,
            "student": {
                "name": user.full_name if user else "",
                "email": user.email if user else "",
                "roll_number": profile.roll_number if profile else "",
                "department": profile.department if profile else None,
                "semester": profile.semester if profile else None,
                "section": profile.section if profile else None,
                "registration_number": profile.registration_number if profile else None,
            },
            "questions": [{"id": str(q.id), "label": f"Q{a.position}", "title": q.title, "marks": q.marks} for a, q in questions],
            "timeline": [
                {"at": iso(t.created_at), "from": t.from_state, "to": t.to_state, "actor": t.actor_type,
                 "actor_id": str(t.actor_id) if t.actor_id else None, "reason": t.reason}
                for t in transitions
            ],
            "connection_history": [
                {"at": iso(h.received_at), "status": h.connection_status} for h in reversed(heartbeats)
            ],
            "events": [incidents.serialize_event(e) for e in events],
            "incidents": [incidents.serialize_incident(i) for i in session_incidents],
            "capabilities": latest_capabilities,
            "compilations": [
                {"job_id": str(j.id), "kind": j.kind, "status": j.status, "question_id": str(j.question_id),
                 "compile_outcome": j.compile_outcome, "warning_count": j.warning_count, "created_at": iso(j.created_at)}
                for j in recent_jobs
            ],
            "submissions": [
                {"id": str(s.id), "receipt_code": s.receipt_code, "type": s.submission_type,
                 "submitted_at": iso(s.submitted_at), "is_current": s.is_current,
                 "termination_reason": s.termination_reason,
                 "supersedes_id": str(s.supersedes_id) if s.supersedes_id else None}
                for s in subs
            ],
            "can": sorted(c.value for c in access.caps),
        }
    )


@router.get("/sessions/{session_id}/code", summary="Latest acknowledged code of a session (audited)")
def session_code(
    session_id: uuid.UUID,
    include_quarantined: bool = False,
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    session, _ = _session_access(db, principal, session_id, Cap.VIEW_CODE)
    latest = revisions.latest_by_question(db, session.id)
    payload: dict[str, Any] = {"revisions": [revisions.serialize_revision(r) for r in latest.values()]}
    if include_quarantined:
        held = db.scalars(
            select(CodeRevision)
            .where(CodeRevision.session_id == session.id, CodeRevision.quarantined.is_(True))
            .order_by(CodeRevision.server_received_at.desc())
        ).all()
        payload["quarantined"] = [revisions.serialize_revision(r) for r in held]
    audit.record(
        db, principal, "session.code_viewed", "session", session.id, session.exam_id,
        {"student_id": str(session.user_id), "include_quarantined": include_quarantined},
    )
    db.commit()
    return ok(payload)


@router.get("/sessions/{session_id}/revisions", summary="Revision history of one question (audited)")
def session_revisions(
    session_id: uuid.UUID,
    question_id: uuid.UUID,
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    session, _ = _session_access(db, principal, session_id, Cap.VIEW_CODE)
    rows = db.scalars(
        select(CodeRevision)
        .where(CodeRevision.session_id == session.id, CodeRevision.question_id == question_id)
        .order_by(CodeRevision.revision_no.desc())
        .limit(500)
    ).all()
    audit.record(db, principal, "session.revisions_viewed", "session", session.id, session.exam_id, {"question_id": str(question_id)})
    db.commit()
    return ok([revisions.serialize_revision(r, include_source=False) for r in rows])


@router.get("/revisions/{revision_id}", summary="One stored revision with its source (audited)")
def revision_detail(revision_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    revision = db.get(CodeRevision, revision_id)
    if revision is None:
        raise not_found("Revision")
    session, _ = _session_access(db, principal, revision.session_id, Cap.VIEW_CODE)
    audit.record(db, principal, "session.revision_viewed", "revision", revision.id, session.exam_id, {"student_id": str(session.user_id)})
    db.commit()
    return ok(revisions.serialize_revision(revision))


# ----- actions --------------------------------------------------------------


@router.post("/sessions/{session_id}/message", summary="Send a message or warning to one student")
def message(
    session_id: uuid.UUID, body: MessageIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    session, _ = _session_access(db, principal, session_id, Cap.ANNOUNCE)
    kind = AnnouncementKind.WARNING if body.warning else AnnouncementKind.MESSAGE
    row = Announcement(
        exam_id=session.exam_id, sender_id=principal.id, target_session_id=session.id, kind=kind.value, body=body.body.strip()
    )
    db.add(row)
    audit.record(db, principal, "session.message", "session", session.id, session.exam_id, {"kind": kind.value})
    db.commit()
    hub.publish(
        session_topic(session.id),
        {"type": "announcement", "id": str(row.id), "kind": row.kind, "body": row.body, "created_at": iso(row.created_at)},
    )
    return ok({"id": str(row.id)})


@router.post("/sessions/{session_id}/suspend", summary="Suspend editing for one student")
def suspend(
    session_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    session, _ = _session_access(db, principal, session_id, Cap.SUSPEND, lock=True)
    state_machine.transition(db, session, S.EXAM_SUSPENDED, ActorType.STAFF, principal.id, body.reason)
    audit.record(db, principal, "session.suspend", "session", session.id, session.exam_id, {"reason": body.reason})
    return _done(db, session)


@router.post("/sessions/{session_id}/resume", summary="Resume a suspended session")
def resume(
    session_id: uuid.UUID, body: OptionalReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    session, _ = _session_access(db, principal, session_id, Cap.SUSPEND, lock=True)
    if session.state != S.EXAM_SUSPENDED.value:
        raise conflict("NOT_SUSPENDED", "This session is not suspended", {"state": session.state})
    state_machine.transition(db, session, S.EXAM_ACTIVE, ActorType.STAFF, principal.id, body.reason or "Resumed by staff")
    audit.record(db, principal, "session.resume", "session", session.id, session.exam_id, {"reason": body.reason})
    return _done(db, session)


@router.post("/sessions/{session_id}/approve-recovery", summary="Authorise a session awaiting recovery to continue")
def approve_recovery(
    session_id: uuid.UUID, body: OptionalReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    session, _ = _session_access(db, principal, session_id, Cap.AUTHORIZE_RECOVERY, lock=True)
    if session.state != S.RECOVERY_PENDING.value:
        raise conflict("NOT_AWAITING_RECOVERY", "This session is not awaiting recovery", {"state": session.state})
    state_machine.transition(
        db, session, S.EXAM_ACTIVE, ActorType.STAFF, principal.id, body.reason or "Recovery authorised by staff"
    )
    session.last_heartbeat_at = utcnow()
    audit.record(db, principal, "session.recovery_approved", "session", session.id, session.exam_id, {"reason": body.reason})
    return _done(db, session)


@router.post("/sessions/{session_id}/admit", summary="Admit a student waiting after late entry has closed")
def admit(session_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    session, access = _session_access(db, principal, session_id, Cap.AUTHORIZE_RECOVERY, lock=True)
    if session.state != S.WAITING_ROOM.value:
        raise conflict("NOT_WAITING", "This student is not in the waiting room", {"state": session.state})
    if access.exam.status != ExamStatus.ACTIVE.value:
        raise conflict("EXAM_NOT_ACTIVE", "The examination is not running")
    sessions.activate(db, access.exam, session, utcnow(), f"Admitted by staff: {body.reason}")
    audit.record(db, principal, "session.admit", "session", session.id, session.exam_id, {"reason": body.reason})
    return _done(db, session)


@router.post("/sessions/{session_id}/finalize", summary="Finalise a session with its latest saved work")
def finalize(
    session_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    session, access = _session_access(db, principal, session_id, Cap.FINALIZE, lock=True)
    if S(session.state) not in STARTED_STATES or session.state == S.SUBMISSION_PENDING.value:
        raise conflict("NOT_FINALIZABLE", "Only a session in progress can be finalised", {"state": session.state})
    submission = submissions.finalize_locked(
        db, access.exam, session, SubmissionType.STAFF_FINALIZED, S.AUTO_FINALIZED,
        ActorType.STAFF, principal.id, f"Finalised by staff: {body.reason}",
    )
    audit.record(
        db, principal, "session.finalize", "session", session.id, session.exam_id,
        {"reason": body.reason, "submission_id": str(submission.id)},
    )
    return _done(db, session)


@router.post("/sessions/{session_id}/reinstate", summary="Reopen a finalised session (instructors only)")
def reinstate(
    session_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    """Reopens a finalised session while time remains. The earlier submission is
    kept; the next submission will reference it as superseded."""
    session, access = _session_access(db, principal, session_id, Cap.REINSTATE, lock=True)
    exam = access.exam
    if S(session.state) not in (S.SUBMITTED, S.AUTO_SUBMITTED, S.AUTO_FINALIZED):
        raise conflict("NOT_REINSTATABLE", "Only a submitted or finalised session can be reinstated", {"state": session.state})
    if exam.status not in (ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value):
        raise conflict("EXAM_NOT_ACTIVE", "The examination is no longer running")
    candidate = db.get(ExaminationCandidate, session.candidate_id)
    assert candidate is not None
    deadline = sessions.compute_deadline(db, exam, candidate)
    if deadline is None or (as_utc(deadline) or utcnow()) <= utcnow():
        raise conflict("NO_TIME_REMAINING", "No examination time remains. Grant an extension first.")
    session.deadline_at = deadline
    state_machine.transition(db, session, S.EXAM_ACTIVE, ActorType.STAFF, principal.id, f"Reinstated: {body.reason}")
    session.last_heartbeat_at = utcnow()
    audit.record(db, principal, "session.reinstate", "session", session.id, session.exam_id, {"reason": body.reason})
    return _done(db, session)


@router.post("/sessions/{session_id}/recovery-submission", summary="Create an authorised recovery submission")
def recovery_submission(
    session_id: uuid.UUID,
    body: RecoverySubmissionIn,
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    """Replace files of a finalised submission with chosen stored revisions,
    for example work that reached the server after the deadline because of a
    network failure. The original submission is retained."""
    session, access = _session_access(db, principal, session_id, Cap.REINSTATE, lock=True)
    if S(session.state) not in TERMINAL_STATES:
        raise conflict("NOT_FINALIZED", "Recovery submissions apply to finalised sessions only")
    submission = submissions.recovery_submission(db, access.exam, session, principal.id, body.revision_ids, body.reason)
    audit.record(
        db, principal, "session.recovery_submission", "session", session.id, session.exam_id,
        {"reason": body.reason, "submission_id": str(submission.id), "revision_ids": [str(r) for r in body.revision_ids]},
    )
    db.commit()
    return ok(submissions.receipt(db, submission, access.exam, session))


# ----- incidents ------------------------------------------------------------


@router.get("/exams/{exam_id}/incidents", summary="Incidents of an examination")
def list_incidents(
    exam_id: uuid.UUID,
    status: str = Query("", max_length=20),
    category: str = Query("", max_length=40),
    severity: str = Query("", max_length=15),
    session_id: uuid.UUID | None = None,
    open_only: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.REVIEW_INCIDENTS)
    stmt = (
        select(SecurityIncident, User.full_name, StudentProfile.roll_number, ExaminationSession.public_code, ExaminationSession.group_id)
        .join(User, User.id == SecurityIncident.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .join(ExaminationSession, ExaminationSession.id == SecurityIncident.session_id)
        .where(SecurityIncident.exam_id == exam_id)
        .order_by(SecurityIncident.updated_at.desc())
    )
    if status:
        stmt = stmt.where(SecurityIncident.status == status)
    if open_only:
        stmt = stmt.where(
            SecurityIncident.status.in_([IncidentStatus.OPEN.value, IncidentStatus.UNDER_REVIEW.value, IncidentStatus.ESCALATED.value])
        )
    if category:
        stmt = stmt.where(SecurityIncident.category == category)
    if severity:
        stmt = stmt.where(SecurityIncident.severity == severity)
    if session_id:
        stmt = stmt.where(SecurityIncident.session_id == session_id)
    if access.group_id:
        stmt = stmt.where(ExaminationSession.group_id == access.group_id)
    rows = [
        incidents.serialize_incident(i, {"name": name, "roll_number": roll or "", "session_code": code})
        for i, name, roll, code, _group in db.execute(stmt).all()
    ]
    items, meta = paginate(rows, page, page_size)
    return ok(items, **meta)


def _incident_access(db: Session, principal: Principal, incident_id: uuid.UUID) -> tuple[SecurityIncident, ExaminationSession, ExamAccess]:
    incident = db.get(SecurityIncident, incident_id)
    if incident is None:
        raise not_found("Incident")
    session, access = _session_access(db, principal, incident.session_id, Cap.REVIEW_INCIDENTS)
    return incident, session, access


@router.get("/incidents/{incident_id}", summary="One incident with its events and reviews")
def get_incident(incident_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    incident, session, _ = _incident_access(db, principal, incident_id)
    events = db.scalars(
        select(SecurityEvent).where(SecurityEvent.incident_id == incident.id).order_by(SecurityEvent.received_at)
    ).all()
    reviews = db.execute(
        select(IncidentReview, User.full_name)
        .join(User, User.id == IncidentReview.reviewer_id)
        .where(IncidentReview.incident_id == incident.id)
        .order_by(IncidentReview.created_at)
    ).all()
    user = db.get(User, incident.user_id)
    profile = db.get(StudentProfile, incident.user_id)
    return ok(
        {
            **incidents.serialize_incident(incident),
            "student": {"name": user.full_name if user else "", "roll_number": profile.roll_number if profile else ""},
            "session_code": session.public_code,
            "session_state": session.state,
            "events": [incidents.serialize_event(e) for e in events],
            "reviews": [
                {"id": str(r.id), "decision": r.decision, "notes": r.notes, "reviewer": name, "created_at": iso(r.created_at)}
                for r, name in reviews
            ],
        }
    )


@router.post("/incidents/{incident_id}/reviews", status_code=201, summary="Record a review decision or note")
def review_incident(
    incident_id: uuid.UUID, body: ReviewIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    incident, session, _ = _incident_access(db, principal, incident_id)
    if body.decision == ReviewDecision.CONTESTED_BY_STUDENT:
        raise bad_request("DECISION_INVALID", "Only the student can contest an incident")
    if body.decision in (ReviewDecision.CONFIRMED_VIOLATION, ReviewDecision.FALSE_POSITIVE) and len(body.notes.strip()) < 10:
        raise bad_request("NOTES_REQUIRED", "Explain this decision in the notes (at least 10 characters)")
    review = incidents.add_review(db, incident, principal.id, body.decision, body.notes.strip())
    audit.record(
        db, principal, "incident.review", "incident", incident.id, incident.exam_id,
        {"decision": body.decision.value, "student_id": str(incident.user_id)},
    )
    db.commit()
    hub.mark_dirty(incident.exam_id, session.id)
    hub.publish(
        monitor_topic(incident.exam_id),
        {"type": "incident", "incident_id": str(incident.id), "status": incident.status,
         "group_id": str(session.group_id) if session.group_id else None},
    )
    return ok({"review_id": str(review.id), "status": incident.status})


@router.get("/exams/{exam_id}/events", summary="Raw security events of an examination")
def list_events(
    exam_id: uuid.UUID,
    session_id: uuid.UUID | None = None,
    category: str = Query("", max_length=40),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.REVIEW_INCIDENTS)
    stmt = select(SecurityEvent).where(SecurityEvent.exam_id == exam_id)
    count = select(func.count()).select_from(SecurityEvent).where(SecurityEvent.exam_id == exam_id)
    if access.group_id:
        scoped = select(ExaminationSession.id).where(
            ExaminationSession.exam_id == exam_id, ExaminationSession.group_id == access.group_id
        )
        stmt, count = stmt.where(SecurityEvent.session_id.in_(scoped)), count.where(SecurityEvent.session_id.in_(scoped))
    if session_id:
        stmt, count = stmt.where(SecurityEvent.session_id == session_id), count.where(SecurityEvent.session_id == session_id)
    if category:
        stmt, count = stmt.where(SecurityEvent.category == category), count.where(SecurityEvent.category == category)
    rows = db.scalars(
        stmt.order_by(SecurityEvent.received_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return ok([incidents.serialize_event(e) for e in rows], page=page, page_size=page_size, total=int(db.scalar(count) or 0))
