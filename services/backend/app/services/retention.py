"""Data retention and administrative deletion.

Submission data and incident (monitoring) data have separate retention
periods. Deletions are bulk statements executed by this module only, and each
run is written to the audit log.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.util import as_utc, utcnow
from app.enums import ExamStatus
from app.models import (
    Announcement,
    AssistanceRequest,
    AuditLog,
    CodeRevision,
    CompilationJob,
    Examination,
    ExaminationSession,
    IncidentReview,
    PlatformCapability,
    PreflightException,
    SecurityEvent,
    SecurityIncident,
    SessionHeartbeat,
    SessionStateTransition,
    Submission,
)
from app.services import institution

_FINISHED = (ExamStatus.ENDED.value, ExamStatus.CANCELLED.value)


def _session_ids(exam_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return select(ExaminationSession.id).where(ExaminationSession.exam_id == exam_id)


def purge_incident_data(db: Session, exam_id: uuid.UUID, user_id: uuid.UUID | None = None) -> dict[str, int]:
    """Delete monitoring data for an examination (optionally one student).

    Covers everything recorded *about the sitting* rather than the answers:
    events, incidents and their reviews, heartbeats, what the device reported,
    personal messages and warnings, requests for assistance, preflight waivers,
    and the monitoring counters kept on the session itself. Announcements to
    everyone or to a group are about the examination, not a student, and stay.
    The audit log is never purged.
    """
    sessions = _session_ids(exam_id)
    waivers = delete(PreflightException).where(PreflightException.exam_id == exam_id)
    if user_id is not None:
        sessions = sessions.where(ExaminationSession.user_id == user_id)
        waivers = waivers.where(PreflightException.user_id == user_id)
    incidents = select(SecurityIncident.id).where(SecurityIncident.session_id.in_(sessions))
    counts = {
        "incident_reviews": db.execute(delete(IncidentReview).where(IncidentReview.incident_id.in_(incidents))).rowcount,
        "security_events": db.execute(delete(SecurityEvent).where(SecurityEvent.session_id.in_(sessions))).rowcount,
        "security_incidents": db.execute(delete(SecurityIncident).where(SecurityIncident.session_id.in_(sessions))).rowcount,
        "heartbeats": db.execute(delete(SessionHeartbeat).where(SessionHeartbeat.session_id.in_(sessions))).rowcount,
        "capabilities": db.execute(delete(PlatformCapability).where(PlatformCapability.session_id.in_(sessions))).rowcount,
        "personal_messages": db.execute(delete(Announcement).where(Announcement.target_session_id.in_(sessions))).rowcount,
        "assistance_requests": db.execute(delete(AssistanceRequest).where(AssistanceRequest.session_id.in_(sessions))).rowcount,
        "preflight_waivers": db.execute(waivers).rowcount,
    }
    # The monitoring counters kept on the session row go too. Every session in
    # scope is reset, whatever its counters hold; the number reported is how
    # many of them had something to clear.
    in_scope = db.execute(
        select(
            ExaminationSession.paste_block_count, ExaminationSession.focus_loss_count,
            ExaminationSession.alert_count, ExaminationSession.open_incident_count, ExaminationSession.warn_counts,
        ).where(ExaminationSession.id.in_(sessions))
    ).all()
    counts["sessions_reset"] = sum(1 for row in in_scope if any(row))
    db.execute(
        update(ExaminationSession)
        .where(ExaminationSession.id.in_(sessions))
        .values(paste_block_count=0, focus_loss_count=0, alert_count=0, open_incident_count=0, warn_counts={})
        .execution_options(synchronize_session=False)
    )
    return {k: int(v or 0) for k, v in counts.items()}


def purge_submission_data(db: Session, exam_id: uuid.UUID, user_id: uuid.UUID | None = None) -> dict[str, int]:
    """Delete code, jobs and submissions for an examination (optionally one student)."""
    sessions = _session_ids(exam_id)
    if user_id is not None:
        sessions = sessions.where(ExaminationSession.user_id == user_id)
    counts = {
        "compilation_jobs": db.execute(delete(CompilationJob).where(CompilationJob.session_id.in_(sessions))).rowcount,
        "submissions": 0,
        "code_revisions": 0,
        "transitions": 0,
    }
    # ORM delete so that submission files cascade on every dialect.
    for submission in db.scalars(select(Submission).where(Submission.session_id.in_(sessions))).all():
        db.delete(submission)
        counts["submissions"] += 1
    db.flush()
    counts["code_revisions"] = db.execute(delete(CodeRevision).where(CodeRevision.session_id.in_(sessions))).rowcount
    counts["transitions"] = db.execute(
        delete(SessionStateTransition).where(SessionStateTransition.session_id.in_(sessions))
    ).rowcount
    return {k: int(v or 0) for k, v in counts.items()}


def run(db: Session) -> dict[str, Any]:
    """Apply retention periods to finished examinations."""
    now = utcnow()
    default_submission_days, default_incident_days = institution.retention_days(db)
    report: dict[str, Any] = {
        "examinations": [],
        "defaults": {"submission_retention_days": default_submission_days, "incident_retention_days": default_incident_days},
    }
    exams = db.scalars(select(Examination).where(Examination.status.in_(_FINISHED))).all()
    for exam in exams:
        ended = as_utc(exam.actual_end_at) or as_utc(exam.updated_at)
        if ended is None:
            continue
        policy = exam.policy
        # The examination's own value, else the institution's setting, else the server default.
        incident_days = (policy.incident_retention_days if policy else None) or default_incident_days
        submission_days = (policy.submission_retention_days if policy else None) or default_submission_days
        entry: dict[str, Any] = {"exam_id": str(exam.id)}
        if now > ended + timedelta(days=incident_days):
            removed = purge_incident_data(db, exam.id)
            if any(removed.values()):
                entry["incident_data"] = removed
        if now > ended + timedelta(days=submission_days):
            removed = purge_submission_data(db, exam.id)
            if any(removed.values()):
                entry["submission_data"] = removed
        if len(entry) > 1:
            report["examinations"].append(entry)
            db.add(
                AuditLog(
                    actor_roles="system",
                    action="retention.purge",
                    object_type="examination",
                    object_id=str(exam.id),
                    exam_id=exam.id,
                    details=entry,
                )
            )
    return report
