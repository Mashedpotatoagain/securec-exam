"""Users, courses, institution settings, audit log and data deletion."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, bad_request, conflict, forbidden, not_found
from app.core.util import iso, ok, random_code
from app.db import get_db
from app.enums import ExamStatus, Role
from app.models import (
    AuditLog,
    Course,
    CourseEnrollment,
    Examination,
    InstitutionSetting,
    RoleModel,
    StudentProfile,
    User,
)
from app.security.deps import Principal, require_admin, require_instructor, require_staff
from app.security.passwords import hash_secret, validate_password_strength
from app.security.permissions import Cap, exam_access
from app.services import audit, auth, institution, jobs, retention

router = APIRouter(tags=["administration"])

STAFF_ROLE_VALUES = {Role.SYSTEM_ADMIN, Role.INSTRUCTOR, Role.INVIGILATOR, Role.TEACHING_ASSISTANT}
_EMAIL = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"

SETTING_DEFAULTS = institution.SETTING_DEFAULTS


class UserIn(BaseModel):
    email: str = Field(max_length=320, pattern=_EMAIL)
    full_name: str = Field(min_length=1, max_length=200)
    roles: list[Role] = Field(min_length=1)
    password: str | None = Field(default=None, max_length=256)


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    roles: list[Role] | None = None
    is_active: bool | None = None


class CourseIn(BaseModel):
    code: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")
    name: str = Field(min_length=1, max_length=200)
    semester: str | None = Field(default=None, max_length=60)


class CourseStaffIn(BaseModel):
    user_id: uuid.UUID


class SettingIn(BaseModel):
    value: Any


class DeletionIn(BaseModel):
    exam_id: uuid.UUID
    user_id: uuid.UUID | None = None
    scope: Literal["incident_data", "submission_data", "all"]
    reason: str = Field(min_length=10, max_length=1000)
    confirm: str = Field(description='Must be the literal text "DELETE"')


# ----- users ----------------------------------------------------------------


@router.get("/users", summary="User accounts")
def list_users(
    q: str = Query("", max_length=100),
    role: Role | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    principal: Principal = Depends(require_instructor),
    db: Session = Depends(get_db),
):
    stmt = select(User).outerjoin(StudentProfile, StudentProfile.user_id == User.id)
    count = select(func.count(func.distinct(User.id))).select_from(User).outerjoin(StudentProfile, StudentProfile.user_id == User.id)
    if not principal.is_admin:
        # Instructors can look up staff to assign; student records come through rosters.
        staff_only = User.roles.any(RoleModel.name != Role.STUDENT.value)
        stmt, count = stmt.where(staff_only), count.where(staff_only)
    if q.strip():
        needle = f"%{q.strip().lower()}%"
        match = or_(func.lower(User.email).like(needle), func.lower(User.full_name).like(needle), func.lower(StudentProfile.roll_number).like(needle))
        stmt, count = stmt.where(match), count.where(match)
    if role is not None:
        has_role = User.roles.any(name=role.value)
        stmt, count = stmt.where(has_role), count.where(has_role)
    rows = db.scalars(stmt.order_by(User.full_name).offset((page - 1) * page_size).limit(page_size)).unique().all()
    return ok([auth.serialize_user(u) for u in rows], page=page, page_size=page_size, total=int(db.scalar(count) or 0))


@router.post("/users", status_code=201, summary="Create a staff account")
def create_user(body: UserIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    if Role.STUDENT in body.roles:
        raise bad_request("USE_ROSTER", "Student accounts are created by importing a roster")
    temporary = None
    password = body.password
    if password:
        problem = validate_password_strength(password)
        if problem:
            raise bad_request("WEAK_PASSWORD", problem)
    elif not get_settings().oidc_enabled:
        # No single sign-on: issue a one-time password the user must change.
        temporary = random_code(16, 4) + "-a1"
        password = temporary
    user = auth.create_user(db, body.email, body.full_name, body.roles, password, must_change_password=bool(temporary))
    audit.record(db, principal, "user.create", "user", user.id, details={"email": user.email, "roles": [r.value for r in body.roles]})
    db.commit()
    data = auth.serialize_user(user)
    if temporary:
        data["temporary_password"] = temporary
    return ok(data)


@router.patch("/users/{user_id}", summary="Update a user's name, roles or active state")
def update_user(user_id: uuid.UUID, body: UserPatch, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("User")
    changes = body.model_dump(exclude_unset=True, mode="json")
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.roles is not None:
        if Role.STUDENT in body.roles and len(body.roles) > 1:
            raise bad_request("ROLE_CONFLICT", "A student account cannot also hold a staff role")
        if user.id == principal.id and Role.SYSTEM_ADMIN not in body.roles:
            raise conflict("SELF_DEMOTION", "You cannot remove your own administrator role")
        user.roles = [auth.get_role(db, role) for role in body.roles]
        auth.revoke_all_for_user(db, user.id)
    if body.is_active is not None:
        if user.id == principal.id and not body.is_active:
            raise conflict("SELF_DEACTIVATION", "You cannot deactivate your own account")
        user.is_active = body.is_active
        if not body.is_active:
            auth.revoke_all_for_user(db, user.id)
    audit.record(db, principal, "user.update", "user", user.id, details=changes)
    db.commit()
    return ok(auth.serialize_user(user))


@router.post("/users/{user_id}/reset-password", summary="Issue a one-time password")
def reset_password(user_id: uuid.UUID, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("User")
    if Role.STUDENT.value in user.role_names:
        raise bad_request("USE_CREDENTIALS", "Students sign in with examination credentials or institutional sign-in")
    temporary = random_code(16, 4) + "-a1"
    user.password_hash = hash_secret(temporary)
    user.must_change_password = True
    auth.revoke_all_for_user(db, user.id)
    audit.record(db, principal, "user.password_reset", "user", user.id)
    db.commit()
    return ok({"temporary_password": temporary})


# ----- courses --------------------------------------------------------------


def _course_out(db: Session, course: Course) -> dict[str, Any]:
    instructors = db.execute(
        select(User.id, User.full_name, User.email)
        .join(CourseEnrollment, CourseEnrollment.user_id == User.id)
        .where(CourseEnrollment.course_id == course.id, CourseEnrollment.course_role == "instructor")
    ).all()
    return {
        "id": str(course.id),
        "code": course.code,
        "name": course.name,
        "semester": course.semester,
        "is_archived": course.is_archived,
        "instructors": [{"id": str(i), "name": name, "email": email} for i, name, email in instructors],
    }


@router.get("/courses", summary="Courses")
def list_courses(principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    stmt = select(Course).order_by(Course.code)
    if not principal.is_admin:
        stmt = stmt.join(CourseEnrollment, CourseEnrollment.course_id == Course.id).where(
            CourseEnrollment.user_id == principal.id
        )
    return ok([_course_out(db, c) for c in db.scalars(stmt).unique().all()])


@router.post("/courses", status_code=201, summary="Create a course")
def create_course(body: CourseIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    code = body.code.strip().upper()
    if db.scalar(select(Course.id).where(Course.code == code)):
        raise conflict("COURSE_EXISTS", "A course with this code already exists")
    course = Course(code=code, name=body.name.strip(), semester=body.semester, created_by=principal.id)
    db.add(course)
    db.flush()
    audit.record(db, principal, "course.create", "course", course.id, details={"code": code})
    db.commit()
    return ok(_course_out(db, course))


@router.post("/courses/{course_id}/instructors", summary="Assign an instructor to a course")
def assign_instructor(
    course_id: uuid.UUID, body: CourseStaffIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
):
    course = db.get(Course, course_id)
    user = db.get(User, body.user_id)
    if course is None:
        raise not_found("Course")
    if user is None or Role.INSTRUCTOR.value not in user.role_names:
        raise bad_request("NOT_AN_INSTRUCTOR", "This user does not hold the instructor role")
    row = db.scalar(
        select(CourseEnrollment).where(CourseEnrollment.course_id == course_id, CourseEnrollment.user_id == user.id)
    )
    if row is None:
        db.add(CourseEnrollment(course_id=course_id, user_id=user.id, course_role="instructor"))
    else:
        row.course_role = "instructor"
    audit.record(db, principal, "course.instructor_assigned", "course", course.id, details={"user_id": str(user.id)})
    db.commit()
    return ok(_course_out(db, course))


@router.delete("/courses/{course_id}/instructors/{user_id}", summary="Remove an instructor from a course")
def remove_instructor(
    course_id: uuid.UUID, user_id: uuid.UUID, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
):
    row = db.scalar(
        select(CourseEnrollment).where(
            CourseEnrollment.course_id == course_id,
            CourseEnrollment.user_id == user_id,
            CourseEnrollment.course_role == "instructor",
        )
    )
    if row is None:
        raise not_found("Assignment")
    db.delete(row)
    audit.record(db, principal, "course.instructor_removed", "course", course_id, details={"user_id": str(user_id)})
    db.commit()
    return ok({"removed": True})


# ----- settings, audit, system ---------------------------------------------


@router.get("/settings", summary="Institution settings")
def get_institution_settings(principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    stored = institution.stored(db)
    values = institution.effective(db)
    return ok(
        [
            {"key": key, "value": values[key], "description": description, "overridden": key in stored}
            for key, (_default, description) in SETTING_DEFAULTS.items()
        ]
    )


@router.put("/settings/{key}", summary="Change an institution setting")
def put_institution_setting(
    key: str, body: SettingIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)
):
    if key not in SETTING_DEFAULTS:
        raise not_found("Setting")
    if key.endswith("_days"):
        if not isinstance(body.value, int) or not 1 <= body.value <= 3650:
            raise bad_request("VALUE_INVALID", "Enter a number of days between 1 and 3650")
    elif not isinstance(body.value, str) or len(body.value) > 2000:
        raise bad_request("VALUE_INVALID", "Enter text of at most 2000 characters")
    elif key == "privacy_notice_url" and body.value.strip() and not body.value.strip().lower().startswith("https://"):
        # The student application shows this as a link.
        raise bad_request("VALUE_INVALID", "Enter an address that starts with https://")
    row = db.get(InstitutionSetting, key)
    if row is None:
        row = InstitutionSetting(key=key, value=body.value, description=SETTING_DEFAULTS[key][1])
        db.add(row)
    row.value = body.value
    row.updated_by = principal.id
    audit.record(db, principal, "settings.update", "setting", key, details={"value": body.value})
    db.commit()
    return ok({"key": key, "value": row.value})


@router.get("/audit-logs", summary="System audit log")
def audit_logs(
    action: str = Query("", max_length=80),
    actor_id: uuid.UUID | None = None,
    exam_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt, count = select(AuditLog), select(func.count()).select_from(AuditLog)
    if action:
        stmt, count = stmt.where(AuditLog.action.like(f"{action}%")), count.where(AuditLog.action.like(f"{action}%"))
    if actor_id:
        stmt, count = stmt.where(AuditLog.actor_id == actor_id), count.where(AuditLog.actor_id == actor_id)
    if exam_id:
        stmt, count = stmt.where(AuditLog.exam_id == exam_id), count.where(AuditLog.exam_id == exam_id)
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    actors = {
        u.id: u for u in db.scalars(select(User).where(User.id.in_({r.actor_id for r in rows if r.actor_id}))).all()
    }
    return ok(
        [
            {"id": r.id, "occurred_at": iso(r.occurred_at), "actor_id": str(r.actor_id) if r.actor_id else None,
             "actor_name": actors[r.actor_id].full_name if r.actor_id in actors else ("System" if r.actor_id is None else ""),
             "actor_email": actors[r.actor_id].email if r.actor_id in actors else "",
             "actor_roles": r.actor_roles, "action": r.action, "object_type": r.object_type, "object_id": r.object_id,
             "exam_id": str(r.exam_id) if r.exam_id else None, "ip_address": r.ip_address, "details": r.details}
            for r in rows
        ],
        page=page, page_size=page_size, total=int(db.scalar(count) or 0),
    )


@router.get("/admin/system", summary="System health for administrators")
def system_status(principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    env = get_settings()
    return ok(
        {
            "environment": env.env,
            "database": "postgresql" if not env.is_sqlite else "sqlite",
            "redis_configured": bool(env.redis_url),
            "oidc_enabled": env.oidc_enabled,
            "scheduler_enabled": env.run_scheduler,
            "queue_depth": jobs.queue_depth(db),
            "workers": jobs.worker_status(db),
            "production_problems": env.production_problems() if env.is_production else [],
        }
    )


@router.post("/admin/retention/run", summary="Apply retention periods now")
def run_retention(principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    report = retention.run(db)
    audit.record(db, principal, "retention.run", details={"examinations": len(report["examinations"])})
    db.commit()
    return ok(report)


@router.post("/admin/data-deletion", summary="Delete examination data for an examination or one student")
def data_deletion(body: DeletionIn, principal: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    """Irreversible. Applies to finished examinations only and is audited."""
    if body.confirm != "DELETE":
        raise bad_request("CONFIRMATION_REQUIRED", 'Type DELETE in the "confirm" field to proceed')
    exam = db.get(Examination, body.exam_id)
    if exam is None:
        raise not_found("Examination")
    if exam.status not in (ExamStatus.ENDED.value, ExamStatus.CANCELLED.value):
        raise conflict("EXAM_NOT_FINISHED", "Data can be deleted only after the examination has ended")
    removed: dict[str, Any] = {}
    if body.scope in ("incident_data", "all"):
        removed["incident_data"] = retention.purge_incident_data(db, exam.id, body.user_id)
    if body.scope in ("submission_data", "all"):
        removed["submission_data"] = retention.purge_submission_data(db, exam.id, body.user_id)
    audit.record(
        db, principal, "data.deletion", "examination", exam.id, exam.id,
        {"scope": body.scope, "user_id": str(body.user_id) if body.user_id else None, "reason": body.reason, "removed": removed},
    )
    db.commit()
    return ok(removed)


@router.get("/exams/{exam_id}/workers", summary="Execution worker availability")
def exam_workers(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id)
    if not (access.can(Cap.MONITOR) or access.can(Cap.MANAGE_EXAM)):
        raise forbidden()
    return ok({"queue_depth": jobs.queue_depth(db), "workers": jobs.worker_status(db)})


__all__ = ["router", "ApiError"]
