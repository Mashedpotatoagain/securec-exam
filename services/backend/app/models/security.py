"""Security events, incidents, reviews and the audit log."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.util import utcnow
from app.enums import EnforcementAction, IncidentStatus
from app.models.base import Base, BigIntPK, JsonType, UTCDateTime, new_uuid


class SecurityEvent(Base):
    __tablename__ = "security_events"
    __table_args__ = (
        UniqueConstraint("session_id", "client_event_id"),
        Index("ix_security_events_exam_received", "exam_id", "received_at"),
        Index("ix_security_events_session", "session_id", "received_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("security_incidents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    client_event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str] = mapped_column(String(40))
    # "CLIENT" events are reported by an untrusted endpoint; "SERVER" events
    # are observed by the server itself.
    origin: Mapped[str] = mapped_column(String(10), default="CLIENT")
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    platform: Mapped[str] = mapped_column(String(20), default="")
    detection_source: Mapped[str] = mapped_column(String(80), default="")
    confidence: Mapped[str] = mapped_column(String(12))
    severity: Mapped[str] = mapped_column(String(15))
    capability_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # What the examination policy prescribes for this category...
    policy_action: Mapped[str] = mapped_column(String(30), default=EnforcementAction.NONE.value)
    # ...and what was actually applied after weighing the confidence.
    enforcement_action: Mapped[str] = mapped_column(String(30), default=EnforcementAction.NONE.value)
    question_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class SecurityIncident(Base):
    __tablename__ = "security_incidents"
    __table_args__ = (
        Index("ix_security_incidents_exam_status", "exam_id", "status"),
        Index("ix_security_incidents_session", "session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    category: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(15))
    confidence: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(20), default=IncidentStatus.OPEN.value)
    enforcement_action: Mapped[str] = mapped_column(String(30), default=EnforcementAction.NONE.value)
    event_count: Mapped[int] = mapped_column(Integer, default=1)
    summary: Mapped[str] = mapped_column(Text, default="")
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class IncidentReview(Base):
    """Append-only record of human decisions and notes on an incident."""

    __tablename__ = "incident_reviews"
    __table_args__ = (Index("ix_incident_reviews_incident", "incident_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("security_incidents.id", ondelete="CASCADE")
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(30))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_exam", "exam_id", "occurred_at"),
        Index("ix_audit_logs_actor", "actor_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    actor_roles: Mapped[str] = mapped_column(String(120), default="")
    action: Mapped[str] = mapped_column(String(80))
    object_type: Mapped[str] = mapped_column(String(40), default="")
    object_id: Mapped[str] = mapped_column(String(64), default="")
    exam_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    details: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class AppendOnlyViolation(RuntimeError):
    pass


def _refuse(_mapper, _connection, target) -> None:  # type: ignore[no-untyped-def]
    raise AppendOnlyViolation(f"{type(target).__name__} rows are append-only")


# Application-level append-only guard. The PostgreSQL migration adds a trigger
# with the same effect so the rule also holds for other database clients that
# use the application role. Retention deletes run through a dedicated bulk
# statement and are themselves audited.
for _model in (AuditLog, IncidentReview, SecurityEvent):
    event.listen(_model, "before_update", _refuse)
for _model in (AuditLog, IncidentReview):
    event.listen(_model, "before_delete", _refuse)
