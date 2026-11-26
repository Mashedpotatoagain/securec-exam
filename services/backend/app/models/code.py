"""Code revisions, compilation jobs and execution results."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.util import decompress_text, utcnow
from app.enums import CompileOutcome, JobStatus, RevisionOrigin, RunOutcome
from app.models.base import Base, BigIntPK, JsonType, UTCDateTime, new_uuid


class CodeRevision(Base):
    __tablename__ = "code_revisions"
    __table_args__ = (
        UniqueConstraint("session_id", "question_id", "revision_no"),
        Index("ix_code_revisions_lookup", "session_id", "question_id", "revision_no"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE")
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_questions.id", ondelete="CASCADE")
    )
    revision_no: Mapped[int] = mapped_column(Integer)
    source_z: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    client_created_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    server_received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    origin: Mapped[str] = mapped_column(String(20), default=RevisionOrigin.ONLINE.value)
    # False for revisions created while the client was offline: the server
    # cannot vouch for when or how they were produced.
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    # True for revisions received while the session was suspended or after it
    # ended. They are kept for staff review and never used for finalisation.
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False)

    @property
    def source(self) -> str:
        return decompress_text(self.source_z)


class CompilationJob(Base):
    __tablename__ = "compilation_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "client_request_id"),
        Index("ix_compilation_jobs_queue", "status", "priority", "created_at"),
        Index("ix_compilation_jobs_session", "session_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_uuid)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("examinations.id", ondelete="CASCADE"))
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("examination_sessions.id", ondelete="CASCADE"), nullable=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examination_questions.id", ondelete="CASCADE")
    )
    revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("code_revisions.id", ondelete="SET NULL"), nullable=True
    )
    submission_file_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=JobStatus.QUEUED.value)
    # Lower runs first. Interactive work is 10; post-submission evaluation is 50.
    priority: Mapped[int] = mapped_column(Integer, default=10)
    standard: Mapped[str] = mapped_column(String(8), default="c17")
    source_z: Mapped[bytes] = mapped_column(LargeBinary)
    source_sha256: Mapped[str] = mapped_column(String(64))
    stdin_text: Mapped[str] = mapped_column(Text, default="")
    limits: Mapped[dict[str, int]] = mapped_column(JsonType, default=dict)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)

    compile_outcome: Mapped[str] = mapped_column(String(30), default=CompileOutcome.NOT_COMPILED.value)
    compile_output: Mapped[str] = mapped_column(Text, default="")
    warning_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")

    results: Mapped[list[ExecutionResult]] = relationship(
        back_populates="job",
        order_by="ExecutionResult.position",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def source(self) -> str:
        return decompress_text(self.source_z)


class ExecutionResult(Base):
    __tablename__ = "execution_results"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("compilation_jobs.id", ondelete="CASCADE"), index=True
    )
    test_case_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("test_cases.id", ondelete="SET NULL"), nullable=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    outcome: Mapped[str] = mapped_column(String(30), default=RunOutcome.NOT_RUN.value)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    signal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stdout_text: Mapped[str] = mapped_column(Text, default="")
    stderr_text: Mapped[str] = mapped_column(Text, default="")
    cpu_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wall_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    memory_kb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    output_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False)

    job: Mapped[CompilationJob] = relationship(back_populates="results")


class WorkerHeartbeat(Base):
    """Liveness of execution workers, used by health checks and preflight."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sandbox: Mapped[str] = mapped_column(String(40), default="")
    selftest_passed: Mapped[bool] = mapped_column(Boolean, default=False)
    info: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
