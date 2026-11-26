"""Examination-scoped authorisation.

A staff member's rights on an examination come from one of:

* being a system administrator;
* being the examination's creator, or an instructor enrolled on its course;
* an explicit staff assignment (co-instructor, invigilator, teaching assistant),
  optionally limited to one student group.

Students never reach these checks; their access is tied to their own session.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import forbidden, not_found
from app.enums import Role, StaffDuty
from app.models import CourseEnrollment, Examination, InvigilatorAssignment
from app.security.deps import Principal


class Cap(StrEnum):
    MANAGE_EXAM = "MANAGE_EXAM"
    VIEW_QUESTIONS = "VIEW_QUESTIONS"
    MONITOR = "MONITOR"
    VIEW_CODE = "VIEW_CODE"
    REVIEW_INCIDENTS = "REVIEW_INCIDENTS"
    ANNOUNCE = "ANNOUNCE"
    SUSPEND = "SUSPEND"
    AUTHORIZE_RECOVERY = "AUTHORIZE_RECOVERY"
    FINALIZE = "FINALIZE"
    REINSTATE = "REINSTATE"
    VIEW_SUBMISSIONS = "VIEW_SUBMISSIONS"
    EVALUATE = "EVALUATE"
    EXPORT_SUBMISSIONS = "EXPORT_SUBMISSIONS"
    EXPORT_INCIDENTS = "EXPORT_INCIDENTS"
    VIEW_AUDIT = "VIEW_AUDIT"


ALL_CAPS = frozenset(Cap)

INVIGILATOR_CAPS = frozenset(
    {Cap.MONITOR, Cap.VIEW_CODE, Cap.REVIEW_INCIDENTS, Cap.ANNOUNCE, Cap.SUSPEND}
)

# Teaching assistants see submissions and results. They do not see monitoring
# records, incidents or live code.
TEACHING_ASSISTANT_CAPS = frozenset(
    {Cap.VIEW_SUBMISSIONS, Cap.EVALUATE, Cap.EXPORT_SUBMISSIONS, Cap.VIEW_QUESTIONS}
)


@dataclass
class ExamAccess:
    exam: Examination
    caps: frozenset[Cap] = field(default_factory=frozenset)
    # When set, the holder may only see this group's students.
    group_id: uuid.UUID | None = None

    def can(self, cap: Cap) -> bool:
        return cap in self.caps

    def require(self, cap: Cap) -> ExamAccess:
        if cap not in self.caps:
            raise forbidden()
        return self

    def covers_group(self, group_id: uuid.UUID | None) -> bool:
        return self.group_id is None or self.group_id == group_id

    def require_group(self, group_id: uuid.UUID | None) -> None:
        if not self.covers_group(group_id):
            raise forbidden("OUTSIDE_ASSIGNED_GROUP", "This student is outside your assigned group")


def resolve_exam_access(db: Session, principal: Principal, exam: Examination) -> ExamAccess:
    if principal.is_admin:
        return ExamAccess(exam, ALL_CAPS)

    if principal.has(Role.INSTRUCTOR):
        if exam.created_by == principal.id:
            return ExamAccess(exam, ALL_CAPS)
        enrolled = db.scalar(
            select(CourseEnrollment.id).where(
                CourseEnrollment.course_id == exam.course_id,
                CourseEnrollment.user_id == principal.id,
                CourseEnrollment.course_role == "instructor",
            )
        )
        if enrolled:
            return ExamAccess(exam, ALL_CAPS)

    assignment = db.scalar(
        select(InvigilatorAssignment).where(
            InvigilatorAssignment.exam_id == exam.id,
            InvigilatorAssignment.user_id == principal.id,
        )
    )
    if assignment is None or not principal.is_staff:
        return ExamAccess(exam, frozenset())

    if assignment.duty == StaffDuty.CO_INSTRUCTOR.value and principal.has(Role.INSTRUCTOR):
        return ExamAccess(exam, ALL_CAPS)
    if assignment.duty == StaffDuty.TEACHING_ASSISTANT.value:
        return ExamAccess(exam, TEACHING_ASSISTANT_CAPS, assignment.group_id)

    caps = set(INVIGILATOR_CAPS)
    if assignment.can_authorize_recovery:
        caps.add(Cap.AUTHORIZE_RECOVERY)
    if assignment.can_finalize:
        caps.add(Cap.FINALIZE)
    return ExamAccess(exam, frozenset(caps), assignment.group_id)


def exam_access(
    db: Session, principal: Principal, exam_id: uuid.UUID, cap: Cap | None = None
) -> ExamAccess:
    """Load an examination and the caller's rights on it.

    An examination the caller has no rights on is reported as not found, so
    identifiers cannot be probed.
    """
    exam = db.get(Examination, exam_id)
    if exam is None:
        raise not_found("Examination")
    access = resolve_exam_access(db, principal, exam)
    if not access.caps:
        raise not_found("Examination")
    if cap is not None:
        access.require(cap)
    return access
