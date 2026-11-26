"""Roster import from CSV or XLSX, with preview and validation.

Nothing is written until every row is valid. The uploaded file is parsed in
memory and discarded; it is never stored under a client-supplied name.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.util import random_code, utcnow
from app.db import locked
from app.enums import Role
from app.models import (
    CourseEnrollment,
    Examination,
    ExaminationCandidate,
    ExaminationGroup,
    StudentProfile,
    User,
)
from app.security.passwords import hash_secret
from app.services import auth

MAX_ROWS = 2000
REQUIRED = ("roll_number", "name", "email")
OPTIONAL = ("group", "section", "department", "semester", "registration_number", "extra_time_minutes")
ALIASES = {
    "roll": "roll_number", "rollno": "roll_number", "roll_no": "roll_number", "roll number": "roll_number",
    "student_name": "name", "full_name": "name", "fullname": "name",
    "mail": "email", "email_address": "email", "institutional_email": "email",
    "registration_no": "registration_number", "reg_no": "registration_number",
    "dept": "department", "sem": "semester", "sec": "section", "grp": "group",
}
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_ROLL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,39}$")


def _header(value: Any) -> str:
    key = str(value or "").strip().lower().replace("-", "_")
    key = re.sub(r"\s+", " ", key)
    return ALIASES.get(key, ALIASES.get(key.replace(" ", "_"), key.replace(" ", "_")))


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _read_csv(data: bytes) -> list[list[str]]:
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ApiError(422, "ROSTER_UNREADABLE", "The file is not valid text. Save it as UTF-8 CSV.")
    return [[_cell(c) for c in row] for row in csv.reader(io.StringIO(text))]


def _read_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ApiError(422, "ROSTER_UNREADABLE", "The file is not a valid XLSX workbook.") from exc
    try:
        sheet = workbook.worksheets[0]
        rows: list[list[str]] = []
        for row in sheet.iter_rows(values_only=True):
            rows.append([_cell(c) for c in row])
            if len(rows) > MAX_ROWS + 5:
                break
        return rows
    finally:
        workbook.close()


def parse(filename: str, data: bytes) -> list[dict[str, Any]]:
    """Parse an uploaded roster into dictionaries keyed by canonical column name."""
    name = filename.lower()
    if name.endswith(".xlsx"):
        raw = _read_xlsx(data)
    elif name.endswith(".csv"):
        raw = _read_csv(data)
    else:
        raise ApiError(415, "ROSTER_TYPE_UNSUPPORTED", "Upload a .csv or .xlsx file.")
    raw = [row for row in raw if any(cell for cell in row)]
    if not raw:
        raise ApiError(422, "ROSTER_EMPTY", "The file contains no rows.")
    headers = [_header(h) for h in raw[0]]
    missing = [column for column in REQUIRED if column not in headers]
    if missing:
        raise ApiError(
            422, "ROSTER_COLUMNS_MISSING",
            "The file is missing required columns: " + ", ".join(missing),
            {"found": headers, "required": list(REQUIRED), "optional": list(OPTIONAL)},
        )
    if len(raw) - 1 > MAX_ROWS:
        raise ApiError(413, "ROSTER_TOO_LARGE", f"A roster may contain at most {MAX_ROWS} students.")
    rows = []
    for line, values in enumerate(raw[1:], start=2):
        record = {"line": line}
        for index, header in enumerate(headers):
            if header in REQUIRED or header in OPTIONAL:
                record[header] = values[index] if index < len(values) else ""
        rows.append(record)
    return rows


def validate(db: Session, exam: Examination, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Check every row. Returns the preview shown to the instructor."""
    seen_rolls: dict[str, int] = {}
    seen_emails: dict[str, int] = {}
    emails = [str(r.get("email", "")).lower() for r in rows]
    rolls = [str(r.get("roll_number", "")).upper() for r in rows]
    existing_users = {u.email: u for u in db.scalars(select(User).where(User.email.in_(emails))).all()} if emails else {}
    existing_profiles = (
        {p.roll_number: p for p in db.scalars(select(StudentProfile).where(StudentProfile.roll_number.in_(rolls))).all()}
        if rolls else {}
    )
    already = set(
        db.scalars(select(ExaminationCandidate.user_id).where(ExaminationCandidate.exam_id == exam.id)).all()
    )

    preview = []
    error_count = 0
    for row in rows:
        errors: list[str] = []
        warnings: list[str] = []
        roll = str(row.get("roll_number", "")).strip().upper()
        name = str(row.get("name", "")).strip()
        email = str(row.get("email", "")).strip().lower()
        extra = str(row.get("extra_time_minutes", "")).strip()

        if not roll:
            errors.append("Roll number is missing")
        elif not _ROLL.match(roll):
            errors.append("Roll number contains unsupported characters")
        elif roll in seen_rolls:
            errors.append(f"Duplicate roll number (also on line {seen_rolls[roll]})")
        else:
            seen_rolls[roll] = row["line"]
        if not name:
            errors.append("Name is missing")
        elif len(name) > 200:
            errors.append("Name is too long")
        if not email:
            errors.append("Email is missing")
        elif not _EMAIL.match(email) or len(email) > 320:
            errors.append("Email address is not valid")
        elif not auth.email_domain_allowed(email):
            errors.append("Email is outside the institution's approved domains")
        elif email in seen_emails:
            errors.append(f"Duplicate email (also on line {seen_emails[email]})")
        else:
            seen_emails[email] = row["line"]
        if extra and (not extra.isdigit() or int(extra) > 600):
            errors.append("extra_time_minutes must be a whole number of minutes (at most 600)")

        user = existing_users.get(email)
        profile = existing_profiles.get(roll)
        action = "create"
        if user is not None:
            action = "update"
            if Role.STUDENT.value not in user.role_names:
                errors.append("This email belongs to a staff account")
            elif user.profile and user.profile.roll_number != roll:
                errors.append(f"This email is already registered with roll number {user.profile.roll_number}")
            if user.id in already:
                action = "already_enrolled"
                warnings.append("Already on this examination's roster; details will be updated")
        if profile is not None and (user is None or profile.user_id != user.id):
            errors.append("This roll number is already registered with a different email")

        error_count += bool(errors)
        preview.append(
            {
                "line": row["line"],
                "roll_number": roll,
                "name": name,
                "email": email,
                "group": str(row.get("group", "")).strip(),
                "section": str(row.get("section", "")).strip(),
                "department": str(row.get("department", "")).strip(),
                "semester": str(row.get("semester", "")).strip(),
                "registration_number": str(row.get("registration_number", "")).strip(),
                "extra_time_minutes": int(extra) if extra.isdigit() else 0,
                "action": action,
                "errors": errors,
                "warnings": warnings,
            }
        )
    return {
        "rows": preview,
        "total": len(preview),
        "valid": len(preview) - error_count,
        "invalid": error_count,
        "groups": sorted({r["group"] for r in preview if r["group"]}),
        "can_import": error_count == 0 and bool(preview),
    }


