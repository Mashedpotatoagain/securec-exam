"""Examination session controller: joining, entry, clock and lifecycle."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, conflict, forbidden, not_found
from app.core.util import as_utc, iso, normalise_code, random_code, utcnow, version_tuple
from app.db import locked
from app.enums import (
    PRE_EXAM_STATES,
    STARTED_STATES,
    TERMINAL_STATES,
    ActorType,
    Confidence,
    ConnectionStatus,
    EventCategory,
    ExamStatus,
    SessionState,
    SubmissionType,
    TestCaseKind,
)
from app.models import (
    Examination,
    ExaminationCandidate,
    ExaminationExtension,
    ExaminationGroup,
    ExaminationQuestion,
    ExaminationSession,
    SessionHeartbeat,
    User,
)
from app.services import assignment, incidents, preflight, state_machine, submissions
from app.services.policy import effective_limits
from app.services.realtime import hub, monitor_topic, session_topic

S = SessionState
OPEN_EXAM_STATUSES = (ExamStatus.PUBLISHED.value, ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value)


# ----- lookups -------------------------------------------------------------


def get_owned_session(db: Session, session_id: uuid.UUID, user_id: uuid.UUID) -> ExaminationSession:
    """A student's own session, or not-found. Never reveals other sessions."""
    session = db.get(ExaminationSession, session_id)
    if session is None or session.user_id != user_id:
        raise not_found("Session")
    return session


def lock_owned_session(db: Session, session_id: uuid.UUID, user_id: uuid.UUID) -> ExaminationSession:
    session = state_machine.lock_session(db, session_id)
    if session is None or session.user_id != user_id:
        raise not_found("Session")
    return session


def get_exam(db: Session, exam_id: uuid.UUID) -> Examination:
    exam = db.get(Examination, exam_id)
    if exam is None:
        raise not_found("Examination")
    return exam


# ----- clock ---------------------------------------------------------------


def exam_base_end(exam: Examination) -> datetime | None:
    start = as_utc(exam.actual_start_at)
    if start is None:
        return None
    return start + timedelta(minutes=exam.duration_minutes, seconds=exam.total_paused_seconds)


def compute_deadline(db: Session, exam: Examination, candidate: ExaminationCandidate) -> datetime | None:
    base = exam_base_end(exam)
    if base is None:
        return None
    extension = db.scalar(
        select(func.coalesce(func.sum(ExaminationExtension.minutes), 0)).where(
            ExaminationExtension.exam_id == exam.id,
            ExaminationExtension.user_id == candidate.user_id,
        )
    )
    accommodation = int((candidate.accommodations or {}).get("extra_time_minutes", 0) or 0)
    return base + timedelta(minutes=int(extension or 0) + accommodation)


def remaining_seconds(exam: Examination, session: ExaminationSession, now: datetime) -> int | None:
    deadline = as_utc(session.deadline_at)
    if deadline is None:
        return None
    reference = now
    if exam.status == ExamStatus.PAUSED.value and exam.paused_at is not None:
        # While paused the clock stands still at the moment of the pause.
        reference = as_utc(exam.paused_at) or now
    return max(0, int((deadline - reference).total_seconds()))


# ----- joining -------------------------------------------------------------


def find_candidacy(db: Session, user_id: uuid.UUID, access_code: str) -> tuple[Examination, ExaminationCandidate]:
    code = normalise_code(access_code)
    denied = forbidden(
        "ACCESS_CODE_INVALID",
        "That access code is not valid for any examination you are registered for.",
    )
    if not code:
        raise denied
    row = db.execute(
        select(Examination, ExaminationCandidate)
        .join(ExaminationCandidate, ExaminationCandidate.exam_id == Examination.id)
        .where(ExaminationCandidate.user_id == user_id, Examination.access_code == code)
    ).first()
    if row is None:
        raise denied
    exam, candidate = row[0], row[1]
    if exam.status not in OPEN_EXAM_STATUSES and exam.status != ExamStatus.ENDED.value:
        raise forbidden("EXAM_NOT_OPEN", "This examination is not open for entry.")
    expires = as_utc(exam.access_code_expires_at)
    if expires is not None and utcnow() > expires and exam.status in OPEN_EXAM_STATUSES:
        # An expired code still lets a student with an existing session return.
        existing = db.scalar(
            select(ExaminationSession.id).where(
                ExaminationSession.exam_id == exam.id, ExaminationSession.user_id == user_id
            )
        )
        if existing is None:
            raise forbidden("ACCESS_CODE_EXPIRED", "This access code has expired. Ask an invigilator.")
    return exam, candidate


