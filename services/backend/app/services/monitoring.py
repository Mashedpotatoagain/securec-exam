"""Dashboard data and the periodic sweepers that keep sessions honest.

Each sweeper selects candidates without locking, then handles every candidate
in its own short transaction that re-checks the condition under the row lock.
Running a sweeper twice, or in two processes, is therefore harmless.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.util import as_utc, iso, utcnow
from app.db import session_factory
from app.enums import (
    STARTED_STATES,
    ActorType,
    Confidence,
    ConnectionStatus,
    EventCategory,
    ExamStatus,
    SessionState,
    SubmissionType,
)
from app.models import (
    Examination,
    ExaminationCandidate,
    ExaminationGroup,
    ExaminationPolicy,
    ExaminationSession,
    SessionHeartbeat,
    StudentProfile,
    User,
)
from app.services import incidents, sessions, state_machine, submissions
from app.services.realtime import hub, monitor_topic

log = logging.getLogger("securec.monitoring")
S = SessionState
INACTIVE_AFTER_SECONDS = 300

_SUBMISSION_LABEL = {
    S.SUBMITTED.value: "SUBMITTED",
    S.AUTO_SUBMITTED.value: "AUTO_SUBMITTED",
    S.AUTO_FINALIZED.value: "AUTO_FINALIZED",
    S.SUBMISSION_PENDING.value: "PENDING",
}


def _row(session: ExaminationSession, user: User, roll: str | None, group: str | None) -> dict[str, Any]:
    return {
        "id": str(session.id),
        "session_code": session.public_code,
        "user_id": str(session.user_id),
        "name": user.full_name,
        "roll_number": roll or "",
        "group": group or "",
        "group_id": str(session.group_id) if session.group_id else None,
        "platform": session.platform,
        "os_version": session.os_version,
        "app_version": session.app_version,
        "state": session.state,
        "connection_status": session.connection_status,
        "last_heartbeat_at": iso(session.last_heartbeat_at),
        "last_interaction_at": iso(session.last_interaction_at),
        "last_code_change_at": iso(session.last_code_change_at),
        "last_autosave_at": iso(session.last_autosave_at),
        "unsynced_revisions": session.unsynced_revisions,
        "current_question_id": str(session.current_question_id) if session.current_question_id else None,
        "started_at": iso(session.started_at),
        "deadline_at": iso(session.deadline_at),
        "ended_at": iso(session.ended_at),
        "active_edit_seconds": session.active_edit_seconds,
        "compile_count": session.compile_count,
        "compile_error_count": session.compile_error_count,
        "run_success_count": session.run_success_count,
        "paste_block_count": session.paste_block_count,
        "focus_loss_count": session.focus_loss_count,
        "alert_count": session.alert_count,
        "open_incident_count": session.open_incident_count,
        "submission_status": _SUBMISSION_LABEL.get(session.state, "NONE"),
        "reason": session.termination_reason or session.suspended_reason or session.recovery_reason or "",
    }


def _rows_query(exam_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        select(ExaminationSession, User, StudentProfile.roll_number, ExaminationGroup.name)
        .join(User, User.id == ExaminationSession.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .outerjoin(ExaminationGroup, ExaminationGroup.id == ExaminationSession.group_id)
        .where(ExaminationSession.exam_id == exam_id)
    )


def session_rows(
    db: Session,
    exam_id: uuid.UUID,
    session_ids: list[uuid.UUID] | None = None,
    group_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    stmt = _rows_query(exam_id)
    if session_ids is not None:
        stmt = stmt.where(ExaminationSession.id.in_(session_ids))
    if group_id is not None:
        stmt = stmt.where(ExaminationSession.group_id == group_id)
    return [_row(*row) for row in db.execute(stmt).all()]


_COUNTERS = (
    "registered", "joined", "in_preflight", "waiting_room", "writing", "inactive", "disconnected", "suspended",
    "recovery_pending", "pending_incidents", "submitted", "auto_submitted", "auto_finalized", "expired",
)
_SESSION_FIELDS = (
    ExaminationSession.state,
    ExaminationSession.connection_status,
    ExaminationSession.last_interaction_at,
    ExaminationSession.last_heartbeat_at,
    ExaminationSession.started_at,
    ExaminationSession.open_incident_count,
)


def _tally(counts: dict[str, int], now: datetime, state, connection, interaction, heartbeat, started, open_incidents) -> None:  # type: ignore[no-untyped-def]
    """Add one session to a set of counters."""
    counts["joined"] += 1
    if open_incidents:
        counts["pending_incidents"] += 1
    if state in (S.AUTHENTICATED.value, S.PREFLIGHT_PENDING.value, S.PREFLIGHT_FAILED.value, S.REGISTERED.value):
        counts["in_preflight"] += 1
    elif state == S.WAITING_ROOM.value:
        counts["waiting_room"] += 1
    elif state == S.EXAM_ACTIVE.value:
        if connection == ConnectionStatus.DISCONNECTED.value:
            counts["disconnected"] += 1
        else:
            reference = as_utc(interaction) or as_utc(started) or as_utc(heartbeat)
            idle = (now - reference).total_seconds() if reference else 0
            counts["inactive" if idle > INACTIVE_AFTER_SECONDS else "writing"] += 1
    elif state == S.TEMPORARILY_DISCONNECTED.value:
        counts["disconnected"] += 1
    elif state == S.EXAM_SUSPENDED.value:
        counts["suspended"] += 1
    elif state == S.RECOVERY_PENDING.value:
        counts["recovery_pending"] += 1
    elif state in (S.SUBMITTED.value, S.SUBMISSION_PENDING.value):
        counts["submitted"] += 1
    elif state == S.AUTO_SUBMITTED.value:
        counts["auto_submitted"] += 1
    elif state == S.AUTO_FINALIZED.value:
        counts["auto_finalized"] += 1
    elif state in (S.EXAM_EXPIRED.value, S.EXAM_CANCELLED.value):
        counts["expired"] += 1


def _finish(counts: dict[str, int], now: datetime) -> dict[str, Any]:
    counts["not_joined"] = max(0, counts["registered"] - counts["joined"])
    return {"counts": counts, "server_time": iso(now)}


def overview(db: Session, exam_id: uuid.UUID, group_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Counters for the whole examination, or for one group of it."""
    now = utcnow()
    candidates = select(func.count()).select_from(ExaminationCandidate).where(ExaminationCandidate.exam_id == exam_id)
    stmt = select(*_SESSION_FIELDS).where(ExaminationSession.exam_id == exam_id)
    if group_id is not None:
        candidates = candidates.where(ExaminationCandidate.group_id == group_id)
        stmt = stmt.where(ExaminationSession.group_id == group_id)
    counts = dict.fromkeys(_COUNTERS, 0)
    counts["registered"] = int(db.scalar(candidates) or 0)
    for fields in db.execute(stmt).all():
        _tally(counts, now, *fields)
    return _finish(counts, now)


