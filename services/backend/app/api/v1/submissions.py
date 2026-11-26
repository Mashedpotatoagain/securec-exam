"""Submission viewing, download, export, evaluation and similarity (staff)."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import paginate
from app.core.errors import bad_request, forbidden, not_found
from app.core.util import iso, ok, safe_filename
from app.db import get_db
from app.models import (
    CompilationJob,
    Course,
    ExaminationGroup,
    ExaminationQuestion,
    SimilarityReport,
    Submission,
    SubmissionFile,
)
from app.security.deps import Principal, require_staff
from app.security.permissions import Cap, ExamAccess, exam_access
from app.services import audit, exports, jobs, similarity

router = APIRouter(tags=["submissions"])


class EvaluateIn(BaseModel):
    marks_awarded: float | None = Field(default=None, ge=0, le=1000)
    # Omit to leave the existing notes unchanged.
    notes: str | None = Field(default=None, max_length=4000)


class SimilarityIn(BaseModel):
    question_id: uuid.UUID
    threshold: float = Field(default=similarity.DEFAULT_THRESHOLD, ge=0.1, le=1.0)


def _download(data: bytes, filename: str, media_type: str) -> Response:
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_filename(filename, "download")}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _group_scope(db: Session, access: ExamAccess, group_id: uuid.UUID | None) -> str | None:
    """Resolve the group name a caller may see. ``None`` means every group."""
    effective = access.group_id or group_id
    if access.group_id and group_id and group_id != access.group_id:
        raise forbidden("OUTSIDE_ASSIGNED_GROUP", "You are assigned to a different group")
    if effective is None:
        return None
    group = db.get(ExaminationGroup, effective)
    if group is None or group.exam_id != access.exam.id:
        raise not_found("Group")
    return group.name


def _file_access(db: Session, principal: Principal, file_id: uuid.UUID, cap: Cap) -> tuple[SubmissionFile, Submission, ExamAccess]:
    file = db.get(SubmissionFile, file_id)
    if file is None:
        raise not_found("Submission file")
    submission = db.get(Submission, file.submission_id)
    assert submission is not None
    access = exam_access(db, principal, submission.exam_id, cap)
    if access.group_id:
        group = db.get(ExaminationGroup, access.group_id)
        if group is None or group.name != submission.group_name:
            raise forbidden("OUTSIDE_ASSIGNED_GROUP", "This student is outside your assigned group")
    return file, submission, access


@router.get("/exams/{exam_id}/submissions", summary="Submission table: one row per submitted file")
def list_submissions(
    exam_id: uuid.UUID,
    q: str = Query("", max_length=100),
    group_id: uuid.UUID | None = None,
    question: str = Query("", max_length=20),
    compile_status: str = Query("", max_length=30),
    submission_type: str = Query("", max_length=30),
    include_superseded: bool = False,
    sort: str = "roll_number",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=1000),
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.VIEW_SUBMISSIONS)
    group_name = _group_scope(db, access, group_id)
    stmt = select(Submission).where(Submission.exam_id == exam_id)
    if not include_superseded:
        stmt = stmt.where(Submission.is_current.is_(True))
    if group_name is not None:
        stmt = stmt.where(Submission.group_name == group_name)
    rows: list[dict[str, Any]] = []
    for submission in db.scalars(stmt).all():
        for file in submission.files:
            rows.append(
                {
                    "file_id": str(file.id),
                    "submission_id": str(submission.id),
                    "session_id": str(submission.session_id),
                    "user_id": str(submission.user_id),
                    "submitted_at": iso(submission.submitted_at),
                    "name": submission.student_name,
                    "roll_number": submission.roll_number,
                    "email": submission.email,
                    "group": submission.group_name,
                    "section": submission.section,
                    "question": file.question_label,
                    "question_title": file.question_title,
                    "size_bytes": file.size_bytes,
                    "sha256": file.sha256,
                    "compile_status": file.compile_status,
                    "tests_passed": file.tests_passed,
                    "tests_total": file.tests_total,
                    "submission_type": submission.submission_type,
                    "is_current": submission.is_current,
                    "termination_reason": submission.termination_reason,
                    "revision_verified": file.revision_verified,
                    "marks_awarded": file.marks_awarded,
                    "evaluator_notes": file.evaluator_notes,
                    "receipt_code": submission.receipt_code,
                }
            )
    needle = q.strip().lower()
    if needle:
        rows = [r for r in rows if needle in r["name"].lower() or needle in r["roll_number"].lower() or needle in r["email"].lower()]
    if question:
        rows = [r for r in rows if r["question"] == question]
    if compile_status:
        rows = [r for r in rows if r["compile_status"] == compile_status]
    if submission_type:
        rows = [r for r in rows if r["submission_type"] == submission_type]
    key = sort if rows and sort in rows[0] else "roll_number"
    rows.sort(key=lambda r: (r.get(key) is None, r.get(key) if r.get(key) is not None else "", r["question"]), reverse=order == "desc")
    items, meta = paginate(rows, page, page_size)
    return ok(items, **meta)


@router.get("/submission-files/{file_id}", summary="View the source of one submitted file (audited)")
def view_file(file_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    file, submission, access = _file_access(db, principal, file_id, Cap.VIEW_SUBMISSIONS)
    evaluation = db.scalar(
        select(CompilationJob)
        .where(CompilationJob.submission_file_id == file.id)
        .order_by(CompilationJob.created_at.desc())
        .limit(1)
    )
    audit.record(
        db, principal, "submission.viewed", "submission_file", file.id, submission.exam_id,
        {"student_id": str(submission.user_id), "question": file.question_label},
    )
    db.commit()
    return ok(
        {
            "file_id": str(file.id),
            "submission_id": str(submission.id),
            "student": {"name": submission.student_name, "roll_number": submission.roll_number, "group": submission.group_name},
            "question": file.question_label,
            "question_title": file.question_title,
            "filename": file.filename,
            "source": file.source,
            "sha256": file.sha256,
            "size_bytes": file.size_bytes,
            "compile_status": file.compile_status,
            "tests_passed": file.tests_passed,
            "tests_total": file.tests_total,
            "revision_verified": file.revision_verified,
            "marks_awarded": file.marks_awarded,
            "evaluator_notes": file.evaluator_notes,
            "submitted_at": iso(submission.submitted_at),
            "submission_type": submission.submission_type,
            "termination_reason": submission.termination_reason,
            "evaluation": jobs.staff_view(db, evaluation) if evaluation else None,
            "can_evaluate": access.can(Cap.EVALUATE),
        }
    )


@router.get("/submission-files/{file_id}/download", summary="Download one submitted .c file (audited)")
def download_file(file_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    file, submission, _ = _file_access(db, principal, file_id, Cap.EXPORT_SUBMISSIONS)
    audit.record(
        db, principal, "submission.downloaded", "submission_file", file.id, submission.exam_id,
        {"student_id": str(submission.user_id), "question": file.question_label},
    )
    db.commit()
    name = f"{safe_filename(submission.roll_number, 'student')}_{file.filename}"
    return _download(file.source.encode("utf-8"), name, "text/x-c; charset=utf-8")


@router.put("/submission-files/{file_id}/evaluation", summary="Record marks and notes for a submitted file")
def evaluate_file(
    file_id: uuid.UUID, body: EvaluateIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    file, submission, _ = _file_access(db, principal, file_id, Cap.EVALUATE)
    question = db.get(ExaminationQuestion, file.question_id)
    if body.marks_awarded is not None and question is not None and question.marks and body.marks_awarded > question.marks:
        raise bad_request("MARKS_EXCEED_MAXIMUM", f"This question carries {question.marks} marks")
    if "marks_awarded" in body.model_fields_set:
        file.marks_awarded = body.marks_awarded
    if body.notes is not None:
        file.evaluator_notes = body.notes.strip()
    file.evaluated_by = principal.id
    audit.record(
        db, principal, "submission.evaluated", "submission_file", file.id, submission.exam_id,
        {"student_id": str(submission.user_id), "marks": body.marks_awarded},
    )
    db.commit()
    return ok({"file_id": str(file.id), "marks_awarded": file.marks_awarded, "evaluator_notes": file.evaluator_notes})


# ----- exports --------------------------------------------------------------


def _course_code(db: Session, access: ExamAccess) -> str:
    course = db.get(Course, access.exam.course_id)
    return course.code if course else "COURSE"


@router.get("/exports/exams/{exam_id}/zip", summary="ZIP of submissions: whole examination, one group, or one student")
def export_zip(
    exam_id: uuid.UUID,
    group_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    principal: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
):
    access = exam_access(db, principal, exam_id, Cap.EXPORT_SUBMISSIONS)
    group_name = _group_scope(db, access, group_id)
    items = exports.current_submissions(db, exam_id, group_name, user_id)
    if not items:
        raise not_found("Submissions")
    code = _course_code(db, access)
    data = exports.build_zip(access.exam, code, items, include_summary=user_id is None)
    scope = "student" if user_id else ("group" if group_name is not None else "all")
    audit.record(
        db, principal, "export.zip", "examination", exam_id, exam_id,
        {"scope": scope, "group": group_name, "user_id": str(user_id) if user_id else None, "submissions": len(items)},
    )
    db.commit()
    suffix = items[0].roll_number if user_id else (f"Group_{group_name}" if group_name is not None else "all")
    return _download(data, f"{exports.archive_root(access.exam, code)}_{suffix}.zip", "application/zip")


@router.get("/exports/exams/{exam_id}/summary.csv", summary="CSV summary of submissions")
def export_csv(
    exam_id: uuid.UUID, group_id: uuid.UUID | None = None, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.EXPORT_SUBMISSIONS)
    rows = exports.summary_rows(exports.current_submissions(db, exam_id, _group_scope(db, access, group_id)))
    audit.record(db, principal, "export.csv", "examination", exam_id, exam_id, {"rows": len(rows)})
    db.commit()
    name = f"{exports.archive_root(access.exam, _course_code(db, access))}_summary.csv"
    return _download(exports.summary_csv(rows), name, "text/csv; charset=utf-8")


@router.get("/exports/exams/{exam_id}/summary.xlsx", summary="XLSX summary of submissions")
def export_xlsx(
    exam_id: uuid.UUID, group_id: uuid.UUID | None = None, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    access = exam_access(db, principal, exam_id, Cap.EXPORT_SUBMISSIONS)
    rows = exports.summary_rows(exports.current_submissions(db, exam_id, _group_scope(db, access, group_id)))
    audit.record(db, principal, "export.xlsx", "examination", exam_id, exam_id, {"rows": len(rows)})
    db.commit()
    name = f"{exports.archive_root(access.exam, _course_code(db, access))}_summary.xlsx"
    return _download(
        exports.summary_xlsx(rows, access.exam.name), name,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/exports/exams/{exam_id}/incidents.csv", summary="Incident report (separately authorised)")
def export_incidents(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    access = exam_access(db, principal, exam_id, Cap.EXPORT_INCIDENTS)
    data = exports.incidents_csv(db, exam_id)
    audit.record(db, principal, "export.incidents", "examination", exam_id, exam_id)
    db.commit()
    name = f"{exports.archive_root(access.exam, _course_code(db, access))}_incidents.csv"
    return _download(data, name, "text/csv; charset=utf-8")


# ----- similarity -----------------------------------------------------------


def _report_out(report: SimilarityReport, include_pairs: bool) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(report.id),
        "question_id": str(report.question_id),
        "created_at": iso(report.created_at),
        "params": report.params,
        "submission_count": report.submission_count,
        "pair_count": len(report.pairs),
        "notes": report.notes,
    }
    if include_pairs:
        data["pairs"] = [
            {"id": str(p.id), "file_a_id": str(p.file_a_id), "file_b_id": str(p.file_b_id), "roll_a": p.roll_a,
             "roll_b": p.roll_b, "score": p.score, "regions": p.regions, "reliable": p.reliable}
            for p in report.pairs
        ]
    return data


@router.post("/exams/{exam_id}/similarity", status_code=201, summary="Run similarity analysis for one question")
def run_similarity(
    exam_id: uuid.UUID, body: SimilarityIn, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)
):
    """Produces candidate pairs for human review. No penalty follows from a score."""
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    question = db.get(ExaminationQuestion, body.question_id)
    if question is None or question.exam_id != exam_id:
        raise not_found("Question")
    report = similarity.run_for_question(db, exam_id, question, principal.id, body.threshold)
    audit.record(db, principal, "similarity.run", "question", question.id, exam_id, {"pairs": len(report.pairs)})
    db.commit()
    return ok(_report_out(report, include_pairs=True))


@router.get("/exams/{exam_id}/similarity", summary="Similarity reports of an examination")
def list_similarity(exam_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    exam_access(db, principal, exam_id, Cap.MANAGE_EXAM)
    reports = db.scalars(
        select(SimilarityReport).where(SimilarityReport.exam_id == exam_id).order_by(SimilarityReport.created_at.desc())
    ).all()
    return ok([_report_out(r, include_pairs=False) for r in reports])


@router.get("/similarity/{report_id}", summary="One similarity report with its candidate pairs")
def get_similarity(report_id: uuid.UUID, principal: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    report = db.get(SimilarityReport, report_id)
    if report is None:
        raise not_found("Report")
    exam_access(db, principal, report.exam_id, Cap.MANAGE_EXAM)
    return ok(_report_out(report, include_pairs=True))