def _new_public_code(db: Session) -> str:
    for _ in range(20):
        code = random_code(8)
        if not db.scalar(select(ExaminationSession.id).where(ExaminationSession.public_code == code)):
            return code
    return secrets.token_hex(6).upper()


def join(
    db: Session,
    user: User,
    access_code: str,
    client_instance_id: str,
    client_launch_id: str,
    platform: str,
    os_version: str,
    app_version: str,
) -> tuple[ExaminationSession, Examination]:
    """Create or re-enter the caller's session for an examination."""
    exam, candidate = find_candidacy(db, user.id, access_code)

    required = preflight.minimum_version(exam)
    if version_tuple(app_version) < version_tuple(required):
        raise ApiError(
            426,
            "CLIENT_VERSION_REJECTED",
            f"SecureC Exam {required} or later is required. You have {app_version}.",
            {"required": required, "current": app_version},
        )

    # Two joins from one student can arrive together (a double click, a retry,
    # two windows). The session row may not exist yet, and a row that does not
    # exist cannot be locked, so they queue on the student's registration row
    # instead; the second then finds the session the first created.
    db.scalar(locked(select(ExaminationCandidate.id).where(ExaminationCandidate.id == candidate.id)))
    session = db.scalar(
        locked(
            select(ExaminationSession).where(
                ExaminationSession.exam_id == exam.id, ExaminationSession.user_id == user.id
            )
        )
    )
    now = utcnow()
    outcome: dict[str, Any] | None = None

    if session is None:
        if exam.status not in OPEN_EXAM_STATUSES:
            raise forbidden("EXAM_NOT_OPEN", "This examination is not open for entry.")
        session = ExaminationSession(
            public_code=_new_public_code(db),
            exam_id=exam.id,
            user_id=user.id,
            candidate_id=candidate.id,
            group_id=candidate.group_id,
            state=S.REGISTERED.value,
            client_instance_id=client_instance_id,
            client_launch_id=client_launch_id,
            platform=platform,
            os_version=os_version,
            app_version=app_version,
            warn_counts={},
            question_status={},
        )
        db.add(session)
        db.flush()
        state_machine.record_initial(db, session)
        state_machine.transition(db, session, S.AUTHENTICATED, ActorType.STUDENT, user.id, "access code accepted")
        state_machine.transition(db, session, S.PREFLIGHT_PENDING, ActorType.STUDENT, user.id, "preflight started")
        db.commit()
        hub.mark_dirty(exam.id, session.id)
        return session, exam

    state = S(session.state)
    if state in TERMINAL_STATES:
        db.commit()
        return session, exam

    policy = exam.policy
    same_instance = session.client_instance_id == client_instance_id
    if not same_instance:
        threshold = policy.heartbeat_disconnect_s if policy else 30
        last = as_utc(session.last_heartbeat_at)
        other_alive = last is not None and (now - last).total_seconds() < threshold
        if other_alive:
            incidents.record_duplicate_attempt(db, candidate, client_instance_id, "session active on another instance")
            db.commit()
            raise conflict(
                "SESSION_ACTIVE_ELSEWHERE",
                "Your examination is open on another device or window. Close it there first, "
                "or ask an invigilator.",
            )
        session.client_instance_id = client_instance_id
        # A suspended session too: without this it moved to the other device silently, and an
        # invigilator who then resumed it would not have known the machine had changed.
        if state in (S.EXAM_ACTIVE, S.TEMPORARILY_DISCONNECTED, S.EXAM_SUSPENDED):
            state_machine.transition(
                db, session, S.RECOVERY_PENDING, ActorType.STUDENT, user.id,
                "Resumed on a different application instance",
            )
            outcome = incidents.record_event(
                db, exam, session, EventCategory.SESSION_RECOVERY_REQUESTED, Confidence.CONFIRMED,
                "server:session-binding", {"reason": "different application instance"}, enforce=False,
            )
    elif session.client_launch_id != client_launch_id and state in (S.EXAM_ACTIVE, S.TEMPORARILY_DISCONNECTED):
        # The same installation restarted during the examination.
        incidents.record_event(
            db, exam, session, EventCategory.APPLICATION_CRASHED, Confidence.MEDIUM,
            "server:launch-change", {"reason": "application restarted during the examination"}, enforce=False,
        )
        if policy is not None and policy.allow_self_resume_same_device:
            if state == S.TEMPORARILY_DISCONNECTED:
                state_machine.transition(db, session, S.EXAM_ACTIVE, ActorType.SYSTEM, None, "resumed after restart")
        else:
            state_machine.transition(
                db, session, S.RECOVERY_PENDING, ActorType.STUDENT, user.id,
                "Application restarted during the examination",
            )
            outcome = incidents.record_event(
                db, exam, session, EventCategory.SESSION_RECOVERY_REQUESTED, Confidence.CONFIRMED,
                "server:launch-change", {"reason": "application restarted"}, enforce=False,
            )

    elif session.client_launch_id != client_launch_id and state == S.EXAM_SUSPENDED:
        # Suspended already, so nothing changes for the student; the restart is still part of
        # the record an invigilator reads before resuming the session.
        incidents.record_event(
            db, exam, session, EventCategory.APPLICATION_CRASHED, Confidence.MEDIUM,
            "server:launch-change", {"reason": "application restarted while the session was suspended"}, enforce=False,
        )

    if S(session.state) in PRE_EXAM_STATES and session.state != S.PREFLIGHT_PENDING.value:
        # A new launch or device before the start repeats the checks.
        if session.state in (S.WAITING_ROOM.value, S.PREFLIGHT_FAILED.value):
            state_machine.transition(db, session, S.PREFLIGHT_PENDING, ActorType.STUDENT, user.id, "checks repeated")
            session.preflight_passed_at = None
        elif session.state == S.AUTHENTICATED.value:
            state_machine.transition(db, session, S.PREFLIGHT_PENDING, ActorType.STUDENT, user.id, "preflight started")

    relaunched = not same_instance or session.client_launch_id != client_launch_id
    if relaunched and S(session.state) in PRE_EXAM_STATES:
        # A pass belongs to the launch that produced it. Without this, a student who had
        # passed the checks but not yet entered the waiting room could join again from a
        # new launch, or from another installation, and enter on the earlier pass.
        session.preflight_passed_at = None

    session.client_launch_id = client_launch_id
    session.platform = platform
    session.os_version = os_version
    session.app_version = app_version
    db.commit()
    hub.mark_dirty(exam.id, session.id)
    if outcome is not None:
        state_machine.notify(session)
    return session, exam


