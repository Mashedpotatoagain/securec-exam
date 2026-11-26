"""The examination session state machine.

``TRANSITIONS`` is the single source of truth. Every state change in the
system goes through :func:`transition`, which validates the move for the acting
party, updates the row, and writes a history record in the same transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import conflict
from app.core.util import utcnow
from app.enums import TERMINAL_STATES, ActorType, SessionState
from app.models import ExaminationSession, SessionStateTransition
from app.services.realtime import hub, session_topic

S = SessionState
STUDENT, STAFF, SYSTEM = ActorType.STUDENT, ActorType.STAFF, ActorType.SYSTEM

_STARTED = (S.EXAM_ACTIVE, S.TEMPORARILY_DISCONNECTED, S.EXAM_SUSPENDED, S.RECOVERY_PENDING)
_PRE_EXAM = (S.AUTHENTICATED, S.PREFLIGHT_PENDING, S.PREFLIGHT_FAILED, S.WAITING_ROOM)
_NON_TERMINAL = tuple(s for s in S if s not in TERMINAL_STATES)

TRANSITIONS: dict[tuple[SessionState, SessionState], frozenset[ActorType]] = {
    (S.REGISTERED, S.AUTHENTICATED): frozenset({STUDENT}),
    (S.AUTHENTICATED, S.PREFLIGHT_PENDING): frozenset({STUDENT}),
    (S.PREFLIGHT_PENDING, S.PREFLIGHT_FAILED): frozenset({SYSTEM}),
    (S.PREFLIGHT_FAILED, S.PREFLIGHT_PENDING): frozenset({STUDENT, STAFF}),
    (S.PREFLIGHT_PENDING, S.WAITING_ROOM): frozenset({STUDENT}),
    # Restarting the application before the start means checking again.
    (S.WAITING_ROOM, S.PREFLIGHT_PENDING): frozenset({STUDENT}),
    (S.WAITING_ROOM, S.EXAM_ACTIVE): frozenset({SYSTEM}),
    (S.EXAM_ACTIVE, S.TEMPORARILY_DISCONNECTED): frozenset({SYSTEM}),
    (S.TEMPORARILY_DISCONNECTED, S.EXAM_ACTIVE): frozenset({SYSTEM}),
    (S.TEMPORARILY_DISCONNECTED, S.RECOVERY_PENDING): frozenset({SYSTEM, STUDENT}),
    (S.EXAM_ACTIVE, S.EXAM_SUSPENDED): frozenset({SYSTEM, STAFF}),
    (S.TEMPORARILY_DISCONNECTED, S.EXAM_SUSPENDED): frozenset({SYSTEM, STAFF}),
    (S.EXAM_SUSPENDED, S.EXAM_ACTIVE): frozenset({STAFF}),
    (S.EXAM_ACTIVE, S.RECOVERY_PENDING): frozenset({STUDENT, SYSTEM}),
    (S.EXAM_SUSPENDED, S.RECOVERY_PENDING): frozenset({STUDENT}),
    (S.RECOVERY_PENDING, S.EXAM_ACTIVE): frozenset({STAFF, SYSTEM}),
    (S.RECOVERY_PENDING, S.EXAM_SUSPENDED): frozenset({STAFF}),
    (S.EXAM_ACTIVE, S.SUBMISSION_PENDING): frozenset({STUDENT}),
    (S.SUBMISSION_PENDING, S.SUBMITTED): frozenset({SYSTEM}),
    # Reinstatement: instructors only, enforced by the caller's permission check.
    (S.SUBMITTED, S.EXAM_ACTIVE): frozenset({STAFF}),
    (S.AUTO_SUBMITTED, S.EXAM_ACTIVE): frozenset({STAFF}),
    (S.AUTO_FINALIZED, S.EXAM_ACTIVE): frozenset({STAFF}),
}
for _state in _STARTED:
    TRANSITIONS[(_state, S.AUTO_SUBMITTED)] = frozenset({SYSTEM})
    TRANSITIONS[(_state, S.AUTO_FINALIZED)] = frozenset({SYSTEM, STAFF})
for _state in (S.REGISTERED, *_PRE_EXAM):
    TRANSITIONS[(_state, S.EXAM_EXPIRED)] = frozenset({SYSTEM})
for _state in _NON_TERMINAL:
    TRANSITIONS[(_state, S.EXAM_CANCELLED)] = frozenset({STAFF, SYSTEM})


def can_transition(source: SessionState, target: SessionState, actor: ActorType) -> bool:
    return actor in TRANSITIONS.get((source, target), frozenset())


def lock_session(db: Session, session_id: uuid.UUID) -> ExaminationSession | None:
    """Load a session row under a write lock.

    On PostgreSQL this is ``SELECT ... FOR UPDATE``; competing transactions wait
    here, which is what makes submission and the deadline sweeper race-free.
    """
    return db.scalar(
        select(ExaminationSession)
        .where(ExaminationSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def transition(
    db: Session,
    session: ExaminationSession,
    target: SessionState,
    actor: ActorType,
    actor_id: uuid.UUID | None = None,
    reason: str = "",
    details: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> ExaminationSession:
    """Move ``session`` to ``target`` or raise ``INVALID_TRANSITION``.

    The caller must already hold the row lock (see :func:`lock_session`) when
    the move competes with others, and commits the transaction.
    """
    source = SessionState(session.state)
    if not can_transition(source, target, actor):
        raise conflict(
            "INVALID_TRANSITION",
            f"A session in state {source.value} cannot move to {target.value}",
            {"from": source.value, "to": target.value, "actor": actor.value},
        )
    now = now or utcnow()
    session.state = target.value

    if target == S.EXAM_ACTIVE:
        if session.started_at is None:
            session.started_at = now
        session.ended_at = None
        session.termination_reason = None
        session.suspended_reason = None
        session.recovery_reason = None
    elif target == S.EXAM_SUSPENDED:
        session.suspended_reason = reason or session.suspended_reason
    elif target == S.RECOVERY_PENDING:
        session.recovery_reason = reason or session.recovery_reason
    elif target in TERMINAL_STATES:
        session.ended_at = now
        session.termination_reason = reason or None

    db.add(
        SessionStateTransition(
            session_id=session.id,
            from_state=source.value,
            to_state=target.value,
            actor_type=actor.value,
            actor_id=actor_id,
            reason=reason,
            details=details or {},
            created_at=now,
        )
    )
    return session


def record_initial(db: Session, session: ExaminationSession) -> None:
    db.add(
        SessionStateTransition(
            session_id=session.id,
            from_state=None,
            to_state=session.state,
            actor_type=SYSTEM.value,
            reason="session created",
        )
    )


def notify(session: ExaminationSession, reason: str = "") -> None:
    """Push the new state to the student and mark the row for the dashboard.

    Call after commit so clients never see uncommitted state.
    """
    hub.publish(
        session_topic(session.id),
        {
            "type": "session_state",
            "state": session.state,
            "reason": reason
            or session.termination_reason
            or session.suspended_reason
            or session.recovery_reason
            or "",
        },
    )
    hub.mark_dirty(session.exam_id, session.id)
