"""Compile and run jobs.

The ``compilation_jobs`` table is the queue (ADR-003). The API inserts rows,
workers claim them through the internal API, and results come back the same
way. Expected outputs never leave this module: workers receive standard input
only, and the comparison happens here.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, conflict, not_found, unavailable
from app.core.util import as_utc, compress_text, iso, sha256_hex, utcnow
from app.db import locked
from app.enums import (
    CompileOutcome,
    ExamStatus,
    JobKind,
    JobStatus,
    MatchMode,
    RunOutcome,
    SessionState,
    TestCaseKind,
)
from app.models import (
    CompilationJob,
    Examination,
    ExaminationQuestion,
    ExaminationSession,
    ExecutionResult,
    SubmissionFile,
    TestCase,
    WorkerHeartbeat,
)
from app.security import ratelimit
from app.services import preflight, revisions
from app.services.policy import effective_limits
from app.services.realtime import hub, session_topic

MAX_DIAGNOSTIC_CHARS = 64_000
INTERACTIVE_KINDS = (JobKind.COMPILE.value, JobKind.RUN.value, JobKind.SAMPLE_TESTS.value)
_ACTIVE = (JobStatus.QUEUED.value, JobStatus.RUNNING.value)


def outputs_match(actual: str, expected: str, mode: str) -> bool:
    if mode == MatchMode.EXACT.value:
        return actual == expected
    # Whitespace-normalised: ignore trailing spaces on each line and trailing
    # blank lines, and treat CRLF as LF. Interior whitespace still matters.
    def normalise(text: str) -> list[str]:
        lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        while lines and lines[-1] == "":
            lines.pop()
        return lines

    return normalise(actual) == normalise(expected)


def queue_depth(db: Session) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(CompilationJob)
            .where(CompilationJob.status == JobStatus.QUEUED.value, CompilationJob.priority < 50)
        )
        or 0
    )


def create_interactive_job(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    question_id: uuid.UUID,
    kind: JobKind,
    source: str,
    revision_no: int,
    stdin_text: str = "",
    client_request_id: str | None = None,
) -> CompilationJob:
    """Save the source as a revision, then queue a job for it.

    The caller holds the session's row lock. The save is committed on its own
    first, which releases that lock, so the lock is taken again before the job
    is queued and everything decided before the commit is checked again.
    """
    settings = get_settings()

    def already_queued() -> CompilationJob | None:
        if not client_request_id:
            return None
        return db.scalar(
            select(CompilationJob).where(
                CompilationJob.user_id == session.user_id,
                CompilationJob.client_request_id == client_request_id,
            )
        )

    existing = already_queued()
    if existing is not None:
        return existing

    if session.state != SessionState.EXAM_ACTIVE.value:
        raise conflict("NOT_EDITABLE", "Compiling is available only while your examination is active", {"state": session.state})
    if exam.status != ExamStatus.ACTIVE.value:
        raise conflict("EXAM_PAUSED", "The examination is not running")

    policy = exam.policy
    per_minute = policy.compile_rate_per_minute if policy else 12
    ratelimit.enforce(
        f"compile:{session.id}", per_minute, 60,
        "You are compiling too often. Wait a moment and try again.",
    )
    limits = effective_limits(policy)
    if len(stdin_text.encode("utf-8")) > limits["max_stdin_bytes"]:
        raise ApiError(413, "STDIN_TOO_LARGE", "Standard input is too large", {"limit": limits["max_stdin_bytes"]})

    # Saving always comes first and never depends on the queue.
    acks = revisions.store_revisions(
        db, exam, session,
        [{"question_id": question_id, "revision_no": revision_no, "source": source, "sha256": sha256_hex(source)}],
    )
    ack = acks[0]
    if ack["status"] == "REJECTED":
        raise ApiError(422, ack["reason"], "The source could not be saved", ack)
    db.commit()

    # The commit released the session lock. Take it again: a retry of this very
    # request, or the end of the examination, may have got in between.
    relocked = db.scalar(locked(select(ExaminationSession).where(ExaminationSession.id == session.id)))
    if relocked is None or relocked.state != SessionState.EXAM_ACTIVE.value:
        raise conflict(
            "NOT_EDITABLE", "Compiling is available only while your examination is active. Your code has been saved.",
            {"state": relocked.state if relocked else None},
        )
    session = relocked
    existing = already_queued()
    if existing is not None:
        return existing

    in_flight = db.scalar(
        select(CompilationJob.id).where(
            CompilationJob.user_id == session.user_id,
            CompilationJob.status.in_(_ACTIVE),
            CompilationJob.kind.in_(INTERACTIVE_KINDS),
        )
    )
    if in_flight is not None:
        raise conflict("JOB_IN_PROGRESS", "A compile or run is already in progress", {"job_id": str(in_flight)})
    if preflight.live_worker_count(db) == 0:
        raise unavailable(
            "EXECUTION_UNAVAILABLE",
            "The compile service is not available right now. Your code has been saved.",
        )
    if queue_depth(db) >= settings.queue_max_depth:
        raise unavailable(
            "EXECUTION_BUSY",
            "The compile service is busy. Your code has been saved; try again shortly.",
            retry_after=10,
        )

    question = db.get(ExaminationQuestion, question_id)
    assert question is not None
    job = CompilationJob(
        exam_id=exam.id,
        session_id=session.id,
        user_id=session.user_id,
        question_id=question_id,
        revision_id=uuid.UUID(ack["revision_id"]) if ack.get("revision_id") else None,
        client_request_id=client_request_id,
        kind=kind.value,
        priority=10,
        standard=exam.compiler_standard,
        source_z=compress_text(source),
        source_sha256=sha256_hex(source),
        stdin_text=stdin_text,
        limits=effective_limits(policy, question.limits),
    )
    db.add(job)
    session.compile_count += 1
    db.commit()
    hub.mark_dirty(exam.id, session.id)
    return job


def _test_cases_for(db: Session, job: CompilationJob) -> list[TestCase]:
    stmt = select(TestCase).where(TestCase.question_id == job.question_id).order_by(TestCase.position)
    if job.kind == JobKind.SAMPLE_TESTS.value:
        stmt = stmt.where(TestCase.kind == TestCaseKind.SAMPLE.value)
    return list(db.scalars(stmt).all())


def claim_next(db: Session, worker_id: str) -> dict[str, Any] | None:
    """Claim the next queued job for ``worker_id``, or return ``None``."""
    job = db.scalar(
        locked(
            select(CompilationJob)
            .where(CompilationJob.status == JobStatus.QUEUED.value)
            .order_by(CompilationJob.priority, CompilationJob.created_at)
            .limit(1),
            skip_locked=True,
        )
    )
    if job is None:
        return None
    job.status = JobStatus.RUNNING.value
    job.claimed_at = utcnow()
    job.worker_id = worker_id
    job.attempts += 1

    runs: list[dict[str, Any]] = []
    if job.kind == JobKind.RUN.value:
        runs.append({"run_id": "custom", "stdin": job.stdin_text})
    elif job.kind in (JobKind.SAMPLE_TESTS.value, JobKind.EVALUATE.value):
        for case in _test_cases_for(db, job):
            run: dict[str, Any] = {"run_id": str(case.id), "stdin": case.stdin_text}
            if case.cpu_time_ms:
                run["cpu_time_ms"] = case.cpu_time_ms
            if case.memory_kb:
                run["memory_kb"] = case.memory_kb
            runs.append(run)
    payload = {
        "job_id": str(job.id),
        "kind": job.kind,
        "standard": job.standard,
        "source": job.source,
        "limits": job.limits,
        "runs": runs,
    }
    db.commit()
    return payload


def is_cancelled(db: Session, job_id: uuid.UUID) -> bool:
    job = db.get(CompilationJob, job_id)
    return job is None or job.cancel_requested or job.status != JobStatus.RUNNING.value


def complete(db: Session, worker_id: str, job_id: uuid.UUID, result: dict[str, Any]) -> bool:
    """Store a worker's result. Returns ``False`` if the job was not this worker's."""
    job = db.scalar(locked(select(CompilationJob).where(CompilationJob.id == job_id)))
    if job is None or job.status != JobStatus.RUNNING.value or job.worker_id != worker_id:
        return False
    now = utcnow()
    compile_info = result.get("compile") or {}
    try:
        outcome = CompileOutcome(compile_info.get("outcome"))
    except ValueError:
        outcome = CompileOutcome.UNAVAILABLE
    job.compile_outcome = outcome.value
    job.compile_output = str(compile_info.get("diagnostics") or "")[:MAX_DIAGNOSTIC_CHARS]
    job.warning_count = int(compile_info.get("warning_count") or 0)
    job.error_message = str(result.get("error") or "")[:2000]
    job.finished_at = now

    cases = {str(c.id): c for c in _test_cases_for(db, job)} if job.kind != JobKind.RUN.value else {}
    max_output = int(job.limits.get("max_output_bytes", 65536))
    passed_count = 0
    any_success = False
    for index, run in enumerate(result.get("runs") or []):
        run_id = str(run.get("run_id"))
        case = cases.get(run_id)
        try:
            run_outcome = RunOutcome(run.get("outcome"))
        except ValueError:
            run_outcome = RunOutcome.SERVICE_UNAVAILABLE
        stdout = str(run.get("stdout") or "")[:max_output]
        passed: bool | None = None
        if case is not None:
            passed = run_outcome == RunOutcome.SUCCESS and outputs_match(stdout, case.expected_stdout, case.match_mode)
            passed_count += int(bool(passed))
        any_success = any_success or run_outcome == RunOutcome.SUCCESS
        db.add(
            ExecutionResult(
                job_id=job.id,
                test_case_id=case.id if case else None,
                position=index,
                outcome=run_outcome.value,
                exit_code=run.get("exit_code"),
                signal=run.get("signal"),
                stdout_text=stdout,
                stderr_text=str(run.get("stderr") or "")[:max_output],
                cpu_time_ms=run.get("cpu_time_ms"),
                wall_time_ms=run.get("wall_time_ms"),
                memory_kb=run.get("memory_kb"),
                passed=passed,
                output_truncated=bool(run.get("output_truncated")),
                is_hidden=bool(case is not None and case.kind == TestCaseKind.HIDDEN.value),
            )
        )

    cancelled = job.cancel_requested or result.get("cancelled")
    if cancelled:
        job.status = JobStatus.CANCELLED.value
    elif result.get("error") or outcome == CompileOutcome.UNAVAILABLE:
        job.status = JobStatus.FAILED.value
    else:
        job.status = JobStatus.COMPLETED.value

    if job.kind == JobKind.EVALUATE.value and job.submission_file_id:
        file = db.get(SubmissionFile, job.submission_file_id)
        if file is not None:
            file.compile_status = outcome.value
            if outcome in (CompileOutcome.SUCCESS, CompileOutcome.SUCCESS_WITH_WARNINGS):
                file.tests_passed = passed_count
                file.tests_total = len(cases)
    elif job.session_id:
        session = db.get(ExaminationSession, job.session_id)
        if session is not None:
            if outcome == CompileOutcome.ERROR:
                session.compile_error_count += 1
            if any_success:
                session.run_success_count += 1
            hub.mark_dirty(session.exam_id, session.id)
    db.commit()
    if job.session_id and job.kind in INTERACTIVE_KINDS:
        hub.publish(session_topic(job.session_id), {"type": "job", "job_id": str(job.id), "status": job.status})
    return True


def cancel(db: Session, job: CompilationJob) -> CompilationJob:
    if job.status == JobStatus.QUEUED.value:
        job.status = JobStatus.CANCELLED.value
        job.finished_at = utcnow()
    elif job.status == JobStatus.RUNNING.value:
        job.cancel_requested = True
    db.commit()
    return job


def get_student_job(db: Session, job_id: uuid.UUID, user_id: uuid.UUID) -> CompilationJob:
    job = db.get(CompilationJob, job_id)
    # Evaluation jobs carry hidden-test results and are never shown to students.
    if job is None or job.user_id != user_id or job.kind not in INTERACTIVE_KINDS:
        raise not_found("Job")
    return job


def student_view(db: Session, job: CompilationJob) -> dict[str, Any]:
    """A student's view of their own interactive job."""
    cases = {c.id: c for c in _test_cases_for(db, job)} if job.kind == JobKind.SAMPLE_TESTS.value else {}
    results = []
    for result in job.results:
        if result.is_hidden:
            continue
        entry: dict[str, Any] = {
            "position": result.position,
            "outcome": result.outcome,
            "exit_code": result.exit_code,
            "signal": result.signal,
            "stdout": result.stdout_text,
            "stderr": result.stderr_text,
            "cpu_time_ms": result.cpu_time_ms,
            "wall_time_ms": result.wall_time_ms,
            "memory_kb": result.memory_kb,
            "output_truncated": result.output_truncated,
        }
        case = cases.get(result.test_case_id) if result.test_case_id else None
        if case is not None:
            entry.update(
                {
                    "test_case_id": str(case.id),
                    "passed": result.passed,
                    "stdin": case.stdin_text,
                    "expected_stdout": case.expected_stdout,
                }
            )
        results.append(entry)
    queue_position = None
    if job.status == JobStatus.QUEUED.value:
        queue_position = int(
            db.scalar(
                select(func.count())
                .select_from(CompilationJob)
                .where(
                    CompilationJob.status == JobStatus.QUEUED.value,
                    CompilationJob.priority <= job.priority,
                    CompilationJob.created_at < job.created_at,
                )
            )
            or 0
        ) + 1
    return {
        "job_id": str(job.id),
        "kind": job.kind,
        "status": job.status,
        "question_id": str(job.question_id),
        "queue_position": queue_position,
        "created_at": iso(job.created_at),
        "finished_at": iso(job.finished_at),
        "compile": {
            "outcome": job.compile_outcome,
            "diagnostics": job.compile_output,
            "warning_count": job.warning_count,
        },
        "results": results,
        "error": job.error_message,
    }