def overviews_by_group(db: Session, exam_id: uuid.UUID) -> dict[uuid.UUID | None, dict[str, Any]]:
    """Counters for the whole examination (key ``None``) and for every group, in one pass.

    Equivalent to calling :func:`overview` once per group, without reading the
    sessions once per group. Used by the once-a-second monitoring update.
    """
    now = utcnow()
    group_ids = db.scalars(select(ExaminationGroup.id).where(ExaminationGroup.exam_id == exam_id)).all()
    result: dict[uuid.UUID | None, dict[str, int]] = {None: dict.fromkeys(_COUNTERS, 0)}
    for group_id in group_ids:
        result[group_id] = dict.fromkeys(_COUNTERS, 0)
    registered = db.execute(
        select(ExaminationCandidate.group_id, func.count())
        .where(ExaminationCandidate.exam_id == exam_id)
        .group_by(ExaminationCandidate.group_id)
    ).all()
    for group_id, count in registered:
        result[None]["registered"] += int(count)
        if group_id in result and group_id is not None:
            result[group_id]["registered"] = int(count)
    stmt = select(ExaminationSession.group_id, *_SESSION_FIELDS).where(ExaminationSession.exam_id == exam_id)
    for group_id, *fields in db.execute(stmt).all():
        _tally(result[None], now, *fields)
        if group_id is not None and group_id in result:
            _tally(result[group_id], now, *fields)
    return {key: _finish(counts, now) for key, counts in result.items()}