# ----- entry ---------------------------------------------------------------


def submit_preflight(
    db: Session, session_id: uuid.UUID, user_id: uuid.UUID, reported: list[dict[str, Any]]
) -> dict[str, Any]:
    session = lock_owned_session(db, session_id, user_id)
    exam = get_exam(db, session.exam_id)
    state = S(session.state)
    if state == S.PREFLIGHT_FAILED:
        state_machine.transition(db, session, S.PREFLIGHT_PENDING, ActorType.STUDENT, user_id, "checks repeated")
    elif state != S.PREFLIGHT_PENDING:
        raise conflict("PREFLIGHT_NOT_EXPECTED", "Preflight checks are not expected in this state", {"state": state.value})

    result = preflight.evaluate(db, exam, session, reported)
    if result["passed"]:
        session.preflight_passed_at = result["evaluated_at"]
    else:
        session.preflight_passed_at = None
        failed = [c["key"] for c in result["checks"] if c["outcome"] == "FAIL"]
        state_machine.transition(
            db, session, S.PREFLIGHT_FAILED, ActorType.SYSTEM, None,
            "Mandatory checks failed: " + ", ".join(failed), {"failed": failed},
        )
    db.commit()
    hub.mark_dirty(exam.id, session.id)
    return {
        "passed": result["passed"],
        "state": session.state,
        "checks": result["checks"],
        "evaluated_at": iso(result["evaluated_at"]),
    }


