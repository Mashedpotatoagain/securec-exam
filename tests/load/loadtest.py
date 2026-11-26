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
By default the database is a temporary SQLite file; pass --database-url to test
against PostgreSQL, which is what production uses.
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


class Metrics:
    def __init__(self) -> None:
        self.latency: dict[str, list[float]] = defaultdict(list)
        self.errors: Counter[str] = Counter()
        self.counts: Counter[str] = Counter()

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


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def api(base: str) -> str:
    return f"{base}/api/v1"


def start_server(port: int, database_url: str, log_path: Path) -> subprocess.Popen[bytes]:
    env = {
        **os.environ,
        "SECUREC_ENV": "development",
        "SECUREC_AUTO_CREATE_SCHEMA": "1",
        "SECUREC_DATABASE_URL": database_url,
        "SECUREC_RUN_SCHEDULER": "1",
        "SECUREC_SERVE_INTERNAL_API": "1",
        "SECUREC_WORKER_TOKEN": WORKER_TOKEN,
        "SECUREC_ALLOWED_EMAIL_DOMAINS": "",
        # One address stands in for a whole class here, so the per-address limits are lifted.
        "SECUREC_LOGIN_RATE_PER_MINUTE": "1000000",
        "SECUREC_API_RATE_PER_MINUTE": "1000000",
        "SECUREC_LOG_LEVEL": "WARNING",
        "SECUREC_REDIS_URL": "",
    }
    log = open(log_path, "wb")  # noqa: SIM115 - closed with the process
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT,
    )


def wait_ready(base: str, timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"{api(base)}/health", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError("the server did not start")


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
        def login(email: str, password: str) -> dict[str, str]:
            data = client.post("/auth/login", json={"email": email, "password": password}).raise_for_status().json()["data"]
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
        "exam_id": exam["id"], "access_code": code, "staff": staff,
        "credentials": {row["roll_number"]: row["credential"] for row in credentials},
    }


async def student(
    index: int, roll: str, credential: str, base: str, setup: dict[str, Any], metrics: Metrics,
    client: httpx.AsyncClient, ramp: float, started: asyncio.Event, steady_seconds: float, rng: random.Random,
) -> None:
    await asyncio.sleep(rng.uniform(0, ramp))
    instance = secrets.token_hex(12)
    response = await metrics.timed("login", client.post("/auth/student/credential-login", json={"identifier": roll, "credential": credential, "client_instance_id": instance}))
    if response is None or response.status_code != 200:
        metrics.counts["students_failed_entry"] += 1
        return
    headers = {"Authorization": f"Bearer {response.json()['data']['access_token']}"}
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

    await started.wait()
    await asyncio.sleep(rng.uniform(0, 5))  # clients are not synchronised to the same instant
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
        accepted_at = time.perf_counter()
        response = await metrics.timed("run_request", client.post("/run", headers=headers, json={
            "session_id": session_id, "question_id": question, "source": sources[question],
            "revision_no": revision[question], "mode": "SAMPLES", "client_request_id": secrets.token_hex(12)}))
        if response is None or response.status_code != 202:
            return
        job_id = response.json()["data"]["job_id"]
        for _ in range(120):
            await asyncio.sleep(0.7)
            poll = await metrics.timed("job_poll", client.get(f"/jobs/{job_id}", headers=headers))
            if poll is not None and poll.status_code == 200 and poll.json()["data"]["status"] not in ("QUEUED", "RUNNING"):
                metrics.latency["compile_turnaround"].append((time.perf_counter() - accepted_at) * 1000)
                metrics.counts[f"job_{poll.json()['data']['status']}"] += 1
                return
        metrics.errors["compile_turnaround:timeout"] += 1

    compile_task: asyncio.Task[None] | None = None
    while time.monotonic() < end:
        tick = time.monotonic()
        await metrics.timed("heartbeat", client.post(f"/sessions/{session_id}/heartbeat", headers=headers, json={
            "client_instance_id": instance, "current_question_id": questions[0], "active_edit_ms": 4000, "idle_ms": 500, "unsynced_revisions": 0}))
        if rng.random() < 0.7:  # the code changed since the last synchronisation
            question = rng.choice(questions)
            edits += 1
            revision[question] += 1
            sources[question] = SOURCE + f"/* edit {edits} by {roll} */\n"
            response = await metrics.timed("autosave", client.post(f"/sessions/{session_id}/revisions", headers=headers, json={"items": [{
                "question_id": question, "revision_no": revision[question], "source": sources[question], "sha256": sha(sources[question])}]}))
            metrics.counts["autosave_attempts"] += 1
            if response is not None and response.status_code == 200 and response.json()["data"]["acks"][0]["status"] in ("STORED", "DUPLICATE", "UNCHANGED"):
                metrics.counts["autosave_acknowledged"] += 1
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
    await asyncio.sleep(rng.uniform(0, 10))  # the submission rush
    final = [{"question_id": q, "revision_no": revision[q] + 1, "source": sources[q], "sha256": sha(sources[q])} for q in questions]
    metrics.counts["submit_attempts"] += 1
    response = await metrics.timed("final_submit", client.post(f"/sessions/{session_id}/submit", headers=headers, json={
        "idempotency_key": secrets.token_hex(16), "final_sources": final}))
    if response is not None and response.status_code == 200 and response.json()["data"].get("receipt_code"):
        metrics.counts["submit_confirmed"] += 1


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


