"""Tests that need real server processes and a real PostgreSQL.

Run from the repository root:

    $env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
    .venv\\Scripts\\python.exe -m pytest tests/production --rootdir tests/production -p no:cacheprovider

Everything here is skipped, with the reason shown, when
``SECUREC_TEST_DATABASE_URL`` does not name a PostgreSQL database. The tests
that need Redis are skipped unless ``SECUREC_TEST_REDIS_URL`` names a real
Redis server. THE DATABASE NAMED IS EMPTIED: use one kept for tests.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import Cluster, database_url, redis_url  # noqa: E402


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if database_url().startswith("postgresql"):
        return
    skip = pytest.mark.skip(reason="needs SECUREC_TEST_DATABASE_URL pointing at a PostgreSQL test database")
    for item in items:
        item.add_marker(skip)


def _label(count: int) -> str:
    return f"{count}-api-process" if count == 1 else f"{count}-api-processes"


@pytest.fixture(scope="module", params=[1, 2, 4], ids=_label)
def cluster(request: pytest.FixtureRequest) -> Iterator[Cluster]:
    """A running backend with 1, 2 or 4 API processes, one scheduler and two worker listeners.

    Shared by the tests of a module; each test makes its own examination.
    """
    running = Cluster(database_url(), api_processes=request.param, schedulers=1, internal_listeners=2, redis=redis_url())
    try:
        running.start()
        yield running
    finally:
        running.stop()


@pytest.fixture
def server_errors(cluster: Cluster) -> Iterator[None]:
    """An error logged by any server process fails the test during which it happened,
    even when every response looked right."""
    before = cluster.tracebacks()
    yield
    after = cluster.tracebacks()
    assert after == before, f"the server logged {after - before} error(s) during this test:\n{cluster.logs()[-8000:]}"