def staff_view(db: Session, job: CompilationJob) -> dict[str, Any]:
    """Staff view: includes hidden-test verdicts but not their expected output."""
    return {
        "job_id": str(job.id),
        "kind": job.kind,
        "status": job.status,
        "question_id": str(job.question_id),
        "created_at": iso(job.created_at),
        "finished_at": iso(job.finished_at),
        "source_sha256": job.source_sha256,
        "compile": {
            "outcome": job.compile_outcome,
            "diagnostics": job.compile_output,
            "warning_count": job.warning_count,
        },
        "results": [
            {
                "position": r.position,
                "test_case_id": str(r.test_case_id) if r.test_case_id else None,
                "hidden": r.is_hidden,
                "outcome": r.outcome,
                "passed": r.passed,
                "cpu_time_ms": r.cpu_time_ms,
                "memory_kb": r.memory_kb,
            }
            for r in job.results
        ],
        "error": job.error_message,
    }


def reap(db: Session) -> dict[str, int]:
    """Recover jobs whose worker went silent, and fail jobs nobody can run."""
    settings = get_settings()
    now = utcnow()
    counts = {"requeued": 0, "failed": 0}
    stale_before = now - timedelta(seconds=settings.job_running_timeout_seconds)
    stuck = db.scalars(
        locked(
            select(CompilationJob).where(
                CompilationJob.status == JobStatus.RUNNING.value, CompilationJob.claimed_at < stale_before
            ),
            skip_locked=True,
        )
    ).all()
    for job in stuck:
        if job.attempts < settings.job_max_attempts and not job.cancel_requested:
            job.status = JobStatus.QUEUED.value
            job.worker_id = None
            counts["requeued"] += 1
        else:
            _fail(db, job, "The execution worker stopped responding")
            counts["failed"] += 1

    if preflight.live_worker_count(db) == 0:
        waiting_before = now - timedelta(seconds=settings.job_running_timeout_seconds)
        orphans = db.scalars(
            locked(
                select(CompilationJob).where(
                    CompilationJob.status == JobStatus.QUEUED.value,
                    CompilationJob.kind.in_(INTERACTIVE_KINDS),
                    CompilationJob.created_at < waiting_before,
                ),
                skip_locked=True,
            )
        ).all()
        for job in orphans:
            _fail(db, job, "No execution worker is available")
            counts["failed"] += 1
    db.commit()
    return counts


