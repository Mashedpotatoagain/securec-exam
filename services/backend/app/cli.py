"""Administration commands.

    python -m app.cli migrate
    python -m app.cli create-admin --email admin@college.edu --name "Ada Admin"
    python -m app.cli check-config
    python -m app.cli export-openapi ../../docs/openapi.json
    python -m app.cli seed-demo            (demonstration mode only)
    python -m app.cli reset-demo --yes     (demonstration mode only)

Run from ``services/backend`` with the virtual environment active.
"""

from __future__ import annotations

import argparse
import getpass
import json
import secrets
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.util import random_code
from app.db import get_engine, session_scope
from app.enums import ExamStatus, MatchMode, Role, StaffDuty, TestCaseKind
from app.models import (
    Base,
    Course,
    CourseEnrollment,
    Examination,
    ExaminationCandidate,
    ExaminationQuestion,
    InvigilatorAssignment,
    TestCase,
    User,
)
from app.security.passwords import hash_secret, validate_password_strength
from app.services import auth, roster
from app.services import policy as policy_service

BACKEND_DIR = Path(__file__).resolve().parents[1]


def sample_data_dir() -> Path:
    """Locate ``sample-data``: an explicit setting, then the repository layout, then the image layout."""
    import os

    configured = os.environ.get("SECUREC_SAMPLE_DATA_DIR")
    candidates = [Path(configured)] if configured else []
    candidates += [parent / "sample-data" for parent in BACKEND_DIR.parents] + [BACKEND_DIR / "sample-data"]
    for candidate in candidates:
        if (candidate / "practice_exam.json").is_file():
            return candidate
    raise SystemExit("The sample-data directory was not found. Set SECUREC_SAMPLE_DATA_DIR.")

DEMO_PROVIDER = "demo"
DEMO_STAFF_PASSWORD = "Demo-Password-2026!"
DEMO_ACCESS_CODE = "DEMO26"
DEMO_DOMAIN = "college.edu"
DEMO_STAFF = [
    ("admin@college.edu", "Ada Admin", [Role.SYSTEM_ADMIN]),
    ("instructor@college.edu", "Ivan Instructor", [Role.INSTRUCTOR]),
    ("invigilator1@college.edu", "Ines Invigilator", [Role.INVIGILATOR]),
    ("invigilator2@college.edu", "Idris Invigilator", [Role.INVIGILATOR]),
    ("ta1@college.edu", "Tara Assistant", [Role.TEACHING_ASSISTANT]),
    ("ta2@college.edu", "Tomas Assistant", [Role.TEACHING_ASSISTANT]),
]
DEMO_STUDENT_COUNT = 20


def demo_credential(roll: str) -> str:
    """The fixed demonstration credential of a student, for example ``DEMO-CS001``."""
    return f"DEMO-{roll}"


def demo_roster_rows() -> list[dict[str, Any]]:
    rows = []
    for index in range(1, DEMO_STUDENT_COUNT + 1):
        roll = f"CS{index:03d}"
        rows.append(
            {
                "line": index + 1,
                "roll_number": roll,
                "name": f"Demo Student {index:02d}",
                "email": f"{roll.lower()}@{DEMO_DOMAIN}",
                "group": "A" if index <= DEMO_STUDENT_COUNT // 2 else "B",
                "section": "1" if index % 2 else "2",
                "department": "Computer Science",
                "semester": "1",
                "registration_number": f"2026{index:04d}",
                "extra_time_minutes": "",
            }
        )
    return rows


def _require_demo_mode() -> None:
    settings = get_settings()
    if settings.is_production or not settings.demo_mode:
        raise SystemExit(
            "Demonstration data is available only with SECUREC_DEMO_MODE=1 outside production.\n"
            "It creates accounts with published passwords and must never exist on a real server."
        )


