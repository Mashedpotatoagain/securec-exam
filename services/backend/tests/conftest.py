"""Test configuration.

By default the suite runs on a throw-away SQLite file. Set
``SECUREC_TEST_DATABASE_URL`` to a PostgreSQL URL to run the same tests there;
the database it names is emptied before every test.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="securec-tests-")
os.environ["SECUREC_ENV"] = "test"
# An empty value (for example from a CI variable that is not set) means "not set".
os.environ["SECUREC_DATABASE_URL"] = (
    os.environ.get("SECUREC_TEST_DATABASE_URL", "").strip() or f"sqlite:///{Path(_TMP, 'test.sqlite3').as_posix()}"
)
os.environ["SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE"] = "100000"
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
from tests.helpers import World  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_factory()() as db:
        auth_service.ensure_roles(db)
        db.commit()
    ratelimit.set_limiter(ratelimit.InMemoryRateLimiter())
    yield


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def world(client: TestClient) -> World:
    return World(client)


@pytest.fixture
def db():
    with session_factory()() as session:
        yield session