def _fail(db: Session, job: CompilationJob, message: str) -> None:
    job.status = JobStatus.FAILED.value
    job.compile_outcome = CompileOutcome.UNAVAILABLE.value
    job.error_message = message
    job.finished_at = utcnow()
    if job.session_id and job.kind in INTERACTIVE_KINDS:
        hub.publish(session_topic(job.session_id), {"type": "job", "job_id": str(job.id), "status": job.status})


def worker_heartbeat(db: Session, worker_id: str, sandbox: str, selftest_passed: bool, info: dict[str, Any]) -> None:
    record = db.get(WorkerHeartbeat, worker_id)
    if record is None:
        record = WorkerHeartbeat(worker_id=worker_id)
        db.add(record)
    record.last_seen_at = utcnow()
    record.sandbox = sandbox[:40]
    record.selftest_passed = selftest_passed
    record.info = info
    db.commit()


def worker_refusal(db: Session, worker_id: str) -> str | None:
    """Why this worker must not be given student code, or ``None`` if it may.

    A correctly configured worker checks itself and never asks for work it
    should not run. This is the server's own check, against a worker started
    with the wrong settings: in production only a worker that has reported the
    isolating sandbox and a passed self-test receives jobs.
    """
    record = db.get(WorkerHeartbeat, worker_id)
    if record is not None and not record.selftest_passed:
        return "this worker reported a failed self-test"
    if get_settings().is_production:
        if record is None:
            return "this worker has not reported its sandbox and self-test"
        if record.sandbox != "isolate":
            return f"sandbox '{record.sandbox}' is not accepted in production; only 'isolate' is"
    return None


def worker_status(db: Session) -> list[dict[str, Any]]:
    cutoff = utcnow() - timedelta(seconds=get_settings().worker_stale_seconds)
    return [
        {
            "worker_id": w.worker_id,
            "sandbox": w.sandbox,
            "selftest_passed": w.selftest_passed,
            "last_seen_at": iso(w.last_seen_at),
            "alive": (as_utc(w.last_seen_at) or cutoff) >= cutoff,
        }
        for w in db.scalars(select(WorkerHeartbeat).order_by(WorkerHeartbeat.worker_id)).all()
    ]
