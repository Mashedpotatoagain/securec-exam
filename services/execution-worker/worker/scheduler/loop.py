"""The worker's main loop: reset the sandbox, self-test, heartbeat, claim, execute, report."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from worker import __version__, selftest
from worker.client import BackendClient
from worker.config import WorkerConfig
from worker.sandbox import base
from worker.scheduler.runner import process_job

log = logging.getLogger("securec.worker")


class Worker:
    def __init__(self, config: WorkerConfig, sandbox: base.Sandbox, client: BackendClient) -> None:
        self.config = config
        self.sandbox = sandbox
        self.client = client
        self.stop_event = threading.Event()
        self.selftest_passed = False
        self.selftest_summary: dict[str, Any] = {}
        self.jobs_done = 0
        self._lock = threading.Lock()

    @property
    def isolating(self) -> bool:
        enforced = self.sandbox.info.enforces
        return all(enforced.get(key) for key in ("network", "filesystem", "memory", "processes"))

    def recover(self) -> None:
        """Reset whatever an earlier worker process left in this worker's boxes.

        Only a sandbox that keeps state outside the worker process (isolate)
        offers this. A failure here is logged and not fatal by itself: the
        self-test that follows decides whether the sandbox is fit for jobs.
        """
        recover = getattr(self.sandbox, "recover", None)
        if recover is None:
            return
        try:
            recover()
        except Exception as exc:
            log.error("could not reset the sandbox after an earlier run: %s", exc)

    def run_selftest(self) -> bool:
        """Run the probes and decide whether this worker may accept jobs.

        A production worker must pass every probe, including the isolation
        probes. The development runner cannot isolate, so only its functional
        probes are run, and it is never accepted in production (the
        configuration check already refuses it there). A self-test that cannot
        be completed counts as failed.
        """
        try:
            results = selftest.run_probes(self.sandbox, slot=0, only_functional=not self.isolating)
        except Exception as exc:
            log.exception("the self-test could not be completed")
            results = [selftest.ProbeResult("selftest", True, False, f"could not be completed: {type(exc).__name__}: {exc}")]
        self.selftest_summary = selftest.summarise(results)
        for result in results:
            if not result.passed:
                log.error("self-test probe %s FAILED: %s", result.name, result.detail)
        if self.config.env == "production" and not self.isolating:
            self.selftest_passed = False
        else:
            self.selftest_passed = self.selftest_summary["passed"]
        log.info(
            "self-test: %s (%d probes, %d failed, sandbox=%s)",
            "passed" if self.selftest_passed else "FAILED",
            self.selftest_summary["total"], len(self.selftest_summary["failed"]), self.sandbox.info.name,
        )
        return self.selftest_passed

    def _info(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "isolation": self.sandbox.info.isolation,
            "isolating": self.isolating,
            "concurrency": self.config.concurrency,
            "jobs_done": self.jobs_done,
            "selftest": self.selftest_summary,
        }

    def _heartbeat_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.client.heartbeat(self.sandbox.info.name, self.selftest_passed, self._info())
            except Exception as exc:
                log.warning("heartbeat failed: %s", exc)
            self.stop_event.wait(self.config.heartbeat_seconds)

    def _slot_loop(self, slot: int) -> None:
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                job = self.client.claim(self.config.claim_wait_seconds)
                backoff = 1.0
            except Exception as exc:
                log.warning("claim failed: %s (retrying in %.0f s)", exc, backoff)
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            if job is None:
                continue
            self.handle_job(slot, job)

    def handle_job(self, slot: int, job: dict[str, Any]) -> None:
        job_id = str(job.get("job_id"))
        started = time.monotonic()

        def cancelled() -> bool:
            return self.client.is_cancelled(job_id)

        result = process_job(self.sandbox, slot, job, cancelled)
        for attempt in range(3):
            try:
                self.client.submit_result(job_id, result)
                break
            except Exception as exc:
                log.warning("could not report job %s (attempt %d): %s", job_id, attempt + 1, exc)
                self.stop_event.wait(2 ** attempt)
        with self._lock:
            self.jobs_done += 1
        log.info(
            "job %s kind=%s compile=%s runs=%d in %.0f ms",
            job_id, job.get("kind"), result["compile"]["outcome"], len(result.get("runs", [])),
            (time.monotonic() - started) * 1000,
        )

    def serve(self) -> int:
        """Run until stopped. Returns a process exit status."""
        self.recover()
        if not self.run_selftest():
            # Report the failure so the dashboard shows the worker as unavailable,
            # and do not claim any jobs.
            try:
                self.client.heartbeat(self.sandbox.info.name, False, self._info())
            except Exception as exc:
                log.warning("could not report the failed self-test: %s", exc)
            log.error("this worker will not accept jobs because its sandbox self-test failed")
            return 2
        # Tell the server who this worker is before asking it for work. The server gives jobs
        # only to a worker whose heartbeat it has seen (in production: an isolating sandbox and a
        # passed self-test). A claim sent first was refused with 403 and logged as a failure at
        # every start, which read like a fault.
        try:
            self.client.heartbeat(self.sandbox.info.name, self.selftest_passed, self._info())
        except Exception as exc:
            log.warning("first heartbeat failed: %s (it is sent again shortly)", exc)
        threads = [threading.Thread(target=self._heartbeat_loop, name="heartbeat", daemon=True)]
        threads += [
            threading.Thread(target=self._slot_loop, args=(slot,), name=f"slot-{slot}", daemon=True)
            for slot in range(self.config.concurrency)
        ]
        for thread in threads:
            thread.start()
        try:
            while not self.stop_event.is_set():
                self.stop_event.wait(1.0)
        except KeyboardInterrupt:
            self.stop_event.set()
        for thread in threads:
            thread.join(timeout=self.config.claim_wait_seconds + 20)
        return 0
