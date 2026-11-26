"""Question and test-case management (staff only).

Students never reach these endpoints. Their paper comes from
``GET /sessions/{id}/paper``, which serialises sample cases only.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError, conflict, not_found
from app.core.util import ok
from app.db import get_db
from app.enums import ExamStatus, MatchMode, TestCaseKind
from app.models import ExaminationGroup, ExaminationQuestion, QuestionAssignment, TestCase
from app.security.deps import Principal, require_staff
from app.security.permissions import Cap, ExamAccess, exam_access
from app.services import audit
from app.services import policy as policy_service

router = APIRouter(tags=["questions"])


class QuestionIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=20000)
    input_format: str = Field(default="", max_length=5000)
    output_format: str = Field(default="", max_length=5000)
    constraints_text: str = Field(default="", max_length=5000)
    marks: int = Field(default=0, ge=0, le=1000)
    starter_code: str = Field(default="", max_length=20000)
    set_label: str | None = Field(default=None, max_length=40)
    group_id: uuid.UUID | None = None
    in_pool: bool = True
    position: int | None = Field(default=None, ge=0, le=1000)
    limits: dict[str, int] | None = None


class QuestionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=20000)
    input_format: str | None = Field(default=None, max_length=5000)
    output_format: str | None = Field(default=None, max_length=5000)
    constraints_text: str | None = Field(default=None, max_length=5000)
    marks: int | None = Field(default=None, ge=0, le=1000)
    starter_code: str | None = Field(default=None, max_length=20000)
    set_label: str | None = Field(default=None, max_length=40)
    group_id: uuid.UUID | None = None
    in_pool: bool | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    limits: dict[str, int] | None = None


class TestCaseIn(BaseModel):
    __test__ = False
    kind: TestCaseKind = TestCaseKind.SAMPLE
    stdin_text: str = Field(default="", max_length=65536)
    expected_stdout: str = Field(default="", max_length=65536)
    match_mode: MatchMode = MatchMode.WHITESPACE_NORMALIZED
    cpu_time_ms: int | None = Field(default=None, ge=100, le=10000)
    memory_kb: int | None = Field(default=None, ge=8192, le=524288)
    weight: int = Field(default=1, ge=0, le=100)
    explanation: str = Field(default="", max_length=2000)
    position: int | None = Field(default=None, ge=0, le=1000)


def case_out(case: TestCase) -> dict[str, Any]:
    return {
        "id": str(case.id),
        "position": case.position,
        "kind": case.kind,
        "stdin_text": case.stdin_text,
        "expected_stdout": case.expected_stdout,
        "match_mode": case.match_mode,
        "cpu_time_ms": case.cpu_time_ms,
        "memory_kb": case.memory_kb,
        "weight": case.weight,
        "explanation": case.explanation,
    }


def question_out(question: ExaminationQuestion, include_hidden: bool) -> dict[str, Any]:
    cases = [c for c in question.test_cases if include_hidden or c.kind == TestCaseKind.SAMPLE.value]
    return {
        "id": str(question.id),
        "exam_id": str(question.exam_id),
        "position": question.position,
        "title": question.title,
        "body": question.body,
        "input_format": question.input_format,
        "output_format": question.output_format,
        "constraints_text": question.constraints_text,
        "marks": question.marks,
        "starter_code": question.starter_code,
        "set_label": question.set_label,
        "group_id": str(question.group_id) if question.group_id else None,
        "in_pool": question.in_pool,
        "limits": question.limits,
        "test_cases": [case_out(c) for c in cases],
        "hidden_case_count": sum(1 for c in question.test_cases if c.kind == TestCaseKind.HIDDEN.value),
    }


def _question_access(db: Session, principal: Principal, question_id: uuid.UUID, cap: Cap) -> tuple[ExaminationQuestion, ExamAccess]:
    question = db.get(ExaminationQuestion, question_id)
    if question is None:
        raise not_found("Question")
    return question, exam_access(db, principal, question.exam_id, cap)


def _check_editable(db: Session, access: ExamAccess, question: ExaminationQuestion | None = None) -> None:
    """Questions freeze once any student has been assigned them."""
    if access.exam.status in (ExamStatus.ENDED.value, ExamStatus.CANCELLED.value):
        raise conflict("EXAM_FINISHED", "A finished examination cannot be edited")
    if question is not None and access.exam.status in (ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value):
        assigned = db.scalar(
            select(func.count()).select_from(QuestionAssignment).where(QuestionAssignment.question_id == question.id)
        )
        if assigned:
            raise conflict("QUESTION_IN_USE", "This question has been issued to students and cannot be changed")


def _validate(db: Session, exam_id: uuid.UUID, limits: dict[str, int] | None, group_id: uuid.UUID | None) -> None:
    if limits:
        problems = policy_service.validate_limits(limits)
        if problems:
            raise ApiError(422, "LIMITS_INVALID", "The limits are not valid", problems)
    if group_id:
        group = db.get(ExaminationGroup, group_id)
        if group is None or group.exam_id != exam_id:
            raise not_found("Group")


@router.get("/exams/{exam_id}/questions", summary="Questions of an examination")
def list_questions(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id)
    if not (access.can(Cap.MANAGE_EXAM) or access.can(Cap.VIEW_QUESTIONS)):
        # Invigilators do not need the paper; they see it only if granted.
        raise not_found("Examination")
    questions = db.scalars(
        select(ExaminationQuestion).where(ExaminationQuestion.exam_id == exam_id).order_by(ExaminationQuestion.position)
    ).all()
    # Hidden test definitions are for those who manage the examination.
    return ok([question_out(q, include_hidden=access.can(Cap.MANAGE_EXAM)) for q in questions])


@router.post("/exams/{exam_id}/questions", status_code=201, summary="Add a question")
def create_question(
    exam_id: uuid.UUID, body: QuestionIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    _check_editable(db, access)
    _validate(db, exam_id, body.limits, body.group_id)
    position = body.position
    if position is None:
        last = db.scalar(select(func.max(ExaminationQuestion.position)).where(ExaminationQuestion.exam_id == exam_id))
        position = (last or 0) + 1
    question = ExaminationQuestion(exam_id=exam_id, **{**body.model_dump(exclude={"position"}), "position": position})
    db.add(question)
    db.flush()
    audit.record(db, principal, "question.create", "question", question.id, exam_id, {"title": question.title})
    db.commit()
    db.refresh(question)
    return ok(question_out(question, include_hidden=True))


@router.get("/questions/{question_id}", summary="One question")
def get_question(question_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    question, access = _question_access(db, principal, question_id, Cap.VIEW_QUESTIONS)
    return ok(question_out(question, include_hidden=access.can(Cap.MANAGE_EXAM)))


@router.patch("/questions/{question_id}", summary="Update a question")
def update_question(
    question_id: uuid.UUID, body: QuestionPatch, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    question, access = _question_access(db, principal, question_id, Cap.MANAGE_EXAM)
    _check_editable(db, access, question)
    changes = body.model_dump(exclude_unset=True)
    _validate(db, question.exam_id, changes.get("limits"), changes.get("group_id"))
    for key, value in changes.items():
        if value is None and key not in {"set_label", "group_id", "limits"}:
            continue
        setattr(question, key, value)
    audit.record(db, principal, "question.update", "question", question.id, question.exam_id, {"fields": sorted(changes)})
    db.commit()
    db.refresh(question)
    return ok(question_out(question, include_hidden=True))


@router.delete("/questions/{question_id}", summary="Delete a question")
def delete_question(question_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    question, access = _question_access(db, principal, question_id, Cap.MANAGE_EXAM)
    _check_editable(db, access, question)
    if access.exam.status != ExamStatus.DRAFT.value:
        assigned = db.scalar(
            select(func.count()).select_from(QuestionAssignment).where(QuestionAssignment.question_id == question.id)
        )
        if assigned:
            raise conflict("QUESTION_IN_USE", "This question has been issued to students and cannot be deleted")
    audit.record(db, principal, "question.delete", "question", question.id, question.exam_id, {"title": question.title})
    db.delete(question)
    db.commit()
    return ok({"deleted": True})


@router.post("/questions/{question_id}/test-cases", status_code=201, summary="Add a test case")
def create_case(
    question_id: uuid.UUID, body: TestCaseIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    question, access = _question_access(db, principal, question_id, Cap.MANAGE_EXAM)
    _check_editable(db, access)
    position = body.position if body.position is not None else len(question.test_cases) + 1
    case = TestCase(
        question_id=question.id,
        position=position,
        kind=body.kind.value,
        stdin_text=body.stdin_text,
        expected_stdout=body.expected_stdout,
        match_mode=body.match_mode.value,
        cpu_time_ms=body.cpu_time_ms,
        memory_kb=body.memory_kb,
        weight=body.weight,
        explanation=body.explanation,
    )
    db.add(case)
    audit.record(db, principal, "test_case.create", "question", question.id, question.exam_id, {"kind": case.kind})
    db.commit()
    return ok(case_out(case))


@router.put("/test-cases/{case_id}", summary="Replace a test case")
def update_case(
    case_id: uuid.UUID, body: TestCaseIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    case = db.get(TestCase, case_id)
    if case is None:
        raise not_found("Test case")
    question, access = _question_access(db, principal, case.question_id, Cap.MANAGE_EXAM)
    _check_editable(db, access)
    for key, value in body.model_dump(exclude={"position"}).items():
        setattr(case, key, value.value if isinstance(value, (TestCaseKind, MatchMode)) else value)
    if body.position is not None:
        case.position = body.position
    audit.record(db, principal, "test_case.update", "question", question.id, question.exam_id)
    db.commit()
    return ok(case_out(case))


@router.delete("/test-cases/{case_id}", summary="Delete a test case")
def delete_case(case_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    case = db.get(TestCase, case_id)
    if case is None:
        raise not_found("Test case")
    question, access = _question_access(db, principal, case.question_id, Cap.MANAGE_EXAM)
    _check_editable(db, access)
    db.delete(case)
    audit.record(db, principal, "test_case.delete", "question", question.id, question.exam_id)
    db.commit()
    return ok({"deleted": True})
