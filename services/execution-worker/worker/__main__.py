"""Entry point: ``python -m worker``."""

from __future__ import annotations

import logging
import signal
import sys

from worker.client import BackendClient
from worker.config import WorkerConfig
from worker.sandbox import create_sandbox
from worker.scheduler.loop import Worker


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log = logging.getLogger("securec.worker")
    config = WorkerConfig.from_env()
    problems = config.problems()
    if problems:
        for problem in problems:
            log.error("configuration: %s", problem)
        return 2
    try:
        sandbox = create_sandbox(config)
    except Exception as exc:
        log.error("cannot start the sandbox: %s", exc)
        return 2
    worker = Worker(config, sandbox, BackendClient(config))

    def stop(_signum, _frame) -> None:  # type: ignore[no-untyped-def]
        log.info("stopping after the current jobs finish")
        worker.stop_event.set()

    signal.signal(signal.SIGINT, stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop)
    log.info("worker %s starting: sandbox=%s api=%s", config.worker_id, sandbox.info.name, config.api_url)
    return worker.serve()


if __name__ == "__main__":
    sys.exit(main())