def acknowledge_policy(db: Session, session_id: uuid.UUID, user_id: uuid.UUID) -> ExaminationSession:
    session = lock_owned_session(db, session_id, user_id)
    if S(session.state) not in PRE_EXAM_STATES:
        raise conflict("ACK_NOT_EXPECTED", "The policy has already been acknowledged for this session")
    session.policy_acknowledged_at = utcnow()
    db.commit()
    return session


def late_entry_closed(exam: Examination, now: datetime) -> bool:
    start = as_utc(exam.actual_start_at)
    if start is None or exam.late_entry_minutes is None:
        return False
    return now > start + timedelta(minutes=exam.late_entry_minutes)


def activate(db: Session, exam: Examination, session: ExaminationSession, now: datetime, reason: str) -> None:
    """WAITING_ROOM -> EXAM_ACTIVE. Fixes the question assignment and deadline."""
    candidate = db.get(ExaminationCandidate, session.candidate_id)
    assert candidate is not None
    assignment.ensure_assignment(db, exam, candidate)
    session.deadline_at = compute_deadline(db, exam, candidate)
    state_machine.transition(db, session, S.EXAM_ACTIVE, ActorType.SYSTEM, None, reason, now=now)
    session.connection_status = ConnectionStatus.ONLINE.value
    session.last_heartbeat_at = session.last_heartbeat_at or now


def enter_waiting_room(db: Session, session_id: uuid.UUID, user_id: uuid.UUID) -> tuple[ExaminationSession, Examination]:
    session = lock_owned_session(db, session_id, user_id)
    exam = get_exam(db, session.exam_id)
    state = S(session.state)
    if state == S.WAITING_ROOM:
        db.commit()
        return session, exam
    if state != S.PREFLIGHT_PENDING:
        raise conflict("ENTRY_NOT_ALLOWED", "You cannot enter the waiting room in this state", {"state": state.value})
    now = utcnow()
    passed = as_utc(session.preflight_passed_at)
    validity = get_settings().preflight_validity_seconds
    if passed is None or (now - passed).total_seconds() > validity:
        raise conflict("PREFLIGHT_REQUIRED", "Run the system checks before entering")
    if session.policy_acknowledged_at is None:
        raise conflict("POLICY_NOT_ACKNOWLEDGED", "Acknowledge the examination policy before entering")
    if exam.status not in OPEN_EXAM_STATUSES:
        raise forbidden("EXAM_NOT_OPEN", "This examination is not open for entry.")

    state_machine.transition(db, session, S.WAITING_ROOM, ActorType.STUDENT, user_id, "entered waiting room", now=now)
    if exam.status == ExamStatus.ACTIVE.value and not late_entry_closed(exam, now):
        activate(db, exam, session, now, "entered after the start")
    db.commit()
    state_machine.notify(session)
    return session, exam


# ----- examination lifecycle (staff) ---------------------------------------


def _broadcast_exam(db: Session, exam: Examination) -> None:
    session_ids = db.scalars(
        select(ExaminationSession.id).where(ExaminationSession.exam_id == exam.id)
    ).all()
    for session_id in session_ids:
        hub.publish(session_topic(session_id), {"type": "exam_state", "status": exam.status})
        hub.mark_dirty(exam.id, session_id)
    hub.publish(monitor_topic(exam.id), {"type": "exam", "status": exam.status})


def publish_exam(db: Session, exam: Examination) -> None:
    if exam.status != ExamStatus.DRAFT.value:
        raise conflict("INVALID_EXAM_STATE", "Only a draft examination can be published")
    questions = db.scalar(
        select(func.count()).select_from(ExaminationQuestion).where(ExaminationQuestion.exam_id == exam.id)
    )
    if not questions:
        raise conflict("NO_QUESTIONS", "Add at least one question before publishing")
    if not exam.access_code:
        exam.access_code = random_code(6)
    exam.status = ExamStatus.PUBLISHED.value


