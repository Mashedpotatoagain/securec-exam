"""The student's own examination session.

Every endpoint here resolves the session through the caller's identity. A
session identifier that belongs to someone else behaves exactly like one that
does not exist.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApiError, conflict, not_found
from app.core.util import as_utc, iso, ok, utcnow
from app.db import get_db
from app.enums import (
    CLIENT_REPORTABLE,
    STARTED_STATES,
    TERMINAL_STATES,
    ActorType,
    AssistanceStatus,
    CapabilityStatus,
    Confidence,
    EventCategory,
    JobKind,
    ReviewDecision,
    SessionState,
)
from app.models import (
    Announcement,
    AssistanceRequest,
    CompilationJob,
    ExaminationSession,
    SecurityIncident,
)
from app.security import ratelimit
from app.security.deps import Principal, require_student
from app.services import incidents, jobs, revisions, sessions, state_machine, submissions
from app.services.realtime import hub, monitor_topic

router = APIRouter(tags=["sessions"])
S = SessionState

_PLATFORM = Literal["windows", "macos", "linux"]


class JoinIn(BaseModel):
    access_code: str = Field(min_length=4, max_length=32)
    client_instance_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    client_launch_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    platform: _PLATFORM
    os_version: str = Field(default="", max_length=80)
    app_version: str = Field(max_length=20, pattern=r"^\d+(\.\d+){0,3}([+-][A-Za-z0-9.]+)?$")


class CheckIn(BaseModel):
    key: str = Field(max_length=60)
    status: CapabilityStatus
    detail: str = Field(default="", max_length=500)
    data: dict[str, Any] = Field(default_factory=dict)


class PreflightIn(BaseModel):
    checks: list[CheckIn] = Field(max_length=40)


class HeartbeatIn(BaseModel):
    client_instance_id: str | None = Field(default=None, max_length=64)
    client_time: datetime | None = None
    current_question_id: uuid.UUID | None = None
    active_edit_ms: int = Field(default=0, ge=0, le=600_000)
    idle_ms: int | None = Field(default=None, ge=0)
    unsynced_revisions: int | None = Field(default=None, ge=0, le=100_000)


class RevisionIn(BaseModel):
    question_id: uuid.UUID
    revision_no: int = Field(ge=1, le=1_000_000)
    source: str = Field(max_length=300_000)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    client_created_at: datetime | None = None
    origin: Literal["ONLINE", "OFFLINE_BUFFERED"] = "ONLINE"


class RevisionsIn(BaseModel):
    items: list[RevisionIn] = Field(min_length=1, max_length=50)


class EventIn(BaseModel):
    client_event_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    category: EventCategory
    occurred_at: datetime
    confidence: Confidence
    detection_source: str = Field(max_length=80)
    capability_status: CapabilityStatus | None = None
    question_id: uuid.UUID | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class EventsIn(BaseModel):
    events: list[EventIn] = Field(min_length=1, max_length=50)


class ExecuteIn(BaseModel):
    session_id: uuid.UUID
    question_id: uuid.UUID
    source: str = Field(max_length=300_000)
    revision_no: int = Field(ge=1, le=1_000_000)
    client_request_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class RunIn(ExecuteIn):
    stdin: str = Field(default="", max_length=300_000)
    mode: Literal["CUSTOM", "SAMPLES"] = "CUSTOM"


class SubmitIn(BaseModel):
    idempotency_key: str = Field(min_length=16, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    final_sources: list[RevisionIn] = Field(default_factory=list, max_length=50)


class AssistanceIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class QuestionStatusIn(BaseModel):
    status: Literal["IN_PROGRESS", "SUBMITTED"]


class ContestIn(BaseModel):
    statement: str = Field(min_length=5, max_length=2000)


def _details_ok(details: dict[str, Any]) -> dict[str, Any]:
    """Bound the size of free-form event details from an untrusted client."""
    cleaned: dict[str, Any] = {}
    for key, value in list(details.items())[:20]:
        if isinstance(value, str):
            cleaned[str(key)[:40]] = value[:300]
        elif isinstance(value, (int, float, bool)) or value is None:
            cleaned[str(key)[:40]] = value
        elif isinstance(value, list):
            cleaned[str(key)[:40]] = [str(v)[:80] for v in value[:10]]
    return cleaned


# ----- joining and entry ----------------------------------------------------


@router.post("/sessions/join", summary="Join an examination with its access code")
def join(body: JoinIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    ratelimit.enforce(f"join:{principal.id}", 20, 60, "Too many attempts. Wait a minute and try again.")
    session, exam = sessions.join(
        db, principal.user, body.access_code, body.client_instance_id, body.client_launch_id,
        body.platform, body.os_version, body.app_version,
    )
    return ok(sessions.session_view(db, session, exam, principal.user))


@router.get("/sessions/{session_id}", summary="Session state, identity, policy and clock")
def get_session(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    session = sessions.get_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    return ok(sessions.session_view(db, session, exam, principal.user))


@router.post("/sessions/{session_id}/preflight", summary="Report preflight checks")
def preflight(
    session_id: uuid.UUID, body: PreflightIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    reported = [c.model_dump(mode="json") for c in body.checks]
    return ok(sessions.submit_preflight(db, session_id, principal.id, reported))


@router.post("/sessions/{session_id}/acknowledge-policy", summary="Acknowledge the examination and monitoring policy")
def acknowledge(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    session = sessions.acknowledge_policy(db, session_id, principal.id)
    return ok({"acknowledged_at": iso(session.policy_acknowledged_at)})


@router.post("/sessions/{session_id}/enter-waiting-room", summary="Enter the waiting room")
def enter_waiting_room(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    session, exam = sessions.enter_waiting_room(db, session_id, principal.id)
    return ok(sessions.session_view(db, session, exam, principal.user))


@router.get("/sessions/{session_id}/paper", summary="The student's assigned questions")
def paper(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    session = sessions.get_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    return ok(sessions.paper(db, session, exam))


@router.post("/sessions/{session_id}/heartbeat", summary="Liveness, activity summary and authoritative clock")
def heartbeat(
    session_id: uuid.UUID, body: HeartbeatIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    return ok(sessions.heartbeat(db, session_id, principal.id, body.model_dump()))


# ----- code -----------------------------------------------------------------


@router.post("/sessions/{session_id}/revisions", summary="Save code revisions")
def save_revisions(
    session_id: uuid.UUID, body: RevisionsIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    session = sessions.lock_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    items = [item.model_dump() for item in body.items]
    acks = revisions.store_revisions(db, exam, session, items)
    offline = [a for a in acks if a["status"] == "STORED" and a.get("verified") is False]
    if offline and S(session.state) in STARTED_STATES:
        incidents.record_event(
            db, exam, session, EventCategory.OFFLINE_REVISIONS_SYNCED, Confidence.CONFIRMED,
            "server:revisions", {"count": len(offline)}, enforce=False,
        )
    db.commit()
    hub.mark_dirty(exam.id, session.id)
    return ok({"acks": acks, "state": session.state, "server_time": iso(utcnow())})


@router.get("/sessions/{session_id}/revisions/latest", summary="Latest acknowledged revision of each question")
def latest_revisions(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    session = sessions.get_owned_session(db, session_id, principal.id)
    latest = revisions.latest_by_question(db, session.id)
    return ok([revisions.serialize_revision(r) for r in latest.values()])


@router.put("/sessions/{session_id}/questions/{question_id}/status", summary="Mark a question as submitted or in progress")
def question_status(
    session_id: uuid.UUID,
    question_id: uuid.UUID,
    body: QuestionStatusIn,
    principal: Principal = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = sessions.lock_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    if session.state != S.EXAM_ACTIVE.value:
        raise conflict("NOT_EDITABLE", "The examination is not active")
    if body.status == "SUBMITTED" and exam.policy is not None and not exam.policy.allow_question_submit:
        raise conflict("QUESTION_SUBMIT_DISABLED", "Per-question submission is not enabled for this examination")
    if question_id not in revisions.assigned_question_ids(db, session):
        raise not_found("Question")
    session.question_status = {**(session.question_status or {}), str(question_id): body.status}
    db.commit()
    return ok({"question_status": session.question_status})


# ----- compile and run ------------------------------------------------------


def _start_job(db: Session, principal: Principal, body: ExecuteIn, kind: JobKind, stdin: str = "") -> CompilationJob:
    # Under the session's row lock, like an autosave: a compile stores a
    # revision too, and must not race the save or its own retry.
    session = sessions.lock_owned_session(db, body.session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    return jobs.create_interactive_job(
        db, exam, session, body.question_id, kind, body.source, body.revision_no, stdin, body.client_request_id
    )


@router.post("/compile", status_code=202, summary="Save, then compile the current source")
def compile_source(body: ExecuteIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    job = _start_job(db, principal, body, JobKind.COMPILE)
    return ok(jobs.student_view(db, job))


@router.post("/run", status_code=202, summary="Save, compile and run with custom input or the sample tests")
def run_source(body: RunIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    kind = JobKind.SAMPLE_TESTS if body.mode == "SAMPLES" else JobKind.RUN
    job = _start_job(db, principal, body, kind, body.stdin if kind == JobKind.RUN else "")
    return ok(jobs.student_view(db, job))


@router.get("/jobs/{job_id}", summary="Status and result of a compile or run")
def get_job(job_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    return ok(jobs.student_view(db, jobs.get_student_job(db, job_id, principal.id)))


@router.post("/jobs/{job_id}/cancel", summary="Stop a queued or running job")
def cancel_job(job_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    job = jobs.cancel(db, jobs.get_student_job(db, job_id, principal.id))
    return ok(jobs.student_view(db, job))


# ----- security events ------------------------------------------------------


@router.post("/sessions/{session_id}/events", summary="Report examination security events")
def report_events(
    session_id: uuid.UUID, body: EventsIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    ratelimit.enforce(f"events:{session_id}", 240, 60)
    session = sessions.lock_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    outcomes = []
    now = utcnow()
    for event in body.events:
        if event.category not in CLIENT_REPORTABLE:
            raise ApiError(422, "CATEGORY_NOT_REPORTABLE", f"{event.category.value} cannot be reported by a client")
        occurred = as_utc(event.occurred_at) or now
        # A client clock cannot place an event in the future.
        occurred = min(occurred, now)
        outcome = incidents.record_event(
            db, exam, session, event.category, event.confidence, event.detection_source,
            _details_ok(event.details), occurred, event.client_event_id, "CLIENT",
            event.capability_status.value if event.capability_status else None, event.question_id,
        )
        outcomes.append(outcome)
        if S(session.state) in TERMINAL_STATES:
            break
    db.commit()
    for outcome in outcomes:
        incidents.publish_outcome(session, outcome)
    return ok(
        {
            "state": session.state,
            "results": [
                {k: o.get(k) for k in ("event_id", "duplicate", "action", "message", "category")} for o in outcomes
            ],
            "reason": session.termination_reason or session.suspended_reason or "",
        }
    )


@router.post("/sessions/{session_id}/emergency-exit", summary="Leave examination mode in an emergency")
def emergency_exit(
    session_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    """Records the exit and requires staff authorisation to re-enter. Work already saved is kept."""
    session = sessions.lock_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    state = S(session.state)
    incident_id = None
    if state in (S.EXAM_ACTIVE, S.EXAM_SUSPENDED, S.TEMPORARILY_DISCONNECTED):
        incident_id = incidents.record_event(
            db, exam, session, EventCategory.EMERGENCY_EXIT, Confidence.CONFIRMED, "client:emergency-exit",
            {"reason": body.reason[:300]}, enforce=False,
        )["incident_id"]
        state_machine.transition(
            db, session, S.RECOVERY_PENDING, ActorType.STUDENT, principal.id,
            "Emergency exit" + (f": {body.reason}" if body.reason else ""),
        )
    db.commit()
    state_machine.notify(session)
    hub.publish(
        monitor_topic(exam.id),
        {"type": "alert", "session_id": str(session.id), "category": EventCategory.EMERGENCY_EXIT.value,
         "group_id": str(session.group_id) if session.group_id else None, "incident_id": incident_id,
         "severity": "MEDIUM", "confidence": "CONFIRMED", "action": "NONE"},
    )
    return ok({"state": session.state})


# ----- submission -----------------------------------------------------------


@router.post("/sessions/{session_id}/submit", summary="Final submission of the examination")
def submit(
    session_id: uuid.UUID, body: SubmitIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    session = sessions.get_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    receipt, session, created = submissions.submit_final(
        db, exam, session_id, principal.id, body.idempotency_key, [s.model_dump() for s in body.final_sources]
    )
    if created:
        state_machine.notify(session)
    return ok(receipt, newly_finalized=created)


@router.get("/sessions/{session_id}/receipt", summary="Receipt for the current submission")
def get_receipt(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    session = sessions.get_owned_session(db, session_id, principal.id)
    exam = sessions.get_exam(db, session.exam_id)
    submission = submissions.current_submission(db, session.id)
    if submission is None:
        raise not_found("Submission")
    return ok(submissions.receipt(db, submission, exam, session))


# ----- messages and help ----------------------------------------------------


@router.get("/sessions/{session_id}/announcements", summary="Announcements and messages for this session")
def announcements(
    session_id: uuid.UUID,
    after: datetime | None = Query(default=None),
    principal: Principal = Depends(require_student),
    db: Session = Depends(get_db),
):
    session = sessions.get_owned_session(db, session_id, principal.id)
    stmt = (
        select(Announcement)
        .where(
            Announcement.exam_id == session.exam_id,
            (Announcement.target_session_id == session.id)
            | (
                Announcement.target_session_id.is_(None)
                & (Announcement.target_group_id.is_(None) | (Announcement.target_group_id == session.group_id))
            ),
        )
        .order_by(Announcement.created_at)
        .limit(200)
    )
    if after is not None:
        stmt = stmt.where(Announcement.created_at > after)
    return ok(
        [{"id": str(a.id), "kind": a.kind, "body": a.body, "created_at": iso(a.created_at)} for a in db.scalars(stmt).all()]
    )


@router.post("/sessions/{session_id}/assistance", status_code=201, summary="Ask an invigilator for help")
def request_assistance(
    session_id: uuid.UUID, body: AssistanceIn, principal: Principal = Depends(require_student), db: Session = Depends(get_db)
):
    ratelimit.enforce(f"assist:{session_id}", 6, 300, "You have asked for help several times. An invigilator has been notified.")
    session = sessions.get_owned_session(db, session_id, principal.id)
    row = AssistanceRequest(
        exam_id=session.exam_id, session_id=session.id, user_id=principal.id,
        message=body.message.strip(), status=AssistanceStatus.OPEN.value,
    )
    db.add(row)
    db.commit()
    hub.publish(
        monitor_topic(session.exam_id),
        {"type": "assistance", "id": str(row.id), "status": row.status, "session_id": str(session.id),
         "group_id": str(session.group_id) if session.group_id else None, "message": row.message},
    )
    return ok({"id": str(row.id), "status": row.status, "created_at": iso(row.created_at)})


@router.get("/sessions/{session_id}/incidents", summary="Incidents recorded against the student's own session")
def own_incidents(session_id: uuid.UUID, principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    """Transparency: a student can see what was recorded and contest it."""
    session = sessions.get_owned_session(db, session_id, principal.id)
    rows = db.scalars(
        select(SecurityIncident).where(SecurityIncident.session_id == session.id).order_by(SecurityIncident.opened_at)
    ).all()
    return ok(
        [
            {"id": str(i.id), "category": i.category, "status": i.status, "event_count": i.event_count,
             "enforcement_action": i.enforcement_action, "opened_at": iso(i.opened_at), "summary": i.summary}
            for i in rows
        ]
    )


@router.post("/sessions/{session_id}/incidents/{incident_id}/contest", summary="Contest an incident classification")
def contest_incident(
    session_id: uuid.UUID,
    incident_id: uuid.UUID,
    body: ContestIn,
    principal: Principal = Depends(require_student),
    db: Session = Depends(get_db),
):
    ratelimit.enforce(f"contest:{session_id}", 10, 3600)
    session = sessions.get_owned_session(db, session_id, principal.id)
    incident = db.get(SecurityIncident, incident_id)
    if incident is None or incident.session_id != session.id:
        raise not_found("Incident")
    incidents.add_review(db, incident, principal.id, ReviewDecision.CONTESTED_BY_STUDENT, body.statement.strip())
    db.commit()
    hub.publish(
        monitor_topic(session.exam_id),
        {"type": "incident", "incident_id": str(incident.id), "status": incident.status,
         "group_id": str(session.group_id) if session.group_id else None},
    )
    return ok({"status": incident.status})


def session_exists(db: Session, session_id: uuid.UUID) -> ExaminationSession | None:
    return db.get(ExaminationSession, session_id)