def get_or_create_group(db: Session, exam_id: uuid.UUID, name: str) -> ExaminationGroup | None:
    name = name.strip()[:60]
    if not name:
        return None
    group = db.scalar(
        select(ExaminationGroup).where(ExaminationGroup.exam_id == exam_id, ExaminationGroup.name == name)
    )
    if group is None:
        group = ExaminationGroup(exam_id=exam_id, name=name)
        db.add(group)
        db.flush()
    return group


def apply(db: Session, exam: Examination, preview: dict[str, Any]) -> dict[str, int]:
    """Write a validated roster. The caller commits."""
    if not preview["can_import"]:
        raise ApiError(422, "ROSTER_INVALID", "Fix the reported problems and upload the file again.", preview)
    student_role = auth.get_role(db, Role.STUDENT)
    counts = {"users_created": 0, "users_updated": 0, "candidates_added": 0, "candidates_updated": 0}
    for row in preview["rows"]:
        user = db.scalar(select(User).where(User.email == row["email"]))
        if user is None:
            user = User(email=row["email"], full_name=row["name"], auth_provider="roster")
            user.roles = [student_role]
            db.add(user)
            db.flush()
            counts["users_created"] += 1
        else:
            user.full_name = row["name"]
            counts["users_updated"] += 1
        profile = db.get(StudentProfile, user.id)
        if profile is None:
            profile = StudentProfile(user_id=user.id, roll_number=row["roll_number"])
            db.add(profile)
        profile.registration_number = row["registration_number"] or profile.registration_number
        profile.department = row["department"] or profile.department
        profile.semester = row["semester"] or profile.semester
        profile.section = row["section"] or profile.section

        enrolled = db.scalar(
            select(CourseEnrollment.id).where(
                CourseEnrollment.course_id == exam.course_id, CourseEnrollment.user_id == user.id
            )
        )
        if enrolled is None:
            db.add(CourseEnrollment(course_id=exam.course_id, user_id=user.id, course_role="student"))

        group = get_or_create_group(db, exam.id, row["group"])
        candidate = db.scalar(
            select(ExaminationCandidate).where(
                ExaminationCandidate.exam_id == exam.id, ExaminationCandidate.user_id == user.id
            )
        )
        if candidate is None:
            candidate = ExaminationCandidate(exam_id=exam.id, user_id=user.id, accommodations={})
            db.add(candidate)
            counts["candidates_added"] += 1
        else:
            counts["candidates_updated"] += 1
        candidate.group_id = group.id if group else None
        candidate.section = row["section"] or None
        if row["extra_time_minutes"]:
            candidate.accommodations = {
                **(candidate.accommodations or {}),
                "extra_time_minutes": row["extra_time_minutes"],
            }
        db.flush()
    return counts