def cmd_migrate(_args: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(config, "head")
    with session_scope() as db:
        auth.ensure_roles(db)
    print("Database is at the latest revision.")
    return 0


def cmd_create_admin(args: argparse.Namespace) -> int:
    password = args.password
    generated = False
    if not password:
        if sys.stdin.isatty():
            password = getpass.getpass("Password (leave empty to generate one): ")
            if password and getpass.getpass("Repeat password: ") != password:
                print("The passwords do not match.", file=sys.stderr)
                return 1
        if not password:
            password = random_code(20, 5) + "-" + secrets.token_hex(2) + "!"
            generated = True
    problem = validate_password_strength(password)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    with session_scope() as db:
        auth.ensure_roles(db)
        if db.scalar(select(User.id).where(User.email == args.email.strip().lower())):
            print("An account with this email already exists.", file=sys.stderr)
            return 1
        auth.create_user(db, args.email, args.name, [Role.SYSTEM_ADMIN], password, must_change_password=generated)
    print(f"Administrator {args.email} created.")
    if generated:
        print(f"One-time password: {password}")
        print("It must be changed at first sign-in and is not stored anywhere in readable form.")
    return 0


def cmd_check_config(_args: argparse.Namespace) -> int:
    settings = get_settings()
    problems = settings.production_problems()
    print(f"Environment: {settings.env}")
    if not problems:
        print("This configuration is acceptable for production.")
        return 0
    print("This configuration is NOT acceptable for production:" if settings.is_production else
          "For production the following would have to change:")
    for problem in problems:
        print(f"  - {problem}")
    return 1 if settings.is_production else 0


def cmd_export_openapi(args: argparse.Namespace) -> int:
    from app.main import app

    target = Path(args.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {target} ({len(app.openapi()['paths'])} paths)")
    return 0


def load_practice_exam() -> dict[str, Any]:
    return json.loads((sample_data_dir() / "practice_exam.json").read_text(encoding="utf-8"))


def seed_demo() -> dict[str, Any]:
    """Create the deterministic demonstration data set. Idempotent."""
    data = load_practice_exam()
    with session_scope() as db:
        auth.ensure_roles(db)
        staff: dict[str, User] = {}
        for email, name, roles in DEMO_STAFF:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = auth.create_user(db, email, name, roles, DEMO_STAFF_PASSWORD, auth_provider=DEMO_PROVIDER)
            staff[email] = user
        instructor = staff["instructor@college.edu"]

        course = db.scalar(select(Course).where(Course.code == data["course"]["code"]))
        if course is None:
            course = Course(created_by=staff["admin@college.edu"].id, **data["course"])
            db.add(course)
            db.flush()
        if not db.scalar(
            select(CourseEnrollment.id).where(
                CourseEnrollment.course_id == course.id, CourseEnrollment.user_id == instructor.id
            )
        ):
            db.add(CourseEnrollment(course_id=course.id, user_id=instructor.id, course_role="instructor"))

        spec = data["examination"]
        exam = db.scalar(
            select(Examination).where(Examination.course_id == course.id, Examination.name == spec["name"])
        )
        created = exam is None
        if exam is None:
            exam = Examination(
                course_id=course.id,
                name=spec["name"],
                semester=course.semester,
                duration_minutes=spec["duration_minutes"],
                compiler_standard=spec["compiler_standard"],
                is_mock=spec["is_mock"],
                randomization_seed="demo-seed-0000000000000000",
                access_code=DEMO_ACCESS_CODE,
                created_by=instructor.id,
                max_marks=sum(q["marks"] for q in data["questions"]),
            )
            exam.policy = policy_service.build_default_policy(spec["policy_preset"])
            db.add(exam)
            db.flush()
            for position, question in enumerate(data["questions"], start=1):
                row = ExaminationQuestion(
                    exam_id=exam.id, position=position, title=question["title"], body=question["body"],
                    input_format=question["input_format"], output_format=question["output_format"],
                    constraints_text=question["constraints_text"], marks=question["marks"],
                    starter_code=question["starter_code"],
                )
                db.add(row)
                db.flush()
                cases = [(TestCaseKind.SAMPLE, c) for c in question["samples"]] + [
                    (TestCaseKind.HIDDEN, c) for c in question["hidden"]
                ]
                for index, (kind, case) in enumerate(cases, start=1):
                    db.add(
                        TestCase(
                            question_id=row.id, position=index, kind=kind.value, stdin_text=case["stdin"],
                            expected_stdout=case["expected_stdout"], explanation=case.get("explanation", ""),
                            match_mode=MatchMode.WHITESPACE_NORMALIZED.value,
                        )
                    )
            db.flush()

        preview = roster.validate(db, exam, demo_roster_rows())
        if not preview["can_import"]:
            problems = sorted({error for row in preview["rows"] for error in row["errors"]})
            raise SystemExit(
                "The demonstration roster could not be imported: " + "; ".join(problems) + "\n"
                f"Demonstration accounts use @{DEMO_DOMAIN} addresses. Leave SECUREC_ALLOWED_EMAIL_DOMAINS "
                "empty or include that domain while in demonstration mode."
            )
        roster.apply(db, exam, preview)
        demo_students = db.scalars(select(User).where(User.email.like(f"cs0%@{DEMO_DOMAIN}"))).all()
        for user in demo_students:
            user.auth_provider = DEMO_PROVIDER
        for candidate, roll in db.execute(
            select(ExaminationCandidate, User.email)
            .join(User, User.id == ExaminationCandidate.user_id)
            .where(ExaminationCandidate.exam_id == exam.id)
        ).all():
            if candidate.credential_hash is None:
                plain = demo_credential(roll.split("@")[0].upper())
                candidate.credential_hash = hash_secret(plain.replace("-", ""))

        duties = {
            "invigilator1@college.edu": (StaffDuty.INVIGILATOR, True),
            "invigilator2@college.edu": (StaffDuty.INVIGILATOR, False),
            "ta1@college.edu": (StaffDuty.TEACHING_ASSISTANT, False),
            "ta2@college.edu": (StaffDuty.TEACHING_ASSISTANT, False),
        }
        for email, (duty, can_finalize) in duties.items():
            if not db.scalar(
                select(InvigilatorAssignment.id).where(
                    InvigilatorAssignment.exam_id == exam.id, InvigilatorAssignment.user_id == staff[email].id
                )
            ):
                db.add(
                    InvigilatorAssignment(
                        exam_id=exam.id, user_id=staff[email].id, duty=duty.value,
                        can_finalize=can_finalize, assigned_by=instructor.id,
                    )
                )
        if created and exam.status == ExamStatus.DRAFT.value:
            exam.status = ExamStatus.PUBLISHED.value
        return {"exam_id": str(exam.id), "created": created, "students": len(demo_students)}


def cmd_seed_demo(_args: argparse.Namespace) -> int:
    _require_demo_mode()
    settings = get_settings()
    if settings.auto_create_schema or settings.is_sqlite:
        Base.metadata.create_all(get_engine())
    result = seed_demo()
    print("Demonstration data is ready." if result["created"] else "Demonstration data already existed; verified.")
    print(f"  Examination: Practice Examination   access code: {DEMO_ACCESS_CODE}")
    print(f"  Staff password (all demonstration staff): {DEMO_STAFF_PASSWORD}")
    for email, name, roles in DEMO_STAFF:
        print(f"    {email:<28} {name:<20} {roles[0].value}")
    print(f"  Students: CS001 to CS{DEMO_STUDENT_COUNT:03d}; credential DEMO-<roll>, for example {demo_credential('CS001')}")
    print("These accounts work only while SECUREC_DEMO_MODE=1 and are refused in production.")
    return 0


def cmd_reset_demo(args: argparse.Namespace) -> int:
    _require_demo_mode()
    if not args.yes:
        print(
            "This deletes EVERYTHING in the configured database and recreates the demonstration data.\n"
            f"Database: {get_settings().database_url.split('@')[-1]}\n"
            "Run again with --yes to proceed.",
            file=sys.stderr,
        )
        return 1
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    seed_demo()
    print("The database was reset to the demonstration data set.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="SecureC Exam administration")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Apply database migrations").set_defaults(func=cmd_migrate)
    admin = commands.add_parser("create-admin", help="Create a system administrator")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    admin.add_argument("--password", help="Omit to be prompted, or to have one generated")
    admin.set_defaults(func=cmd_create_admin)
    commands.add_parser("check-config", help="Report settings unsafe for production").set_defaults(func=cmd_check_config)
    export = commands.add_parser("export-openapi", help="Write the OpenAPI document to a file")
    export.add_argument("path")
    export.set_defaults(func=cmd_export_openapi)
    commands.add_parser("seed-demo", help="Create demonstration data (demo mode only)").set_defaults(func=cmd_seed_demo)
    reset = commands.add_parser("reset-demo", help="Wipe the database and recreate demonstration data")
    reset.add_argument("--yes", action="store_true", help="Confirm the wipe")
    reset.set_defaults(func=cmd_reset_demo)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