def start_exam(db: Session, exam: Examination) -> int:
    """Start the clock and admit everyone in the waiting room."""
    if exam.status != ExamStatus.PUBLISHED.value:
        raise conflict("INVALID_EXAM_STATE", "Only a published examination can be started")
    now = utcnow()
    exam.status = ExamStatus.ACTIVE.value
    exam.actual_start_at = now
    exam.total_paused_seconds = 0
    assignment.assign_sets(db, exam)
    db.flush()
    # Rows are always locked in the same order (by id), so two operations that
    # each lock many sessions cannot wait on each other in a circle.
    waiting = db.scalars(
        locked(
            select(ExaminationSession)
            .where(ExaminationSession.exam_id == exam.id, ExaminationSession.state == S.WAITING_ROOM.value)
            .order_by(ExaminationSession.id)
        )
    ).all()
    for session in waiting:
        activate(db, exam, session, now, "examination started")
    return len(waiting)


def pause_exam(db: Session, exam: Examination) -> None:
    if exam.status != ExamStatus.ACTIVE.value:
        raise conflict("INVALID_EXAM_STATE", "Only a running examination can be paused")
    exam.status = ExamStatus.PAUSED.value
    exam.paused_at = utcnow()


def resume_exam(db: Session, exam: Examination) -> None:
    if exam.status != ExamStatus.PAUSED.value or exam.paused_at is None:
        raise conflict("INVALID_EXAM_STATE", "Only a paused examination can be resumed")
    now = utcnow()
    paused = int((now - (as_utc(exam.paused_at) or now)).total_seconds())
    exam.total_paused_seconds += max(0, paused)
    exam.paused_at = None
    exam.status = ExamStatus.ACTIVE.value
    recompute_deadlines(db, exam)


def recompute_deadlines(db: Session, exam: Examination, user_id: uuid.UUID | None = None) -> int:
    """Recalculate stored deadlines after a pause or an extension."""
    stmt = select(ExaminationSession).where(
        ExaminationSession.exam_id == exam.id,
        ExaminationSession.state.in_([s.value for s in STARTED_STATES]),
    )
    if user_id is not None:
        stmt = stmt.where(ExaminationSession.user_id == user_id)
    changed = 0
    for session in db.scalars(locked(stmt.order_by(ExaminationSession.id))).all():
        candidate = db.get(ExaminationCandidate, session.candidate_id)
        if candidate is None:
            continue
        deadline = compute_deadline(db, exam, candidate)
        if deadline != as_utc(session.deadline_at):
            session.deadline_at = deadline
            changed += 1
            hub.publish(
                session_topic(session.id),
                {"type": "deadline", "deadline_at": iso(deadline), "server_time": iso(utcnow())},
            )
            hub.mark_dirty(exam.id, session.id)
    return changed


def end_exam(db: Session, exam: Examination, reason: str, cancelled: bool = False) -> dict[str, int]:
    """End or cancel an examination and settle every open session."""
    if exam.status in (ExamStatus.ENDED.value, ExamStatus.CANCELLED.value):
        raise conflict("INVALID_EXAM_STATE", "The examination has already ended")
    if not cancelled and exam.status not in (ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value):
        raise conflict("INVALID_EXAM_STATE", "Only a running examination can be ended. Cancel it instead.")
    now = utcnow()
    counts = {"auto_submitted": 0, "expired": 0, "cancelled": 0}
    sessions = db.scalars(
        locked(
            select(ExaminationSession)
            .where(ExaminationSession.exam_id == exam.id)
            .order_by(ExaminationSession.id)
        )
    ).all()
    for session in sessions:
        state = S(session.state)
        if state in TERMINAL_STATES:
            continue
        if cancelled:
            state_machine.transition(db, session, S.EXAM_CANCELLED, ActorType.STAFF, None, reason, now=now)
            counts["cancelled"] += 1
        elif state in STARTED_STATES:
            if state == S.SUBMISSION_PENDING:
                continue
            submissions.finalize_locked(
                db, exam, session, SubmissionType.AUTO_DEADLINE, S.AUTO_SUBMITTED,
                ActorType.SYSTEM, reason=reason, now=now,
            )
            counts["auto_submitted"] += 1
        else:
            state_machine.transition(db, session, S.EXAM_EXPIRED, ActorType.SYSTEM, None, reason, now=now)
            counts["expired"] += 1
    exam.status = ExamStatus.CANCELLED.value if cancelled else ExamStatus.ENDED.value
    exam.actual_end_at = now
    exam.paused_at = None
    return counts


