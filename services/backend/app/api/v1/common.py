"""Shared helpers for API routers."""

from __future__ import annotations

from typing import Any

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.util import iso
from app.models import Course, Examination, ExaminationPolicy
from app.security.permissions import Cap, ExamAccess


def paginate[T](items: list[T], page: int, page_size: int) -> tuple[list[T], dict[str, int]]:
    total = len(items)
    start = (page - 1) * page_size
    return items[start : start + page_size], {"page": page, "page_size": page_size, "total": total}


async def read_upload(file: UploadFile) -> bytes:
    """Read an uploaded file, refusing anything over the configured limit."""
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", f"The file is larger than {limit // 1024} KB")
    return data


def policy_out(policy: ExaminationPolicy | None) -> dict[str, Any] | None:
    if policy is None:
        return None
    return {
        "preset": policy.preset,
        "enforcement": policy.enforcement,
        "warn_limit": policy.warn_limit,
        "autosave_local_ms": policy.autosave_local_ms,
        "autosave_sync_ms": policy.autosave_sync_ms,
        "heartbeat_interval_s": policy.heartbeat_interval_s,
        "heartbeat_warning_s": policy.heartbeat_warning_s,
        "heartbeat_disconnect_s": policy.heartbeat_disconnect_s,
        "connectivity_mode": policy.connectivity_mode,
        "offline_grace_seconds": policy.offline_grace_seconds,
        "allow_internal_clipboard": policy.allow_internal_clipboard,
        "allow_code_completion": policy.allow_code_completion,
        "allow_question_submit": policy.allow_question_submit,
        "allow_self_resume_same_device": policy.allow_self_resume_same_device,
        "record_foreground_process": policy.record_foreground_process,
        "content_protection": policy.content_protection,
        "max_displays": policy.max_displays,
        "focus_confirm_ms": policy.focus_confirm_ms,
        "large_insert_threshold": policy.large_insert_threshold,
        "compile_rate_per_minute": policy.compile_rate_per_minute,
        "mandatory_checks": policy.mandatory_checks,
        "verified_checks": policy.verified_checks,
        "prohibited_categories": policy.prohibited_categories,
        "limits": policy.limits,
        "accessibility": policy.accessibility,
        "submission_retention_days": policy.submission_retention_days,
        "incident_retention_days": policy.incident_retention_days,
    }


def exam_out(db: Session, exam: Examination, access: ExamAccess | None = None) -> dict[str, Any]:
    course = db.get(Course, exam.course_id)
    data: dict[str, Any] = {
        "id": str(exam.id),
        "name": exam.name,
        "course": {"id": str(course.id), "code": course.code, "name": course.name} if course else None,
        "semester": exam.semester,
        "status": exam.status,
        "scheduled_start": iso(exam.scheduled_start),
        "scheduled_end": iso(exam.scheduled_end),
        "duration_minutes": exam.duration_minutes,
        "actual_start_at": iso(exam.actual_start_at),
        "actual_end_at": iso(exam.actual_end_at),
        "paused_at": iso(exam.paused_at),
        "total_paused_seconds": exam.total_paused_seconds,
        "max_marks": exam.max_marks,
        "compiler_standard": exam.compiler_standard,
        "question_mode": exam.question_mode,
        "shuffle_questions": exam.shuffle_questions,
        "pool_draw_count": exam.pool_draw_count,
        "is_mock": exam.is_mock,
        "late_entry_minutes": exam.late_entry_minutes,
        "min_client_version": exam.min_client_version,
        "created_at": iso(exam.created_at),
    }
    if access is not None:
        data["capabilities"] = sorted(c.value for c in access.caps)
        data["assigned_group_id"] = str(access.group_id) if access.group_id else None
        if access.can(Cap.MANAGE_EXAM) or access.can(Cap.MONITOR):
            data["access_code"] = exam.access_code
            data["access_code_expires_at"] = iso(exam.access_code_expires_at)
    return data
