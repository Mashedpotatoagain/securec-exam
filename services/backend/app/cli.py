"""Administration commands.

    python -m app.cli migrate
    python -m app.cli create-admin --email admin@college.edu --name "Ada Admin"
    python -m app.cli check-config
    python -m app.cli export-openapi ../../docs/openapi.json
    python -m app.cli import-questions --exam <examination id> --file paper.json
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


def import_questions(exam_id: str, paper: dict[str, Any], source_name: str, append: bool = False) -> dict[str, int]:
    """Add the questions and test cases of a paper file to an examination that has not started.

    The file has the layout of ``sample-data/practice_exam.json``: a list of
    ``questions``, each with ``samples`` and ``hidden`` test cases. Every value
    passes the same validation as the questions API. Nothing is stored unless
    the whole file is valid.
    """
    import uuid as uuid_module

    from pydantic import ValidationError
    from sqlalchemy import func

    from app.api.v1.questions import QuestionIn, TestCaseIn
    from app.services import audit

    try:
        exam_uuid = uuid_module.UUID(exam_id)
    except ValueError as exc:
        raise SystemExit(f"'{exam_id}' is not an examination id (see the examination's address in the portal).") from exc
    questions = paper.get("questions")
    if not isinstance(questions, list) or not questions:
        raise SystemExit("The file has no 'questions' list.")

    problems: list[str] = []
    parsed: list[tuple[QuestionIn, list[TestCaseIn]]] = []
    for number, raw in enumerate(questions, start=1):
        label = f"question {number} ({str(raw.get('title', '?'))[:40]})"
        try:
            question = QuestionIn(**{k: v for k, v in raw.items() if k not in ("samples", "hidden", "position", "group_id")})
        except ValidationError as exc:
            problems += [f"{label}: {'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
            continue
        cases: list[TestCaseIn] = []
        for kind, key in ((TestCaseKind.SAMPLE, "samples"), (TestCaseKind.HIDDEN, "hidden")):
            for index, case in enumerate(raw.get(key) or [], start=1):
                try:
                    cases.append(TestCaseIn(
                        kind=kind, stdin_text=case.get("stdin", ""), expected_stdout=case["expected_stdout"],
                        explanation=case.get("explanation", ""),
                        **{k: case[k] for k in ("match_mode", "cpu_time_ms", "memory_kb", "weight") if k in case},
                    ))
                except KeyError:
                    problems.append(f"{label}: {key} case {index}: 'expected_stdout' is missing")
                except ValidationError as exc:
                    problems += [f"{label}: {key} case {index}: {e['msg']}" for e in exc.errors()]
        if not any(c.kind == TestCaseKind.HIDDEN for c in cases):
            problems.append(f"{label}: no hidden test case, so a submission could not be evaluated")
        if question.limits:
            problems += [f"{label}: limits: {p}" for p in policy_service.validate_limits(question.limits)]
        parsed.append((question, cases))
    if problems:
        raise SystemExit("The file was not imported:\n  - " + "\n  - ".join(problems))

    with session_scope() as db:
        exam = db.get(Examination, exam_uuid)
        if exam is None:
            raise SystemExit("No examination has that id.")
        if exam.status not in (ExamStatus.DRAFT.value, ExamStatus.PUBLISHED.value):
            raise SystemExit(f"Questions can be imported only before the examination starts; this one is {exam.status}.")
        existing = db.scalar(select(func.count()).select_from(ExaminationQuestion).where(ExaminationQuestion.exam_id == exam.id)) or 0
        if existing and not append:
            raise SystemExit(
                f"The examination already has {existing} question(s). Nothing was imported. "
                "Use --append to add these after them."
            )
        position = db.scalar(select(func.max(ExaminationQuestion.position)).where(ExaminationQuestion.exam_id == exam.id)) or 0
        case_count = 0
        for question, cases in parsed:
            position += 1
            row = ExaminationQuestion(exam_id=exam.id, **{**question.model_dump(exclude={"position"}), "position": position})
            db.add(row)
            db.flush()
            for index, case in enumerate(cases, start=1):
                db.add(TestCase(question_id=row.id, **{**case.model_dump(exclude={"position"}), "position": index,
                                                       "kind": case.kind.value, "match_mode": case.match_mode.value}))
                case_count += 1
        audit.record(db, None, "question.import", "examination", exam.id, exam.id,
                     {"questions": len(parsed), "test_cases": case_count, "file": source_name, "via": "command line"})
        return {"questions": len(parsed), "test_cases": case_count, "marks": sum(q.marks for q, _ in parsed),
                "examination_max_marks": exam.max_marks}


def cmd_import_questions(args: argparse.Namespace) -> int:
    # "-" reads the paper from standard input: in the deployed stack the file is on the host and
    # the command runs in a container whose file system is read-only.
    source_name = "standard input" if args.file == "-" else Path(args.file).name
    try:
        raw = sys.stdin.buffer.read().decode("utf-8") if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        paper = json.loads(raw)
    except (OSError, ValueError) as exc:
        print(f"Could not read {source_name}: {exc}", file=sys.stderr)
        return 1
    result = import_questions(args.exam, paper, source_name, append=args.append)
    print(f"Imported {result['questions']} question(s) with {result['test_cases']} test case(s), {result['marks']} marks in total.")
    if result["examination_max_marks"] != result["marks"] and not args.append:
        print(f"Note: the examination's maximum marks are set to {result['examination_max_marks']}; "
              "change that on the examination's Details tab if it should match.")
    print("Check the Questions tab before publishing: hidden cases are visible there to instructors only.")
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
    paper = commands.add_parser("import-questions", help="Add the questions of a paper file to an examination that has not started")
    paper.add_argument("--exam", required=True, help="Examination id (the identifier in the examination's portal address)")
    paper.add_argument("--file", required=True, help="Paper file in the layout of sample-data/practice_exam.json, or - for standard input")
    paper.add_argument("--append", action="store_true", help="Add after the questions the examination already has")
    paper.set_defaults(func=cmd_import_questions)
    commands.add_parser("seed-demo", help="Create demonstration data (demo mode only)").set_defaults(func=cmd_seed_demo)
    reset = commands.add_parser("reset-demo", help="Wipe the database and recreate demonstration data")
    reset.add_argument("--yes", action="store_true", help="Confirm the wipe")
    reset.set_defaults(func=cmd_reset_demo)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
