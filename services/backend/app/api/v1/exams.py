"""Examination management, roster, staffing and live monitoring (staff)."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.common import exam_out, paginate, policy_out, read_upload
from app.core.errors import ApiError, bad_request, conflict, forbidden, not_found
from app.core.util import iso, ok, random_code, utcnow
from app.db import get_db, locked
from app.enums import (
    AnnouncementKind,
    AssistanceStatus,
    ConnectivityMode,
    ExamStatus,
    QuestionMode,
    Role,
    StaffDuty,
)
from app.models import (
    Announcement,
    AssistanceRequest,
    AuditLog,
    Course,
    CourseEnrollment,
    Examination,
    ExaminationCandidate,
    ExaminationExtension,
    ExaminationGroup,
    ExaminationQuestion,
    ExaminationSession,
    InvigilatorAssignment,
    PreflightException,
    QuestionAssignment,
    StudentProfile,
    User,
)
from app.security.deps import Principal, require_instructor, require_staff, require_student
from app.security.permissions import Cap, exam_access, resolve_exam_access
from app.services import assignment, audit, monitoring, roster, sessions
from app.services import policy as policy_service
from app.services.realtime import hub, monitor_topic, session_topic

router = APIRouter(prefix="/exams", tags=["exams"])


class ExamIn(BaseModel):
    course_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    semester: str | None = Field(default=None, max_length=60)
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    duration_minutes: int = Field(default=120, ge=1, le=720)
    compiler_standard: Literal["c99", "c11", "c17"] = "c17"
    question_mode: QuestionMode = QuestionMode.COMMON
    shuffle_questions: bool = False
    pool_draw_count: int | None = Field(default=None, ge=1, le=100)
    is_mock: bool = False
    late_entry_minutes: int | None = Field(default=None, ge=0, le=720)
    min_client_version: str | None = Field(default=None, max_length=20, pattern=r"^\d+(\.\d+){0,3}$")
    max_marks: int = Field(default=0, ge=0, le=10000)
    policy_preset: Literal["MONITOR", "STANDARD", "STRICT"] = "STANDARD"


class ExamPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    semester: str | None = Field(default=None, max_length=60)
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=720)
    compiler_standard: Literal["c99", "c11", "c17"] | None = None
    question_mode: QuestionMode | None = None
    shuffle_questions: bool | None = None
    pool_draw_count: int | None = Field(default=None, ge=1, le=100)
    is_mock: bool | None = None
    late_entry_minutes: int | None = Field(default=None, ge=0, le=720)
    min_client_version: str | None = Field(default=None, max_length=20, pattern=r"^\d+(\.\d+){0,3}$")
    max_marks: int | None = Field(default=None, ge=0, le=10000)


class PolicyIn(BaseModel):
    preset: Literal["MONITOR", "STANDARD", "STRICT", "CUSTOM"] | None = None
    enforcement: dict[str, str] | None = None
    warn_limit: int | None = Field(default=None, ge=0, le=20)
    autosave_local_ms: int | None = Field(default=None, ge=500, le=60000)
    autosave_sync_ms: int | None = Field(default=None, ge=1000, le=120000)
    heartbeat_interval_s: int | None = Field(default=None, ge=2, le=60)
    heartbeat_warning_s: int | None = Field(default=None, ge=5, le=300)
    heartbeat_disconnect_s: int | None = Field(default=None, ge=10, le=600)
    connectivity_mode: ConnectivityMode | None = None
    offline_grace_seconds: int | None = Field(default=None, ge=0, le=3600)
    allow_internal_clipboard: bool | None = None
    allow_code_completion: bool | None = None
    allow_question_submit: bool | None = None
    allow_self_resume_same_device: bool | None = None
    record_foreground_process: bool | None = None
    content_protection: bool | None = None
    max_displays: int | None = Field(default=None, ge=1, le=6)
    focus_confirm_ms: int | None = Field(default=None, ge=250, le=10000)
    large_insert_threshold: int | None = Field(default=None, ge=50, le=100000)
    compile_rate_per_minute: int | None = Field(default=None, ge=1, le=120)
    mandatory_checks: list[str] | None = None
    verified_checks: list[str] | None = None
    prohibited_categories: list[str] | None = None
    limits: dict[str, int] | None = None
    accessibility: dict[str, Any] | None = None
    submission_retention_days: int | None = Field(default=None, ge=1, le=3650)
    incident_retention_days: int | None = Field(default=None, ge=1, le=3650)


class AccessCodeIn(BaseModel):
    ttl_minutes: int | None = Field(default=None, ge=1, le=1440)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class StaffIn(BaseModel):
    user_id: uuid.UUID
    duty: StaffDuty
    group_id: uuid.UUID | None = None
    can_authorize_recovery: bool = True
    can_finalize: bool = False


class ExtensionIn(BaseModel):
    user_id: uuid.UUID
    minutes: int = Field(ge=1, le=600)
    reason: str = Field(min_length=3, max_length=500)


class ExceptionIn(BaseModel):
    user_id: uuid.UUID
    check_key: str = Field(max_length=60)
    reason: str = Field(min_length=3, max_length=500)


class AnnouncementIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class CredentialsIn(BaseModel):
    user_ids: list[uuid.UUID] | None = None
    regenerate: bool = False


class AssignmentIn(BaseModel):
    question_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class AssistanceReplyIn(BaseModel):
    response: str = Field(default="", max_length=1000)
    status: Literal["ACKNOWLEDGED", "RESOLVED"] = "RESOLVED"


# ----- listing and creation -------------------------------------------------


@router.get("", summary="Examinations the caller has a role on")
def list_exams(principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exams = db.scalars(select(Examination).order_by(Examination.created_at.desc())).all()
    visible = []
    for exam in exams:
        access = resolve_exam_access(db, principal, exam)
        if access.caps:
            visible.append(exam_out(db, exam, access))
    return ok(visible)


@router.get("/mine", summary="Examinations the signed-in student is registered for")
def my_exams(principal: Principal = Depends(require_student), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Examination, Course.code)
        .join(ExaminationCandidate, ExaminationCandidate.exam_id == Examination.id)
        .join(Course, Course.id == Examination.course_id)
        .where(
            ExaminationCandidate.user_id == principal.id,
            Examination.status.in_([ExamStatus.PUBLISHED.value, ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value]),
        )
    ).all()
    # Deliberately minimal: no access code, no questions, no policy.
    return ok(
        [
            {"id": str(e.id), "name": e.name, "course_code": code, "status": e.status,
             "scheduled_start": iso(e.scheduled_start), "duration_minutes": e.duration_minutes}
            for e, code in rows
        ]
    )


@router.post("", status_code=201, summary="Create an examination")
def create_exam(body: ExamIn, principal: Principal = Depends(require_instructor), db: Session = Depends(get_db)):
    course = db.get(Course, body.course_id)
    if course is None:
        raise not_found("Course")
    if not principal.is_admin:
        teaches = db.scalar(
            select(CourseEnrollment.id).where(
                CourseEnrollment.course_id == course.id,
                CourseEnrollment.user_id == principal.id,
                CourseEnrollment.course_role == "instructor",
            )
        )
        if not teaches:
            raise forbidden("NOT_COURSE_INSTRUCTOR", "You are not an instructor on this course")
    if body.scheduled_start and body.scheduled_end and body.scheduled_end <= body.scheduled_start:
        raise bad_request("SCHEDULE_INVALID", "The end time must be after the start time")
    exam = Examination(
        course_id=course.id,
        name=body.name.strip(),
        semester=body.semester or course.semester,
        scheduled_start=body.scheduled_start,
        scheduled_end=body.scheduled_end,
        duration_minutes=body.duration_minutes,
        compiler_standard=body.compiler_standard,
        question_mode=body.question_mode.value,
        shuffle_questions=body.shuffle_questions,
        pool_draw_count=body.pool_draw_count,
        is_mock=body.is_mock,
        late_entry_minutes=body.late_entry_minutes,
        min_client_version=body.min_client_version,
        max_marks=body.max_marks,
        randomization_seed=secrets.token_hex(16),
        access_code=random_code(6),
        created_by=principal.id,
    )
    exam.policy = policy_service.build_default_policy(body.policy_preset)
    db.add(exam)
    db.flush()
    audit.record(db, principal, "exam.create", "examination", exam.id, exam.id, {"name": exam.name})
    db.commit()
    return ok(exam_out(db, exam, resolve_exam_access(db, principal, exam)))


@router.get("/{exam_id}", summary="One examination")
def get_exam(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id)
    data = exam_out(db, access.exam, access)
    if access.can(Cap.MANAGE_EXAM) or access.can(Cap.MONITOR):
        data["policy"] = policy_out(access.exam.policy)
    data["question_count"] = db.scalar(
        select(func.count()).select_from(ExaminationQuestion).where(ExaminationQuestion.exam_id == exam_id)
    )
    data["candidate_count"] = db.scalar(
        select(func.count()).select_from(ExaminationCandidate).where(ExaminationCandidate.exam_id == exam_id)
    )
    return ok(data)


@router.patch("/{exam_id}", summary="Update an examination")
def update_exam(
    exam_id: uuid.UUID, body: ExamPatch, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    exam = access.exam
    changes = body.model_dump(exclude_unset=True)
    structural = {"question_mode", "shuffle_questions", "pool_draw_count", "compiler_standard"}
    if exam.status not in (ExamStatus.DRAFT.value, ExamStatus.PUBLISHED.value) and structural & changes.keys():
        raise conflict("EXAM_STARTED", "Question assignment and compiler settings cannot change after the start")
    if exam.status in (ExamStatus.ENDED.value, ExamStatus.CANCELLED.value):
        raise conflict("EXAM_FINISHED", "A finished examination cannot be edited")
    nullable = {"semester", "scheduled_start", "scheduled_end", "pool_draw_count", "late_entry_minutes", "min_client_version"}
    for key, value in changes.items():
        if value is None and key not in nullable:
            continue
        setattr(exam, key, value.value if isinstance(value, QuestionMode) else value)
    if "duration_minutes" in changes and exam.actual_start_at is not None:
        sessions.recompute_deadlines(db, exam)
    audit.record(db, principal, "exam.update", "examination", exam.id, exam.id, changes)
    db.commit()
    return ok(exam_out(db, exam, access))


@router.get("/{exam_id}/policy", summary="Examination policy")
def get_policy(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id)
    if not (access.can(Cap.MANAGE_EXAM) or access.can(Cap.MONITOR)):
        raise forbidden()
    return ok(
        {
            "policy": policy_out(access.exam.policy),
            "configurable_categories": [c.value for c in policy_service.CONFIGURABLE_CATEGORIES],
            "presets": {name: {k.value: v.value for k, v in rules.items()} for name, rules in policy_service.PRESETS.items()},
            "default_limits": policy_service.DEFAULT_LIMITS,
            "limit_ceilings": policy_service.LIMIT_CEILINGS,
            "client_checks": list(policy_service.CLIENT_CHECKS),
            "server_checks": list(policy_service.SERVER_CHECKS),
        }
    )


@router.put("/{exam_id}/policy", summary="Update the examination policy")
def put_policy(
    exam_id: uuid.UUID, body: PolicyIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    exam = access.exam
    policy = exam.policy
    assert policy is not None
    changes = body.model_dump(exclude_unset=True)
    problems: list[str] = []
    if body.preset and body.preset != "CUSTOM" and body.enforcement is None:
        changes["enforcement"] = {k.value: v.value for k, v in policy_service.PRESETS[body.preset].items()}
    if "enforcement" in changes and changes["enforcement"] is not None:
        problems += policy_service.validate_enforcement(changes["enforcement"])
    if changes.get("limits") is not None:
        problems += policy_service.validate_limits(changes["limits"])
    known = set(policy_service.CLIENT_CHECKS) | set(policy_service.SERVER_CHECKS)
    for field in ("mandatory_checks", "verified_checks"):
        unknown = set(changes.get(field) or []) - known
        if unknown:
            problems.append(f"Unknown checks in {field}: {', '.join(sorted(unknown))}")
    warning = changes.get("heartbeat_warning_s", policy.heartbeat_warning_s)
    disconnect = changes.get("heartbeat_disconnect_s", policy.heartbeat_disconnect_s)
    if warning >= disconnect:
        problems.append("heartbeat_warning_s must be less than heartbeat_disconnect_s")
    if problems:
        raise ApiError(422, "POLICY_INVALID", "The policy is not valid", problems)
    for key, value in changes.items():
        if value is None:
            continue
        setattr(policy, key, value.value if isinstance(value, ConnectivityMode) else value)
    if body.enforcement is not None and body.preset is None:
        policy.preset = "CUSTOM"
    audit.record(db, principal, "exam.policy_update", "examination", exam.id, exam.id, changes)
    db.commit()
    return ok(policy_out(policy))


@router.post("/{exam_id}/access-code", summary="Generate a new access code")
def regenerate_access_code(
    exam_id: uuid.UUID, body: AccessCodeIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    exam = access.exam
    exam.access_code = random_code(6)
    exam.access_code_expires_at = utcnow() + timedelta(minutes=body.ttl_minutes) if body.ttl_minutes else None
    audit.record(db, principal, "exam.access_code_regenerated", "examination", exam.id, exam.id)
    db.commit()
    return ok({"access_code": exam.access_code, "access_code_expires_at": iso(exam.access_code_expires_at)})


# ----- lifecycle ------------------------------------------------------------


def _lifecycle(db: Session, principal: Principal, exam_id: uuid.UUID) -> Examination:
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    # The access check has already loaded this examination. Take the lock and
    # read it again: another request may have started or ended it meanwhile.
    exam = db.scalar(locked(select(Examination).where(Examination.id == exam_id)))
    assert exam is not None
    return exam


@router.post("/{exam_id}/publish", summary="Open the waiting room")
def publish(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam = _lifecycle(db, principal, exam_id)
    sessions.publish_exam(db, exam)
    audit.record(db, principal, "exam.publish", "examination", exam.id, exam.id)
    db.commit()
    sessions.broadcast_exam_change(db, exam)
    return ok(exam_out(db, exam, resolve_exam_access(db, principal, exam)))


@router.post("/{exam_id}/start", summary="Start the examination clock")
def start(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam = _lifecycle(db, principal, exam_id)
    admitted = sessions.start_exam(db, exam)
    audit.record(db, principal, "exam.start", "examination", exam.id, exam.id, {"admitted": admitted})
    db.commit()
    sessions.broadcast_exam_change(db, exam)
    for session_id in db.scalars(select(ExaminationSession.id).where(ExaminationSession.exam_id == exam.id)).all():
        hub.publish(session_topic(session_id), {"type": "session_state", "state": "REFRESH", "reason": ""})
    return ok({**exam_out(db, exam, resolve_exam_access(db, principal, exam)), "admitted": admitted})


@router.post("/{exam_id}/pause", summary="Pause the examination clock")
def pause(exam_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam = _lifecycle(db, principal, exam_id)
    sessions.pause_exam(db, exam)
    audit.record(db, principal, "exam.pause", "examination", exam.id, exam.id, {"reason": body.reason})
    db.commit()
    sessions.broadcast_exam_change(db, exam)
    return ok(exam_out(db, exam, resolve_exam_access(db, principal, exam)))


@router.post("/{exam_id}/resume", summary="Resume a paused examination")
def resume(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam = _lifecycle(db, principal, exam_id)
    sessions.resume_exam(db, exam)
    audit.record(db, principal, "exam.resume", "examination", exam.id, exam.id)
    db.commit()
    sessions.broadcast_exam_change(db, exam)
    return ok(exam_out(db, exam, resolve_exam_access(db, principal, exam)))


@router.post("/{exam_id}/end", summary="End the examination and submit all open sessions")
def end(exam_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam = _lifecycle(db, principal, exam_id)
    counts = sessions.end_exam(db, exam, body.reason or "Examination ended by the instructor")
    audit.record(db, principal, "exam.end", "examination", exam.id, exam.id, counts)
    db.commit()
    sessions.broadcast_exam_change(db, exam)
    return ok({**exam_out(db, exam, resolve_exam_access(db, principal, exam)), "settled": counts})


@router.post("/{exam_id}/cancel", summary="Cancel the examination")
def cancel(exam_id: uuid.UUID, body: ReasonIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam = _lifecycle(db, principal, exam_id)
    if not body.reason.strip():
        raise bad_request("REASON_REQUIRED", "Give a reason for cancelling the examination")
    counts = sessions.end_exam(db, exam, body.reason, cancelled=True)
    audit.record(db, principal, "exam.cancel", "examination", exam.id, exam.id, {"reason": body.reason, **counts})
    db.commit()
    sessions.broadcast_exam_change(db, exam)
    return ok({**exam_out(db, exam, resolve_exam_access(db, principal, exam)), "settled": counts})


# ----- monitoring -----------------------------------------------------------


@router.get("/{exam_id}/overview", summary="Live counters for the dashboard")
def overview(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id, Cap.MONITOR)
    return ok({**monitoring.overview(db, exam_id, access.group_id), "exam_status": access.exam.status})


_SORTABLE = {
    "roll_number", "name", "group", "state", "connection_status", "last_heartbeat_at", "last_interaction_at",
    "last_autosave_at", "compile_count", "alert_count", "open_incident_count", "focus_loss_count",
    "paste_block_count", "active_edit_seconds", "platform",
}


@router.get("/{exam_id}/monitor", summary="Student monitoring table")
def monitor(
    exam_id: uuid.UUID,
    q: str = Query("", max_length=100),
    group_id: uuid.UUID | None = None,
    state: str = Query("", max_length=40),
    connection: str = Query("", max_length=20),
    has_incidents: bool | None = None,
    include_absent: bool = False,
    sort: str = "roll_number",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.MONITOR)
    scope = access.group_id or group_id
    if access.group_id and group_id and group_id != access.group_id:
        raise forbidden("OUTSIDE_ASSIGNED_GROUP", "You are assigned to a different group")
    rows = monitoring.session_rows(db, exam_id, group_id=scope)
    if include_absent or state == "NOT_JOINED":
        joined = {r["user_id"] for r in rows}
        stmt = (
            select(ExaminationCandidate, User, StudentProfile.roll_number, ExaminationGroup.name)
            .join(User, User.id == ExaminationCandidate.user_id)
            .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
            .outerjoin(ExaminationGroup, ExaminationGroup.id == ExaminationCandidate.group_id)
            .where(ExaminationCandidate.exam_id == exam_id)
        )
        if scope:
            stmt = stmt.where(ExaminationCandidate.group_id == scope)
        for candidate, user, roll, group in db.execute(stmt).all():
            if str(user.id) in joined:
                continue
            rows.append(
                {"id": None, "session_code": "", "user_id": str(user.id), "name": user.full_name,
                 "roll_number": roll or "", "group": group or "",
                 "group_id": str(candidate.group_id) if candidate.group_id else None,
                 "state": "NOT_JOINED", "connection_status": "UNKNOWN", "platform": "",
                 "compile_count": 0, "alert_count": 0, "open_incident_count": 0, "submission_status": "NONE"}
            )
    needle = q.strip().lower()
    if needle:
        rows = [
            r for r in rows
            if needle in r["name"].lower() or needle in r["roll_number"].lower() or needle in (r.get("session_code") or "").lower()
        ]
    if state:
        rows = [r for r in rows if r["state"] == state]
    if connection:
        rows = [r for r in rows if r["connection_status"] == connection]
    if has_incidents is not None:
        rows = [r for r in rows if bool(r.get("open_incident_count")) == has_incidents]
    key = sort if sort in _SORTABLE else "roll_number"
    rows.sort(key=lambda r: (r.get(key) is None, r.get(key) if r.get(key) is not None else ""), reverse=order == "desc")
    items, meta = paginate(rows, page, page_size)
    return ok(items, **meta)


# ----- roster ---------------------------------------------------------------


@router.post("/{exam_id}/roster/preview", summary="Validate a roster file without importing it")
async def roster_preview(
    exam_id: uuid.UUID,
    file: UploadFile = File(...),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    data = await read_upload(file)
    return ok(roster.validate(db, access.exam, roster.parse(file.filename or "", data)))


@router.post("/{exam_id}/roster/import", summary="Import a validated roster file")
async def roster_import(
    exam_id: uuid.UUID,
    file: UploadFile = File(...),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    exam = access.exam
    if exam.status in (ExamStatus.ENDED.value, ExamStatus.CANCELLED.value):
        raise conflict("EXAM_FINISHED", "A finished examination cannot take new students")
    data = await read_upload(file)
    preview = roster.validate(db, exam, roster.parse(file.filename or "", data))
    counts = roster.apply(db, exam, preview)
    audit.record(db, principal, "roster.import", "examination", exam.id, exam.id, counts)
    db.commit()
    return ok({"imported": counts, "total": preview["total"], "groups": preview["groups"]})


@router.get("/{exam_id}/roster", summary="Students registered for the examination")
def roster_list(
    exam_id: uuid.UUID,
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=1000),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id)
    if not (access.can(Cap.MANAGE_EXAM) or access.can(Cap.MONITOR) or access.can(Cap.VIEW_SUBMISSIONS)):
        raise forbidden()
    stmt = (
        select(ExaminationCandidate, User, StudentProfile, ExaminationGroup.name)
        .join(User, User.id == ExaminationCandidate.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .outerjoin(ExaminationGroup, ExaminationGroup.id == ExaminationCandidate.group_id)
        .where(ExaminationCandidate.exam_id == exam_id)
    )
    if access.group_id:
        stmt = stmt.where(ExaminationCandidate.group_id == access.group_id)
    rows = []
    for candidate, user, profile, group in db.execute(stmt).all():
        rows.append(
            {
                "user_id": str(user.id),
                "name": user.full_name,
                "email": user.email,
                "roll_number": profile.roll_number if profile else "",
                "registration_number": profile.registration_number if profile else None,
                "department": profile.department if profile else None,
                "semester": profile.semester if profile else None,
                "section": candidate.section or (profile.section if profile else None),
                "group": group or "",
                "group_id": str(candidate.group_id) if candidate.group_id else None,
                "assigned_set": candidate.assigned_set,
                "has_credential": candidate.credential_hash is not None,
                "credential_used": candidate.credential_used_at is not None,
                "accommodations": candidate.accommodations or {},
            }
        )
    needle = q.strip().lower()
    if needle:
        rows = [r for r in rows if needle in r["name"].lower() or needle in r["roll_number"].lower() or needle in r["email"]]
    rows.sort(key=lambda r: r["roll_number"])
    items, meta = paginate(rows, page, page_size)
    return ok(items, **meta)


@router.delete("/{exam_id}/roster/{user_id}", summary="Remove a student who has not joined")
def roster_remove(
    exam_id: uuid.UUID, user_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    candidate = db.scalar(
        select(ExaminationCandidate).where(ExaminationCandidate.exam_id == exam_id, ExaminationCandidate.user_id == user_id)
    )
    if candidate is None:
        raise not_found("Student")
    joined = db.scalar(
        select(ExaminationSession.id).where(ExaminationSession.exam_id == exam_id, ExaminationSession.user_id == user_id)
    )
    if joined:
        raise conflict("ALREADY_JOINED", "This student has already joined and cannot be removed")
    db.delete(candidate)
    audit.record(db, principal, "roster.remove", "user", user_id, exam_id)
    db.commit()
    return ok({"removed": True})


@router.post("/{exam_id}/roster/credentials", summary="Issue one-time examination credentials")
def roster_credentials(
    exam_id: uuid.UUID, body: CredentialsIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    """The plain credentials are returned once and are not retrievable later."""
    access = exam_access(db, principal, exam_id)
    if not access.can(Cap.MANAGE_EXAM):
        # Invigilators may re-issue for an individual student to authorise a device change.
        if not (access.can(Cap.AUTHORIZE_RECOVERY) and body.user_ids and len(body.user_ids) == 1):
            raise forbidden()
        # A new credential releases the device binding, so it stays within the caller's group.
        access.require_group(_require_candidate(db, exam_id, body.user_ids[0]).group_id)
    issued = roster.issue_credentials(db, access.exam, body.user_ids, only_missing=not body.regenerate)
    audit.record(
        db, principal, "roster.credentials_issued", "examination", exam_id, exam_id,
        {"count": len(issued), "user_ids": [str(u) for u in body.user_ids or []]},
    )
    db.commit()
    return ok(issued, count=len(issued))


@router.get("/{exam_id}/groups", summary="Student groups")
def groups(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id)
    rows = db.execute(
        select(ExaminationGroup, func.count(ExaminationCandidate.id))
        .outerjoin(ExaminationCandidate, ExaminationCandidate.group_id == ExaminationGroup.id)
        .where(ExaminationGroup.exam_id == exam_id)
        .group_by(ExaminationGroup.id)
        .order_by(ExaminationGroup.name)
    ).all()
    return ok(
        [
            {"id": str(g.id), "name": g.name, "students": count}
            for g, count in rows
            if access.covers_group(g.id)
        ]
    )


# ----- staffing -------------------------------------------------------------


@router.get("/{exam_id}/staff", summary="Staff assigned to the examination")
def staff_list(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    rows = db.execute(
        select(InvigilatorAssignment, User, ExaminationGroup.name)
        .join(User, User.id == InvigilatorAssignment.user_id)
        .outerjoin(ExaminationGroup, ExaminationGroup.id == InvigilatorAssignment.group_id)
        .where(InvigilatorAssignment.exam_id == exam_id)
    ).all()
    return ok(
        [
            {
                "user_id": str(u.id), "name": u.full_name, "email": u.email, "duty": a.duty,
                "group_id": str(a.group_id) if a.group_id else None, "group": group,
                "can_authorize_recovery": a.can_authorize_recovery, "can_finalize": a.can_finalize,
            }
            for a, u, group in rows
        ]
    )


@router.post("/{exam_id}/staff", summary="Assign an invigilator, teaching assistant or co-instructor")
def staff_assign(
    exam_id: uuid.UUID, body: StaffIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    user = db.get(User, body.user_id)
    if user is None or not user.is_active:
        raise not_found("User")
    required = {
        StaffDuty.CO_INSTRUCTOR: {Role.INSTRUCTOR.value, Role.SYSTEM_ADMIN.value},
        StaffDuty.INVIGILATOR: {Role.INVIGILATOR.value, Role.INSTRUCTOR.value},
        StaffDuty.TEACHING_ASSISTANT: {Role.TEACHING_ASSISTANT.value, Role.INSTRUCTOR.value},
    }[body.duty]
    if not (user.role_names & required):
        raise bad_request("ROLE_MISMATCH", f"This user does not hold a role that permits the {body.duty.value} duty")
    if body.group_id:
        group = db.get(ExaminationGroup, body.group_id)
        if group is None or group.exam_id != exam_id:
            raise not_found("Group")
    row = db.scalar(
        select(InvigilatorAssignment).where(
            InvigilatorAssignment.exam_id == exam_id, InvigilatorAssignment.user_id == user.id
        )
    )
    if row is None:
        row = InvigilatorAssignment(exam_id=exam_id, user_id=user.id, assigned_by=principal.id)
        db.add(row)
    row.duty = body.duty.value
    row.group_id = body.group_id
    row.can_authorize_recovery = body.can_authorize_recovery
    row.can_finalize = body.can_finalize
    audit.record(db, principal, "exam.staff_assign", "user", user.id, exam_id, body.model_dump(mode="json"))
    db.commit()
    return ok({"assigned": True})


@router.delete("/{exam_id}/staff/{user_id}", summary="Remove a staff assignment")
def staff_remove(
    exam_id: uuid.UUID, user_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    row = db.scalar(
        select(InvigilatorAssignment).where(
            InvigilatorAssignment.exam_id == exam_id, InvigilatorAssignment.user_id == user_id
        )
    )
    if row is None:
        raise not_found("Assignment")
    db.delete(row)
    audit.record(db, principal, "exam.staff_remove", "user", user_id, exam_id)
    db.commit()
    return ok({"removed": True})


# ----- extensions and exceptions -------------------------------------------


def _group_members(exam_id: uuid.UUID, group_id: uuid.UUID):  # type: ignore[no-untyped-def]
    """Subquery: the students of one group of an examination."""
    return select(ExaminationCandidate.user_id).where(
        ExaminationCandidate.exam_id == exam_id, ExaminationCandidate.group_id == group_id
    )


def _require_candidate(db: Session, exam_id: uuid.UUID, user_id: uuid.UUID) -> ExaminationCandidate:
    candidate = db.scalar(
        select(ExaminationCandidate).where(ExaminationCandidate.exam_id == exam_id, ExaminationCandidate.user_id == user_id)
    )
    if candidate is None:
        raise not_found("Student")
    return candidate


@router.get("/{exam_id}/extensions", summary="Additional-time allowances")
def extensions_list(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id)
    if not (access.can(Cap.MANAGE_EXAM) or access.can(Cap.MONITOR)):
        raise forbidden()
    stmt = (
        select(ExaminationExtension, User.full_name, StudentProfile.roll_number)
        .join(User, User.id == ExaminationExtension.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(ExaminationExtension.exam_id == exam_id)
        .order_by(ExaminationExtension.created_at)
    )
    if access.group_id:
        stmt = stmt.where(ExaminationExtension.user_id.in_(_group_members(exam_id, access.group_id)))
    rows = db.execute(stmt).all()
    return ok(
        [
            {"id": str(e.id), "user_id": str(e.user_id), "name": name, "roll_number": roll or "",
             "minutes": e.minutes, "reason": e.reason, "granted_by": str(e.granted_by), "created_at": iso(e.created_at)}
            for e, name, roll in rows
        ]
    )


@router.post("/{exam_id}/extensions", status_code=201, summary="Grant additional time to one student")
def extension_grant(
    exam_id: uuid.UUID, body: ExtensionIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    _require_candidate(db, exam_id, body.user_id)
    db.add(
        ExaminationExtension(
            exam_id=exam_id, user_id=body.user_id, minutes=body.minutes, reason=body.reason, granted_by=principal.id
        )
    )
    db.flush()
    changed = sessions.recompute_deadlines(db, access.exam, body.user_id)
    audit.record(db, principal, "exam.extension_granted", "user", body.user_id, exam_id, {"minutes": body.minutes, "reason": body.reason})
    db.commit()
    return ok({"granted": True, "sessions_updated": changed})


@router.get("/{exam_id}/preflight-exceptions", summary="Documented preflight waivers")
def exceptions_list(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id, Cap.MONITOR)
    stmt = (
        select(PreflightException, User.full_name, StudentProfile.roll_number)
        .join(User, User.id == PreflightException.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(PreflightException.exam_id == exam_id)
        .order_by(PreflightException.created_at)
    )
    if access.group_id:
        stmt = stmt.where(PreflightException.user_id.in_(_group_members(exam_id, access.group_id)))
    return ok(
        [
            {"id": str(e.id), "user_id": str(e.user_id), "name": name, "roll_number": roll or "",
             "check_key": e.check_key, "reason": e.reason, "granted_by": str(e.granted_by), "created_at": iso(e.created_at)}
            for e, name, roll in db.execute(stmt).all()
        ]
    )


@router.post("/{exam_id}/preflight-exceptions", status_code=201, summary="Waive one mandatory check for one student")
def exception_grant(
    exam_id: uuid.UUID, body: ExceptionIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    """A waiver applies to one student and one check. It never relaxes the policy for others."""
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    _require_candidate(db, exam_id, body.user_id)
    if body.check_key not in policy_service.CLIENT_CHECKS:
        raise bad_request("CHECK_NOT_WAIVABLE", "Only client-side checks can be waived")
    exists = db.scalar(
        select(PreflightException.id).where(
            PreflightException.exam_id == exam_id,
            PreflightException.user_id == body.user_id,
            PreflightException.check_key == body.check_key,
        )
    )
    if not exists:
        db.add(
            PreflightException(
                exam_id=exam_id, user_id=body.user_id, check_key=body.check_key, reason=body.reason, granted_by=principal.id
            )
        )
    audit.record(db, principal, "exam.preflight_exception", "user", body.user_id, exam_id, {"check": body.check_key, "reason": body.reason})
    db.commit()
    return ok({"granted": True})


# ----- question assignment --------------------------------------------------


@router.get("/{exam_id}/assignment-preview", summary="Questions a student will receive")
def assignment_preview(
    exam_id: uuid.UUID, user_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    candidate = _require_candidate(db, exam_id, user_id)
    stored = assignment.assigned_questions(db, exam_id, user_id)
    questions = assignment.preview(access.exam, candidate, db)
    return ok(
        {
            "stored": bool(stored),
            "mode": access.exam.question_mode,
            "assigned_set": candidate.assigned_set,
            "questions": [{"id": str(q.id), "title": q.title, "marks": q.marks, "set_label": q.set_label} for q in questions],
        }
    )


@router.put("/{exam_id}/assignments/{user_id}", summary="Assign specific questions to one student")
def assignment_set(
    exam_id: uuid.UUID,
    user_id: uuid.UUID,
    body: AssignmentIn,
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    exam = access.exam
    if exam.question_mode != QuestionMode.INDIVIDUAL.value:
        raise conflict("NOT_INDIVIDUAL_MODE", "Individual assignment requires the INDIVIDUAL question mode")
    if exam.status not in (ExamStatus.DRAFT.value, ExamStatus.PUBLISHED.value):
        raise conflict("EXAM_STARTED", "Assignments cannot change after the start")
    _require_candidate(db, exam_id, user_id)
    valid = set(db.scalars(select(ExaminationQuestion.id).where(ExaminationQuestion.exam_id == exam_id)).all())
    if len(set(body.question_ids)) != len(body.question_ids) or not set(body.question_ids) <= valid:
        raise bad_request("QUESTIONS_INVALID", "The list contains duplicate or unknown questions")
    for row in db.scalars(
        select(QuestionAssignment).where(QuestionAssignment.exam_id == exam_id, QuestionAssignment.user_id == user_id)
    ).all():
        db.delete(row)
    db.flush()
    for index, question_id in enumerate(body.question_ids, start=1):
        db.add(QuestionAssignment(exam_id=exam_id, user_id=user_id, question_id=question_id, position=index, method="MANUAL"))
    audit.record(db, principal, "exam.assignment_set", "user", user_id, exam_id, {"questions": [str(q) for q in body.question_ids]})
    db.commit()
    return ok({"assigned": len(body.question_ids)})


# ----- announcements and assistance ----------------------------------------


@router.get("/{exam_id}/announcements", summary="Announcements sent to the whole examination")
def announcements_list(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id, Cap.MONITOR)
    stmt = (
        select(Announcement, User.full_name)
        .join(User, User.id == Announcement.sender_id)
        .where(Announcement.exam_id == exam_id)
        .order_by(Announcement.created_at.desc())
        .limit(200)
    )
    if access.group_id:
        # Staff limited to a group see what their group's students could see: announcements for
        # everyone or for their group, and personal messages to students of their group.
        own_sessions = select(ExaminationSession.id).where(
            ExaminationSession.exam_id == exam_id, ExaminationSession.group_id == access.group_id
        )
        stmt = stmt.where(
            or_(
                and_(Announcement.target_session_id.is_(None), Announcement.target_group_id.is_(None)),
                Announcement.target_group_id == access.group_id,
                Announcement.target_session_id.in_(own_sessions),
            )
        )
    return ok(
        [
            {"id": str(a.id), "kind": a.kind, "body": a.body, "sender": sender, "created_at": iso(a.created_at),
             "target_session_id": str(a.target_session_id) if a.target_session_id else None,
             "target_group_id": str(a.target_group_id) if a.target_group_id else None}
            for a, sender in db.execute(stmt).all()
        ]
    )


@router.post("/{exam_id}/announcements", status_code=201, summary="Send an announcement to every student")
def announce(
    exam_id: uuid.UUID, body: AnnouncementIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.ANNOUNCE)
    row = Announcement(
        exam_id=exam_id, sender_id=principal.id, kind=AnnouncementKind.ANNOUNCEMENT.value, body=body.body.strip(),
        # Staff limited to one group can address only that group.
        target_group_id=access.group_id,
    )
    db.add(row)
    audit.record(db, principal, "exam.announcement", "examination", exam_id, exam_id, {"length": len(body.body)})
    db.commit()
    message = {"type": "announcement", "id": str(row.id), "kind": row.kind, "body": row.body, "created_at": iso(row.created_at)}
    stmt = select(ExaminationSession.id).where(ExaminationSession.exam_id == exam_id)
    if access.group_id:
        stmt = stmt.where(ExaminationSession.group_id == access.group_id)
    for session_id in db.scalars(stmt).all():
        hub.publish(session_topic(session_id), message)
    return ok({"id": str(row.id), "created_at": iso(row.created_at)})


@router.get("/{exam_id}/assistance", summary="Assistance requests from students")
def assistance_list(
    exam_id: uuid.UUID,
    status: str = Query("", max_length=20),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.MONITOR)
    stmt = (
        select(AssistanceRequest, User.full_name, StudentProfile.roll_number, ExaminationSession.group_id)
        .join(User, User.id == AssistanceRequest.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .join(ExaminationSession, ExaminationSession.id == AssistanceRequest.session_id)
        .where(AssistanceRequest.exam_id == exam_id)
        .order_by(AssistanceRequest.created_at.desc())
    )
    if status:
        stmt = stmt.where(AssistanceRequest.status == status)
    return ok(
        [
            {"id": str(r.id), "session_id": str(r.session_id), "name": name, "roll_number": roll or "",
             "message": r.message, "status": r.status, "created_at": iso(r.created_at),
             "response": r.response, "handled_at": iso(r.handled_at)}
            for r, name, roll, group in db.execute(stmt).all()
            if access.covers_group(group)
        ]
    )


@router.post("/{exam_id}/assistance/{request_id}/respond", summary="Acknowledge or resolve an assistance request")
def assistance_respond(
    exam_id: uuid.UUID,
    request_id: uuid.UUID,
    body: AssistanceReplyIn,
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.MONITOR)
    row = db.get(AssistanceRequest, request_id)
    if row is None or row.exam_id != exam_id:
        raise not_found("Assistance request")
    requester = db.get(ExaminationSession, row.session_id)
    access.require_group(requester.group_id if requester else None)
    row.status = AssistanceStatus(body.status).value
    row.response = body.response.strip()
    row.handled_by = principal.id
    row.handled_at = utcnow()
    audit.record(db, principal, "assistance.respond", "assistance_request", row.id, exam_id, {"status": body.status})
    db.commit()
    hub.publish(
        session_topic(row.session_id),
        {"type": "assistance", "id": str(row.id), "status": row.status, "response": row.response},
    )
    asker = db.get(ExaminationSession, row.session_id)
    hub.publish(
        monitor_topic(exam_id),
        {"type": "assistance", "id": str(row.id), "status": row.status, "session_id": str(row.session_id),
         "group_id": str(asker.group_id) if asker and asker.group_id else None},
    )
    return ok({"id": str(row.id), "status": row.status})


@router.get("/{exam_id}/audit", summary="Audit trail for this examination")
def exam_audit(
    exam_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    exam_access(db, principal, exam_id, Cap.VIEW_AUDIT)
    total = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.exam_id == exam_id)) or 0
    rows = db.execute(
        select(AuditLog, User.full_name, User.email)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.exam_id == exam_id)
        .order_by(AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ok(
        [
            {"id": r.id, "occurred_at": iso(r.occurred_at), "actor_id": str(r.actor_id) if r.actor_id else None,
             "actor_name": name or ("System" if r.actor_id is None else ""), "actor_email": email or "",
             "actor_roles": r.actor_roles, "action": r.action, "object_type": r.object_type,
             "object_id": r.object_id, "details": r.details}
            for r, name, email in rows
        ],
        page=page, page_size=page_size, total=int(total),
    )
