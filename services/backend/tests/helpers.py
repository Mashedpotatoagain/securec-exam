"""Scenario helpers shared by the tests.

``World`` drives the system through its public HTTP API, exactly as the web
portal, the desktop client and an execution worker would.
"""

from __future__ import annotations

import hashlib
import io
import secrets
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi.testclient import TestClient

from app.db import session_factory
from app.enums import Role
from app.services import auth as auth_service

API = "/api/v1"
WORKER_TOKEN = "test-worker-token-0123456789abcdef"
STAFF_PASSWORD = "Correct-Horse-42!"
APP_VERSION = "0.1.0"

ROSTER_CSV = """roll_number,name,email,group,section
CS001,Student One,cs001@college.edu,A,1
CS002,Student Two,cs002@college.edu,A,1
CS003,Student Three,cs003@college.edu,B,2
CS004,Student Four,cs004@college.edu,B,2
"""

HELLO = '#include <stdio.h>\nint main(void) {\n    printf("hello\\n");\n    return 0;\n}\n'

PASSING_CHECKS = [
    "operating_system", "server_connectivity", "clock_sync", "kiosk_mode", "focus_monitoring",
    "foreground_detection", "paste_guard", "content_protection", "virtual_machine", "remote_access",
    "prohibited_apps", "display_configuration", "recovery_storage", "disk_space", "accessibility",
]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def token_id() -> str:
    return secrets.token_hex(12)


@dataclass
class Actor:
    """A signed-in user with a ready-made Authorization header."""

    client: TestClient
    access_token: str
    refresh_token: str
    user: dict[str, Any]
    instance_id: str = field(default_factory=token_id)
    launch_id: str = field(default_factory=token_id)
    session_id: str | None = None
    revision: dict[str, int] = field(default_factory=dict)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    @property
    def id(self) -> str:
        return self.user["id"]

    def get(self, path: str, **kwargs: Any):
        return self.client.get(API + path, headers=self.headers, **kwargs)

    def post(self, path: str, json: Any = None, **kwargs: Any):
        return self.client.post(API + path, headers=self.headers, json=json, **kwargs)

    def put(self, path: str, json: Any = None, **kwargs: Any):
        return self.client.put(API + path, headers=self.headers, json=json, **kwargs)

    def patch(self, path: str, json: Any = None, **kwargs: Any):
        return self.client.patch(API + path, headers=self.headers, json=json, **kwargs)

    def delete(self, path: str, **kwargs: Any):
        return self.client.delete(API + path, headers=self.headers, **kwargs)

    # ----- student conveniences ------------------------------------------

    def next_revision(self, question_id: str) -> int:
        self.revision[question_id] = self.revision.get(question_id, 0) + 1
        return self.revision[question_id]

    def save(self, question_id: str, source: str, origin: str = "ONLINE"):
        return self.post(
            f"/sessions/{self.session_id}/revisions",
            {"items": [{"question_id": question_id, "revision_no": self.next_revision(question_id),
                        "source": source, "sha256": sha(source), "origin": origin}]},
        )

    def heartbeat(self, **extra: Any):
        return self.post(f"/sessions/{self.session_id}/heartbeat", {"client_instance_id": self.instance_id, **extra})

    def event(self, category: str, confidence: str = "HIGH", **details: Any):
        return self.post(
            f"/sessions/{self.session_id}/events",
            {"events": [{"client_event_id": token_id(), "category": category,
                         "occurred_at": "2026-01-01T00:00:00Z", "confidence": confidence,
                         "detection_source": "test", "details": details}]},
        )

    def submit(self, sources: dict[str, str] | None = None, key: str | None = None):
        final = [
            {"question_id": q, "revision_no": self.next_revision(q), "source": s, "sha256": sha(s)}
            for q, s in (sources or {}).items()
        ]
        return self.post(
            f"/sessions/{self.session_id}/submit",
            {"idempotency_key": key or secrets.token_hex(16), "final_sources": final},
        )

    def state(self) -> str:
        return self.get(f"/sessions/{self.session_id}").json()["data"]["state"]


