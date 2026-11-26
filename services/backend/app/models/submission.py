"""Submissions and similarity analysis."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.util import decompress_text, utcnow
from app.enums import CompileOutcome
from app.models.base import Base, JsonType, UTCDateTime, new_uuid


class Submission(Base):
    """A finalised set of answers. Rows are never updated except to clear
    ``is_current`` when an authorised later submission supersedes them."""

    __tablename__ = "submissions"
    __table_args__ = (
        Index("ix_submissions_exam", "exam_id", "submitted_at"),
        # At most one current submission per session.
        Index(
            "uq_submissions_current_per_session",
            "session_id",
            unique=True,
            postgresql_where=text("is_current"),
            sqlite_where=text("is_current"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    receipt_code: Mapped[str] = mapped_column(String(20), unique=True)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    submission_type: Mapped[str] = mapped_column(String(30))
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    termination_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("security_incidents.id", ondelete="SET NULL"), nullable=True
    )
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("submissions.id", ondelete="SET NULL"), nullable=True
    )
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    finalized_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    # Identity snapshot taken at submission time.
    student_name: Mapped[str] = mapped_column(String(200))
    roll_number: Mapped[str] = mapped_column(String(40))
    email: Mapped[str] = mapped_column(String(320))
    group_name: Mapped[str] = mapped_column(String(60), default="")
    section: Mapped[str] = mapped_column(String(40), default="")

    files: Mapped[list[SubmissionFile]] = relationship(
        back_populates="submission",
        order_by="SubmissionFile.position",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class SubmissionFile(Base):
    __tablename__ = "submission_files"
    __table_args__ = (Index("ix_submission_files_submission", "submission_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    submission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE")
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_questions.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    question_label: Mapped[str] = mapped_column(String(20))
    question_title: Mapped[str] = mapped_column(String(200), default="")
    filename: Mapped[str] = mapped_column(String(60))
    source_z: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("code_revisions.id", ondelete="SET NULL"), nullable=True
    )
    revision_verified: Mapped[bool] = mapped_column(Boolean, default=True)

    # Filled in by the post-submission evaluation job.
    compile_status: Mapped[str] = mapped_column(String(30), default=CompileOutcome.NOT_COMPILED.value)
    tests_passed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tests_total: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Optional manual evaluation by teaching staff.
    marks_awarded: Mapped[float | None] = mapped_column(Float, nullable=True)
    evaluated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    evaluator_notes: Mapped[str] = mapped_column(Text, default="")

    submission: Mapped[Submission] = relationship(back_populates="files")

    @property
    def source(self) -> str:
        return decompress_text(self.source_z)


class SimilarityReport(Base):
    __tablename__ = "similarity_reports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examinations.id", ondelete="CASCADE"), index=True
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_questions.id", ondelete="CASCADE")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    params: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    submission_count: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")

    pairs: Mapped[list[SimilarityPair]] = relationship(
        back_populates="report",
        order_by="SimilarityPair.score.desc()",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class SimilarityPair(Base):
    __tablename__ = "similarity_pairs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("similarity_reports.id", ondelete="CASCADE"), index=True
    )
    file_a_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    file_b_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    roll_a: Mapped[str] = mapped_column(String(40))
    roll_b: Mapped[str] = mapped_column(String(40))
    score: Mapped[float] = mapped_column(Float)
    # Matching line ranges: [{"a": [start, end], "b": [start, end]}, ...]
    regions: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    reliable: Mapped[bool] = mapped_column(Boolean, default=True)

    report: Mapped[SimilarityReport] = relationship(back_populates="pairs")