def flush_dirty() -> int:
    """Send one coalesced update per examination for all changed sessions."""
    dirty = hub.take_dirty()
    if not dirty:
        return 0
    sent = 0
    with session_factory()() as db:
        for exam_id, session_ids in dirty.items():
            topic = monitor_topic(exam_id)
            if hub.subscriber_count(topic) == 0 and hub._redis_sync is None:
                continue
            try:
                exam_uuid = uuid.UUID(exam_id)
                rows = session_rows(db, exam_uuid, [uuid.UUID(s) for s in session_ids])
                # Whole-examination counters for unrestricted staff (group_id None), and one
                # set per group for staff limited to that group. The hub delivers each to
                # its audience.
                counters = overviews_by_group(db, exam_uuid)
                db.rollback()  # reading is finished; do not hold the transaction while publishing
                hub.publish(topic, {"type": "sessions", "items": rows})
                for group_id, payload in counters.items():
                    hub.publish(topic, {"type": "overview", "group_id": str(group_id) if group_id else None, **payload})
                sent += len(rows)
            except Exception:
                log.exception("failed to flush monitoring delta for %s", exam_id)
    return sent


# ----- sweepers ------------------------------------------------------------


def sweep_deadlines(now: datetime | None = None) -> int:
    """Auto-submit every started session whose deadline (plus grace) has passed."""
    now = now or utcnow()
    grace = timedelta(seconds=get_settings().submission_grace_seconds)
    factory = session_factory()
    with factory() as db:
        due = db.scalars(
            select(ExaminationSession.id)
            .join(Examination, Examination.id == ExaminationSession.exam_id)
            .where(
                ExaminationSession.state.in_(
                    [s.value for s in STARTED_STATES if s != S.SUBMISSION_PENDING]
                ),
                ExaminationSession.deadline_at.is_not(None),
                ExaminationSession.deadline_at <= now - grace,
                Examination.status == ExamStatus.ACTIVE.value,
            )
        ).all()
    done = 0
    for session_id in due:
        with factory() as db:
            try:
                session = state_machine.lock_session(db, session_id)
                if session is None or S(session.state) not in STARTED_STATES:
                    db.rollback()
                    continue
                deadline = as_utc(session.deadline_at)
                if deadline is None or deadline > now - grace:
                    db.rollback()
                    continue
                exam = db.get(Examination, session.exam_id)
                if exam is None or exam.status != ExamStatus.ACTIVE.value:
                    db.rollback()
                    continue
                submissions.finalize_locked(
                    db, exam, session, SubmissionType.AUTO_DEADLINE, S.AUTO_SUBMITTED,
                    ActorType.SYSTEM, reason="Examination time expired", now=now,
                )
                db.commit()
                state_machine.notify(session)
                done += 1
            except Exception:
                db.rollback()
                log.exception("deadline sweep failed for session %s", session_id)
    return done


