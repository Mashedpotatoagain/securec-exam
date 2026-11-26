"""Background loop for the sweepers.

Runs inside the API process when ``SECUREC_RUN_SCHEDULER`` is on. Every task
is idempotent, so a second scheduler process causes no harm beyond wasted work;
still, enable it in exactly one process in production.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from starlette.concurrency import run_in_threadpool

from app.db import session_scope
from app.services import jobs, monitoring, retention

log = logging.getLogger("securec.scheduler")


def _reap_jobs() -> Any:
    with session_scope() as db:
        return jobs.reap(db)


def _retention() -> Any:
    with session_scope() as db:
        return retention.run(db)


# (name, interval seconds, callable)
TASKS: list[tuple[str, float, Callable[[], Any]]] = [
    ("monitor-flush", 1.0, monitoring.flush_dirty),
    ("deadlines", 1.0, monitoring.sweep_deadlines),
    ("heartbeats", 2.0, monitoring.sweep_heartbeats),
    ("job-reaper", 5.0, _reap_jobs),
    ("exam-closer", 5.0, monitoring.close_finished_exams),
    ("retention", 24 * 3600.0, _retention),
]

# The dashboard flush must run in every API process (it drains that process's
# own dirty set); the rest only in the scheduler process.
LOCAL_TASKS = {"monitor-flush"}


class Scheduler:
    def __init__(self, run_sweepers: bool) -> None:
        self._run_sweepers = run_sweepers
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        # Retention first runs a minute after start-up, not immediately.
        next_run = {name: time.monotonic() + (60.0 if name == "retention" else 0.0) for name, _, _ in TASKS}
        while True:
            now = time.monotonic()
            for name, interval, func in TASKS:
                if name not in LOCAL_TASKS and not self._run_sweepers:
                    continue
                if now < next_run[name]:
                    continue
                next_run[name] = now + interval
                try:
                    await run_in_threadpool(func)
                except Exception:
                    log.exception("scheduler task %s failed", name)
            await asyncio.sleep(0.25)
