#!/usr/bin/env python3
"""A synthetic examination driven through the public proxy, for the deployment validation.

Standard library only, so that it runs on a bare host with python3.

    synthetic_exam.py setup   --state FILE --base https://exam.example.edu [--connect ADDRESS] [--ca FILE] [--students 3]
    synthetic_exam.py signin  --state FILE
    synthetic_exam.py run-job --state FILE [--timeout 180]

``setup`` signs in as an administrator (address and password are read from
the environment variables SYNTH_ADMIN_EMAIL and SYNTH_ADMIN_PASSWORD, never
from the command line), creates an instructor, a course, an examination with
one question, a roster of made-up students and their credentials, publishes
the examination, and writes everything a later step needs into FILE (mode
600). FILE contains passwords and credentials: it is not evidence and must not
be copied into the repository.

``signin`` proves that the instructor and every student in FILE can sign in,
and that a wrong credential is refused.

``run-job`` makes one more examination with one student, takes that student
through joining, the preflight report and the waiting room, starts the
examination, and has the student run three programs against the sample test:
a correct one, one that does not compile and one that never ends. It needs an
accepted execution worker. Exit status: 0 all three ended as expected, 3 the
first job was never picked up (no worker), 1 anything else.

Everything goes through the reverse proxy, with the certificate verified.
Nothing here prints a password, a credential or a token.

STATUS: run during the deployment validation; see docs/DEPLOYMENT_VALIDATION.md.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import secrets
import socket
import ssl
import sys
import time
from typing import Any
from urllib.parse import urlsplit

API = "/api/v1"
CHECKS = [
    "operating_system", "server_connectivity", "clock_sync", "kiosk_mode", "focus_monitoring",
    "foreground_detection", "paste_guard", "content_protection", "virtual_machine", "remote_access",
    "prohibited_apps", "display_configuration", "recovery_storage", "disk_space", "accessibility",
]
CORRECT = (
    "#include <stdio.h>\n"
    "int main(void) {\n"
    "    int a, b;\n"
    '    if (scanf("%d %d", &a, &b) != 2) return 1;\n'
    '    printf("%d\\n", a + b);\n'
    "    return 0;\n"
    "}\n"
)
DOES_NOT_COMPILE = '#include <stdio.h>\nint main(void) {\n    printf("%d\\n", undeclared_name);\n    return 0;\n}\n'
NEVER_ENDS = "int main(void) {\n    volatile unsigned long n = 0;\n    for (;;) n++;\n    return 0;\n}\n"


class Failure(Exception):
    pass


class _PinnedConnection(http.client.HTTPSConnection):
    """HTTPS to a chosen address while verifying the certificate for the host name."""

    def __init__(self, host: str, port: int, connect_to: str, context: ssl.SSLContext) -> None:
        super().__init__(host, port, timeout=60, context=context)
        self._connect_to = connect_to
        self._tls = context

    def connect(self) -> None:
        raw = socket.create_connection((self._connect_to, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


class Client:
    def __init__(self, base: str, connect: str | None, ca: str | None) -> None:
        parts = urlsplit(base)
        if parts.scheme != "https" or not parts.hostname:
            raise Failure("--base must be an https URL")
        self.host = parts.hostname
        self.port = parts.port or 443
        self.connect_to = connect or self.host
        self.context = ssl.create_default_context(cafile=ca or None)

    def call(self, method: str, path: str, body: Any = None, token: str | None = None,
             raw: tuple[bytes, str] | None = None, expect: tuple[int, ...] = (200, 201, 202)) -> Any:
        headers = {"Accept": "application/json"}
        payload = None
        if raw is not None:
            payload, headers["Content-Type"] = raw
        elif body is not None:
            payload = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        connection = _PinnedConnection(self.host, self.port, self.connect_to, self.context)
        try:
            connection.request(method, API + path, body=payload, headers=headers)
            response = connection.getresponse()
            text = response.read().decode("utf-8", "replace")
        finally:
            connection.close()
        if response.status not in expect:
            try:
                error = json.loads(text).get("error", {})
                detail = f"{error.get('code')}: {error.get('message')}"
            except ValueError:
                detail = text[:200]
            raise Failure(f"{method} {path} -> HTTP {response.status} ({detail})")
        return json.loads(text).get("data") if text else None


def strong_password() -> str:
    # Letters, digits and hyphens only: nothing a shell would need to quote.
    return f"Val-{secrets.token_hex(8)}-Aa1"


def load(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def save(path: str, state: dict[str, Any]) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)
        handle.write("\n")
    os.chmod(path, 0o600)


def client_of(state: dict[str, Any]) -> Client:
    return Client(state["base"], state.get("connect"), state.get("ca"))


def create_exam(api: Client, staff: str, course_id: str, label: str, students: int) -> dict[str, Any]:
    """A published examination with one question, a roster of made-up students and their credentials."""
    tag = secrets.token_hex(3).upper()
    exam = api.call("POST", "/exams", {"course_id": course_id, "name": f"{label} {tag}", "duration_minutes": 180}, token=staff)
    question = api.call("POST", f"/exams/{exam['id']}/questions", {
        "title": "Sum of two integers", "body": "Read two integers and print their sum.", "marks": 10,
        "starter_code": "#include <stdio.h>\nint main(void) {\n    return 0;\n}\n"}, token=staff)
    api.call("POST", f"/questions/{question['id']}/test-cases",
             {"kind": "SAMPLE", "stdin_text": "1 2\n", "expected_stdout": "3\n"}, token=staff)
    api.call("POST", f"/questions/{question['id']}/test-cases",
             {"kind": "HIDDEN", "stdin_text": "40 2\n", "expected_stdout": "42\n"}, token=staff)
    rows = ["roll_number,name,email,group"] + [
        f"{tag}{i:03d},Synthetic Student {tag} {i:03d},{tag.lower()}{i:03d}@validation.test,A"
        for i in range(1, students + 1)
    ]
    boundary = "----securec" + secrets.token_hex(12)
    multipart = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="roster.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n" + "\n".join(rows) + f"\r\n--{boundary}--\r\n"
    ).encode()
    api.call("POST", f"/exams/{exam['id']}/roster/import", token=staff,
             raw=(multipart, f"multipart/form-data; boundary={boundary}"))
    issued = api.call("POST", f"/exams/{exam['id']}/roster/credentials", {}, token=staff)
    api.call("POST", f"/exams/{exam['id']}/publish", token=staff)
    code = api.call("GET", f"/exams/{exam['id']}", token=staff)["access_code"]
    return {
        "exam_id": exam["id"], "exam_name": f"{label} {tag}", "access_code": code, "question_id": question["id"],
        # "instance" stands for the student's laptop. A credential belongs to the first device that
        # uses it, so every later sign-in of this student has to come from the same one.
        "students": [{"roll_number": row["roll_number"], "credential": row["credential"], "instance": secrets.token_hex(12)}
                     for row in issued],
    }


def cmd_setup(args: argparse.Namespace) -> int:
    admin_email = os.environ.get("SYNTH_ADMIN_EMAIL", "")
    admin_password = os.environ.get("SYNTH_ADMIN_PASSWORD", "")
    if not admin_email or not admin_password:
        raise Failure("SYNTH_ADMIN_EMAIL and SYNTH_ADMIN_PASSWORD must be set in the environment")
    api = Client(args.base, args.connect, args.ca)
    tag = secrets.token_hex(3).upper()
    admin = api.call("POST", "/auth/login", {"email": admin_email, "password": admin_password})["access_token"]
    print("ok: the administrator signed in through the proxy")
    instructor_email = f"instructor-{tag.lower()}@validation.test"
    instructor_password = strong_password()
    teacher = api.call("POST", "/users", {"email": instructor_email, "full_name": f"Validation Instructor {tag}",
                                           "roles": ["instructor"], "password": instructor_password}, token=admin)
    course = api.call("POST", "/courses", {"code": f"VAL{tag}", "name": f"Deployment validation {tag}"}, token=admin)
    api.call("POST", f"/courses/{course['id']}/instructors", {"user_id": teacher["id"]}, token=admin)
    staff = api.call("POST", "/auth/login", {"email": instructor_email, "password": instructor_password})["access_token"]
    print("ok: an instructor account was created and signed in")
    exam = create_exam(api, staff, course["id"], "Deployment validation examination", args.students)
    print(f"ok: examination {exam['exam_id']} published with {len(exam['students'])} synthetic students and one question")
    save(args.state, {
        "base": args.base, "connect": args.connect, "ca": args.ca,
        "admin_email": admin_email, "admin_password": admin_password,
        "instructor_email": instructor_email, "instructor_password": instructor_password,
        "course_id": course["id"], **exam,
    })
    print(f"ok: sign-in details written to {args.state} (mode 600; not evidence)")
    return 0


def student_token(api: Client, student: dict[str, str], instance: str) -> str:
    return api.call("POST", "/auth/student/credential-login", {
        "identifier": student["roll_number"], "credential": student["credential"], "client_instance_id": instance,
    })["access_token"]


def cmd_signin(args: argparse.Namespace) -> int:
    state = load(args.state)
    api = client_of(state)
    staff = api.call("POST", "/auth/login", {"email": state["instructor_email"], "password": state["instructor_password"]})
    me = api.call("GET", "/auth/me", token=staff["access_token"])
    status = api.call("GET", "/exams/" + state["exam_id"], token=staff["access_token"])["status"]
    print(f"ok: staff sign-in: {me.get('email', state['instructor_email'])}; the examination is {status}")
    if any("instance" not in student for student in state["students"]):
        # A state file written before the device was remembered: its credentials are bound to devices
        # nobody knows any more, and the server rightly refuses them from anywhere else
        # (CREDENTIAL_ALREADY_USED). New ones are issued, as an invigilator would for a student
        # whose laptop was replaced.
        issued = api.call("POST", f"/exams/{state['exam_id']}/roster/credentials", {"regenerate": True}, token=staff["access_token"])
        fresh = {row["roll_number"]: row["credential"] for row in issued}
        for student in state["students"]:
            student["credential"] = fresh[student["roll_number"]]
            student["instance"] = secrets.token_hex(12)
        save(args.state, state)
        print(f"ok: new credentials issued for {len(fresh)} student(s) whose earlier ones were bound to a device of an earlier run")
    for student in state["students"]:
        token = student_token(api, student, student["instance"])
        me = api.call("GET", "/auth/me", token=token)
        print(f"ok: student sign-in: {student['roll_number']} ({me.get('full_name', '?')})")
    try:  # the same credential from another device is refused: it is bound to the first one
        student_token(api, state["students"][0], secrets.token_hex(12))
    except Failure as refused:
        print(f"ok: a credential already used on one device is refused on another ({str(refused).split(' -> ')[-1]})")
    else:
        raise Failure("a credential bound to one device was ACCEPTED from another")
    wrong = dict(state["students"][0], credential="WRONG-WRONG-WRONG")
    try:
        student_token(api, wrong, state["students"][0]["instance"])
    except Failure as refused:
        print(f"ok: a wrong credential is refused ({str(refused).split(' -> ')[-1]})")
    else:
        raise Failure("a wrong credential was ACCEPTED")
    return 0


def wait_for_job(api: Client, token: str, job_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        job = api.call("GET", f"/jobs/{job_id}", token=token)
        if job["status"] in ("COMPLETED", "FAILED", "CANCELLED") or time.monotonic() >= deadline:
            return job
        time.sleep(1.0)


def cmd_run_job(args: argparse.Namespace) -> int:
    state = load(args.state)
    api = client_of(state)
    staff = api.call("POST", "/auth/login",
                     {"email": state["instructor_email"], "password": state["instructor_password"]})["access_token"]
    # An examination of its own for every run: the one made by "setup" stays
    # published and untouched for a person to try from a second computer.
    state = {**state, **create_exam(api, staff, state["course_id"], "Compile-and-run job examination", 1)}
    print(f"ok: examination {state['exam_id']} made for this job run")
    student = state["students"][0]
    instance, launch = secrets.token_hex(12), secrets.token_hex(12)
    token = student_token(api, student, instance)
    session = api.call("POST", "/sessions/join", {
        "access_code": state["access_code"], "client_instance_id": instance, "client_launch_id": launch,
        "platform": "linux", "os_version": "deployment validation", "app_version": "0.1.0"}, token=token)["session_id"]
    checks = [{"key": key, "status": "SUPPORTED_ACTIVE", "detail": "", "data": {}} for key in CHECKS]
    api.call("POST", f"/sessions/{session}/preflight", {"checks": checks}, token=token)
    api.call("POST", f"/sessions/{session}/acknowledge-policy", token=token)
    api.call("POST", f"/sessions/{session}/enter-waiting-room", token=token)
    if api.call("GET", f"/exams/{state['exam_id']}", token=staff)["status"] == "PUBLISHED":
        api.call("POST", f"/exams/{state['exam_id']}/start", token=staff)
    current = api.call("GET", f"/sessions/{session}", token=token)["state"]
    if current != "EXAM_ACTIVE":
        raise Failure(f"the student's session is {current}, not EXAM_ACTIVE")
    question = api.call("GET", f"/sessions/{session}/paper", token=token)[0]["id"]
    print(f"ok: student {student['roll_number']} joined, passed the preflight report and is writing the examination")

    def run(label: str, source: str, revision: int) -> dict[str, Any]:
        submitted = api.call("POST", "/run", {
            "session_id": session, "question_id": question, "source": source, "revision_no": revision,
            "mode": "SAMPLES", "client_request_id": secrets.token_hex(12)}, token=token)
        job = wait_for_job(api, token, submitted["job_id"], args.timeout)
        results = job.get("results") or []
        summary = ", ".join(f"{r.get('outcome')} passed={r.get('passed')} cpu={r.get('cpu_time_ms')}ms" for r in results)
        print(f"job [{label}]: status {job['status']}; compile {job['compile']['outcome']}; results: {summary or 'none'}")
        return job

    first = run("correct program", CORRECT, 1)
    if first["status"] in ("QUEUED", "RUNNING"):
        print(f"UNABLE: the job was still {first['status']} after {args.timeout:.0f} s: no accepted execution worker took it")
        return 3
    problems = []
    if not (first["status"] == "COMPLETED" and first["results"] and all(r.get("passed") for r in first["results"])):
        problems.append("the correct program did not pass the sample test")
    else:
        print(f"ok: the correct program compiled, ran in the sandbox and printed {first['results'][0].get('stdout')!r}")
    second = run("program that does not compile", DOES_NOT_COMPILE, 2)
    if second["compile"]["outcome"] != "ERROR" or "undeclared_name" not in (second["compile"]["diagnostics"] or ""):
        problems.append(f"the broken program was reported as {second['compile']['outcome']}")
    else:
        print("ok: the broken program was reported as a compile error, with the compiler's diagnostics")
    third = run("program that never ends", NEVER_ENDS, 3)
    outcomes = [r.get("outcome") for r in third.get("results") or []]
    if third["status"] != "COMPLETED" or not outcomes or any(o != "TIME_LIMIT_EXCEEDED" for o in outcomes):
        problems.append(f"the endless program ended as {third['status']} {outcomes}")
    else:
        print("ok: the endless program was stopped at its time limit")
    for problem in problems:
        print(f"FAILED: {problem}")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup")
    setup.add_argument("--state", required=True)
    setup.add_argument("--base", required=True)
    setup.add_argument("--connect")
    setup.add_argument("--ca")
    setup.add_argument("--students", type=int, default=3)
    setup.set_defaults(func=cmd_setup)
    signin = commands.add_parser("signin")
    signin.add_argument("--state", required=True)
    signin.set_defaults(func=cmd_signin)
    job = commands.add_parser("run-job")
    job.add_argument("--state", required=True)
    job.add_argument("--timeout", type=float, default=180.0)
    job.set_defaults(func=cmd_run_job)
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except Failure as failure:
        print(f"FAILED: {failure}")
        return 1
    except (OSError, ssl.SSLError) as failure:
        print(f"FAILED: {type(failure).__name__}: {failure}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
