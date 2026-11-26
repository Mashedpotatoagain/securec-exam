"""Check the synthetic pilot data before it is used in a pilot examination.

    .venv\\Scripts\\python.exe scripts\\pilot\\verify_pilot_data.py        (from the repository root)

What it checks:

1. Question papers, ``sample-data/pilot/pilot_*_exam.json``. Each has the keys
   that ``services/backend/app/cli.py`` reads from ``practice_exam.json`` and
   stays inside the limits the questions API enforces. Every reference solution
   is compiled with the examination's fixed command and run against every
   sample and hidden test case of its question. Every starter program compiles
   and passes no hidden case.
2. Rosters, ``sample-data/pilot/roster_pilot_*.csv``. The rules of
   ``services/backend/app/services/roster.py`` are restated here and applied.
3. The same data against the product's own code, when the backend and worker
   packages can be imported: the worker's compile arguments, the server's
   output comparison, the questions API's request models, and the roster
   importer run against an empty in-memory database.

The programs compiled here are this repository's own reference solutions and
starter code. They run directly on this machine with NO isolation, as the
development runner does. Never point this script at code you did not write.

Exit status: 0 every check ran and passed; 1 something failed; 2 nothing
failed but part 3 could not be run, so that part is unverified.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

REPO = Path(__file__).resolve().parents[2]
PILOT = REPO / "sample-data" / "pilot"

# Expected shape of the pilot data: paper -> permitted duration in minutes; roster -> (students, groups).
PAPERS = {"pilot_a_exam.json": (30, 30), "pilot_b_exam.json": (60, 60), "pilot_c_exam.json": (90, 120)}
ROSTERS = {"roster_pilot_a.csv": (10, 1), "roster_pilot_b.csv": (30, 2), "roster_pilot_c.csv": (100, 4)}
RESERVED_DOMAIN = "example.edu"
MIN_SAMPLES, MIN_HIDDEN = 2, 5

# The product's rules, restated so that parts 1 and 2 run without the backend
# installed. Part 3 fails if the product has moved away from them.
STANDARDS = ("c99", "c11", "c17")
PRESETS = ("MONITOR", "STANDARD", "STRICT")
FLAGS = ("-Wall", "-Wextra", "-O0", "-fdiagnostics-color=never", "-fmax-errors=25")
WARNING = re.compile(r"(?m)^[^\s:][^\n:]*:\d+(?::\d+)?:\s*warning:")
COURSE_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")
ROLL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,39}$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
ROSTER_REQUIRED = ("roll_number", "name", "email")
ROSTER_OPTIONAL = ("group", "section", "department", "semester", "registration_number", "extra_time_minutes")
ROSTER_LENGTHS = {"name": 200, "email": 320, "group": 60, "section": 40, "department": 120, "semester": 40, "registration_number": 60}
MAX_ROSTER_ROWS = 2000
MAX_SOURCE_BYTES = 100 * 1024  # default limit on one answer
MAX_STDIN_BYTES = 64 * 1024  # default limit on standard input
COMPILE_TIMEOUT_S = 180  # the first zig compile fills a cache and can take tens of seconds
RUN_TIMEOUT_S = 5  # the default wall-clock limit


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.unverified: list[str] = []

    def check(self, condition: bool, where: str, message: str) -> bool:
        if not condition:
            self.failures.append(f"{where}: {message}")
            print(f"  FAIL  {where}: {message}")
        return condition

    def unable(self, where: str, message: str) -> None:
        self.unverified.append(f"{where}: {message}")
        print(f"  UNABLE TO VERIFY  {where}: {message}")


def outputs_match(actual: str, expected: str) -> bool:
    """Whitespace-normalised comparison, as in app.services.jobs.outputs_match."""

    def normalise(text: str) -> list[str]:
        lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        while lines and lines[-1] == "":
            lines.pop()
        return lines

    return normalise(actual) == normalise(expected)


# ----- compiling and running ------------------------------------------------


def find_compiler(configured: str) -> list[str] | None:
    """The development compiler: an explicit command, else zig cc, else gcc, clang or cc."""
    if configured.strip():
        return shlex.split(configured, posix=os.name == "posix")
    try:
        import ziglang  # noqa: F401  (pip install ziglang)

        return [sys.executable, "-m", "ziglang", "cc"]
    except ImportError:
        pass
    for name in ("gcc", "clang", "cc"):
        path = shutil.which(name)
        if path:
            return [path]
    return None


def compile_arguments(compiler: list[str], standard: str) -> tuple[list[str], str]:
    """The fixed command of worker.compiler, adapted as the development runner adapts it."""
    binary = "main.exe" if os.name == "nt" else "main"
    arguments = [f"-std={standard}", *FLAGS, "-o", binary, "main.c", "-lm"]
    if any("zig" in part.lower() or "clang" in part.lower() for part in compiler):
        arguments = [a.replace("-fmax-errors=", "-ferror-limit=") for a in arguments]
    return arguments, binary


def build(compiler: list[str], source: str, standard: str, workdir: Path) -> tuple[Path | None, str, int]:
    """Compile one program in its own directory. Returns (executable or None, diagnostics, warnings)."""
    directory = Path(tempfile.mkdtemp(dir=workdir))
    (directory / "main.c").write_text(source, encoding="utf-8", newline="\n")
    arguments, binary = compile_arguments(compiler, standard)
    try:
        done = subprocess.run(
            compiler + arguments, cwd=directory, capture_output=True, stdin=subprocess.DEVNULL, timeout=COMPILE_TIMEOUT_S
        )
    except subprocess.TimeoutExpired:
        return None, f"compilation exceeded {COMPILE_TIMEOUT_S} s", 0
    diagnostics = (done.stderr + done.stdout).decode("utf-8", errors="replace").strip()
    executable = directory / binary
    if done.returncode != 0 or not executable.is_file():
        return None, diagnostics or f"the compiler exited with status {done.returncode}", 0
    return executable, diagnostics, len(WARNING.findall(diagnostics))


def run(executable: Path, stdin: str) -> tuple[str, str, float]:
    """Run one test case. Returns (problem or "", standard output, wall-clock milliseconds)."""
    env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "LANG": "C"}
    started = time.perf_counter()
    try:
        done = subprocess.run(
            [str(executable)], input=stdin.encode("utf-8"), capture_output=True, cwd=executable.parent, env=env,
            timeout=RUN_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return f"no result within {RUN_TIMEOUT_S} s", "", RUN_TIMEOUT_S * 1000.0
    elapsed = (time.perf_counter() - started) * 1000.0
    stdout = done.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if done.returncode != 0:
        return f"exit status {done.returncode}", stdout, elapsed
    return "", stdout, elapsed


# ----- question papers ------------------------------------------------------


def check_paper(path: Path, compiler: list[str], workdir: Path, report: Report, totals: dict[str, Any]) -> dict[str, Any] | None:
    name = path.name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report.check(False, name, f"cannot be read as JSON: {exc}")
        return None
    ok = report.check(isinstance(data, dict) and {"course", "examination", "questions"} <= set(data), name,
                      "needs the keys course, examination and questions")
    if not ok:
        return None

    course, exam, questions = data["course"], data["examination"], data["questions"]
    report.check(set(course) == {"code", "name", "semester"}, name, "course needs exactly code, name and semester")
    report.check(bool(COURSE_CODE.match(str(course.get("code", "")))) and len(str(course.get("code", ""))) <= 40, name,
                 "course code is not one the portal accepts")
    for key in ("name", "duration_minutes", "compiler_standard", "is_mock", "policy_preset"):
        report.check(key in exam, name, f"examination.{key} is missing")
    duration, standard = exam.get("duration_minutes"), exam.get("compiler_standard")
    low, high = PAPERS[name]
    report.check(isinstance(duration, int) and low <= duration <= high, name,
                 f"duration_minutes is {duration!r}; this paper is sized for {low} to {high} minutes")
    report.check(standard in STANDARDS, name, f"compiler_standard {standard!r} is not one of {STANDARDS}")
    report.check(exam.get("policy_preset") in PRESETS, name, f"policy_preset must be one of {PRESETS}")
    report.check(exam.get("is_mock") is True, name, "a pilot paper must be marked as a mock examination")
    report.check(0 < len(str(exam.get("name", ""))) <= 200, name, "examination name must be 1 to 200 characters")
    report.check(isinstance(questions, list) and len(questions) > 0, name, "there are no questions")
    titles = [q.get("title") for q in questions]
    report.check(len(set(titles)) == len(titles), name, "two questions share a title")
    if standard not in STANDARDS:
        return data

    marks = sum(q.get("marks", 0) for q in questions if isinstance(q.get("marks"), int))
    print(f"[paper] {name}: \"{exam.get('name')}\", {duration} minutes, {len(questions)} questions, {marks} marks")
    for number, question in enumerate(questions, start=1):
        where = f"{name} Q{number}"
        before = len(report.failures)
        limits = {"title": 200, "body": 20000, "input_format": 5000, "output_format": 5000,
                  "constraints_text": 5000, "starter_code": 20000}
        for key, limit in limits.items():
            value = question.get(key)
            report.check(isinstance(value, str) and 0 < len(value) <= limit, where, f"{key} must be 1 to {limit} characters")
        report.check(isinstance(question.get("marks"), int) and 0 < question["marks"] <= 1000, where, "marks must be 1 to 1000")
        report.check(bool(question.get("topic")), where, "topic is missing")
        samples, hidden = question.get("samples", []), question.get("hidden", [])
        report.check(len(samples) >= MIN_SAMPLES, where, f"needs at least {MIN_SAMPLES} sample cases")
        report.check(len(hidden) >= MIN_HIDDEN, where, f"needs at least {MIN_HIDDEN} hidden cases")
        cases = [("sample", c) for c in samples] + [("hidden", c) for c in hidden]
        inputs = [c.get("stdin") for _, c in cases]
        report.check(len(set(inputs)) == len(inputs), where, "two test cases have the same input")
        for index, (kind, case) in enumerate(cases, start=1):
            stdin, expected = case.get("stdin"), case.get("expected_stdout")
            good = isinstance(stdin, str) and isinstance(expected, str)
            if not report.check(good, f"{where} case {index}", "stdin and expected_stdout must be text"):
                continue
            report.check(len(stdin.encode()) <= MAX_STDIN_BYTES and len(expected) <= 65536, f"{where} case {index}", "too large")
            report.check((stdin + expected).isascii(), f"{where} case {index}", "contains non-ASCII characters")
            report.check(expected.strip() != "", f"{where} case {index}",
                         "expected output is empty, so a program that prints nothing would pass")
            report.check(len(case.get("explanation", "")) <= 2000, f"{where} case {index}", "explanation is too long")
            report.check(kind == "hidden" or "explanation" in case, f"{where} case {index}", "a sample needs an explanation key")

        solution_path = PILOT / "reference_solutions" / str(question.get("solution_file", ""))
        if not report.check(solution_path.is_file(), where, f"reference solution {solution_path.name!r} not found"):
            continue
        source = solution_path.read_text(encoding="utf-8")
        report.check(len(source.encode()) <= MAX_SOURCE_BYTES, where, "reference solution exceeds the source size limit")

        executable, diagnostics, warnings = build(compiler, source, standard, workdir)
        passed = 0
        if report.check(executable is not None, where, f"reference solution does not compile:\n{diagnostics}"):
            report.check(warnings == 0, where, f"reference solution compiles with {warnings} warning(s):\n{diagnostics}")
            for index, (kind, case) in enumerate(cases, start=1):
                if not (isinstance(case.get("stdin"), str) and isinstance(case.get("expected_stdout"), str)):
                    continue
                problem, stdout, elapsed = run(executable, case["stdin"])
                totals["slowest_ms"] = max(totals["slowest_ms"], elapsed)
                matched = not problem and outputs_match(stdout, case["expected_stdout"])
                totals["comparisons"].append((stdout, case["expected_stdout"], outputs_match(stdout, case["expected_stdout"])))
                totals[kind] += 1
                totals["passed"] += matched
                passed += matched
                report.check(matched, f"{where} {kind} case {index}",
                             problem or f"input {case['stdin']!r}: expected {case['expected_stdout']!r}, got {stdout!r}")

        starter, starter_diagnostics, starter_warnings = build(compiler, question.get("starter_code") or "", standard, workdir)
        solved = 0
        if report.check(starter is not None, where, f"starter code does not compile:\n{starter_diagnostics}"):
            for case in hidden:
                problem, stdout, _ = run(starter, case["stdin"])
                matches = outputs_match(stdout, case["expected_stdout"])
                totals["comparisons"].append((stdout, case["expected_stdout"], matches))
                solved += not problem and matches
            report.check(solved == 0, where, f"the starter code already passes {solved} hidden case(s)")
        totals["questions"] += 1
        totals["starter_warnings"] += starter_warnings
        verdict = "PASS" if len(report.failures) == before else "FAIL"
        print(f"  {verdict}  Q{number} {question.get('title')}: reference solution {passed}/{len(cases)} cases "
              f"({len(samples)} sample, {len(hidden)} hidden); starter compiles with {starter_warnings} warning(s), "
              f"passes {solved}/{len(hidden)} hidden")
    return data


# ----- rosters --------------------------------------------------------------


def check_roster(path: Path, report: Report) -> list[dict[str, str]]:
    name = path.name
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        report.check(False, name, f"cannot be read as UTF-8 text: {exc}")
        return []
    table = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
    if not report.check(len(table) > 1, name, "contains no students"):
        return []
    header = [cell.strip() for cell in table[0]]
    before = len(report.failures)
    report.check(all(column in header for column in ROSTER_REQUIRED), name, f"needs the columns {ROSTER_REQUIRED}")
    unknown = [column for column in header if column not in ROSTER_REQUIRED + ROSTER_OPTIONAL]
    report.check(not unknown, name, f"columns the importer would ignore: {unknown}")
    report.check(len(set(header)) == len(header), name, "a column appears twice")
    report.check(len(table) - 1 <= MAX_ROSTER_ROWS, name, f"more than {MAX_ROSTER_ROWS} students")

    rows: list[dict[str, str]] = []
    rolls: dict[str, int] = {}
    emails: dict[str, int] = {}
    for line, cells in enumerate(table[1:], start=2):
        where = f"{name} line {line}"
        if not report.check(len(cells) == len(header), where, f"{len(cells)} cells for {len(header)} columns"):
            continue
        row = {column: cell.strip() for column, cell in zip(header, cells, strict=True)}
        roll, email, extra = row.get("roll_number", "").upper(), row.get("email", "").lower(), row.get("extra_time_minutes", "")
        report.check(bool(ROLL.match(roll)), where, f"roll number {roll!r} is not accepted by the importer")
        report.check(roll not in rolls, where, f"duplicate roll number (also on line {rolls.get(roll)})")
        report.check(bool(row.get("name")), where, "name is missing")
        report.check(bool(EMAIL.match(email)), where, f"email {email!r} is not valid")
        report.check(email.rsplit("@", 1)[-1] == RESERVED_DOMAIN, where, f"email is not in the reserved domain {RESERVED_DOMAIN}")
        report.check(email not in emails, where, f"duplicate email (also on line {emails.get(email)})")
        report.check(extra == "" or (extra.isdigit() and int(extra) <= 600), where, "extra_time_minutes must be 0 to 600")
        report.check(row.get("name", "").startswith("Synthetic "), where, "the name is not marked as synthetic")
        for column, limit in ROSTER_LENGTHS.items():
            report.check(len(row.get(column, "")) <= limit, where, f"{column} is longer than {limit} characters")
        rolls.setdefault(roll, line)
        emails.setdefault(email, line)
        rows.append({**row, "roll_number": roll, "email": email})

    students, group_count = ROSTERS[name]
    groups = sorted({row.get("group", "") for row in rows if row.get("group")})
    report.check(len(rows) == students, name, f"{len(rows)} students; {students} expected")
    report.check(len(groups) == group_count, name, f"{len(groups)} groups; {group_count} expected")
    report.check(all(row.get("group") for row in rows), name, "a student has no group and would be invisible to group-limited staff")
    extra_time = sum(1 for row in rows if row.get("extra_time_minutes"))
    verdict = "PASS" if len(report.failures) == before else "FAIL"
    print(f"[roster] {name}: {verdict}, {len(rows)} students, groups {', '.join(groups)}, {extra_time} with extra time")
    return rows


# ----- the same data against the product's own code ---------------------------


def cross_check_product(report: Report, papers: dict[str, dict[str, Any]], totals: dict[str, Any]) -> None:
    print("[product] the same data against the product's own code")
    os.environ["SECUREC_ALLOWED_EMAIL_DOMAINS"] = RESERVED_DOMAIN  # as in .env.example; read when settings are first built
    sys.path[:0] = [str(REPO / "services" / "backend"), str(REPO / "services" / "execution-worker")]
    try:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.api.v1.questions import QuestionIn, TestCaseIn
        from app.models import Base, Course, ExaminationGroup, User
        from app.services import auth, roster
        from app.services.jobs import outputs_match as product_match
        from worker import compiler as product_compiler
    except Exception as exc:  # noqa: BLE001 - any import problem means this part did not run
        report.unable("product", f"the backend or worker package could not be imported ({type(exc).__name__}: {exc})")
        return

    where = "product"
    for standard in STANDARDS:
        report.check(product_compiler.compile_arguments(standard) == [f"-std={standard}", *FLAGS, "-o", "main", "main.c", "-lm"],
                     where, f"worker.compiler.compile_arguments({standard!r}) differs from the command used here")
    print("  compile arguments: the worker's fixed command is the one used above")

    disagreements = sum(1 for actual, expected, local in totals["comparisons"]
                        if product_match(actual, expected, "WHITESPACE_NORMALIZED") != local)
    report.check(disagreements == 0, where, f"app.services.jobs.outputs_match disagrees on {disagreements} comparison(s)")
    print(f"  output comparison: the server's function agrees on all {len(totals['comparisons'])} comparisons")

    models = 0
    for name, data in papers.items():
        report.check(set(data["course"]) <= set(Course.__table__.columns.keys()), f"{name}", "course has a key the loader cannot store")
        for number, question in enumerate(data["questions"], start=1):
            try:
                QuestionIn(**{key: question[key] for key in
                              ("title", "body", "input_format", "output_format", "constraints_text", "marks", "starter_code")})
                for kind, group in (("SAMPLE", question["samples"]), ("HIDDEN", question["hidden"])):
                    for case in group:
                        TestCaseIn(kind=kind, stdin_text=case["stdin"], expected_stdout=case["expected_stdout"],
                                   explanation=case.get("explanation", ""))
                        models += 1
                models += 1
            except Exception as exc:  # noqa: BLE001 - a validation error is the finding
                report.check(False, f"{name} Q{number}", f"refused by the questions API models: {exc}")
    print(f"  questions API models: {models} questions and test cases accepted")

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False, autoflush=False) as db:
        auth.ensure_roles(db)
        db.commit()
        for name, (students, group_count) in ROSTERS.items():
            exam = SimpleNamespace(id=uuid.uuid4(), course_id=uuid.uuid4())  # the importer reads only these two
            try:
                preview = roster.validate(db, exam, roster.parse(name, (PILOT / name).read_bytes()))
                problems = sorted({error for row in preview["rows"] for error in row["errors"]})
                accepted = report.check(preview["can_import"], name, f"refused by the importer: {problems}")
                report.check(preview["total"] == students and len(preview["groups"]) == group_count, name,
                             f"the importer sees {preview['total']} students in {len(preview['groups'])} groups")
                if not accepted:
                    continue
                counts = roster.apply(db, exam, preview)
                db.commit()
                again = roster.validate(db, exam, roster.parse(name, (PILOT / name).read_bytes()))
                report.check(counts["users_created"] == students and counts["candidates_added"] == students, name,
                             f"the importer created {counts}")
                report.check(again["can_import"] and {row["action"] for row in again["rows"]} == {"already_enrolled"}, name,
                             "a second import of the same file is not treated as an update")
                stored = db.query(ExaminationGroup).filter(ExaminationGroup.exam_id == exam.id).count()
                print(f"  importer: {name} accepted with SECUREC_ALLOWED_EMAIL_DOMAINS={RESERVED_DOMAIN}; "
                      f"{counts['users_created']} accounts and {stored} groups created; re-import is an update")
            except Exception as exc:  # noqa: BLE001 - report what the importer said
                db.rollback()
                report.check(False, name, f"the importer raised {type(exc).__name__}: {exc}")
        total = db.query(User).count()
        report.check(total == sum(count for count, _ in ROSTERS.values()), where,
                     f"{total} accounts after importing all three rosters into one database")
    engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the synthetic pilot data (sample-data/pilot)")
    parser.add_argument("--compiler", default=os.environ.get("SECUREC_DEV_COMPILER", ""),
                        help="compiler command; default: zig cc from this Python environment, else gcc, clang or cc")
    args = parser.parse_args()

    report = Report()
    totals: dict[str, Any] = {"questions": 0, "sample": 0, "hidden": 0, "passed": 0, "slowest_ms": 0.0,
                              "starter_warnings": 0, "comparisons": []}
    print("SecureC Exam: check of the synthetic pilot data")
    compiler = find_compiler(args.compiler)
    if compiler is None:
        print("No C compiler was found. Run `pip install ziglang` in the virtual environment, or pass --compiler.")
        return 1
    arguments, _ = compile_arguments(compiler, "<standard>")
    print("compile command: " + " ".join(compiler + arguments))
    print("These programs run on this machine WITHOUT isolation. They are the repository's own reference solutions.")

    missing = [name for name in list(PAPERS) + list(ROSTERS) if not (PILOT / name).is_file()]
    if missing:
        print(f"Missing from {PILOT}: {', '.join(missing)}")
        return 1

    papers: dict[str, dict[str, Any]] = {}
    workdir = Path(tempfile.mkdtemp(prefix="securec-pilot-verify-"))
    try:
        for name in PAPERS:
            data = check_paper(PILOT / name, compiler, workdir, report, totals)
            if data is not None:
                papers[name] = data
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    solutions = {q.get("solution_file") for data in papers.values() for q in data["questions"]}
    unused = sorted(p.name for p in (PILOT / "reference_solutions").glob("*.c") if p.name not in solutions)
    report.check(not unused, "reference_solutions", f"files no question refers to: {unused}")

    seen: dict[str, str] = {}
    students = shared = 0
    for name in ROSTERS:
        for row in check_roster(PILOT / name, report):
            students += 1
            for value in (row["roll_number"], row["email"]):
                shared += not report.check(value not in seen, name, f"{value} also appears in {seen.get(value)}")
                seen.setdefault(value, name)

    if not report.failures:
        cross_check_product(report, papers, totals)

    cases = totals["sample"] + totals["hidden"]
    print()
    print(f"Summary: {len(papers)} papers, {totals['questions']} questions, {cases} test cases "
          f"({totals['sample']} sample, {totals['hidden']} hidden): {totals['passed']} passed, {cases - totals['passed']} failed. "
          f"Slowest run {totals['slowest_ms']:.0f} ms. Starter programs: {totals['starter_warnings']} compiler warning(s) in total.")
    print(f"         {len(ROSTERS)} rosters, {students} synthetic students, "
          f"{shared} roll number(s) or email(s) shared between rosters.")
    if report.failures:
        print(f"RESULT: FAIL ({len(report.failures)} problem(s))")
        for failure in report.failures:
            print(f"  - {failure.splitlines()[0]}")
        return 1
    if report.unverified:
        print("RESULT: PARTS 1 AND 2 PASS; PART 3 (the product's own code) WAS NOT RUN AND IS UNVERIFIED")
        return 2
    print("RESULT: PASS (development compiler, no isolation; this says nothing about GCC or the isolate sandbox)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
