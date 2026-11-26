"""Integration fixtures: the real backend application and a real worker.

The worker uses the development runner (no isolation) with whatever C compiler
this machine offers, and reaches the backend's internal API through an
in-process bridge. Everything else is production code on both sides.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "services" / "backend"
WORKER = ROOT / "services" / "execution-worker"
for path in (BACKEND, WORKER):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

_TMP = tempfile.mkdtemp(prefix="securec-integration-")
os.environ["SECUREC_ENV"] = "test"
os.environ["SECUREC_DATABASE_URL"] = os.environ.get(
    "SECUREC_TEST_DATABASE_URL", f"sqlite:///{Path(_TMP, 'integration.sqlite3').as_posix()}"
)
os.environ["SECUREC_RUN_SCHEDULER"] = "0"
os.environ["SECUREC_SERVE_INTERNAL_API"] = "1"
os.environ["SECUREC_WORKER_TOKEN"] = "test-worker-token-0123456789abcdef"
os.environ["SECUREC_SECRET_KEY"] = "test-secret-key-0123456789abcdef-0123456789"
os.environ["SECUREC_ALLOWED_EMAIL_DOMAINS"] = "college.edu"
os.environ["SECUREC_LOGIN_RATE_PER_MINUTE"] = "1000"
os.environ["SECUREC_API_RATE_PER_MINUTE"] = "100000"
os.environ["SECUREC_LOG_LEVEL"] = "WARNING"
os.environ.pop("SECUREC_REDIS_URL", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.db import get_engine, session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.security import ratelimit  # noqa: E402
from app.services import auth as auth_service  # noqa: E402
from worker.client import BackendClient  # noqa: E402
from worker.config import WorkerConfig  # noqa: E402
from worker.sandbox import base as sandbox_base  # noqa: E402
from worker.sandbox.dev_unsafe import DevUnsafeSandbox, detect_compiler  # noqa: E402
from worker.scheduler.loop import Worker  # noqa: E402

# The backend's scenario helper, loaded by path so its package name ("tests")
# cannot be confused with this directory.
_spec = importlib.util.spec_from_file_location("securec_backend_helpers", BACKEND / "tests" / "helpers.py")
helpers = importlib.util.module_from_spec(_spec)
sys.modules["securec_backend_helpers"] = helpers
_spec.loader.exec_module(helpers)


@pytest.fixture(scope="session")
def sandbox() -> DevUnsafeSandbox:
    if detect_compiler() is None:
        pytest.skip("no C compiler available on this machine")
    box_factory = DevUnsafeSandbox(WorkerConfig(env="test", sandbox="dev-unsafe", allow_unsafe_dev_runner=True))
    box = box_factory.open(0)
    try:  # warm the toolchain cache so later compiles fit the ordinary limit
        warm = box.compile("int main(void){return 0;}\n", "c17", {**sandbox_base.DEFAULT_LIMITS, "compile_timeout_ms": 180_000})
        assert warm.ok, warm.diagnostics
    finally:
        box.close()
    return box_factory


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_factory()() as db:
        auth_service.ensure_roles(db)
        db.commit()
    ratelimit.set_limiter(ratelimit.InMemoryRateLimiter())
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def world(client: TestClient):
    return helpers.World(client)


class LiveWorker:
    """A real ``Worker`` that the test steps manually, one job at a time."""

    def __init__(self, worker: Worker, backend: BackendClient) -> None:
        self.worker = worker
        self.backend = backend

    def announce(self) -> None:
        self.backend.heartbeat(self.worker.sandbox.info.name, self.worker.selftest_passed, {"test": True})

    def run_pending(self) -> int:
        """Claim and execute every queued job. Returns how many were run."""
        done = 0
        while True:
            job = self.backend.claim(0)
            if job is None:
                return done
            self.worker.handle_job(0, job)
            done += 1


@pytest.fixture
def live_worker(client: TestClient, sandbox: DevUnsafeSandbox) -> LiveWorker:
    def bridge(request: httpx.Request) -> httpx.Response:
        response = client.request(
            request.method, request.url.raw_path.decode(), content=request.content,
            headers={"authorization": request.headers.get("authorization", ""),
                     "content-type": request.headers.get("content-type", "application/json")},
        )
        return httpx.Response(response.status_code, content=response.content,
                              headers={"content-type": response.headers.get("content-type", "application/json")})

    config = WorkerConfig(
        env="test", sandbox="dev-unsafe", allow_unsafe_dev_runner=True, api_url="http://backend.test",
        worker_token=os.environ["SECUREC_WORKER_TOKEN"], worker_id="integration-worker",
    )
    backend = BackendClient(config, transport=httpx.MockTransport(bridge))
    worker = Worker(config, sandbox, backend)
    worker.selftest_passed = True  # the functional probes are exercised in the worker's own test suite
    live = LiveWorker(worker, backend)
    live.announce()
    return live