def sweep_heartbeats(now: datetime | None = None) -> dict[str, int]:
    """Update connection status from heartbeat age.

    Missing heartbeats are an operational signal, not evidence of misconduct;
    the events recorded here are advisory.
    """
    now = now or utcnow()
    factory = session_factory()
    watched = [S.EXAM_ACTIVE.value, S.WAITING_ROOM.value, S.EXAM_SUSPENDED.value, S.RECOVERY_PENDING.value]
    with factory() as db:
        rows = db.execute(
            select(
                ExaminationSession.id,
                ExaminationSession.state,
                ExaminationSession.connection_status,
                ExaminationSession.last_heartbeat_at,
                ExaminationPolicy.heartbeat_warning_s,
                ExaminationPolicy.heartbeat_disconnect_s,
            )
            .join(Examination, Examination.id == ExaminationSession.exam_id)
            .outerjoin(ExaminationPolicy, ExaminationPolicy.exam_id == Examination.id)
            .where(
                ExaminationSession.state.in_(watched),
                ExaminationSession.last_heartbeat_at.is_not(None),
                ExaminationSession.connection_status != ConnectionStatus.DISCONNECTED.value,
                Examination.status.in_([ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value, ExamStatus.PUBLISHED.value]),
            )
        ).all()

    counts = {"warning": 0, "disconnected": 0}
    for session_id, _state, status, last, warn_s, disconnect_s in rows:
        age = (now - (as_utc(last) or now)).total_seconds()
        warn_s, disconnect_s = warn_s or 15, disconnect_s or 30
        if age >= disconnect_s:
            target = ConnectionStatus.DISCONNECTED
        elif age >= warn_s and status == ConnectionStatus.ONLINE.value:
            target = ConnectionStatus.WARNING
        else:
            continue
        with factory() as db:
            try:
                session = state_machine.lock_session(db, session_id)
                if session is None:
                    db.rollback()
                    continue
                current_age = (now - (as_utc(session.last_heartbeat_at) or now)).total_seconds()
                if current_age < (disconnect_s if target == ConnectionStatus.DISCONNECTED else warn_s):
                    db.rollback()
                    continue  # a heartbeat arrived in the meantime
                exam = db.get(Examination, session.exam_id)
                assert exam is not None
                session.connection_status = target.value
                db.add(SessionHeartbeat(session_id=session.id, received_at=now, connection_status=target.value, note="status-change"))
                if target == ConnectionStatus.WARNING:
                    if session.state == S.EXAM_ACTIVE.value:
                        incidents.record_event(
                            db, exam, session, EventCategory.HEARTBEAT_MISSING, Confidence.CONFIRMED,
                            "server:heartbeat-monitor", {"seconds_since_heartbeat": int(current_age)}, enforce=False,
                        )
                    counts["warning"] += 1
                else:
                    session.disconnected_since = as_utc(session.last_heartbeat_at)
                    if session.state == S.EXAM_ACTIVE.value:
                        incidents.record_event(
                            db, exam, session, EventCategory.NETWORK_DISCONNECTED, Confidence.CONFIRMED,
                            "server:heartbeat-monitor", {"seconds_since_heartbeat": int(current_age)}, enforce=False,
                        )
                        state_machine.transition(
                            db, session, S.TEMPORARILY_DISCONNECTED, ActorType.SYSTEM, None,
                            f"No heartbeat for {int(current_age)} s",
                        )
                    counts["disconnected"] += 1
                db.commit()
                hub.mark_dirty(session.exam_id, session.id)
            except Exception:
                db.rollback()
                log.exception("heartbeat sweep failed for session %s", session_id)
    return counts


def close_finished_exams(now: datetime | None = None) -> int:
    """End running examinations once their time is over and nobody is still writing."""
    now = now or utcnow()
    grace = timedelta(seconds=get_settings().submission_grace_seconds + 5)
    factory = session_factory()
    closed = 0
    with factory() as db:
        exam_ids = db.scalars(select(Examination.id).where(Examination.status == ExamStatus.ACTIVE.value)).all()
    for exam_id in exam_ids:
        with factory() as db:
            try:
                exam = db.scalar(select(Examination).where(Examination.id == exam_id).with_for_update())
                if exam is None or exam.status != ExamStatus.ACTIVE.value:
                    db.rollback()
                    continue
                base_end = sessions.exam_base_end(exam)
                if base_end is None or now < base_end + grace:
                    db.rollback()
                    continue
                still_writing = db.scalar(
                    select(func.count())
                    .select_from(ExaminationSession)
                    .where(
                        ExaminationSession.exam_id == exam.id,
                        ExaminationSession.state.in_([s.value for s in STARTED_STATES]),
                    )
                )
                if still_writing:
                    db.rollback()
                    continue  # students with extensions are still working
                sessions.end_exam(db, exam, "Examination time is over")
                db.commit()
                sessions.broadcast_exam_change(db, exam)
                closed += 1
            except Exception:
                db.rollback()
                log.exception("failed to close examination %s", exam_id)
    return closed
