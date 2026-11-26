"""Execute one job inside one box and build the result the backend expects."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from worker.compiler import ALLOWED_STANDARDS
from worker.sandbox import base

log = logging.getLogger("securec.worker.runner")

MAX_RUNS_PER_JOB = 64
CANCEL_POLL_SECONDS = 0.5


def _unavailable(message: str) -> dict[str, Any]:
    return {
        "compile": {"outcome": base.COMPILE_UNAVAILABLE, "diagnostics": "", "warning_count": 0},
        "runs": [],
        "error": message,
    }


def validate_job(job: dict[str, Any]) -> str | None:
    """Reject malformed jobs before anything touches the sandbox."""
    if not isinstance(job.get("source"), str):
        return "job has no source"
    if job.get("standard") not in ALLOWED_STANDARDS:
        return f"unsupported C standard {job.get('standard')!r}"
    if job.get("kind") not in ("COMPILE", "RUN", "SAMPLE_TESTS", "EVALUATE"):
        return f"unknown job kind {job.get('kind')!r}"
    runs = job.get("runs")
    if not isinstance(runs, list) or len(runs) > MAX_RUNS_PER_JOB:
        return "job has an invalid list of runs"
    for run in runs:
        if not isinstance(run, dict) or not isinstance(run.get("stdin", ""), str) or "run_id" not in run:
            return "job contains a malformed run"
    return None


def process_job(
    sandbox: base.Sandbox,
    slot: int,
    job: dict[str, Any],
    is_cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Compile, then run each requested input. Never raises."""
    problem = validate_job(job)
    if problem:
        return _unavailable(problem)
    limits = base.normalise_limits(job.get("limits"))
    source: str = job["source"]
    if len(source.encode("utf-8")) > limits["max_source_bytes"]:
        return {
            "compile": {"outcome": base.COMPILE_ERROR, "diagnostics": "The source file is larger than the permitted size.",
                        "warning_count": 0},
            "runs": [],
        }

    try:
        box = sandbox.open(slot)
    except Exception as exc:
        log.exception("could not open a sandbox box")
        return _unavailable(f"sandbox unavailable: {type(exc).__name__}")

    stop = threading.Event()
    cancelled = threading.Event()

    def watch() -> None:
        while not stop.wait(CANCEL_POLL_SECONDS):
            try:
                if is_cancelled is not None and is_cancelled():
                    cancelled.set()
                    box.kill()
                    return
            except Exception:  # a failed poll must not abort the job
                log.debug("cancellation poll failed", exc_info=True)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        compiled = box.compile(source, job["standard"], limits)
        result: dict[str, Any] = {"compile": compiled.as_dict(), "runs": []}
        if cancelled.is_set():
            result["cancelled"] = True
            return result
        if not compiled.ok or job["kind"] == "COMPILE":
            return result
        for run in job["runs"]:
            if cancelled.is_set():
                result["runs"].append(base.RunResult(base.RUN_CANCELLED).as_dict(str(run["run_id"])))
                continue
            stdin = run.get("stdin", "")
            if len(stdin.encode("utf-8")) > limits["max_stdin_bytes"]:
                result["runs"].append(
                    base.RunResult(base.RUN_RUNTIME_ERROR, stderr="Standard input is larger than the permitted size.")
                    .as_dict(str(run["run_id"]))
                )
                continue
            per_run = base.normalise_limits(limits, {k: run[k] for k in ("cpu_time_ms", "memory_kb") if k in run})
            outcome = box.run(stdin, per_run)
            result["runs"].append(outcome.as_dict(str(run["run_id"])))
        if cancelled.is_set():
            result["cancelled"] = True
        return result
    except Exception as exc:
        log.exception("job %s failed inside the sandbox wrapper", job.get("job_id"))
        return _unavailable(f"execution failed: {type(exc).__name__}")
    finally:
        stop.set()
        watcher.join(timeout=2)
        try:
            box.close()
        except Exception:
            log.exception("failed to clean up the box for job %s", job.get("job_id"))
