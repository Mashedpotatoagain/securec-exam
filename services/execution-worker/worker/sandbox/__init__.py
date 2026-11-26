"""Sandbox back ends and the factory that selects one."""

from __future__ import annotations

from worker.config import WorkerConfig
from worker.sandbox.base import Sandbox


def create_sandbox(config: WorkerConfig) -> Sandbox:
    problems = config.problems()
    if problems:
        raise RuntimeError("Refusing to start: " + "; ".join(problems))
    if config.sandbox == "dev-unsafe":
        from worker.sandbox.dev_unsafe import DevUnsafeSandbox

        return DevUnsafeSandbox(config)
    from worker.sandbox.isolate import IsolateSandbox

    return IsolateSandbox(config)