async def invigilator(base: str, exam_id: str, token: str, stop: asyncio.Event, metrics: Metrics) -> None:
    url = f"{base.replace('http', 'ws')}/api/v1/ws/monitor/{exam_id}"
    try:
        async with websockets.connect(url, max_size=16 * 1024 * 1024) as socket:
            await socket.send(json.dumps({"type": "auth", "token": token}))
            while not stop.is_set():
                try:
                    raw = await asyncio.wait_for(socket.recv(), timeout=1)
                except TimeoutError:
                    continue
                metrics.counts["ws_messages"] += 1
                metrics.counts["ws_bytes"] += len(raw)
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


async def sample_resources(process: psutil.Process, stop: asyncio.Event, samples: dict[str, list[float]]) -> None:
    tree = process_tree(process)
    for item in tree:
        item.cpu_percent(None)
    psutil.cpu_percent(None)
    while not stop.is_set():
        await asyncio.sleep(1)
        try:
            samples["server_cpu_percent_of_one_core"].append(sum(item.cpu_percent(None) for item in tree))
            samples["server_rss_mb"].append(sum(item.memory_info().rss for item in tree) / 1e6)
            samples["system_cpu_percent"].append(psutil.cpu_percent(None))
            samples["system_memory_percent"].append(psutil.virtual_memory().percent)
        except psutil.Error:
            return


def arrival_window(students: int, requested: float | None) -> float:
    """Seconds over which the class signs in and reaches the waiting room.

    By default students arrive over a few minutes, as they do in a room:
    0.3 s per student, at least 15 s (60 s for 200, 150 s for 500).
    Pass --ramp to force a harsher burst.
    """
    return float(requested) if requested is not None else max(15.0, students * 0.3)


async def run_level(base: str, setup: dict[str, Any], students: int, steady: float, workers: int, service_ms: int,
                    invigilators: int, server: psutil.Process, seed: int, requested_ramp: float | None = None) -> dict[str, Any]:
    metrics = Metrics()
    stop = asyncio.Event()
    started = asyncio.Event()
    samples: dict[str, list[float]] = defaultdict(list)
    ramp = arrival_window(students, requested_ramp)
    token = setup["staff"]["Authorization"].split(" ", 1)[1]
    limits = httpx.Limits(max_connections=students + 100, max_keepalive_connections=students + 100)
    background = [asyncio.create_task(sample_resources(server, stop, samples))]
    background += [asyncio.create_task(simulated_worker(f"sim-{i}", base, service_ms, stop, metrics)) for i in range(workers)]
    background += [asyncio.create_task(invigilator(base, setup["exam_id"], token, stop, metrics)) for _ in range(invigilators)]
    wall_started = time.monotonic()

    async with httpx.AsyncClient(base_url=api(base), timeout=60, limits=limits) as client:
        rolls = sorted(setup["credentials"])
        tasks = [
            asyncio.create_task(student(i, roll, setup["credentials"][roll], base, setup, metrics, client, ramp, started, steady, random.Random(seed + i)))
            for i, roll in enumerate(rolls)
        ]
        # Start once everyone has had time to arrive, as an instructor would.
        await asyncio.sleep(ramp + 8)
        deadline = time.monotonic() + 120
        while metrics.counts["students_in_waiting_room"] + metrics.counts["students_failed_entry"] < students and time.monotonic() < deadline:
            await asyncio.sleep(1)
        admitted = None
        response = await metrics.timed("start_examination", client.post(f"/exams/{setup['exam_id']}/start", headers=setup["staff"], timeout=300))
        if response is not None and response.status_code == 200:
            admitted = response.json()["data"].get("admitted")
        started.set()
        await asyncio.gather(*tasks)
        # Let post-submission evaluation jobs drain, then ask the server what it holds.
        await asyncio.sleep(5)
        overview: dict[str, Any] = {}
        submissions = None
        try:
            overview = (await client.get(f"/exams/{setup['exam_id']}/overview", headers=setup["staff"])).json()["data"]["counts"]
            submissions = (await client.get(f"/exams/{setup['exam_id']}/submissions", headers=setup["staff"], params={"page_size": 1})).json()["meta"]["total"]
        except Exception as exc:
            metrics.errors[f"final_readback:{type(exc).__name__}"] += 1

    stop.set()
    await asyncio.gather(*background, return_exceptions=True)

    def stats(values: list[float]) -> dict[str, float]:
        return {"mean": round(statistics.fmean(values), 1), "max": round(max(values), 1)} if values else {}

    counts = metrics.counts
    attempts = max(1, counts["autosave_attempts"])
    return {
        "students": students,
        "steady_seconds": steady,
        "ramp_seconds": ramp,
        "wall_seconds": round(time.monotonic() - wall_started, 1),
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
                    "simulated_workers": workers, "simulated_service_ms": service_ms},
        "websocket": {"connections": invigilators, "messages": counts["ws_messages"], "megabytes": round(counts["ws_bytes"] / 1e6, 2),
                      "dropped_or_failed": sum(v for k, v in metrics.errors.items() if k.startswith("websocket"))},
        "latency_ms": metrics.summary(),
        "errors": dict(metrics.errors),
        "requests_total": sum(len(v) for k, v in metrics.latency.items() if k != "compile_turnaround"),
        "resources": {name: stats(values) for name, values in samples.items()},
    }