def issue_credentials(
    db: Session, exam: Examination, user_ids: list[uuid.UUID] | None = None, only_missing: bool = True
) -> list[dict[str, str]]:
    """Generate one-time examination credentials.

    The plain values are returned once, for printing, and only their Argon2id
    hashes are stored. Issuing a new credential releases the device binding.
    """
    stmt = (
        select(
            ExaminationCandidate.id, ExaminationCandidate.credential_hash,
            User.full_name, User.email, StudentProfile.roll_number,
        )
        .join(User, User.id == ExaminationCandidate.user_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(ExaminationCandidate.exam_id == exam.id)
    )
    if user_ids:
        stmt = stmt.where(ExaminationCandidate.user_id.in_(user_ids))
    targets = [
        (candidate_id, name, email, roll)
        for candidate_id, existing, name, email, roll in db.execute(stmt).all()
        if not (only_missing and existing and not user_ids)
    ]
    # Hashing is deliberately slow (a class of 500 takes most of a minute of
    # processor time). End the transaction first so nothing is held open, and
    # hash on a few threads; Argon2 releases the interpreter lock.
    db.rollback()
    plain = {candidate_id: random_code(12, 4) for candidate_id, *_ in targets}
    with ThreadPoolExecutor(max_workers=max(1, get_settings().argon2_max_concurrency)) as pool:
        hashed = dict(zip(plain, pool.map(lambda value: hash_secret(value.replace("-", "")), plain.values()), strict=True))

    now = utcnow()
    stored: set[uuid.UUID] = set()
    for chunk in range(0, len(targets), 400):
        ids = [candidate_id for candidate_id, *_ in targets[chunk : chunk + 400]]
        for candidate in db.scalars(
            locked(
                select(ExaminationCandidate)
                .where(ExaminationCandidate.id.in_(ids))
                .order_by(ExaminationCandidate.id)
            )
        ).all():
            candidate.credential_hash = hashed[candidate.id]
            candidate.credential_issued_at = now
            candidate.credential_used_at = None
            candidate.credential_bound_instance = None
            stored.add(candidate.id)
    db.flush()
    # A student removed from the roster in the meantime gets no credential.
    issued = [
        {"roll_number": roll or "", "name": name, "email": email, "credential": plain[candidate_id]}
        for candidate_id, name, email, roll in targets
        if candidate_id in stored
    ]
    return sorted(issued, key=lambda item: item["roll_number"])