class World:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.admin = self.make_staff("admin@college.edu", "Ada Admin", [Role.SYSTEM_ADMIN])
        self.instructor = self.make_staff("instructor@college.edu", "Ivan Instructor", [Role.INSTRUCTOR])
        self.course_id = self.admin.post("/courses", {"code": "CS101", "name": "Programming in C"}).json()["data"]["id"]
        self.admin.post(f"/courses/{self.course_id}/instructors", {"user_id": self.instructor.id})
        self.exam_id: str = ""
        self.questions: list[dict[str, Any]] = []
        self.credentials: dict[str, str] = {}

    # ----- people ----------------------------------------------------------

    def make_staff(self, email: str, name: str, roles: list[Role]) -> Actor:
        with session_factory()() as db:
            auth_service.create_user(db, email, name, roles, STAFF_PASSWORD)
            db.commit()
        return self.login(email)

    def login(self, email: str, password: str = STAFF_PASSWORD) -> Actor:
        response = self.client.post(f"{API}/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        return Actor(self.client, data["access_token"], data["refresh_token"], data["user"])

    def student(self, roll: str, instance_id: str | None = None) -> Actor:
        instance = instance_id or token_id()
        response = self.client.post(
            f"{API}/auth/student/credential-login",
            json={"identifier": roll, "credential": self.credentials[roll], "client_instance_id": instance},
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        return Actor(self.client, data["access_token"], data["refresh_token"], data["user"], instance_id=instance)

    # ----- examination set-up ---------------------------------------------

    def create_exam(self, **overrides: Any) -> str:
        body = {"course_id": self.course_id, "name": "Midterm", "duration_minutes": 60, **overrides}
        response = self.instructor.post("/exams", body)
        assert response.status_code == 201, response.text
        self.exam_id = response.json()["data"]["id"]
        return self.exam_id

    def add_question(self, title: str = "Sum", hidden: bool = True, **overrides: Any) -> dict[str, Any]:
        body = {"title": title, "body": "Read two integers and print their sum.", "marks": 10,
                "starter_code": "#include <stdio.h>\nint main(void) {\n    return 0;\n}\n", **overrides}
        response = self.instructor.post(f"/exams/{self.exam_id}/questions", body)
        assert response.status_code == 201, response.text
        question = response.json()["data"]
        self.instructor.post(f"/questions/{question['id']}/test-cases",
                             {"kind": "SAMPLE", "stdin_text": "1 2\n", "expected_stdout": "3\n"})
        if hidden:
            self.instructor.post(f"/questions/{question['id']}/test-cases",
                                 {"kind": "HIDDEN", "stdin_text": "40 2\n", "expected_stdout": "42\n"})
        self.questions.append(question)
        return question

    def import_roster(self, csv_text: str = ROSTER_CSV) -> dict[str, Any]:
        response = self.instructor.post(
            f"/exams/{self.exam_id}/roster/import",
            files={"file": ("roster.csv", io.BytesIO(csv_text.encode()), "text/csv")},
        )
        assert response.status_code == 200, response.text
        issued = self.instructor.post(f"/exams/{self.exam_id}/roster/credentials", {}).json()["data"]
        self.credentials.update({row["roll_number"]: row["credential"] for row in issued})
        return response.json()["data"]

    def access_code(self) -> str:
        return self.instructor.get(f"/exams/{self.exam_id}").json()["data"]["access_code"]

    def ready_exam(self, questions: int = 2, **overrides: Any) -> str:
        """A published examination with questions, a roster and credentials."""
        self.create_exam(**overrides)
        for index in range(questions):
            self.add_question(f"Question {index + 1}")
        self.import_roster()
        assert self.instructor.post(f"/exams/{self.exam_id}/publish").status_code == 200
        return self.exam_id

    def start(self) -> None:
        response = self.instructor.post(f"/exams/{self.exam_id}/start")
        assert response.status_code == 200, response.text

    # ----- student journey -------------------------------------------------

    def join(self, student: Actor, expect: int = 200, **overrides: Any):
        body = {"access_code": self.access_code(), "client_instance_id": student.instance_id,
                "client_launch_id": student.launch_id, "platform": "windows",
                "os_version": "Windows 11", "app_version": APP_VERSION, **overrides}
        response = student.post("/sessions/join", body)
        assert response.status_code == expect, response.text
        if response.status_code == 200:
            student.session_id = response.json()["data"]["session_id"]
        return response

    def preflight(self, student: Actor, overrides: dict[str, str] | None = None, data: dict[str, dict] | None = None):
        checks = []
        for key in PASSING_CHECKS:
            status = (overrides or {}).get(key, "SUPPORTED_ACTIVE")
            checks.append({"key": key, "status": status, "detail": "", "data": (data or {}).get(key, {})})
        return student.post(f"/sessions/{student.session_id}/preflight", {"checks": checks})

    def enter(self, roll: str) -> Actor:
        """Sign in, join, pass preflight, acknowledge and enter the waiting room."""
        student = self.student(roll)
        self.join(student)
        assert self.preflight(student).json()["data"]["passed"]
        assert student.post(f"/sessions/{student.session_id}/acknowledge-policy").status_code == 200
        response = student.post(f"/sessions/{student.session_id}/enter-waiting-room")
        assert response.status_code == 200, response.text
        return student

    def active_student(self, roll: str = "CS001") -> Actor:
        """A student writing a started examination."""
        if not self.exam_id:
            self.ready_exam()
        student = self.enter(roll)
        status = self.instructor.get(f"/exams/{self.exam_id}").json()["data"]["status"]
        if status == "PUBLISHED":
            self.start()
        assert student.state() == "EXAM_ACTIVE"
        return student

    def paper(self, student: Actor) -> list[dict[str, Any]]:
        response = student.get(f"/sessions/{student.session_id}/paper")
        assert response.status_code == 200, response.text
        return response.json()["data"]

    # ----- worker ----------------------------------------------------------

    @property
    def worker_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {WORKER_TOKEN}"}

    def worker_alive(self, worker_id: str = "worker-1", selftest: bool = True) -> None:
        response = self.client.post(
            "/internal/v1/worker/heartbeat", headers=self.worker_headers,
            json={"worker_id": worker_id, "sandbox": "fake", "selftest_passed": selftest, "info": {}},
        )
        assert response.status_code == 200, response.text

    def worker_claim(self, worker_id: str = "worker-1") -> dict[str, Any] | None:
        response = self.client.post(
            "/internal/v1/worker/claim", headers=self.worker_headers, json={"worker_id": worker_id, "wait_seconds": 0}
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["job"]

    def worker_finish(self, job: dict[str, Any], compile_outcome: str = "SUCCESS", outputs: dict[str, str] | None = None,
                      diagnostics: str = "", worker_id: str = "worker-1", run_outcome: str = "SUCCESS") -> bool:
        """Complete a claimed job the way a worker would."""
        runs = []
        if compile_outcome in ("SUCCESS", "SUCCESS_WITH_WARNINGS"):
            for run in job["runs"]:
                stdout = (outputs or {}).get(run["stdin"], "")
                runs.append({"run_id": run["run_id"], "outcome": run_outcome, "exit_code": 0, "stdout": stdout,
                             "stderr": "", "cpu_time_ms": 3, "wall_time_ms": 5, "memory_kb": 900})
        response = self.client.post(
            f"/internal/v1/worker/jobs/{job['job_id']}/result", headers=self.worker_headers,
            json={"worker_id": worker_id, "result": {"compile": {"outcome": compile_outcome, "diagnostics": diagnostics,
                                                                  "warning_count": 0}, "runs": runs}},
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["accepted"]

    def drain_worker(self, outputs: Any = None) -> int:
        """Run every queued job.

        ``outputs`` maps stdin to stdout, or is a callable taking the claimed
        job and returning such a mapping (to behave differently per source).
        """
        self.worker_alive()
        done = 0
        while True:
            job = self.worker_claim()
            if job is None:
                return done
            self.worker_finish(job, outputs=outputs(job) if callable(outputs) else outputs)
            done += 1


def new_uuid() -> str:
    return str(uuid.uuid4())
