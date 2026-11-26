"""Security events, incidents and enforcement.

Events are facts with a confidence. Incidents group the events of one category
for one session so reviewers see "paste blocked, 7 times" rather than seven
rows. Enforcement is decided by :func:`app.services.policy.decide` and applied
through the state machine; nothing here determines misconduct.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.util import iso, utcnow
from app.enums import (
    ActorType,
    Confidence,
    EnforcementAction,
    EventCategory,
    IncidentStatus,
    ReviewDecision,
    SessionState,
    Severity,
    SubmissionType,
)
from app.models import (
    Examination,
    ExaminationCandidate,
    ExaminationSession,
    IncidentReview,
    SecurityEvent,
    SecurityIncident,
)
from app.services import policy as policy_service
from app.services import state_machine, submissions
from app.services.realtime import hub, monitor_topic, session_topic

_SEVERITY_ORDER = [Severity.INFORMATIONAL, Severity.LOW, Severity.MEDIUM, Severity.HIGH]
_CONFIDENCE_ORDER = [Confidence.LOW, Confidence.MEDIUM, Confidence.HIGH, Confidence.CONFIRMED]
_OPEN_STATUSES = (IncidentStatus.OPEN.value, IncidentStatus.UNDER_REVIEW.value, IncidentStatus.ESCALATED.value)
_ENFORCEABLE_STATES = {SessionState.EXAM_ACTIVE, SessionState.TEMPORARILY_DISCONNECTED}

WARNING_TEXT: dict[str, str] = {
    EventCategory.EXAM_FOCUS_LOST: "The examination window lost focus. Stay in the examination window.",
    EventCategory.APPLICATION_SWITCH_CONFIRMED: "Switching to another application is not permitted during this examination.",
    EventCategory.EXTERNAL_PASTE_BLOCKED: "Pasting from outside the examination is not permitted. The paste was blocked.",
    EventCategory.REMOTE_ACCESS_INDICATOR: "A remote-access application appears to be active. Close it.",
    EventCategory.VIRTUALIZATION_INDICATOR: "The examination appears to be running inside a virtual machine.",
    EventCategory.PROHIBITED_APPLICATION_INDICATOR: "A prohibited application appears to be running. Close it.",
    EventCategory.DISPLAY_CONFIGURATION_CHANGED: "An additional display was detected. Disconnect it.",
    EventCategory.SCREEN_LOCKED: "The screen was locked during the examination.",
    EventCategory.SYSTEM_SLEEP: "The computer went to sleep during the examination.",
}


def _max(order: list[Any], a: str, b: str) -> str:
    return max((a, b), key=lambda v: order.index(type(order[0])(v)))


def serialize_event(event: SecurityEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "session_id": str(event.session_id),
        "incident_id": str(event.incident_id) if event.incident_id else None,
        "category": event.category,
        "origin": event.origin,
        "occurred_at": iso(event.occurred_at),
        "received_at": iso(event.received_at),
        "platform": event.platform,
        "detection_source": event.detection_source,
        "confidence": event.confidence,
        "severity": event.severity,
        "capability_status": event.capability_status,
        "policy_action": event.policy_action,
        "enforcement_action": event.enforcement_action,
        "question_id": str(event.question_id) if event.question_id else None,
        "details": event.details,
    }


def serialize_incident(incident: SecurityIncident, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    data = {
        "id": str(incident.id),
        "exam_id": str(incident.exam_id),
        "session_id": str(incident.session_id),
        "user_id": str(incident.user_id),
        "category": incident.category,
        "severity": incident.severity,
        "confidence": incident.confidence,
        "status": incident.status,
        "enforcement_action": incident.enforcement_action,
        "event_count": incident.event_count,
        "summary": incident.summary,
        "opened_at": iso(incident.opened_at),
        "updated_at": iso(incident.updated_at),
        "closed_at": iso(incident.closed_at),
    }
    if extra:
        data.update(extra)
    return data


def _opens_incident(category: EventCategory, severity: Severity, applied: EnforcementAction) -> bool:
    if applied not in (EnforcementAction.NONE, EnforcementAction.MONITOR_ONLY):
        return True
    if category in (EventCategory.EXAM_FOCUS_RESTORED, EventCategory.SYSTEM_RESUME, EventCategory.NETWORK_RESTORED):
        return False
    return _SEVERITY_ORDER.index(severity) >= _SEVERITY_ORDER.index(Severity.MEDIUM)


def _attach_incident(
    db: Session,
    session: ExaminationSession,
    category: EventCategory,
    severity: Severity,
    confidence: Confidence,
    applied: EnforcementAction,
    summary: str,
    now: datetime,
) -> SecurityIncident:
    incident = db.scalar(
        select(SecurityIncident).where(
            SecurityIncident.session_id == session.id,
            SecurityIncident.category == category.value,
            SecurityIncident.status.in_(_OPEN_STATUSES),
        )
    )
    if incident is None:
        incident = SecurityIncident(
            exam_id=session.exam_id,
            session_id=session.id,
            user_id=session.user_id,
            category=category.value,
            severity=severity.value,
            confidence=confidence.value,
            enforcement_action=applied.value,
            event_count=0,
            summary=summary,
            opened_at=now,
        )
        db.add(incident)
        db.flush()
        session.open_incident_count += 1
    incident.event_count += 1
    incident.severity = _max(_SEVERITY_ORDER, incident.severity, severity.value)
    incident.confidence = _max(_CONFIDENCE_ORDER, incident.confidence, confidence.value)
    order = list(EnforcementAction)
    if order.index(applied) > order.index(EnforcementAction(incident.enforcement_action)):
        incident.enforcement_action = applied.value
    incident.summary = summary or incident.summary
    incident.updated_at = now
    return incident


def record_event(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    category: EventCategory,
    confidence: Confidence,
    detection_source: str,
    details: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
    client_event_id: str | None = None,
    origin: str = "SERVER",
    capability_status: str | None = None,
    question_id: uuid.UUID | None = None,
    enforce: bool = True,
) -> dict[str, Any]:
    """Record one event and apply the resulting policy action.

    The caller holds the session row lock when ``enforce`` may change state,
    and commits. Returns a description of what happened for the client.
    """
    now = utcnow()
    if client_event_id:
        existing = db.scalar(
            select(SecurityEvent).where(
                SecurityEvent.session_id == session.id,
                SecurityEvent.client_event_id == client_event_id,
            )
        )
        if existing is not None:
            return {
                "event_id": str(existing.id),
                "duplicate": True,
                "action": existing.enforcement_action,
                "state": session.state,
                "message": "",
                # The client matches answers to what it sent by category.
                "category": existing.category,
            }

    severity = policy_service.DEFAULT_SEVERITY.get(category, Severity.LOW)
    exam_policy = exam.policy
    state = SessionState(session.state)
    note = ""
    if enforce and exam_policy is not None and state in _ENFORCEABLE_STATES:
        prior = int((session.warn_counts or {}).get(category.value, 0))
        decision = policy_service.decide(
            exam_policy.enforcement or {}, category, confidence, prior, exam_policy.warn_limit
        )
        policy_action, applied, note = decision.policy_action, decision.applied_action, decision.note
    else:
        configured = (exam_policy.enforcement or {}).get(category.value) if exam_policy else None
        policy_action = EnforcementAction(configured) if configured else EnforcementAction.NONE
        applied = EnforcementAction.NONE
        if enforce and state not in _ENFORCEABLE_STATES:
            note = f"not enforced: session is {state.value}"

    summary = _summary(category, details or {})
    incident = None
    if _opens_incident(category, severity, applied):
        incident = _attach_incident(db, session, category, severity, confidence, applied, summary, now)

    payload = dict(details or {})
    if note:
        payload["decision_note"] = note
    event = SecurityEvent(
        exam_id=exam.id,
        user_id=session.user_id,
        session_id=session.id,
        incident_id=incident.id if incident else None,
        client_event_id=client_event_id,
        category=category.value,
        origin=origin,
        occurred_at=occurred_at or now,
        received_at=now,
        platform=session.platform,
        detection_source=detection_source[:80],
        confidence=confidence.value,
        severity=severity.value,
        capability_status=capability_status,
        policy_action=policy_action.value,
        enforcement_action=applied.value,
        question_id=question_id,
        details=payload,
    )
    db.add(event)

    if category == EventCategory.EXTERNAL_PASTE_BLOCKED:
        session.paste_block_count += 1
    elif category in (EventCategory.EXAM_FOCUS_LOST, EventCategory.APPLICATION_SWITCH_CONFIRMED):
        session.focus_loss_count += 1
    if _SEVERITY_ORDER.index(severity) >= _SEVERITY_ORDER.index(Severity.MEDIUM):
        session.alert_count += 1

    message = ""
    if applied in (EnforcementAction.WARN_CONTINUE, EnforcementAction.WARN_SUSPEND):
        counts = dict(session.warn_counts or {})
        counts[category.value] = int(counts.get(category.value, 0)) + 1
        session.warn_counts = counts
        message = WARNING_TEXT.get(category, "This activity is not permitted during the examination.")
    elif applied == EnforcementAction.SUSPEND_PENDING_REVIEW:
        reason = f"Suspended for review: {summary}"
        state_machine.transition(
            db, session, SessionState.EXAM_SUSPENDED, ActorType.SYSTEM, None, reason,
            {"incident_id": str(incident.id) if incident else None, "category": category.value},
        )
        _system_event(db, exam, session, EventCategory.SESSION_SUSPENDED, incident, reason, now)
        message = "Your session has been suspended and an invigilator has been notified."
    elif applied == EnforcementAction.AUTO_FINALIZE:
        reason = f"Finalised by examination policy: {summary}"
        submissions.finalize_locked(
            db, exam, session, SubmissionType.POLICY_FINALIZED, SessionState.AUTO_FINALIZED,
            ActorType.SYSTEM, reason=reason, incident_id=incident.id if incident else None, now=now,
        )
        _system_event(db, exam, session, EventCategory.EXAM_AUTO_FINALIZED, incident, reason, now)
        message = (
            "Your examination has been finalised under the examination policy. Your latest saved "
            "work was submitted. An invigilator will review this decision."
        )

    db.flush()
    return {
        "event_id": str(event.id),
        "duplicate": False,
        "action": applied.value,
        "policy_action": policy_action.value,
        "state": session.state,
        "message": message,
        "incident_id": str(incident.id) if incident else None,
        "category": category.value,
        "severity": severity.value,
        "confidence": confidence.value,
    }


def _system_event(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    category: EventCategory,
    incident: SecurityIncident | None,
    reason: str,
    now: datetime,
) -> None:
    db.add(
        SecurityEvent(
            exam_id=exam.id,
            user_id=session.user_id,
            session_id=session.id,
            incident_id=incident.id if incident else None,
            category=category.value,
            origin="SERVER",
            occurred_at=now,
            received_at=now,
            platform=session.platform,
            detection_source="policy-engine",
            confidence=Confidence.CONFIRMED.value,
            severity=policy_service.DEFAULT_SEVERITY[category].value,
            details={"reason": reason},
        )
    )


def _summary(category: EventCategory, details: dict[str, Any]) -> str:
    label = category.value.replace("_", " ").capitalize()
    hint = details.get("classification") or details.get("reason") or details.get("matched") or ""
    if isinstance(hint, list):
        hint = ", ".join(str(h) for h in hint[:5])
    return f"{label}: {hint}"[:300] if hint else label


def publish_outcome(session: ExaminationSession, outcome: dict[str, Any]) -> None:
    """Notify the student and the dashboard. Call after commit."""
    if outcome.get("duplicate"):
        return
    hub.mark_dirty(session.exam_id, session.id)
    if outcome.get("message"):
        hub.publish(
            session_topic(session.id),
            {"type": "enforcement", "action": outcome["action"], "message": outcome["message"],
             "category": outcome.get("category"), "state": outcome["state"]},
        )
    if outcome.get("incident_id") or outcome.get("action") not in ("NONE", "MONITOR_ONLY"):
        hub.publish(
            monitor_topic(session.exam_id),
            {
                "type": "alert",
                "session_id": str(session.id),
                "group_id": str(session.group_id) if session.group_id else None,
                "incident_id": outcome.get("incident_id"),
                "category": outcome.get("category"),
                "severity": outcome.get("severity"),
                "confidence": outcome.get("confidence"),
                "action": outcome.get("action"),
            },
        )
    if outcome["state"] != SessionState.EXAM_ACTIVE.value:
        state_machine.notify(session)


def record_duplicate_attempt(
    db: Session, candidate: ExaminationCandidate, client_instance_id: str, reason: str
) -> None:
    """Server-observed attempt to open the examination from a second instance."""
    session = db.scalar(
        select(ExaminationSession).where(
            ExaminationSession.exam_id == candidate.exam_id,
            ExaminationSession.user_id == candidate.user_id,
        )
    )
    if session is None:
        return
    exam = db.get(Examination, candidate.exam_id)
    assert exam is not None
    outcome = record_event(
        db, exam, session, EventCategory.DUPLICATE_SESSION_ATTEMPT, Confidence.HIGH,
        "server:session-binding",
        {"reason": reason, "attempting_instance": client_instance_id[:12]},
        enforce=False,
    )
    hub.mark_dirty(session.exam_id, session.id)
    hub.publish(
        monitor_topic(session.exam_id),
        {"type": "alert", "session_id": str(session.id), "category": outcome["category"],
         "group_id": str(session.group_id) if session.group_id else None,
         "severity": outcome["severity"], "confidence": outcome["confidence"],
         "incident_id": outcome["incident_id"], "action": "NONE"},
    )


def add_review(
    db: Session,
    incident: SecurityIncident,
    reviewer_id: uuid.UUID,
    decision: ReviewDecision,
    notes: str,
) -> IncidentReview:
    """Append a review and move the incident's status accordingly."""
    now = utcnow()
    review = IncidentReview(
        incident_id=incident.id, reviewer_id=reviewer_id, decision=decision.value, notes=notes, created_at=now
    )
    db.add(review)
    was_open = incident.status in _OPEN_STATUSES
    new_status = {
        ReviewDecision.NOTE: IncidentStatus.UNDER_REVIEW if incident.status == IncidentStatus.OPEN.value else None,
        ReviewDecision.FALSE_POSITIVE: IncidentStatus.DISMISSED,
        ReviewDecision.NO_ACTION: IncidentStatus.RESOLVED,
        ReviewDecision.WARNING_ISSUED: IncidentStatus.RESOLVED,
        ReviewDecision.CONFIRMED_VIOLATION: IncidentStatus.CONFIRMED,
        ReviewDecision.ESCALATED: IncidentStatus.ESCALATED,
        ReviewDecision.CONTESTED_BY_STUDENT: IncidentStatus.UNDER_REVIEW,
    }[decision]
    if new_status is not None:
        incident.status = new_status.value
    if decision == ReviewDecision.ESCALATED:
        incident.escalated_at = now
    incident.updated_at = now
    is_open = incident.status in _OPEN_STATUSES
    if was_open != is_open:
        session = db.get(ExaminationSession, incident.session_id)
        if session is not None:
            session.open_incident_count = max(0, session.open_incident_count + (1 if is_open else -1))
        incident.closed_at = None if is_open else now
    return review
