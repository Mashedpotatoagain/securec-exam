"""Run the backend as separate processes against PostgreSQL, as production does.

The backend's own test suite drives the application in-process with a test
client. That shows the logic is right; it cannot show what happens when several
server processes handle requests for the same student at the same instant, or
when the database or Redis goes away underneath them. This harness starts real
processes for that:

    N public API processes     (uvicorn app.main:app, scheduler off)
    1 scheduler process        (the same application with the sweepers on)
    1 or more worker listeners (uvicorn app.internal_main:app)

which is the layout of ``infrastructure/deployment/docker-compose.prod.yml``
without the reverse proxy. The schema is created by the Alembic migration, not
by ``create_all``. Requests are spread over the API processes in turn, so
consecutive requests of one student reach different processes.

The processes run with ``SECUREC_ENV=development``: production mode insists on
https origins and on Redis. Tests that need Redis are skipped unless
``SECUREC_TEST_REDIS_URL`` names a real server.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import os
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import psutil
from sqlalchemy import Engine, create_engine, text

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "services" / "backend"
WORKER_TOKEN = "harness-worker-token-0123456789abcdef-0123"
SECRET_KEY = "harness-secret-key-0123456789abcdef-0123456789"
ADMIN = ("harness-admin@college.edu", "Harness-Admin-2026!")
INSTRUCTOR = ("harness-instructor@college.edu", "Harness-Teach-2026!")
CHECKS = [
    "operating_system", "server_connectivity", "clock_sync", "kiosk_mode", "focus_monitoring",
    "foreground_detection", "paste_guard", "content_protection", "virtual_machine", "remote_access",
    "prohibited_apps", "display_configuration", "recovery_storage", "disk_space", "accessibility",
]
SOURCE = '#include <stdio.h>\nint main(void){int a,b;scanf("%d %d",&a,&b);printf("%d\\n",a+b);return 0;}\n'


def sha(source: str) -> str:
    return hashlib.sha256(source.encode()).hexdigest()


def database_url() -> str:
    return os.environ.get("SECUREC_TEST_DATABASE_URL", "").strip()


def redis_url() -> str:
    return os.environ.get("SECUREC_TEST_REDIS_URL", "").strip()


def requires_redis() -> str:
    """The Redis URL for tests that need a real server; skips the test when there is none."""
    import pytest

    url = redis_url()
    if not url:
        pytest.skip("Blocked by external requirements: needs SECUREC_TEST_REDIS_URL pointing at a real Redis server")
    return url


def free_port_block(count: int, start: int = 18100) -> int:
    """First port of ``count`` consecutive ports nobody is listening on."""
    listening = {c.laddr.port for c in psutil.net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN}
    port = start
    while any(p in listening for p in range(port, port + count)):
        port += count
    return port


class Api:
    """HTTP client that sends each request to the next API process in turn."""

    def __init__(self, bases: list[str], timeout: float = 60) -> None:
        self.bases = bases
        limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
        self._clients = [httpx.Client(base_url=f"{base}/api/v1", timeout=timeout, limits=limits) for base in bases]
        self._turn = itertools.count()

    def client(self, index: int | None = None) -> httpx.Client:
        if index is None:
            index = next(self._turn)
        return self._clients[index % len(self._clients)]

    def request(self, method: str, path: str, *, process: int | None = None, **kwargs: Any) -> httpx.Response:
        return self.client(process).request(method, path, **kwargs)

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", path, **kwargs)

    def close(self) -> None:
        for client in self._clients:
            client.close()


class Cluster:
    def __init__(
        self,
        url: str,
        api_processes: int = 1,
        schedulers: int = 1,
        internal_listeners: int = 1,
        redis: str = "",
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.url = url
        self.redis = redis
        self.api_processes = api_processes
        self.schedulers = schedulers
        self.internal_listeners = internal_listeners
        self.extra_env = extra_env or {}
        self.work = Path(tempfile.mkdtemp(prefix="securec-cluster-"))
        self._processes: list[tuple[str, subprocess.Popen[bytes]]] = []
        self.api_bases: list[str] = []
        self.internal_bases: list[str] = []
        self.scheduler_bases: list[str] = []
        self.api: Api | None = None
        # pre_ping: tests restart the database, and a pooled connection does not survive that.
        self.engine: Engine = create_engine(url, pool_size=5, max_overflow=20, pool_pre_ping=True)

    # ----- environment and database ------------------------------------------

    def env(self, scheduler: bool) -> dict[str, str]:
        return {
            **os.environ,
            "SECUREC_ENV": "development",
            "SECUREC_DATABASE_URL": self.url,
            "SECUREC_REDIS_URL": self.redis,
            "SECUREC_AUTO_CREATE_SCHEMA": "0",
            "SECUREC_RUN_SCHEDULER": "1" if scheduler else "0",
            "SECUREC_SERVE_INTERNAL_API": "0",
            "SECUREC_WORKER_TOKEN": WORKER_TOKEN,
            "SECUREC_SECRET_KEY": SECRET_KEY,
            "SECUREC_ALLOWED_EMAIL_DOMAINS": "",
            "SECUREC_DEMO_MODE": "0",
            # One address stands in for every student here.
            "SECUREC_LOGIN_RATE_PER_MINUTE": "1000000",
            "SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE": "1000000",
            "SECUREC_API_RATE_PER_MINUTE": "1000000",
            "SECUREC_LOG_LEVEL": "WARNING",
            **self.extra_env,
        }

    def reset_database(self) -> None:
        """Empty the database and build the schema with the real migration."""
        with self.engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        self.engine.dispose()
        self.cli("migrate")

    def cli(self, *args: str) -> str:
        done = subprocess.run(
            [sys.executable, "-m", "app.cli", *args], cwd=BACKEND, env=self.env(False), capture_output=True, text=True,
        )
        if done.returncode != 0:
            raise RuntimeError(f"app.cli {' '.join(args[:1])} failed:\n{done.stdout}\n{done.stderr}")
        return done.stdout

    # ----- processes ----------------------------------------------------------

    def _spawn(self, name: str, module: str, port: int, scheduler: bool) -> None:
        log = open(self.work / f"{name}.log", "ab")  # noqa: SIM115 - closed with the process
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", module, "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=BACKEND, env=self.env(scheduler), stdout=log, stderr=subprocess.STDOUT,
        )
        self._processes.append((name, process))

    def start(self, reset: bool = True) -> Cluster:
        if reset:
            self.reset_database()
        total = self.api_processes + self.schedulers + self.internal_listeners
        port = free_port_block(total)
        for index in range(self.api_processes):
            self._spawn(f"api-{index}", "app.main:app", port, scheduler=False)
            self.api_bases.append(f"http://127.0.0.1:{port}")
            port += 1
        for index in range(self.schedulers):
            self._spawn(f"scheduler-{index}", "app.main:app", port, scheduler=True)
            self.scheduler_bases.append(f"http://127.0.0.1:{port}")
            port += 1
        for index in range(self.internal_listeners):
            self._spawn(f"internal-{index}", "app.internal_main:app", port, scheduler=False)
            self.internal_bases.append(f"http://127.0.0.1:{port}")
            port += 1
        self.wait_ready()
        self.api = Api(self.api_bases)
        return self

    def wait_ready(self, timeout: float = 90) -> None:
        deadline = time.time() + timeout
        pending = [f"{base}/api/v1/health" for base in self.api_bases + self.scheduler_bases]
        pending += [f"{base}/internal/health" for base in self.internal_bases]
        while pending and time.time() < deadline:
            for name, process in self._processes:
                if process.poll() is not None:
                    raise RuntimeError(f"{name} exited with {process.returncode}:\n{self.log(name)[-3000:]}")
            still = []
            for address in pending:
                try:
                    if httpx.get(address, timeout=2).status_code == 200:
                        continue
                except httpx.HTTPError:
                    pass
                still.append(address)
            pending = still
            if pending:
                time.sleep(0.3)
        if pending:
            raise RuntimeError(f"not ready after {timeout} s: {pending}")

    def log(self, name: str) -> str:
        try:
            return (self.work / f"{name}.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def logs(self) -> str:
        return "\n".join(f"--- {name} ---\n{self.log(name)}" for name, _ in self._processes)

    def tracebacks(self) -> int:
        return self.logs().count("Traceback (most recent call last)")

    def process_ids(self) -> dict[str, int]:
        return {name: process.pid for name, process in self._processes}

    def kill(self, name: str) -> None:
        """Kill one process abruptly, as a crash would."""
        for label, process in self._processes:
            if label == name:
                _kill_tree(process)

    def stop(self) -> None:
        if self.api is not None:
            self.api.close()
        for _, process in self._processes:
            _kill_tree(process)
        self._processes.clear()
        self.engine.dispose()

    # ----- convenience --------------------------------------------------------

    def sql(self, statement: str, **params: Any) -> list[tuple[Any, ...]]:
        with self.engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(statement), params).all()]

    def scalar(self, statement: str, **params: Any) -> Any:
        with self.engine.connect() as connection:
            return connection.execute(text(statement), params).scalar()


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    try:
        parent = psutil.Process(process.pid)
        tree = [parent, *parent.children(recursive=True)]
    except psutil.Error:
        tree = []
    for item in reversed(tree):
        try:
            item.kill()
        except psutil.Error:
            pass
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()


@contextmanager
def running(url: str, **kwargs: Any) -> Iterator[Cluster]:
    cluster = Cluster(url, **kwargs)
    try:
        cluster.start()
        yield cluster
    finally:
        cluster.stop()


# ----- an examination, and students who take it ----------------------------------


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def ok(response: httpx.Response) -> Any:
    assert response.status_code < 400, f"{response.request.method} {response.request.url} -> {response.status_code} {response.text[:400]}"
    return response.json()["data"]


def prepare_exam(cluster: Cluster, students: int, duration_minutes: int = 60, questions: int = 2) -> dict[str, Any]:
    """Staff accounts, a course, a published examination with a roster. Returns what tests need.

    Every call makes its own instructor, course and students, so several
    examinations can live in one database.
    """
    api = cluster.api
    assert api is not None
    tag = secrets.token_hex(3).upper()
    if not getattr(cluster, "_admin_created", False):
        cluster.cli("create-admin", "--email", ADMIN[0], "--name", "Harness Admin", "--password", ADMIN[1])
        cluster._admin_created = True  # type: ignore[attr-defined]
    admin = bearer(ok(api.post("/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}))["access_token"])
    instructor_email = f"instructor-{tag.lower()}@college.edu"
    teacher = ok(api.post("/users", headers=admin, json={
        "email": instructor_email, "full_name": f"Harness Instructor {tag}", "roles": ["instructor"], "password": INSTRUCTOR[1]}))
    course = ok(api.post("/courses", headers=admin, json={"code": f"H{tag}", "name": f"Harness {tag}"}))
    ok(api.post(f"/courses/{course['id']}/instructors", headers=admin, json={"user_id": teacher["id"]}))
    staff_token = ok(api.post("/auth/login", json={"email": instructor_email, "password": INSTRUCTOR[1]}))["access_token"]
    staff = bearer(staff_token)
    exam = ok(api.post("/exams", headers=staff, json={
        "course_id": course["id"], "name": "Harness examination", "duration_minutes": duration_minutes}))
    question_ids = []
    for index in range(questions):
        question = ok(api.post(f"/exams/{exam['id']}/questions", headers=staff, json={
            "title": f"Question {index + 1}", "body": "Sum two integers.", "marks": 10}))
        question_ids.append(question["id"])
        ok(api.post(f"/questions/{question['id']}/test-cases", headers=staff, json={
            "kind": "SAMPLE", "stdin_text": "1 2\n", "expected_stdout": "3\n"}))
        ok(api.post(f"/questions/{question['id']}/test-cases", headers=staff, json={
            "kind": "HIDDEN", "stdin_text": "40 2\n", "expected_stdout": "42\n"}))
    rows = ["roll_number,name,email,group"] + [
        f"{tag}{i:04d},Harness Student {tag} {i:04d},{tag.lower()}{i:04d}@college.edu,{'A' if i % 2 else 'B'}"
        for i in range(1, students + 1)
    ]
    files = {"file": ("roster.csv", io.BytesIO("\n".join(rows).encode()), "text/csv")}
    ok(api.post(f"/exams/{exam['id']}/roster/import", headers=staff, files=files))
    credentials = ok(api.post(f"/exams/{exam['id']}/roster/credentials", headers=staff, json={}))
    ok(api.post(f"/exams/{exam['id']}/publish", headers=staff))
    code = ok(api.get(f"/exams/{exam['id']}", headers=staff))["access_code"]
    return {
        "exam_id": exam["id"], "access_code": code, "staff": staff, "staff_token": staff_token, "admin": admin,
        "question_ids": question_ids,
        "credentials": {row["roll_number"]: row["credential"] for row in credentials},
    }


class Student:
    """One simulated student client. Every call goes to whichever API process is next."""

    def __init__(self, cluster: Cluster, setup: dict[str, Any], roll: str) -> None:
        assert cluster.api is not None
        self.api = cluster.api
        self.setup = setup
        self.roll = roll
        self.instance = secrets.token_hex(12)
        self.launch = secrets.token_hex(12)
        self.headers: dict[str, str] = {}
        self.session_id = ""
        self.questions: list[str] = []

    def sign_in(self, instance: str | None = None) -> httpx.Response:
        response = self.api.post("/auth/student/credential-login", json={
            "identifier": self.roll, "credential": self.setup["credentials"][self.roll],
            "client_instance_id": instance or self.instance})
        if response.status_code == 200:
            self.headers = bearer(response.json()["data"]["access_token"])
        return response

    def join_body(self, instance: str | None = None, launch: str | None = None) -> dict[str, Any]:
        return {
            "access_code": self.setup["access_code"], "client_instance_id": instance or self.instance,
            "client_launch_id": launch or self.launch, "platform": "windows", "os_version": "harness", "app_version": "0.1.0",
        }

    def join(self, **kwargs: Any) -> httpx.Response:
        response = self.api.post("/sessions/join", headers=self.headers, json=self.join_body(**kwargs))
        if response.status_code == 200:
            self.session_id = response.json()["data"]["session_id"]
        return response

    def enter(self) -> None:
        """Sign in and get as far as the waiting room."""
        ok(self.sign_in())
        ok(self.join())
        checks = [{"key": key, "status": "SUPPORTED_ACTIVE", "detail": "", "data": {}} for key in CHECKS]
        ok(self.api.post(f"/sessions/{self.session_id}/preflight", headers=self.headers, json={"checks": checks}))
        ok(self.api.post(f"/sessions/{self.session_id}/acknowledge-policy", headers=self.headers))
        ok(self.api.post(f"/sessions/{self.session_id}/enter-waiting-room", headers=self.headers))

    def paper(self) -> list[str]:
        self.questions = [q["id"] for q in ok(self.api.get(f"/sessions/{self.session_id}/paper", headers=self.headers))]
        return self.questions

    def state(self) -> str:
        return ok(self.api.get(f"/sessions/{self.session_id}", headers=self.headers))["state"]

    def heartbeat(self, instance: str | None = None) -> httpx.Response:
        return self.api.post(f"/sessions/{self.session_id}/heartbeat", headers=self.headers, json={
            "client_instance_id": instance or self.instance, "current_question_id": self.questions[0] if self.questions else None,
            "active_edit_ms": 1000, "idle_ms": 100, "unsynced_revisions": 0})

    def save(self, question: str, revision_no: int, source: str) -> httpx.Response:
        return self.api.post(f"/sessions/{self.session_id}/revisions", headers=self.headers, json={"items": [{
            "question_id": question, "revision_no": revision_no, "source": source, "sha256": sha(source)}]})

    def run(self, question: str, revision_no: int, source: str, request_id: str | None = None) -> httpx.Response:
        return self.api.post("/run", headers=self.headers, json={
            "session_id": self.session_id, "question_id": question, "source": source, "revision_no": revision_no,
            "mode": "SAMPLES", "client_request_id": request_id or secrets.token_hex(12)})

    def submit(self, final: list[dict[str, Any]] | None = None, key: str | None = None) -> httpx.Response:
        return self.api.post(f"/sessions/{self.session_id}/submit", headers=self.headers, json={
            "idempotency_key": key or secrets.token_hex(16), "final_sources": final or []})


def enter_all(cluster: Cluster, setup: dict[str, Any], count: int | None = None) -> list[Student]:
    rolls = sorted(setup["credentials"])[: count or None]
    students = [Student(cluster, setup, roll) for roll in rolls]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda s: s.enter(), students))
    return students


def start_exam(cluster: Cluster, setup: dict[str, Any], students: list[Student]) -> None:
    assert cluster.api is not None
    ok(cluster.api.post(f"/exams/{setup['exam_id']}/start", headers=setup["staff"]))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda s: s.paper(), students))


def together(calls: list[Any], workers: int | None = None) -> list[Any]:
    """Run the callables as nearly simultaneously as threads allow; results in order."""
    import threading

    barrier = threading.Barrier(len(calls))

    def fire(call: Any) -> Any:
        barrier.wait(timeout=30)
        return call()

    with ThreadPoolExecutor(max_workers=workers or len(calls)) as pool:
        return list(pool.map(fire, calls))


class SimulatedWorker:
    """Claims jobs through the real worker API and answers them. Compiles nothing."""

    def __init__(self, cluster: Cluster, worker_id: str, listener: int = 0) -> None:
        self.worker_id = worker_id
        base = cluster.internal_bases[listener % len(cluster.internal_bases)]
        self.client = httpx.Client(base_url=f"{base}/internal/v1/worker", timeout=30, headers=bearer(WORKER_TOKEN))

    def heartbeat(self) -> None:
        self.client.post("/heartbeat", json={"worker_id": self.worker_id, "sandbox": "simulated", "selftest_passed": True, "info": {}}).raise_for_status()

    def claim(self, wait: float = 0.0) -> dict[str, Any] | None:
        response = self.client.post("/claim", json={"worker_id": self.worker_id, "wait_seconds": wait})
        response.raise_for_status()
        return response.json()["data"]["job"]

    def answer(self, job: dict[str, Any]) -> bool:
        runs = [{"run_id": run["run_id"], "outcome": "SUCCESS", "exit_code": 0, "stdout": "3\n" if run["stdin"] == "1 2\n" else "42\n",
                 "stderr": "", "cpu_time_ms": 2, "wall_time_ms": 3, "memory_kb": 900} for run in job["runs"]]
        response = self.client.post(f"/jobs/{job['job_id']}/result", json={
            "worker_id": self.worker_id, "result": {"compile": {"outcome": "SUCCESS", "diagnostics": "", "warning_count": 0}, "runs": runs}})
        response.raise_for_status()
        return bool(response.json()["data"]["accepted"])

    def close(self) -> None:
        self.client.close()