def broadcast_exam_change(db: Session, exam: Examination) -> None:
    _broadcast_exam(db, exam)


# ----- heartbeat -----------------------------------------------------------


def restore_connection(db: Session, exam: Examination, session: ExaminationSession, now: datetime, source: str) -> bool:
    """Resume a session the server had marked as temporarily disconnected.

    A request from the session's own student is proof that the application is
    connected again. A network interruption is not misconduct: the session
    resumes, and the offline duration is recorded so staff can see it. The
    caller holds the session row lock. Returns whether anything changed.
    """
    if S(session.state) != S.TEMPORARILY_DISCONNECTED:
        return False
    offline_for = int((now - (as_utc(session.disconnected_since) or now)).total_seconds())
    incidents.record_event(
        db, exam, session, EventCategory.NETWORK_RESTORED, Confidence.CONFIRMED,
        source, {"offline_seconds": offline_for}, enforce=False,
    )
    state_machine.transition(
        db, session, S.EXAM_ACTIVE, ActorType.SYSTEM, None, f"connection restored after {offline_for} s",
    )
    session.connection_status = ConnectionStatus.ONLINE.value
    session.disconnected_since = None
    session.last_heartbeat_at = now
    return True


def heartbeat(db: Session, session_id: uuid.UUID, user_id: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
    """Record liveness and activity, and return the authoritative clock."""
    session = get_owned_session(db, session_id, user_id)
    if payload.get("client_instance_id") and payload["client_instance_id"] != session.client_instance_id:
        raise conflict("SESSION_ACTIVE_ELSEWHERE", "This session is bound to another application instance")
    exam = get_exam(db, session.exam_id)
    now = utcnow()
    previous = as_utc(session.last_heartbeat_at)
    previous_status = session.connection_status
    state = S(session.state)
    notify = False

    if state == S.TEMPORARILY_DISCONNECTED:
        session = lock_owned_session(db, session_id, user_id)
        notify = restore_connection(db, exam, session, now, "server:heartbeat")

    session.last_heartbeat_at = now
    session.connection_status = ConnectionStatus.ONLINE.value
    session.disconnected_since = None

    if S(session.state) in STARTED_STATES:
        elapsed_ms = int((now - previous).total_seconds() * 1000) if previous else 0
        active_ms = max(0, min(int(payload.get("active_edit_ms") or 0), elapsed_ms + 2000))
        session.active_edit_seconds += active_ms // 1000
        idle_ms = payload.get("idle_ms")
        if isinstance(idle_ms, int) and idle_ms >= 0:
            session.last_interaction_at = now - timedelta(milliseconds=min(idle_ms, 24 * 3600 * 1000))
        question = payload.get("current_question_id")
        if question:
            session.current_question_id = question
        unsynced = payload.get("unsynced_revisions")
        if isinstance(unsynced, int) and unsynced >= 0:
            session.unsynced_revisions = min(unsynced, 10_000)

    sample_every = get_settings().heartbeat_sample_seconds
    last_sample = as_utc(session.last_heartbeat_sample_at)
    status_changed = previous_status != ConnectionStatus.ONLINE.value
    if status_changed or last_sample is None or (now - last_sample).total_seconds() >= sample_every:
        db.add(
            SessionHeartbeat(
                session_id=session.id,
                received_at=now,
                client_time=as_utc(payload.get("client_time")),
                connection_status=ConnectionStatus.ONLINE.value,
                note="status-change" if status_changed else "",
            )
        )
        session.last_heartbeat_sample_at = now
        hub.mark_dirty(exam.id, session.id)
    db.commit()
    if notify:
        state_machine.notify(session)

    return clock_view(exam, session, now)


def clock_view(exam: Examination, session: ExaminationSession, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    return {
        "server_time": iso(now),
        "state": session.state,
        "exam_status": exam.status,
        "deadline_at": iso(session.deadline_at),
        "remaining_seconds": remaining_seconds(exam, session, now),
        "reason": session.termination_reason or session.suspended_reason or session.recovery_reason or "",
    }


# ----- views ---------------------------------------------------------------


def student_policy_view(exam: Examination) -> dict[str, Any]:
    """The part of the policy the client needs in order to behave correctly."""
    policy = exam.policy
    if policy is None:
        return {}
    return {
        "preset": policy.preset,
        "autosave_local_ms": policy.autosave_local_ms,
        "autosave_sync_ms": policy.autosave_sync_ms,
        "heartbeat_interval_s": policy.heartbeat_interval_s,
        "connectivity_mode": policy.connectivity_mode,
        "offline_grace_seconds": policy.offline_grace_seconds,
        "allow_internal_clipboard": policy.allow_internal_clipboard,
        "allow_code_completion": policy.allow_code_completion,
        "allow_question_submit": policy.allow_question_submit,
        "record_foreground_process": policy.record_foreground_process,
        "content_protection": policy.content_protection,
        "max_displays": policy.max_displays,
        "focus_confirm_ms": policy.focus_confirm_ms,
        "large_insert_threshold": policy.large_insert_threshold,
        "prohibited_categories": policy.prohibited_categories,
        "limits": effective_limits(policy),
        "accessibility": policy.accessibility or {},
    }


def session_view(db: Session, session: ExaminationSession, exam: Examination, user: User) -> dict[str, Any]:
    profile = user.profile
    group = db.get(ExaminationGroup, session.group_id) if session.group_id else None
    settings = get_settings()
    return {
        "session_id": str(session.id),
        "session_code": session.public_code,
        "institution": settings.institution_name,
        "examination": {
            "id": str(exam.id),
            "name": exam.name,
            "status": exam.status,
            "duration_minutes": exam.duration_minutes,
            "compiler_standard": exam.compiler_standard,
            "is_mock": exam.is_mock,
            "scheduled_start": iso(exam.scheduled_start),
        },
        "student": {
            "name": user.full_name,
            "email": user.email,
            "roll_number": profile.roll_number if profile else "",
            "group": group.name if group else "",
            "section": (profile.section or "") if profile else "",
            "department": (profile.department or "") if profile else "",
        },
        "policy": student_policy_view(exam),
        "policy_acknowledged": session.policy_acknowledged_at is not None,
        "preflight_passed": session.preflight_passed_at is not None,
        "question_status": session.question_status or {},
        **clock_view(exam, session),
    }


def paper(db: Session, session: ExaminationSession, exam: Examination) -> list[dict[str, Any]]:
    """The student's questions. Refused until the session has started.

    Hidden test cases are excluded here by construction: only SAMPLE rows are
    read into the response.
    """
    if S(session.state) not in STARTED_STATES:
        raise forbidden("PAPER_NOT_AVAILABLE", "Questions are available only while your examination is in progress.")
    limits = effective_limits(exam.policy)
    out = []
    for row, question in assignment.assigned_questions(db, exam.id, session.user_id):
        question_limits = effective_limits(exam.policy, question.limits)
        out.append(
            {
                "id": str(question.id),
                "label": f"Q{row.position}",
                "position": row.position,
                "title": question.title,
                "body": question.body,
                "input_format": question.input_format,
                "output_format": question.output_format,
                "constraints": question.constraints_text,
                "marks": question.marks,
                "starter_code": question.starter_code,
                "limits": {
                    "cpu_time_ms": question_limits["cpu_time_ms"],
                    "memory_kb": question_limits["memory_kb"],
                    "max_source_bytes": limits["max_source_bytes"],
                },
                "samples": [
                    {
                        "id": str(case.id),
                        "stdin": case.stdin_text,
                        "expected_stdout": case.expected_stdout,
                        "explanation": case.explanation,
                    }
                    for case in question.test_cases
                    if case.kind == TestCaseKind.SAMPLE.value
                ],
                "status": (session.question_status or {}).get(str(question.id), "NOT_STARTED"),
            }
        )
    return out
