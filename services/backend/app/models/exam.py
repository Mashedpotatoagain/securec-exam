"""Examinations, policies, questions, candidates and staff assignments."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.util import utcnow
from app.enums import (
    AnnouncementKind,
    AssistanceStatus,
    ConnectivityMode,
    ExamStatus,
    MatchMode,
    QuestionMode,
    StaffDuty,
    TestCaseKind,
)
from app.models.base import Base, JsonType, UTCDateTime, new_uuid


class Examination(Base):
    __tablename__ = "examinations"
    __table_args__ = (Index("ix_examinations_status", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    semester: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=ExamStatus.DRAFT.value)

    access_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    access_code_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    scheduled_start: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    scheduled_end: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=120)
    actual_start_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    actual_end_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    total_paused_seconds: Mapped[int] = mapped_column(Integer, default=0)

    max_marks: Mapped[int] = mapped_column(Integer, default=0)
    compiler_standard: Mapped[str] = mapped_column(String(8), default="c17")
    question_mode: Mapped[str] = mapped_column(String(20), default=QuestionMode.COMMON.value)
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, default=False)
    pool_draw_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    randomization_seed: Mapped[str] = mapped_column(String(64))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    # Minutes after the start during which a student may still enter. NULL = any time.
    late_entry_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_client_version: Mapped[str | None] = mapped_column(String(20), nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    policy: Mapped[ExaminationPolicy | None] = relationship(
        back_populates="exam", uselist=False, lazy="selectin", cascade="all, delete-orphan"
    )


class ExaminationPolicy(Base):
    __tablename__ = "examination_policies"

    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examinations.id", ondelete="CASCADE"), primary_key=True
    )
    preset: Mapped[str] = mapped_column(String(20), default="STANDARD")
    # Map of event category -> enforcement action.
    enforcement: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)
    # WARN_SUSPEND warns this many times, then suspends.
    warn_limit: Mapped[int] = mapped_column(Integer, default=2)

    autosave_local_ms: Mapped[int] = mapped_column(Integer, default=2000)
    autosave_sync_ms: Mapped[int] = mapped_column(Integer, default=5000)
    heartbeat_interval_s: Mapped[int] = mapped_column(Integer, default=5)
    heartbeat_warning_s: Mapped[int] = mapped_column(Integer, default=15)
    heartbeat_disconnect_s: Mapped[int] = mapped_column(Integer, default=30)

    connectivity_mode: Mapped[str] = mapped_column(String(20), default=ConnectivityMode.STRICT.value)
    offline_grace_seconds: Mapped[int] = mapped_column(Integer, default=120)

    allow_internal_clipboard: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_code_completion: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_question_submit: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_self_resume_same_device: Mapped[bool] = mapped_column(Boolean, default=False)
    record_foreground_process: Mapped[bool] = mapped_column(Boolean, default=True)
    content_protection: Mapped[bool] = mapped_column(Boolean, default=True)

    max_displays: Mapped[int] = mapped_column(Integer, default=1)
    focus_confirm_ms: Mapped[int] = mapped_column(Integer, default=1500)
    large_insert_threshold: Mapped[int] = mapped_column(Integer, default=400)
    compile_rate_per_minute: Mapped[int] = mapped_column(Integer, default=12)

    # Preflight check keys that block entry when they report a violation.
    mandatory_checks: Mapped[list[str]] = mapped_column(JsonType, default=list)
    # Check keys that additionally block entry when they cannot be verified
    # (unsupported platform, missing permission, unknown).
    verified_checks: Mapped[list[str]] = mapped_column(JsonType, default=list)
    # Prohibited application categories checked by the client.
    prohibited_categories: Mapped[list[str]] = mapped_column(JsonType, default=list)
    # Compile and run limits; see services.policy.DEFAULT_LIMITS.
    limits: Mapped[dict[str, int]] = mapped_column(JsonType, default=dict)
    accessibility: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)

    submission_retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    incident_retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    exam: Mapped[Examination] = relationship(back_populates="policy")


class ExaminationGroup(Base):
    __tablename__ = "examination_groups"
    __table_args__ = (UniqueConstraint("exam_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examinations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60))


class ExaminationCandidate(Base):
    """A student's eligibility for one examination, imported from the roster."""

    __tablename__ = "examination_candidates"
    __table_args__ = (UniqueConstraint("exam_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examinations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_groups.id", ondelete="SET NULL"), nullable=True
    )
    section: Mapped[str | None] = mapped_column(String(40), nullable=True)
    assigned_set: Mapped[str | None] = mapped_column(String(40), nullable=True)

    credential_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)
    credential_issued_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    credential_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    credential_bound_instance: Mapped[str | None] = mapped_column(String(64), nullable=True)

    accommodations: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ExaminationQuestion(Base):
    __tablename__ = "examination_questions"
    __table_args__ = (Index("ix_examination_questions_exam_position", "exam_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    input_format: Mapped[str] = mapped_column(Text, default="")
    output_format: Mapped[str] = mapped_column(Text, default="")
    constraints_text: Mapped[str] = mapped_column(Text, default="")
    marks: Mapped[int] = mapped_column(Integer, default=0)
    starter_code: Mapped[str] = mapped_column(Text, default="")
    set_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_groups.id", ondelete="SET NULL"), nullable=True
    )
    in_pool: Mapped[bool] = mapped_column(Boolean, default=True)
    limits: Mapped[dict[str, int] | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    test_cases: Mapped[list[TestCase]] = relationship(
        back_populates="question",
        order_by="TestCase.position",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class TestCase(Base):
    __test__ = False  # not a pytest class
    __tablename__ = "test_cases"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_questions.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(10), default=TestCaseKind.SAMPLE.value)
    stdin_text: Mapped[str] = mapped_column(Text, default="")
    expected_stdout: Mapped[str] = mapped_column(Text, default="")
    match_mode: Mapped[str] = mapped_column(String(30), default=MatchMode.WHITESPACE_NORMALIZED.value)
    cpu_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    memory_kb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight: Mapped[int] = mapped_column(Integer, default=1)
    explanation: Mapped[str] = mapped_column(Text, default="")

    question: Mapped[ExaminationQuestion] = relationship(back_populates="test_cases")


class QuestionAssignment(Base):
    """The exact questions, in order, given to one student. Never recomputed."""

    __tablename__ = "question_assignments"
    __table_args__ = (
        UniqueConstraint("exam_id", "user_id", "question_id"),
        Index("ix_question_assignments_exam_user", "exam_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_questions.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(20))
    seed_digest: Mapped[str] = mapped_column(String(64), default="")
    assigned_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class InvigilatorAssignment(Base):
    __tablename__ = "invigilator_assignments"
    __table_args__ = (UniqueConstraint("exam_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examinations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    duty: Mapped[str] = mapped_column(String(30), default=StaffDuty.INVIGILATOR.value)
    # NULL = the whole examination; otherwise only this group.
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_groups.id", ondelete="SET NULL"), nullable=True
    )
    can_authorize_recovery: Mapped[bool] = mapped_column(Boolean, default=True)
    can_finalize: Mapped[bool] = mapped_column(Boolean, default=False)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ExaminationExtension(Base):
    __tablename__ = "examination_extensions"
    __table_args__ = (Index("ix_examination_extensions_exam_user", "exam_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    minutes: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    granted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PreflightException(Base):
    """A documented, per-student waiver of one mandatory preflight check."""

    __tablename__ = "preflight_exceptions"
    __table_args__ = (UniqueConstraint("exam_id", "user_id", "check_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    check_key: Mapped[str] = mapped_column(String(60))
    reason: Mapped[str] = mapped_column(Text)
    granted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Announcement(Base):
    __tablename__ = "announcements"
    __table_args__ = (Index("ix_announcements_exam_created", "exam_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # NULL = everyone in the examination; otherwise one session.
    target_session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE"), nullable=True
    )
    # Set when the sender could address only one group. NULL = not limited to a group.
    target_group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_groups.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(20), default=AnnouncementKind.ANNOUNCEMENT.value)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AssistanceRequest(Base):
    __tablename__ = "assistance_requests"
    __table_args__ = (Index("ix_assistance_requests_exam_status", "exam_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default=AssistanceStatus.OPEN.value)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    handled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    handled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    response: Mapped[str] = mapped_column(Text, default="")
