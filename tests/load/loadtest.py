"""Load test for the SecureC Exam backend.

Starts a real server process, prepares an examination for N students through
the public API, then drives N simulated student clients through the complete
workflow while sampling the server's resource usage:

    sign in -> join -> preflight -> acknowledge -> waiting room
    (instructor starts the examination)
    steady state: heartbeat every 5 s, autosave every 5 s when the code changed,
                  a compile-and-run every 30 to 90 s, occasional security events

Students arrive over a window (--ramp; by default 0.3 s per student) rather than
all in the same second.
    a rush of final submissions within a 10 s window

Invigilator dashboards are represented by WebSocket connections to the
monitoring channel. Compile jobs are served by SIMULATED workers that claim
jobs through the real internal API and answer after a fixed service time; no C
code is compiled, so "compile turnaround" here measures queueing in the
backend, not compiler speed.

    .venv/Scripts/python.exe tests/load/loadtest.py --students 50,100,200,500 --steady 60

Results are printed and written to tests/load/results/<timestamp>.json.

What this does and does not show is spelled out in docs/PERFORMANCE_REPORT.md.
By default the database is a temporary SQLite file and the server is one
process. With --database-url pointing at PostgreSQL the server runs in the
production layout (--api-processes N, a scheduler process and a separate worker
listener), requests are spread over the API processes in turn, and after each
level the database itself is asked whether it holds what clients were told
("integrity" in the results). THE POSTGRESQL DATABASE NAMED IS EMPTIED.

    .venv/Scripts/python.exe tests/load/loadtest.py --database-url <url> --api-processes 4 \
        --students 500 --steady 120 --label E7
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import random
import secrets
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psutil
import websockets

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "services" / "backend"
WORKER_TOKEN = "loadtest-worker-token-0123456789abcdef"
ADMIN = ("loadadmin@college.edu", "Load-Test-Admin-2026!")
INSTRUCTOR = ("loadinstructor@college.edu", "Load-Test-Teach-2026!")
CHECKS = [
    "operating_system", "server_connectivity", "clock_sync", "kiosk_mode", "focus_monitoring",
    "foreground_detection", "paste_guard", "content_protection", "virtual_machine", "remote_access",
    "prohibited_apps", "display_configuration", "recovery_storage", "disk_space", "accessibility",
]
SOURCE = '#include <stdio.h>\nint main(void){int a,b;scanf("%d %d",&a,&b);printf("%d\\n",a+b);return 0;}\n'


TERMINAL_STATES = {"SUBMITTED", "AUTO_SUBMITTED", "AUTO_FINALIZED"}


class Metrics:
    def __init__(self) -> None:
        self.latency: dict[str, list[float]] = defaultdict(list)
        self.errors: Counter[str] = Counter()
        self.counts: Counter[str] = Counter()
        # What each client was told the server holds: (session, question) -> (revision number, sha256).
        self.acknowledged: dict[tuple[str, str], tuple[int, str]] = {}
        # When each student's receipt arrived, and when a dashboard first showed the session as finished.
        self.receipt_at: dict[str, float] = {}
        self.dashboard_at: dict[str, float] = {}
        self.receipts: dict[str, str] = {}

    def acknowledge(self, session_id: str, question: str, revision_no: int, digest: str) -> None:
        held = self.acknowledged.get((session_id, question))
        if held is None or revision_no > held[0]:
            self.acknowledged[(session_id, question)] = (revision_no, digest)

    async def timed(self, name: str, request) -> httpx.Response | None:  # type: ignore[no-untyped-def]
        started = time.perf_counter()
        try:
            response = await request
        except Exception as exc:
            self.errors[f"{name}:{type(exc).__name__}"] += 1
            return None
        self.latency[name].append((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            self.errors[f"{name}:{response.status_code}"] += 1
        return response

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, values in sorted(self.latency.items()):
            ordered = sorted(values)
            out[name] = {
                "count": len(ordered),
                "p50_ms": round(statistics.median(ordered), 1),
                "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 1),
                "p99_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))], 1),
                "max_ms": round(ordered[-1], 1),
            }
        return out


class Tokens:
    """A sign-in kept fresh the way the clients keep it.

    An access token lives for fifteen minutes; an examination lasts hours. The client
    exchanges its refresh token for a new pair before the access token lapses. Runs of
    two minutes never needed this; a run as long as an examination does.
    """

    def __init__(self, data: dict[str, Any]) -> None:
        self._set(data)

    def _set(self, data: dict[str, Any]) -> None:
        self.access: str = data["access_token"]
        self.refresh_token: str = data.get("refresh_token") or ""
        self.renew_at = time.monotonic() + 0.8 * float(data.get("expires_in") or 900)
        # One key per renewal, sent again if that renewal has to be repeated: the server may have
        # replaced the token although its answer was lost.
        self.retry_key = secrets.token_hex(24)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access}"}

    async def keep_fresh(self, client: Any, metrics: Metrics) -> None:
        if time.monotonic() < self.renew_at or not self.refresh_token:
            return
        response = await metrics.timed("token_refresh", client.post("/auth/refresh", json={"refresh_token": self.refresh_token, "retry_key": self.retry_key}))
        if response is not None and response.status_code == 200:
            self._set(response.json()["data"])
        else:
            self.renew_at = time.monotonic() + 5  # the old token still works for a while: try again shortly


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def api(base: str) -> str:
    return f"{base}/api/v1"


class Servers:
    """The server processes of one level.

    ``single``: one process that is API, scheduler and worker listener at once,
    which is how a developer runs it and how the SQLite results were measured.

    ``production``: the layout of docker-compose.prod.yml without the reverse
    proxy: N API processes with the scheduler off, one scheduler process, and
    the worker listener (app.internal_main) in a process of its own. PostgreSQL
    only; the schema is built by the Alembic migration.
    """

    def __init__(self, layout: str, port: int, database_url: str, redis_url: str, api_processes: int, work: Path) -> None:
        self.layout = layout
        self.database_url = database_url
        self.redis_url = redis_url
        self.work = work
        self.postgres = database_url.startswith("postgresql")
        self.processes: dict[str, subprocess.Popen[bytes]] = {}
        self._spec: dict[str, tuple[str, int, dict[str, str]]] = {}
        if layout == "single":
            self.api_bases = [f"http://127.0.0.1:{port}"]
            self.internal_base = self.api_bases[0]
            self._spec["api-0"] = ("app.main:app", port, {"SECUREC_RUN_SCHEDULER": "1", "SECUREC_SERVE_INTERNAL_API": "1"})
        else:
            if not self.postgres:
                raise SystemExit("the production layout needs --database-url pointing at PostgreSQL")
            self.api_bases = [f"http://127.0.0.1:{port + i}" for i in range(api_processes)]
            for i in range(api_processes):
                self._spec[f"api-{i}"] = ("app.main:app", port + i, {"SECUREC_RUN_SCHEDULER": "0", "SECUREC_SERVE_INTERNAL_API": "0"})
            self._spec["scheduler"] = ("app.main:app", port + api_processes, {"SECUREC_RUN_SCHEDULER": "1", "SECUREC_SERVE_INTERNAL_API": "0"})
            self._spec["internal"] = ("app.internal_main:app", port + api_processes + 1, {"SECUREC_RUN_SCHEDULER": "0", "SECUREC_SERVE_INTERNAL_API": "0"})
            self.internal_base = f"http://127.0.0.1:{port + api_processes + 1}"

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return {
            **os.environ,
            "SECUREC_ENV": "development",
            "SECUREC_AUTO_CREATE_SCHEMA": "0" if self.postgres else "1",
            "SECUREC_DATABASE_URL": self.database_url,
            "SECUREC_WORKER_TOKEN": WORKER_TOKEN,
            "SECUREC_ALLOWED_EMAIL_DOMAINS": "",
            # One address stands in for a whole class here, so the per-address limits are lifted.
            "SECUREC_LOGIN_RATE_PER_MINUTE": "1000000",
            "SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE": "1000000",
            "SECUREC_API_RATE_PER_MINUTE": "1000000",
            "SECUREC_LOG_LEVEL": "WARNING",
            "SECUREC_REDIS_URL": self.redis_url,
            **(extra or {}),
        }

    def reset_database(self) -> None:
        """PostgreSQL: empty the database and build the schema with the real migration."""
        if not self.postgres:
            return
        from sqlalchemy import create_engine, text

        engine = create_engine(self.database_url)
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        engine.dispose()
        done = subprocess.run([sys.executable, "-m", "app.cli", "migrate"], cwd=BACKEND, env=self.env(), capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(done.stdout + done.stderr)

    def spawn(self, name: str) -> None:
        module, port, extra = self._spec[name]
        log = open(self.work / f"{name}.log", "ab")  # noqa: SIM115 - closed with the process
        self.processes[name] = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", module, "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=BACKEND, env=self.env(extra), stdout=log, stderr=subprocess.STDOUT,
        )

    def start(self) -> None:
        self.reset_database()
        for name in self._spec:
            self.spawn(name)
        for base in self.api_bases:
            wait_ready(f"{api(base)}/health")
        if self.layout == "production":
            wait_ready(f"{self.internal_base}/internal/health")

    def kill(self, name: str) -> None:
        stop_tree(self.processes[name])

    def stop(self) -> None:
        for process in self.processes.values():
            stop_tree(process)

    def trees(self) -> list[psutil.Process]:
        found: list[psutil.Process] = []
        for process in self.processes.values():
            try:
                found.extend(process_tree(psutil.Process(process.pid)))
            except psutil.Error:
                pass
        return found

    def log_text(self) -> str:
        parts = []
        for name in self._spec:
            try:
                parts.append((self.work / f"{name}.log").read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
        return "\n".join(parts)


class Balancer:
    """Sends each request to the next API process in turn, as the reverse proxy does.

    A process that refuses the connection is skipped and the request goes to
    the next one (nginx: ``proxy_next_upstream error``); the request had not
    been sent, so trying elsewhere is safe.
    """

    def __init__(self, bases: list[str], timeout: float, limits: httpx.Limits) -> None:
        self.clients = [httpx.AsyncClient(base_url=api(base), timeout=timeout, limits=limits) for base in bases]
        self._turn = 0
        self.skipped = 0

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(len(self.clients)):
            client = self.clients[self._turn % len(self.clients)]
            self._turn += 1
            try:
                return await client.request(method, path, **kwargs)
            except httpx.ConnectError:
                self.skipped += 1
                if attempt == len(self.clients) - 1:
                    raise
        raise RuntimeError("unreachable")

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    async def aclose(self) -> None:
        for client in self.clients:
            await client.aclose()


def wait_ready(address: str, timeout: float = 90) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(address, timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"the server did not start: {address}")


def prepare(base: str, database_url: str, students: int) -> dict[str, Any]:
    """Create staff, a course, an examination, questions and a roster. Returns what the run needs."""
    env = {**os.environ, "SECUREC_ENV": "development", "SECUREC_DATABASE_URL": database_url}
    created = subprocess.run(
        [sys.executable, "-m", "app.cli", "create-admin", "--email", ADMIN[0], "--name", "Load Admin", "--password", ADMIN[1]],
        cwd=BACKEND, env=env, capture_output=True, text=True,
    )
    if created.returncode != 0:
        raise RuntimeError(created.stdout + created.stderr)
    with httpx.Client(base_url=api(base), timeout=600) as client:
        signed_in: dict[str, dict[str, Any]] = {}

        def login(email: str, password: str) -> dict[str, str]:
            data = client.post("/auth/login", json={"email": email, "password": password}).raise_for_status().json()["data"]
            signed_in[email] = data
            return {"Authorization": f"Bearer {data['access_token']}"}

        admin = login(*ADMIN)
        teacher = client.post("/users", headers=admin, json={"email": INSTRUCTOR[0], "full_name": "Load Instructor", "roles": ["instructor"], "password": INSTRUCTOR[1]}).raise_for_status().json()["data"]
        course = client.post("/courses", headers=admin, json={"code": "LOAD101", "name": "Load test"}).raise_for_status().json()["data"]
        client.post(f"/courses/{course['id']}/instructors", headers=admin, json={"user_id": teacher["id"]}).raise_for_status()
        staff = login(*INSTRUCTOR)
        exam = client.post("/exams", headers=staff, json={"course_id": course["id"], "name": "Load examination", "duration_minutes": 180}).raise_for_status().json()["data"]
        for index in range(2):
            question = client.post(f"/exams/{exam['id']}/questions", headers=staff, json={"title": f"Question {index + 1}", "body": "Sum two integers.", "marks": 10}).raise_for_status().json()["data"]
            client.post(f"/questions/{question['id']}/test-cases", headers=staff, json={"kind": "SAMPLE", "stdin_text": "1 2\n", "expected_stdout": "3\n"}).raise_for_status()
            client.post(f"/questions/{question['id']}/test-cases", headers=staff, json={"kind": "HIDDEN", "stdin_text": "40 2\n", "expected_stdout": "42\n"}).raise_for_status()
        rows = ["roll_number,name,email,group"] + [
            f"LT{i:04d},Load Student {i:04d},lt{i:04d}@college.edu,{'A' if i % 2 else 'B'}" for i in range(1, students + 1)
        ]
        files = {"file": ("roster.csv", io.BytesIO("\n".join(rows).encode()), "text/csv")}
        client.post(f"/exams/{exam['id']}/roster/import", headers=staff, files=files).raise_for_status()
        credentials = client.post(f"/exams/{exam['id']}/roster/credentials", headers=staff, json={}).raise_for_status().json()["data"]
        client.post(f"/exams/{exam['id']}/publish", headers=staff).raise_for_status()
        code = client.get(f"/exams/{exam['id']}", headers=staff).raise_for_status().json()["data"]["access_code"]
    return {
        "exam_id": exam["id"], "access_code": code, "staff": staff, "staff_sign_in": signed_in[INSTRUCTOR[0]],
        "credentials": {row["roll_number"]: row["credential"] for row in credentials},
    }


async def student(
    index: int, roll: str, credential: str, setup: dict[str, Any], metrics: Metrics,
    client: Balancer, ramp: float, started: asyncio.Event, steady_seconds: float, rng: random.Random,
    submit_window: float = 10.0,
) -> None:
    await asyncio.sleep(rng.uniform(0, ramp))
    instance = secrets.token_hex(12)
    response = await metrics.timed("login", client.post("/auth/student/credential-login", json={"identifier": roll, "credential": credential, "client_instance_id": instance}))
    if response is None or response.status_code != 200:
        metrics.counts["students_failed_entry"] += 1
        return
    tokens = Tokens(response.json()["data"])
    headers = tokens.headers
    response = await metrics.timed("join", client.post("/sessions/join", headers=headers, json={
        "access_code": setup["access_code"], "client_instance_id": instance, "client_launch_id": secrets.token_hex(12),
        "platform": "windows", "os_version": "load", "app_version": "0.1.0"}))
    if response is None or response.status_code != 200:
        metrics.counts["students_failed_entry"] += 1
        return
    session_id = response.json()["data"]["session_id"]
    checks = [{"key": key, "status": "SUPPORTED_ACTIVE", "detail": "", "data": {}} for key in CHECKS]
    await metrics.timed("preflight", client.post(f"/sessions/{session_id}/preflight", headers=headers, json={"checks": checks}))
    await metrics.timed("acknowledge", client.post(f"/sessions/{session_id}/acknowledge-policy", headers=headers))
    response = await metrics.timed("enter_waiting_room", client.post(f"/sessions/{session_id}/enter-waiting-room", headers=headers))
    if response is None or response.status_code != 200:
        metrics.counts["students_failed_entry"] += 1
        return
    metrics.counts["students_in_waiting_room"] += 1

    while not started.is_set():  # the waiting room can last longer than a token
        await tokens.keep_fresh(client, metrics)
        try:
            await asyncio.wait_for(started.wait(), timeout=20)
        except TimeoutError:
            continue
    await asyncio.sleep(rng.uniform(0, 5))  # clients are not synchronised to the same instant
    await tokens.keep_fresh(client, metrics)
    headers = tokens.headers
    response = await metrics.timed("paper", client.get(f"/sessions/{session_id}/paper", headers=headers))
    if response is None or response.status_code != 200:
        metrics.counts["students_without_paper"] += 1
        return
    questions = [q["id"] for q in response.json()["data"]]
    revision = dict.fromkeys(questions, 0)
    sources = dict.fromkeys(questions, SOURCE)
    end = time.monotonic() + steady_seconds
    next_compile = time.monotonic() + rng.uniform(5, 60)
    edits = 0

    async def compile_once() -> None:
        question = rng.choice(questions)
        revision[question] += 1
        sent = (revision[question], sha(sources[question]))
        accepted_at = time.perf_counter()
        response = await metrics.timed("run_request", client.post("/run", headers=tokens.headers, json={
            "session_id": session_id, "question_id": question, "source": sources[question],
            "revision_no": revision[question], "mode": "SAMPLES", "client_request_id": secrets.token_hex(12)}))
        if response is None or response.status_code != 202:
            return
        metrics.acknowledge(session_id, question, *sent)  # a run saves the source first
        job_id = response.json()["data"]["job_id"]
        for _ in range(120):
            await asyncio.sleep(0.7)
            poll = await metrics.timed("job_poll", client.get(f"/jobs/{job_id}", headers=tokens.headers))
            if poll is not None and poll.status_code == 200 and poll.json()["data"]["status"] not in ("QUEUED", "RUNNING"):
                metrics.latency["compile_turnaround"].append((time.perf_counter() - accepted_at) * 1000)
                metrics.counts[f"job_{poll.json()['data']['status']}"] += 1
                return
        metrics.errors["compile_turnaround:timeout"] += 1

    compile_task: asyncio.Task[None] | None = None
    while time.monotonic() < end:
        tick = time.monotonic()
        await tokens.keep_fresh(client, metrics)
        headers = tokens.headers
        await metrics.timed("heartbeat", client.post(f"/sessions/{session_id}/heartbeat", headers=headers, json={
            "client_instance_id": instance, "current_question_id": questions[0], "active_edit_ms": 4000, "idle_ms": 500, "unsynced_revisions": 0}))
        if rng.random() < 0.7:  # the code changed since the last synchronisation
            question = rng.choice(questions)
            edits += 1
            revision[question] += 1
            sources[question] = SOURCE + f"/* edit {edits} by {roll} */\n"
            sent = (revision[question], sha(sources[question]))
            response = await metrics.timed("autosave", client.post(f"/sessions/{session_id}/revisions", headers=headers, json={"items": [{
                "question_id": question, "revision_no": revision[question], "source": sources[question], "sha256": sha(sources[question])}]}))
            metrics.counts["autosave_attempts"] += 1
            if response is not None and response.status_code == 200 and response.json()["data"]["acks"][0]["status"] in ("STORED", "DUPLICATE", "UNCHANGED"):
                metrics.counts["autosave_acknowledged"] += 1
                metrics.acknowledge(session_id, question, *sent)
        if rng.random() < 0.02:
            await metrics.timed("event", client.post(f"/sessions/{session_id}/events", headers=headers, json={"events": [{
                "client_event_id": secrets.token_hex(12), "category": "UNUSUAL_CODE_INSERTION", "occurred_at": datetime.now(UTC).isoformat(),
                "confidence": "LOW", "detection_source": "loadtest", "details": {"inserted_chars": 500}}]}))
        if time.monotonic() >= next_compile and (compile_task is None or compile_task.done()):
            compile_task = asyncio.create_task(compile_once())
            next_compile = time.monotonic() + rng.uniform(30, 90)
        await asyncio.sleep(max(0.0, 5 - (time.monotonic() - tick)))

    if compile_task is not None:
        await compile_task
    await asyncio.sleep(rng.uniform(0, submit_window))  # the submission rush
    await tokens.keep_fresh(client, metrics)
    headers = tokens.headers
    final = [{"question_id": q, "revision_no": revision[q] + 1, "source": sources[q], "sha256": sha(sources[q])} for q in questions]
    metrics.counts["submit_attempts"] += 1
    response = await metrics.timed("final_submit", client.post(f"/sessions/{session_id}/submit", headers=headers, json={
        "idempotency_key": secrets.token_hex(16), "final_sources": final}))
    if response is not None and response.status_code == 200 and response.json()["data"].get("receipt_code"):
        metrics.counts["submit_confirmed"] += 1
        metrics.receipt_at[session_id] = time.perf_counter()
        metrics.receipts[session_id] = response.json()["data"]["receipt_code"]
        for q in questions:
            metrics.acknowledge(session_id, q, revision[q] + 1, sha(sources[q]))


async def simulated_worker(worker_id: str, base: str, service_ms: int, stop: asyncio.Event, metrics: Metrics) -> None:
    headers = {"Authorization": f"Bearer {WORKER_TOKEN}"}
    async with httpx.AsyncClient(base_url=base, timeout=30) as client:
        last_beat = 0.0
        while not stop.is_set():
            try:
                if time.monotonic() - last_beat > 10:
                    await client.post("/internal/v1/worker/heartbeat", headers=headers, json={"worker_id": worker_id, "sandbox": "simulated", "selftest_passed": True, "info": {}})
                    last_beat = time.monotonic()
                job = (await client.post("/internal/v1/worker/claim", headers=headers, json={"worker_id": worker_id, "wait_seconds": 1})).json()["data"]["job"]
                if job is None:
                    continue
                await asyncio.sleep(service_ms / 1000)
                runs = [{"run_id": run["run_id"], "outcome": "SUCCESS", "exit_code": 0, "stdout": "3\n" if run["stdin"] == "1 2\n" else "42\n",
                         "stderr": "", "cpu_time_ms": 2, "wall_time_ms": 3, "memory_kb": 900} for run in job["runs"]]
                await client.post(f"/internal/v1/worker/jobs/{job['job_id']}/result", headers=headers, json={
                    "worker_id": worker_id, "result": {"compile": {"outcome": "SUCCESS", "diagnostics": "", "warning_count": 0}, "runs": runs}})
                metrics.counts["worker_jobs"] += 1
            except Exception:
                metrics.errors["worker:exception"] += 1
                await asyncio.sleep(0.5)


async def invigilator(base: str, exam_id: str, staff: Tokens, stop: asyncio.Event, metrics: Metrics) -> None:
    url = f"{base.replace('http', 'ws')}/api/v1/ws/monitor/{exam_id}"
    try:
        async with websockets.connect(url, max_size=16 * 1024 * 1024) as socket:
            sent = staff.access
            await socket.send(json.dumps({"type": "auth", "token": sent}))
            while not stop.is_set():
                if staff.access != sent:  # the portal sends its new token on the open socket
                    sent = staff.access
                    await socket.send(json.dumps({"type": "auth", "token": sent}))
                try:
                    raw = await asyncio.wait_for(socket.recv(), timeout=1)
                except TimeoutError:
                    continue
                metrics.counts["ws_messages"] += 1
                metrics.counts["ws_bytes"] += len(raw)
                # When did a dashboard first show a session as finished?
                if '"sessions"' in raw[:40] or '"snapshot"' in raw[:40]:
                    arrived = time.perf_counter()
                    for item in json.loads(raw).get("items", []):
                        if item.get("state") in TERMINAL_STATES:
                            metrics.dashboard_at.setdefault(item["id"], arrived)
    except Exception as exc:
        metrics.errors[f"websocket:{type(exc).__name__}"] += 1


def process_tree(process: psutil.Process) -> list[psutil.Process]:
    """The server process and its children. On Windows a virtual environment's
    python.exe is a launcher, so the real interpreter is a child process."""
    try:
        return [process, *process.children(recursive=True)]
    except psutil.Error:
        return [process]


def stop_tree(process: subprocess.Popen[bytes]) -> None:
    try:
        tree = process_tree(psutil.Process(process.pid))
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


async def sample_resources(servers: Servers, stop: asyncio.Event, samples: dict[str, list[float]]) -> None:
    """Once a second: CPU and memory of the server processes, and, on PostgreSQL, of the database."""
    known: dict[int, psutil.Process] = {}
    database: dict[int, psutil.Process] = {}
    engine = None
    if servers.postgres:
        from sqlalchemy import create_engine, text

        engine = create_engine(servers.database_url, pool_size=1, max_overflow=0)
        activity = text(
            "select count(*), count(*) filter (where state = 'active'), count(*) filter (where wait_event_type = 'Lock') "
            "from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid()"
        )

    def refresh() -> None:
        for item in servers.trees():
            if item.pid not in known:
                known[item.pid] = item
                _cpu(item)
        if servers.postgres:
            for item in psutil.process_iter(["name"]):
                if (item.info["name"] or "").lower() in ("postgres.exe", "postgres") and item.pid not in database:
                    database[item.pid] = item
                    _cpu(item)

    def connections() -> tuple[int, int, int]:
        with engine.connect() as connection:  # type: ignore[union-attr]
            total, active, waiting = connection.execute(activity).one()
            return int(total), int(active), int(waiting)

    refresh()
    psutil.cpu_percent(None)
    tick = 0
    while not stop.is_set():
        await asyncio.sleep(1)
        tick += 1
        if tick % 3 == 0:
            refresh()  # database back ends come and go; a restarted server process is a new process
        samples["server_cpu_percent_of_one_core"].append(sum(_cpu(item) for item in known.values()))
        samples["server_rss_mb"].append(sum(_rss(item) for item in known.values()) / 1e6)
        samples["system_cpu_percent"].append(psutil.cpu_percent(None))
        samples["system_memory_percent"].append(psutil.virtual_memory().percent)
        if engine is not None:
            samples["database_cpu_percent_of_one_core"].append(sum(_cpu(item) for item in database.values()))
            try:
                total, active, waiting = await asyncio.to_thread(connections)
                samples["database_connections"].append(total)
                samples["database_active_queries"].append(active)
                samples["database_lock_waits"].append(waiting)
            except Exception:  # noqa: BLE001 - sampling must never stop the run
                pass
    if engine is not None:
        engine.dispose()


def _cpu(process: psutil.Process) -> float:
    try:
        return process.cpu_percent(None)
    except psutil.Error:
        return 0.0


def _rss(process: psutil.Process) -> float:
    try:
        return float(process.memory_info().rss)
    except psutil.Error:
        return 0.0


def arrival_window(students: int, requested: float | None) -> float:
    """Seconds over which the class signs in and reaches the waiting room.

    By default students arrive over a few minutes, as they do in a room:
    0.3 s per student, at least 15 s (60 s for 200, 150 s for 500).
    Pass --ramp to force a harsher burst.
    """
    return float(requested) if requested is not None else max(15.0, students * 0.3)


def verify_integrity(database_url: str, exam_id: str, metrics: Metrics) -> dict[str, Any]:
    """Ask the database itself whether it holds what the clients were told it holds.

    This is the check behind "no acknowledged revision lost, no submission
    lost, no duplicates": it does not go through the API under test.
    """
    if not database_url.startswith("postgresql"):
        return {"checked": False, "reason": "implemented for PostgreSQL only"}
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)
    exam = {"e": exam_id}
    with engine.connect() as connection:
        duplicate_sessions = connection.execute(text(
            "select count(*) from (select user_id from examination_sessions where exam_id = cast(:e as uuid) "
            "group by user_id having count(*) > 1) d"), exam).scalar()
        submissions = {
            str(session_id): (count, receipt)
            for session_id, count, receipt in connection.execute(text(
                "select session_id, count(*), max(receipt_code) filter (where is_current) from submissions "
                "where exam_id = cast(:e as uuid) group by session_id"), exam)
        }
        latest = {
            (str(session_id), str(question_id)): digest
            for session_id, question_id, digest in connection.execute(text(
                "select distinct on (r.session_id, r.question_id) r.session_id, r.question_id, r.sha256 from code_revisions r "
                "join examination_sessions s on s.id = r.session_id where s.exam_id = cast(:e as uuid) and not r.quarantined "
                "order by r.session_id, r.question_id, r.revision_no desc"), exam)
        }
        files = {
            (str(session_id), str(question_id)): digest
            for session_id, question_id, digest in connection.execute(text(
                "select s.session_id, f.question_id, f.sha256 from submission_files f join submissions s on s.id = f.submission_id "
                "where s.exam_id = cast(:e as uuid) and s.is_current"), exam)
        }
        revisions_held = connection.execute(text(
            "select count(*) from code_revisions r join examination_sessions s on s.id = r.session_id "
            "where s.exam_id = cast(:e as uuid)"), exam).scalar()
        # How long a student's compile or run waited before a worker took it, from the server's own timestamps.
        waited = connection.execute(text(
            "select count(*), "
            "percentile_cont(0.5) within group (order by extract(epoch from claimed_at - created_at) * 1000), "
            "percentile_cont(0.95) within group (order by extract(epoch from claimed_at - created_at) * 1000), "
            "max(extract(epoch from claimed_at - created_at) * 1000) "
            "from compilation_jobs where exam_id = cast(:e as uuid) and kind <> 'EVALUATE' and claimed_at is not null"), exam).one()
    engine.dispose()
    queue_delay = None
    if waited[0]:
        queue_delay = {"jobs": int(waited[0]), "p50_ms": round(float(waited[1]), 1), "p95_ms": round(float(waited[2]), 1),
                       "max_ms": round(float(waited[3]), 1)}

    lost = [key for key, (_, digest) in metrics.acknowledged.items() if latest.get(key) != digest]
    confirmed = set(metrics.receipts)
    return {
        "checked": True,
        "unauthorised_duplicate_sessions": int(duplicate_sessions or 0),
        "duplicate_finalised_submissions": sum(1 for count, _ in submissions.values() if count > 1),
        "confirmed_submissions_missing": sum(1 for session in confirmed if session not in submissions),
        "receipts_that_differ": sum(1 for session in confirmed if session in submissions and submissions[session][1] != metrics.receipts[session]),
        "acknowledged_latest_revisions_checked": len(metrics.acknowledged),
        "acknowledged_revisions_lost": len(lost),
        "submitted_files_that_differ": sum(
            1 for (session, question), (_, digest) in metrics.acknowledged.items()
            if session in confirmed and files.get((session, question)) != digest),
        "revisions_held": int(revisions_held or 0),
        "sessions_with_a_submission": len(submissions),
        "interactive_job_queue_delay_ms": queue_delay,
    }


async def interrupt(servers: Servers, started: asyncio.Event, name: str, after: float, duration: float, record: dict[str, Any]) -> None:
    """Kill one server process during the examination and start it again."""
    await started.wait()
    await asyncio.sleep(after)
    record.update({"process": name, "killed_after_s": after, "down_for_s": duration})
    servers.kill(name)
    await asyncio.sleep(duration)
    began = time.perf_counter()
    servers.spawn(name)
    _, port, _ = servers._spec[name]
    path = "/internal/health" if name == "internal" else "/api/v1/health"
    await asyncio.to_thread(wait_ready, f"http://127.0.0.1:{port}{path}")
    record["ready_again_after_s"] = round(time.perf_counter() - began, 1)


async def run_level(servers: Servers, setup: dict[str, Any], students: int, steady: float, workers: int, service_ms: int,
                    invigilators: int, seed: int, requested_ramp: float | None = None, submit_window: float = 10.0,
                    interruption: tuple[str, float, float] | None = None) -> dict[str, Any]:
    metrics = Metrics()
    stop = asyncio.Event()
    started = asyncio.Event()
    samples: dict[str, list[float]] = defaultdict(list)
    ramp = arrival_window(students, requested_ramp)
    staff = Tokens(setup["staff_sign_in"])
    limits = httpx.Limits(max_connections=students + 100, max_keepalive_connections=students + 100)
    api_count = len(servers.api_bases)
    interrupted: dict[str, Any] = {}
    background = [asyncio.create_task(sample_resources(servers, stop, samples))]
    background += [asyncio.create_task(simulated_worker(f"sim-{i}", servers.internal_base, service_ms, stop, metrics)) for i in range(workers)]
    # Dashboards are spread over the API processes, as connections through a proxy would be.
    background += [asyncio.create_task(invigilator(servers.api_bases[i % api_count], setup["exam_id"], staff, stop, metrics))
                   for i in range(invigilators)]
    if interruption is not None:
        background.append(asyncio.create_task(interrupt(servers, started, *interruption, interrupted)))
    wall_started = time.monotonic()

    client = Balancer(servers.api_bases, timeout=60, limits=limits)

    async def keep_staff_signed_in() -> None:
        while not stop.is_set():
            await staff.keep_fresh(client, metrics)
            await asyncio.sleep(10)

    background.append(asyncio.create_task(keep_staff_signed_in()))
    try:
        rolls = sorted(setup["credentials"])
        tasks = [
            asyncio.create_task(student(i, roll, setup["credentials"][roll], setup, metrics, client, ramp, started, steady,
                                        random.Random(seed + i), submit_window))
            for i, roll in enumerate(rolls)
        ]
        # Start once everyone has had time to arrive, as an instructor would.
        await asyncio.sleep(ramp + 8)
        deadline = time.monotonic() + 120
        while metrics.counts["students_in_waiting_room"] + metrics.counts["students_failed_entry"] < students and time.monotonic() < deadline:
            await asyncio.sleep(1)
        admitted = None
        response = await metrics.timed("start_examination", client.post(f"/exams/{setup['exam_id']}/start", headers=staff.headers, timeout=300))
        if response is not None and response.status_code == 200:
            admitted = response.json()["data"].get("admitted")
        started.set()
        await asyncio.gather(*tasks)
        # Let dashboards catch up and post-submission evaluation jobs drain, then ask the server what it holds.
        await asyncio.sleep(5)
        overview: dict[str, Any] = {}
        submissions = None
        try:
            await staff.keep_fresh(client, metrics)
            overview = (await client.get(f"/exams/{setup['exam_id']}/overview", headers=staff.headers)).json()["data"]["counts"]
            submissions = (await client.get(f"/exams/{setup['exam_id']}/submissions", headers=staff.headers, params={"page_size": 1})).json()["meta"]["total"]
        except Exception as exc:
            metrics.errors[f"final_readback:{type(exc).__name__}"] += 1
    finally:
        await client.aclose()

    stop.set()
    await asyncio.gather(*background, return_exceptions=True)

    # From the receipt reaching the student to a dashboard showing the session as finished.
    shown = [s for s in metrics.receipt_at if s in metrics.dashboard_at]
    for session in shown:
        metrics.latency["dashboard_shows_submission"].append(max(0.0, metrics.dashboard_at[session] - metrics.receipt_at[session]) * 1000)

    def stats(values: list[float]) -> dict[str, float]:
        return {"mean": round(statistics.fmean(values), 1), "max": round(max(values), 1)} if values else {}

    counts = metrics.counts
    attempts = max(1, counts["autosave_attempts"])
    wall = time.monotonic() - wall_started
    busy = counts["worker_jobs"] * service_ms / 1000
    return {
        "students": students,
        "steady_seconds": steady,
        "ramp_seconds": ramp,
        "submit_window_seconds": submit_window,
        "wall_seconds": round(wall, 1),
        "admitted_at_start": admitted,
        "entered_waiting_room": counts["students_in_waiting_room"],
        "failed_entry": counts["students_failed_entry"],
        "without_paper": counts["students_without_paper"],
        "autosave": {"attempts": counts["autosave_attempts"], "acknowledged": counts["autosave_acknowledged"],
                     "success_rate": round(counts["autosave_acknowledged"] / attempts, 5)},
        "submission": {"attempts": counts["submit_attempts"], "confirmed": counts["submit_confirmed"],
                       "success_rate": round(counts["submit_confirmed"] / max(1, counts["submit_attempts"]), 5),
                       "server_sessions_submitted": overview.get("submitted"), "server_submission_files": submissions},
        "compile": {"jobs_completed": counts["job_COMPLETED"], "jobs_failed": counts["job_FAILED"], "worker_jobs_served": counts["worker_jobs"],
                    "simulated_workers": workers, "simulated_service_ms": service_ms,
                    # Share of the workers' time spent on jobs over the whole run (simulated service time only).
                    "simulated_worker_utilisation": round(busy / max(1.0, workers * steady), 3)},
        "websocket": {"connections": invigilators, "messages": counts["ws_messages"], "megabytes": round(counts["ws_bytes"] / 1e6, 2),
                      "dropped_or_failed": sum(v for k, v in metrics.errors.items() if k.startswith("websocket"))},
        "dashboard": {"submissions_confirmed": len(metrics.receipt_at), "seen_finished_on_a_dashboard": len(shown),
                      "note": "" if api_count == 1 or servers.redis_url else
                      "without Redis a dashboard sees only what its own API process handled; coverage and latency here are not the production figure"},
        "requests_retried_on_another_process": client.skipped,
        "interruption": interrupted or None,
        "integrity": verify_integrity(servers.database_url, setup["exam_id"], metrics),
        "latency_ms": metrics.summary(),
        "errors": dict(metrics.errors),
        "requests_total": sum(len(v) for k, v in metrics.latency.items() if k not in ("compile_turnaround", "dashboard_shows_submission")),
        "resources": {name: stats(values) for name, values in samples.items()},
    }


def server_log_summary(text: str) -> dict[str, int]:
    """Count the server-side problems worth knowing about. The servers log at WARNING and above."""
    return {
        "database_is_locked": text.count("database is locked"),
        "deadlocks": text.count("deadlock detected"),
        "database_unavailable": text.count("database unavailable on"),
        "tracebacks": text.count("Traceback (most recent call last)"),
        "lines": len(text.splitlines()),
    }


def machine() -> dict[str, Any]:
    memory = psutil.virtual_memory()
    return {
        "platform": sys.platform, "python": sys.version.split()[0],
        "cpu_logical": psutil.cpu_count(), "cpu_physical": psutil.cpu_count(logical=False),
        "memory_total_gb": round(memory.total / 1e9, 1), "memory_available_gb_at_start": round(memory.available / 1e9, 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--students", default="50", help="comma-separated levels, for example 50,100,200,500")
    parser.add_argument("--steady", type=float, default=60, help="seconds of steady-state activity per level")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--database-url", default="", help="default: a temporary SQLite file per level. A PostgreSQL database named here is EMPTIED")
    parser.add_argument("--api-processes", type=int, default=1, help="API processes (PostgreSQL only; uses the production layout)")
    parser.add_argument("--layout", choices=["auto", "single", "production"], default="auto",
                        help="auto: production layout on PostgreSQL, a single process on SQLite")
    parser.add_argument("--redis-url", default="", help="a real Redis server shared by the processes (default: none)")
    parser.add_argument("--workers", type=int, default=4, help="simulated execution workers")
    parser.add_argument("--service-ms", type=int, default=300, help="simulated compile-and-run time per job")
    parser.add_argument("--invigilators", type=int, default=3, help="monitoring WebSocket connections")
    parser.add_argument("--seed", type=int, default=20261125)
    parser.add_argument("--ramp", type=float, default=None,
                        help="seconds over which students arrive (default: 0.3 s per student, at least 15 s)")
    parser.add_argument("--submit-window", type=float, default=10.0,
                        help="seconds over which the final submissions are spread (0 = all at the same instant)")
    parser.add_argument("--interrupt", default="", help="kill a server process mid-run and restart it: NAME:AFTER_SECONDS:DOWN_SECONDS, "
                        "for example api-1:30:20 (names: api-0.., scheduler, internal)")
    parser.add_argument("--label", default="", help="name of the experiment, stored with the results")
    args = parser.parse_args()

    postgres = args.database_url.startswith("postgresql")
    layout = args.layout if args.layout != "auto" else ("production" if postgres else "single")
    interruption = None
    if args.interrupt:
        name, after, down = args.interrupt.split(":")
        interruption = (name, float(after), float(down))
    results: dict[str, Any] = {
        "label": args.label, "started_at": datetime.now(UTC).isoformat(), "machine": machine(),
        "configuration": {
            "layout": layout,
            "server_processes": {"api": args.api_processes, "scheduler": 1, "worker_listener": 1} if layout == "production" else 1,
            "database": "postgresql" if postgres else "sqlite (temporary file)",
            "redis": bool(args.redis_url), "workers": "simulated", "client_and_server_on_same_machine": True,
        },
        "levels": [],
    }
    for level in [int(value) for value in args.students.split(",")]:
        work = Path(tempfile.mkdtemp(prefix="securec-load-"))
        database_url = args.database_url or f"sqlite:///{(work / 'load.sqlite3').as_posix()}"
        print(f"\n=== {args.label + ': ' if args.label else ''}{level} students, {args.api_processes} API process(es), {layout} layout ===", flush=True)
        servers = Servers(layout, args.port, database_url, args.redis_url, args.api_processes, work)
        try:
            servers.start()
            prepared = time.perf_counter()
            setup = prepare(servers.api_bases[0], database_url, level)
            preparation_seconds = round(time.perf_counter() - prepared, 1)
            outcome = asyncio.run(run_level(servers, setup, level, args.steady, args.workers, args.service_ms, args.invigilators,
                                            args.seed, args.ramp, args.submit_window, interruption))
            outcome["preparation_seconds"] = preparation_seconds
            if not args.database_url:
                outcome["database_file_mb"] = round((work / "load.sqlite3").stat().st_size / 1e6, 1)
            outcome["server_log"] = server_log_summary(servers.log_text())
            results["levels"].append(outcome)
            lat = outcome["latency_ms"]
            print(f"  requests {outcome['requests_total']}  errors {sum(outcome['errors'].values())}  {outcome['errors'] or ''}")
            print(f"  server log: {outcome['server_log']}")
            for name in ("login", "heartbeat", "autosave", "final_submit", "compile_turnaround", "dashboard_shows_submission"):
                if name in lat:
                    print(f"  {name:<28} p50 {lat[name]['p50_ms']:>8} ms   p95 {lat[name]['p95_ms']:>8} ms   max {lat[name]['max_ms']:>8} ms")
            resources = outcome["resources"]
            print(f"  autosave success {outcome['autosave']['success_rate']:.3%}   submission success {outcome['submission']['success_rate']:.3%}"
                  f"   server CPU mean {resources.get('server_cpu_percent_of_one_core', {}).get('mean')}% of one core"
                  f"   database CPU mean {resources.get('database_cpu_percent_of_one_core', {}).get('mean')}%")
            print(f"  integrity: {outcome['integrity']}", flush=True)
            if outcome["interruption"]:
                print(f"  interruption: {outcome['interruption']}   retried elsewhere: {outcome['requests_retried_on_another_process']}", flush=True)
        except Exception as exc:
            # Record the failure and carry on: where the system stops coping is a result too.
            print(f"  LEVEL FAILED: {type(exc).__name__}: {exc}", flush=True)
            results["levels"].append({"students": level, "failed": f"{type(exc).__name__}: {exc}",
                                      "server_log": server_log_summary(servers.log_text())})
        finally:
            servers.stop()
            time.sleep(2)  # let the ports be released before the next level
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"load-{args.label + '-' if args.label else ''}{stamp}.json"
    target = Path(__file__).resolve().parent / "results" / name
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(results, indent=2), encoding="utf-8", newline="\n")
    print(f"\nresults written to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
