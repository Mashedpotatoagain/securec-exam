"""Examination sessions, their history, heartbeats and reported capabilities."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.util import utcnow
from app.enums import ConnectionStatus, SessionState
from app.models.base import Base, BigIntPK, JsonType, UTCDateTime, new_uuid


class ExaminationSession(Base):
    """One row per student per examination (see ADR-014)."""

    __tablename__ = "examination_sessions"
    __table_args__ = (
        UniqueConstraint("exam_id", "user_id"),
        Index("ix_examination_sessions_exam_state", "exam_id", "state"),
        Index("ix_examination_sessions_deadline", "deadline_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    # Short opaque identifier shown to the student and invigilators.
    public_code: Mapped[str] = mapped_column(String(12), unique=True)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_candidates.id", ondelete="CASCADE")
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_groups.id", ondelete="SET NULL"), nullable=True
    )
    state: Mapped[str] = mapped_column(String(30), default=SessionState.REGISTERED.value)

    client_instance_id: Mapped[str] = mapped_column(String(64))
    # Changes on every application launch; lets the server notice a restart.
    client_launch_id: Mapped[str] = mapped_column(String(64), default="")
    platform: Mapped[str] = mapped_column(String(20), default="unknown")
    os_version: Mapped[str] = mapped_column(String(80), default="")
    app_version: Mapped[str] = mapped_column(String(20), default="")

    policy_acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    preflight_passed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    termination_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    recovery_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    last_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_heartbeat_sample_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    connection_status: Mapped[str] = mapped_column(String(20), default=ConnectionStatus.UNKNOWN.value)
    disconnected_since: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    current_question_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    active_edit_seconds: Mapped[int] = mapped_column(Integer, default=0)
    last_interaction_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_code_change_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_autosave_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    unsynced_revisions: Mapped[int] = mapped_column(Integer, default=0)

    compile_count: Mapped[int] = mapped_column(Integer, default=0)
    compile_error_count: Mapped[int] = mapped_column(Integer, default=0)
    run_success_count: Mapped[int] = mapped_column(Integer, default=0)
    paste_block_count: Mapped[int] = mapped_column(Integer, default=0)
    focus_loss_count: Mapped[int] = mapped_column(Integer, default=0)
    alert_count: Mapped[int] = mapped_column(Integer, default=0)
    open_incident_count: Mapped[int] = mapped_column(Integer, default=0)

    # Per-category count of warnings already issued (drives WARN_SUSPEND).
    warn_counts: Mapped[dict[str, int]] = mapped_column(JsonType, default=dict)
    # question id -> "IN_PROGRESS" | "SUBMITTED"
    question_status: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class SessionStateTransition(Base):
    __tablename__ = "session_state_transitions"
    __table_args__ = (Index("ix_session_state_transitions_session", "session_id", "id"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    from_state: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_state: Mapped[str] = mapped_column(String(30))
    actor_type: Mapped[str] = mapped_column(String(10))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SessionHeartbeat(Base):
    """Sampled heartbeats and every connection-status change."""

    __tablename__ = "session_heartbeats"
    __table_args__ = (Index("ix_session_heartbeats_session", "session_id", "received_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    client_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    connection_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(String(60), default="")


class PlatformCapability(Base):
    __tablename__ = "platform_capabilities"
    __table_args__ = (Index("ix_platform_capabilities_session", "session_id", "reported_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    phase: Mapped[str] = mapped_column(String(12), default="PREFLIGHT")
    check_key: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(30))
    mandatory: Mapped[bool] = mapped_column(Boolean, default=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    waived: Mapped[bool] = mapped_column(Boolean, default=False)
    detail: Mapped[str] = mapped_column(Text, default="")
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
