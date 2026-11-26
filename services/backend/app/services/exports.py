"""Submission exports: ZIP archives, CSV and XLSX summaries, incident report.

Archive member names are built only from sanitised components, so no value
from the roster or from a student can produce a path outside the archive root.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
import zipfile
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.util import iso, safe_filename
from app.models import (
    Examination,
    ExaminationSession,
    SecurityIncident,
    StudentProfile,
    Submission,
    User,
)

SUMMARY_COLUMNS = [
    "submitted_at", "name", "roll_number", "email", "group", "section", "question",
    "question_title", "filename", "size_bytes", "sha256", "compile_status", "tests_passed",
    "tests_total", "submission_type", "termination_reason", "revision_verified", "marks_awarded",
    "submission_id", "receipt_code",
]

# Characters that make a spreadsheet treat a cell as a formula.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
    """Neutralise spreadsheet formula injection in exported text."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def current_submissions(
    db: Session,
    exam_id: uuid.UUID,
    group_name: str | None = None,
    user_id: uuid.UUID | None = None,
) -> list[Submission]:
    stmt = select(Submission).where(Submission.exam_id == exam_id, Submission.is_current.is_(True))
    if group_name is not None:
        stmt = stmt.where(Submission.group_name == group_name)
    if user_id is not None:
        stmt = stmt.where(Submission.user_id == user_id)
    return list(db.scalars(stmt.order_by(Submission.group_name, Submission.roll_number)).all())


def summary_rows(submissions: list[Submission]) -> list[dict[str, Any]]:
    rows = []
    for submission in submissions:
        for file in submission.files:
            rows.append(
                {
                    "submitted_at": iso(submission.submitted_at),
                    "name": submission.student_name,
                    "roll_number": submission.roll_number,
                    "email": submission.email,
                    "group": submission.group_name,
                    "section": submission.section,
                    "question": file.question_label,
                    "question_title": file.question_title,
                    "filename": file.filename,
                    "size_bytes": file.size_bytes,
                    "sha256": file.sha256,
                    "compile_status": file.compile_status,
                    "tests_passed": file.tests_passed,
                    "tests_total": file.tests_total,
                    "submission_type": submission.submission_type,
                    "termination_reason": submission.termination_reason or "",
                    "revision_verified": file.revision_verified,
                    "marks_awarded": file.marks_awarded,
                    "submission_id": str(submission.id),
                    "receipt_code": submission.receipt_code,
                }
            )
    return rows


def summary_csv(rows: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=SUMMARY_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _cell(v) for k, v in row.items()})
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def summary_xlsx(rows: list[dict[str, Any]], title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = safe_filename(title, "Submissions")[:31]
    sheet.append(SUMMARY_COLUMNS)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([_cell(row.get(column)) for column in SUMMARY_COLUMNS])
    sheet.freeze_panes = "A2"
    for index, column in enumerate(SUMMARY_COLUMNS, start=1):
        width = max(len(column), *(len(str(r.get(column) or "")) for r in rows[:200])) if rows else len(column)
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = min(max(width + 2, 10), 48)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def archive_root(exam: Examination, course_code: str) -> str:
    return safe_filename(f"{course_code}_{exam.name}", "examination")


def submission_manifest(submission: Submission) -> dict[str, Any]:
    return {
        "submission_id": str(submission.id),
        "receipt_code": submission.receipt_code,
        "examination_id": str(submission.exam_id),
        "student": {
            "name": submission.student_name,
            "roll_number": submission.roll_number,
            "email": submission.email,
            "group": submission.group_name,
            "section": submission.section,
        },
        "submitted_at": iso(submission.submitted_at),
        "submission_type": submission.submission_type,
        "termination_reason": submission.termination_reason,
        "incident_id": str(submission.incident_id) if submission.incident_id else None,
        "supersedes_id": str(submission.supersedes_id) if submission.supersedes_id else None,
        "files": [
            {
                "question": f.question_label,
                "title": f.question_title,
                "filename": f.filename,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "compile_status": f.compile_status,
                "tests_passed": f.tests_passed,
                "tests_total": f.tests_total,
                "revision_verified": f.revision_verified,
            }
            for f in submission.files
        ],
    }


def build_zip(exam: Examination, course_code: str, submissions: list[Submission], include_summary: bool = True) -> bytes:
    """Build ``<Course>_<Exam>/Group_<g>/<roll>/Qn.c`` with manifests."""
    root = archive_root(exam, course_code)
    out = io.BytesIO()
    used: set[str] = set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        if include_summary:
            rows = summary_rows(submissions)
            archive.writestr(f"{root}/submission_manifest.csv", summary_csv(rows))
            archive.writestr(f"{root}/submission_summary.xlsx", summary_xlsx(rows, exam.name))
        for submission in submissions:
            group = "Group_" + safe_filename(submission.group_name, "Ungrouped")
            student = safe_filename(submission.roll_number, str(submission.user_id))
            folder = f"{root}/{group}/{student}"
            if folder in used:
                folder = f"{folder}_{str(submission.id)[:8]}"
            used.add(folder)
            for file in submission.files:
                archive.writestr(f"{folder}/{safe_filename(file.filename, 'answer.c')}", file.source)
            archive.writestr(
                f"{folder}/submission.json", json.dumps(submission_manifest(submission), indent=2)
            )
    return out.getvalue()


INCIDENT_COLUMNS = [
    "opened_at", "roll_number", "name", "group_session", "category", "severity", "confidence",
    "status", "enforcement_action", "event_count", "summary", "closed_at", "incident_id",
]


def incidents_csv(db: Session, exam_id: uuid.UUID) -> bytes:
    rows = db.execute(
        select(SecurityIncident, User.full_name, StudentProfile.roll_number, ExaminationSession.public_code)
        .join(User, User.id == SecurityIncident.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .join(ExaminationSession, ExaminationSession.id == SecurityIncident.session_id)
        .where(SecurityIncident.exam_id == exam_id)
        .order_by(SecurityIncident.opened_at)
    ).all()
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(INCIDENT_COLUMNS)
    for incident, name, roll, code in rows:
        writer.writerow(
            [
                _cell(v)
                for v in (
                    iso(incident.opened_at), roll or "", name, code, incident.category, incident.severity,
                    incident.confidence, incident.status, incident.enforcement_action, incident.event_count,
                    incident.summary, iso(incident.closed_at) or "", str(incident.id),
                )
            ]
        )
    return ("﻿" + buffer.getvalue()).encode("utf-8")
