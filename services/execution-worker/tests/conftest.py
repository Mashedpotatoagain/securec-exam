"""Shared fixtures for the worker tests."""

from __future__ import annotations

import pytest

from worker.config import WorkerConfig
from worker.sandbox import base
from worker.sandbox.dev_unsafe import DevUnsafeSandbox, detect_compiler


@pytest.fixture(scope="session")
def dev_sandbox() -> DevUnsafeSandbox:
    """The development runner with a warmed-up compiler, or a skip."""
    if detect_compiler() is None:
        pytest.skip("no C compiler available on this machine")
    sandbox = DevUnsafeSandbox(WorkerConfig(env="test", sandbox="dev-unsafe", allow_unsafe_dev_runner=True))
    # The first compile can be slow (toolchain caches); do it once, generously.
    box = sandbox.open(0)
    try:
        warm = box.compile("int main(void){return 0;}\n", "c17", base.normalise_limits({"compile_timeout_ms": 30_000}) | {"compile_timeout_ms": 180_000})
        assert warm.ok, warm.diagnostics
    finally:
        box.close()
    return sandbox


@pytest.fixture
def limits() -> dict[str, int]:
    # Generous compile time: this is a shared developer machine, not a worker.
    return base.normalise_limits({"compile_timeout_ms": 30_000, "wall_time_ms": 5_000})