def server_log_summary(path: Path) -> dict[str, int]:
    """Count the server-side problems worth knowing about. The server logs at WARNING and above."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return {
        "database_is_locked": text.count("database is locked"),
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
    parser.add_argument("--database-url", default="", help="default: a temporary SQLite file per level")
    parser.add_argument("--workers", type=int, default=4, help="simulated execution workers")
    parser.add_argument("--service-ms", type=int, default=300, help="simulated compile-and-run time per job")
    parser.add_argument("--invigilators", type=int, default=3, help="monitoring WebSocket connections")
    parser.add_argument("--seed", type=int, default=20261125)
    parser.add_argument("--ramp", type=float, default=None,
                        help="seconds over which students arrive (default: 0.3 s per student, at least 15 s)")
    args = parser.parse_args()

    base = f"http://127.0.0.1:{args.port}"
    results: dict[str, Any] = {
        "started_at": datetime.now(UTC).isoformat(), "machine": machine(),
        "configuration": {"server_processes": 1, "database": "postgresql" if args.database_url.startswith("postgresql") else "sqlite (temporary file)",
                          "redis": False, "workers": "simulated", "client_and_server_on_same_machine": True},
        "levels": [],
    }
    for level in [int(value) for value in args.students.split(",")]:
        work = Path(tempfile.mkdtemp(prefix="securec-load-"))
        database_url = args.database_url or f"sqlite:///{(work / 'load.sqlite3').as_posix()}"
        print(f"\n=== {level} students ===", flush=True)
        process = start_server(args.port, database_url, work / "server.log")
        try:
            wait_ready(base)
            prepared = time.perf_counter()
            setup = prepare(base, database_url, level)
            preparation_seconds = round(time.perf_counter() - prepared, 1)
            outcome = asyncio.run(run_level(base, setup, level, args.steady, args.workers, args.service_ms, args.invigilators,
                                            psutil.Process(process.pid), args.seed, args.ramp))
            outcome["preparation_seconds"] = preparation_seconds
            if not args.database_url:
                outcome["database_file_mb"] = round((work / "load.sqlite3").stat().st_size / 1e6, 1)
            outcome["server_log"] = server_log_summary(work / "server.log")
            results["levels"].append(outcome)
            lat = outcome["latency_ms"]
            print(f"  requests {outcome['requests_total']}  errors {sum(outcome['errors'].values())}  {outcome['errors'] or ''}")
            print(f"  server log: {outcome['server_log']}")
            for name in ("heartbeat", "autosave", "final_submit", "login", "compile_turnaround"):
                if name in lat:
                    print(f"  {name:<20} p50 {lat[name]['p50_ms']:>8} ms   p95 {lat[name]['p95_ms']:>8} ms   max {lat[name]['max_ms']:>8} ms")
            print(f"  autosave success {outcome['autosave']['success_rate']:.3%}   submission success {outcome['submission']['success_rate']:.3%}"
                  f"   server CPU mean {outcome['resources'].get('server_cpu_percent_of_one_core', {}).get('mean')}% of one core", flush=True)
        except Exception as exc:
            # Record the failure and carry on: where the system stops coping is a result too.
            print(f"  LEVEL FAILED: {type(exc).__name__}: {exc}", flush=True)
            results["levels"].append({"students": level, "failed": f"{type(exc).__name__}: {exc}",
                                      "server_log": server_log_summary(work / "server.log")})
        finally:
            stop_tree(process)
            time.sleep(2)  # let the port be released before the next level
    target = Path(__file__).resolve().parent / "results" / f"load-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nresults written to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
