"""Production sandbox built on ``isolate`` in cgroup v2 mode (ADR-005).

Every compile and every run happens inside an isolate box:

* new PID, mount, IPC and network namespaces (no network interfaces);
* a dedicated unprivileged UID per box;
* a cgroup memory limit and process limit;
* CPU-time, wall-time, stack, open-file and file-size limits;
* a minimal read-only view of the system directories plus the box itself.

The worker never reads program output from files inside the box. Input and
output travel through pipes, and the result is taken from isolate's metadata
file, which lives in a directory only the worker can write. A sandboxed
program therefore has no file through which it could redirect the worker to
read something else (the flaw behind the 2024 Judge0 sandbox escapes).

One box serves one job: the compile and every run of that job share the box and
its control group. Two of isolate's counters belong to the control group, not to
the run, and are never reset while the box exists: the out-of-memory flag and
the peak memory figure. ``IsolateBox`` remembers what earlier steps reported so
that one run is not blamed for another (see ``classify_run``).

STATUS: first run against real isolate on 2026-11-26, on one host (a KVM guest
with Ubuntu 24.04.5, kernel 6.8, isolate 2.7 set up as its manual describes for
systemd hosts). What ran, what it showed and what it did not is in
``docs/SANDBOX_VALIDATION.md``. It has not run inside the worker container. On
the development machine, which has no Linux kernel, argument construction and
result classification are unit-tested, partly with metadata written by hand
from isolate's source and partly with metadata recorded from that real run.
The isolation must be validated again on every new host, kernel or isolate.
"""

from __future__ import annotations

import glob
import logging
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from worker.compiler import (
    BINARY_NAME,
    SOURCE_NAME,
    clean_diagnostics,
    compile_arguments,
    count_warnings,
    explain_signal,
)
from worker.config import WorkerConfig
from worker.sandbox import base
from worker.sandbox.procutil import Captured, Handle, run_capped

log = logging.getLogger("securec.worker.isolate")

SIGBUS, SIGKILL, SIGSEGV, SIGXCPU, SIGXFSZ = 7, 9, 11, 24, 25
SANDBOX_ENV = ("PATH=/usr/bin:/bin", "TMPDIR=/tmp", "HOME=/box", "LANG=C", "LC_ALL=C")
MAX_STACK_KB = 64 * 1024
# isolate's --extra-time is an absolute CPU time, not an addition to --time: a
# program is killed once it has used more than both (isolate.c, check_timeout).
# It is therefore set this far above the limit, so that a program slightly over
# the limit is reported with its real time. It is still reported as timed out.
EXTRA_TIME_MS = 500
COMPILE_WALL_MARGIN_MS = 2000
CONTROL_TIMEOUT_SECONDS = 30.0
# The longest an isolate process started by an earlier worker can still be
# running: isolate enforces the wall-clock limit itself, and no limit can exceed
# the worker's ceilings.
LONGEST_RUN_SECONDS = max(base.CEILINGS["wall_time_ms"], base.CEILINGS["compile_timeout_ms"] + COMPILE_WALL_MARGIN_MS) / 1000
RECOVER_TIMEOUT_SECONDS = LONGEST_RUN_SECONDS + 15.0


class SandboxError(RuntimeError):
    pass


def meta_dir_prefix(box_id: int) -> str:
    """Start of the name of the directory that holds isolate's metadata file for one box."""
    return f"securec-meta-{box_id}-"


def remove_stale_meta_dirs(box_id: int) -> int:
    """Remove metadata directories that a killed worker left behind for this box.

    A worker that is killed cannot remove the directory its box was using
    (seen on the first real run: one directory per killed worker stayed in
    /tmp). The name carries the box number, so the worker that owns the box can
    find it again. The temporary directory is shared with other users, so only
    real directories that belong to this user are touched. Returns how many
    were removed.
    """
    me = os.getuid() if hasattr(os, "getuid") else None
    removed = 0
    for path in glob.glob(os.path.join(tempfile.gettempdir(), meta_dir_prefix(box_id) + "*")):
        try:
            status = os.lstat(path)
        except OSError:
            continue
        if not stat.S_ISDIR(status.st_mode) or (me is not None and status.st_uid != me):
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed += 1
    return removed


def parse_meta(text: str) -> dict[str, str]:
    """Parse isolate's ``key:value`` metadata file."""
    meta: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            meta[key.strip()] = value.strip()
    return meta


def _ms(meta: dict[str, str], key: str) -> int | None:
    try:
        return int(float(meta[key]) * 1000)
    except (KeyError, ValueError):
        return None


def _int(meta: dict[str, str], key: str) -> int | None:
    try:
        return int(meta[key])
    except (KeyError, ValueError):
        return None


def was_interrupted(meta: dict[str, str]) -> bool:
    """True when isolate itself was told to stop, not the program.

    isolate writes ``killed:1`` only when it terminated the program. Together
    with status ``SG`` that happens in exactly one place: isolate received
    SIGHUP, SIGINT, SIGQUIT or SIGTERM and gave up (isolate.c, ``box_keeper``).
    A program that dies from a signal of its own has ``SG`` without ``killed``.
    The ``exitsig`` of an interrupted run is the signal sent to isolate, so it
    says nothing about the program.
    """
    return meta.get("status") == "SG" and meta.get("killed") == "1"


def memory_used_kb(meta: dict[str, str], previous_peak_kb: int | None = None) -> int | None:
    """The memory figure to report for one step.

    ``cg-mem`` is the peak of the box's control group since the box was created,
    so after a compile it still shows the compiler's peak. It describes this
    step only when this step raised it. Otherwise the best figure isolate offers
    is ``max-rss``, the largest resident set of a single process of this step.
    """
    peak = _int(meta, "cg-mem")
    resident = _int(meta, "max-rss")
    if previous_peak_kb is None:
        return peak or resident
    if peak is not None and peak > previous_peak_kb:
        return peak
    return resident


def classify_run(
    meta: dict[str, str],
    captured: Captured,
    was_killed: bool,
    *,
    oom_seen_before: bool = False,
    previous_peak_kb: int | None = None,
) -> base.RunResult:
    """Turn isolate's metadata into one unambiguous outcome.

    ``oom_seen_before`` says that an earlier step in the same box was already
    reported as killed for memory. The control group's out-of-memory counter is
    never reset, so from then on ``cg-oom-killed`` appears in every metadata
    file of that box; it counts for a later run only if that run was itself
    killed with SIGKILL, which is how the kernel's out-of-memory killer acts.

    A run counts as successful only if isolate reported exit status 0. A missing
    or incomplete report is a sandbox failure, unless the worker stopped isolate
    itself (cancellation, output cap, or its own time backstop).
    """
    stopped_by_worker = was_killed or captured.output_truncated or captured.timed_out
    interrupted = was_interrupted(meta)
    result = base.RunResult(
        outcome=base.RUN_SUCCESS,
        exit_code=_int(meta, "exitcode"),
        signal=None if interrupted else _int(meta, "exitsig"),
        cpu_time_ms=_ms(meta, "time"),
        wall_time_ms=_ms(meta, "time-wall"),
        memory_kb=memory_used_kb(meta, previous_peak_kb),
        output_truncated=captured.output_truncated,
    )
    status = meta.get("status", "")
    out_of_memory = meta.get("cg-oom-killed") == "1" and (not oom_seen_before or result.signal == SIGKILL)
    if was_killed:
        result.outcome = base.RUN_CANCELLED
    elif status == "XX" or (not meta and not stopped_by_worker):
        result.outcome = base.RUN_UNAVAILABLE
        result.stderr = "The sandbox reported an internal error."
    elif interrupted and not stopped_by_worker:
        # Something other than this worker stopped isolate (for example the
        # host shutting down). The program did nothing wrong.
        result.outcome = base.RUN_UNAVAILABLE
        result.stderr = "The run was interrupted before it finished."
    elif out_of_memory:
        result.outcome = base.RUN_MLE
    elif captured.output_truncated or result.signal == SIGXFSZ:
        result.outcome = base.RUN_OLE
    elif status == "TO" or result.signal == SIGXCPU or captured.timed_out:
        result.outcome = base.RUN_TLE
    elif status == "SG":
        if result.signal in (SIGSEGV, SIGBUS):
            result.outcome = base.RUN_SEGFAULT
        else:
            result.outcome = base.RUN_RUNTIME_ERROR
    elif status == "RE" or result.exit_code not in (None, 0):
        result.outcome = base.RUN_RUNTIME_ERROR
    elif result.exit_code is None:
        result.outcome = base.RUN_UNAVAILABLE
        result.stderr = "The sandbox reported an internal error."
    return result


def classify_compile(meta: dict[str, str], captured: Captured, was_killed: bool, diagnostics: str) -> base.CompileResult:
    """Turn isolate's metadata for the compiler into one outcome.

    The compile succeeded only if isolate reported exit status 0.
    """
    status = meta.get("status", "")
    exit_code = _int(meta, "exitcode")
    if was_killed:
        return base.CompileResult(base.COMPILE_UNAVAILABLE, "Compilation was cancelled.")
    if status == "XX":
        return base.CompileResult(base.COMPILE_UNAVAILABLE, "The sandbox reported an internal error.")
    if status == "TO" or captured.timed_out:
        return base.CompileResult(base.COMPILE_TIMEOUT, "Compilation exceeded the time limit.\n" + diagnostics)
    if was_interrupted(meta) or (not status and exit_code is None):
        # No report, half a report, or isolate was stopped from outside.
        return base.CompileResult(base.COMPILE_UNAVAILABLE, "The sandbox reported an internal error.")
    if meta.get("cg-oom-killed") == "1":
        return base.CompileResult(base.COMPILE_ERROR, "Compilation exceeded the memory limit.\n" + diagnostics)
    if status or exit_code != 0:
        return base.CompileResult(base.COMPILE_ERROR, diagnostics, count_warnings(diagnostics))
    warnings = count_warnings(diagnostics)
    return base.CompileResult(base.COMPILE_WARNINGS if warnings else base.COMPILE_SUCCESS, diagnostics, warnings)


class IsolateBox:
    def __init__(self, config: WorkerConfig, box_id: int) -> None:
        self._config = config
        self._box_id = box_id
        # isolate is asked to stop with SIGTERM: it then kills everything in
        # the box, waits for it, writes the metadata file and restores the box.
        self._handle = Handle(graceful=True)
        self._compiled = False
        self._oom_seen = False
        self._peak_kb: int | None = None
        self._meta_dir = tempfile.mkdtemp(prefix=meta_dir_prefix(box_id))
        try:
            os.chmod(self._meta_dir, 0o700)
            self._control(["--cleanup"], check=False)
            lines = self._control(["--init"]).strip().splitlines()
            if not lines:
                raise SandboxError("isolate --init did not print a box directory")
            self._box_dir = Path(lines[-1]) / "box"
            if not self._box_dir.is_dir():
                raise SandboxError(f"isolate did not create a box at {self._box_dir}")
        except BaseException:
            shutil.rmtree(self._meta_dir, ignore_errors=True)
            raise

    # ----- isolate invocation --------------------------------------------

    def _prefix(self) -> list[str]:
        return [self._config.isolate_path, "--cg", f"--box-id={self._box_id}"]

    def _control(self, arguments: list[str], check: bool = True) -> str:
        try:
            completed = subprocess.run(  # noqa: S603 - fixed arguments, no shell
                self._prefix() + arguments, capture_output=True, text=True, timeout=CONTROL_TIMEOUT_SECONDS, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            if check:
                raise SandboxError(f"isolate {' '.join(arguments)} could not be run: {type(exc).__name__}: {exc}") from exc
            return ""
        if check and completed.returncode != 0:
            raise SandboxError(f"isolate {' '.join(arguments)} failed: {completed.stderr.strip()[:300]}")
        return completed.stdout

    def run_arguments(
        self, command: list[str], cpu_ms: int, wall_ms: int, memory_kb: int, processes: int, fsize_kb: int, meta_path: str
    ) -> list[str]:
        """The complete isolate command line for one execution."""
        arguments = self._prefix() + [
            f"--meta={meta_path}",
            f"--time={cpu_ms / 1000:.3f}",
            f"--wall-time={wall_ms / 1000:.3f}",
            f"--extra-time={(cpu_ms + EXTRA_TIME_MS) / 1000:.3f}",
            f"--cg-mem={memory_kb}",
            f"--stack={min(memory_kb, MAX_STACK_KB)}",
            f"--processes={processes}",
            f"--fsize={fsize_kb}",
            "--open-files=64",
            "--silent",
        ]
        arguments += [f"--env={item}" for item in SANDBOX_ENV]
        # No --share-net: the box gets an empty network namespace.
        # No --full-env: the worker's environment (and its token) stays outside.
        # No --dir: only isolate's default read-only system directories and the box.
        return arguments + ["--run", "--", *command]

    def _execute(
        self, command: list[str], stdin: bytes, cpu_ms: int, wall_ms: int, memory_kb: int,
        processes: int, fsize_kb: int, output_cap: int, kill_on_overflow: bool = True,
    ) -> tuple[dict[str, str], Captured]:
        meta_path = os.path.join(self._meta_dir, "meta.txt")
        try:
            os.unlink(meta_path)
        except FileNotFoundError:
            pass
        captured = run_capped(
            self.run_arguments(command, cpu_ms, wall_ms, memory_kb, processes, fsize_kb, meta_path),
            stdin_data=stdin,
            wall_timeout=wall_ms / 1000 + 5.0,  # isolate enforces the real limit; this is a backstop
            stdout_cap=output_cap,
            stderr_cap=output_cap,
            handle=self._handle,
            kill_on_overflow=kill_on_overflow,
        )
        try:
            with open(meta_path, encoding="utf-8", errors="replace") as handle:
                meta = parse_meta(handle.read())
        except OSError:
            meta = {}
        return meta, captured

    def _account(self, meta: dict[str, str]) -> None:
        """Remember what this step did to the box's control-group counters."""
        if meta.get("cg-oom-killed") == "1":
            self._oom_seen = True
        peak = _int(meta, "cg-mem")
        if peak is not None and (self._peak_kb is None or peak > self._peak_kb):
            self._peak_kb = peak

    def _log_failure(self, step: str, meta: dict[str, str], captured: Captured) -> None:
        """Record why the sandbox failed. This goes to the worker's log, never to a student."""
        detail = meta.get("message") or captured.stderr.decode("utf-8", errors="replace").strip()[-400:]
        log.error(
            "isolate failed during %s in box %d (exit status %s): %s",
            step, self._box_id, captured.returncode, detail or "no message and no metadata",
        )

    # ----- Box interface ---------------------------------------------------

    def compile(self, source: str, standard: str, limits: dict[str, int]) -> base.CompileResult:
        arguments = compile_arguments(standard)  # raises on a standard outside the allow-list
        target = self._box_dir / SOURCE_NAME
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(target, flags, 0o644)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(source)

        meta, captured = self._execute(
            [self._config.gcc_path, *arguments],
            stdin=b"",
            cpu_ms=limits["compile_timeout_ms"],
            wall_ms=limits["compile_timeout_ms"] + COMPILE_WALL_MARGIN_MS,
            memory_kb=limits["compile_memory_kb"],
            processes=32,
            fsize_kb=limits["max_file_kb"],
            output_cap=256 * 1024,
            # A long list of warnings is not a reason to stop the compiler:
            # the diagnostics are cut to size and the program may still build.
            kill_on_overflow=False,
        )
        diagnostics = clean_diagnostics(
            (captured.stderr + captured.stdout).decode("utf-8", errors="replace"), ("/box",)
        )
        result = classify_compile(meta, captured, self._handle.kill_requested, diagnostics)
        self._account(meta)
        if result.outcome == base.COMPILE_UNAVAILABLE and not self._handle.kill_requested:
            self._log_failure("compile", meta, captured)
        self._compiled = result.ok
        return result

    def run(self, stdin: str, limits: dict[str, int]) -> base.RunResult:
        if not self._compiled:
            return base.RunResult(base.RUN_UNAVAILABLE, stderr="Nothing has been compiled in this box.")
        cap = limits["max_output_bytes"]
        meta, captured = self._execute(
            [f"./{BINARY_NAME}"],
            stdin=stdin.encode("utf-8"),
            cpu_ms=limits["cpu_time_ms"],
            wall_ms=limits["wall_time_ms"],
            memory_kb=limits["memory_kb"],
            processes=limits["max_processes"],
            fsize_kb=limits["max_file_kb"],
            output_cap=cap,
        )
        result = classify_run(
            meta, captured, self._handle.kill_requested,
            oom_seen_before=self._oom_seen, previous_peak_kb=self._peak_kb,
        )
        self._account(meta)
        if result.outcome == base.RUN_UNAVAILABLE:
            self._log_failure("run", meta, captured)
        else:
            result.stdout = captured.stdout.decode("utf-8", errors="replace")
            result.stderr = captured.stderr.decode("utf-8", errors="replace")
            if result.outcome in (base.RUN_SEGFAULT, base.RUN_RUNTIME_ERROR) and result.signal:
                result.stderr = (result.stderr + "\n" + explain_signal(result.signal)).strip()
        if result.wall_time_ms is None:
            result.wall_time_ms = captured.wall_ms
        return result

    def kill(self) -> None:
        self._handle.kill()

    def close(self) -> None:
        """Destroy the box. Raises ``SandboxError`` if isolate could not remove it."""
        try:
            try:
                self._control(["--cleanup"])
            except SandboxError:
                time.sleep(0.25)  # a control group can stay busy for a moment after its last process has gone
                self._control(["--cleanup"])
        finally:
            shutil.rmtree(self._meta_dir, ignore_errors=True)


class IsolateSandbox:
    def __init__(self, config: WorkerConfig) -> None:
        self._config = config
        self.info = base.SandboxInfo(
            name="isolate",
            isolation="isolate: namespaces, cgroup v2 memory and process limits, per-box UID, no network",
            enforces={"network": True, "filesystem": True, "memory": True, "cpu_time": True,
                      "wall_time": True, "processes": True, "output": True},
        )
        if os.name != "posix":
            raise SandboxError("the isolate sandbox requires Linux")
        if not os.access(config.isolate_path, os.X_OK):
            raise SandboxError(f"isolate was not found at {config.isolate_path}")
        if not os.access(config.gcc_path, os.X_OK):
            raise SandboxError(f"gcc was not found at {config.gcc_path}")

    def box_ids(self) -> range:
        """The box identifiers this worker owns, one per slot."""
        return range(self._config.first_box_id, self._config.first_box_id + self._config.concurrency)

    def open(self, slot: int) -> IsolateBox:
        return IsolateBox(self._config, self._config.first_box_id + slot)

    def recover(self) -> None:
        """Reset every box this worker owns. Run once at start-up, before the self-test.

        A worker that was killed leaves its boxes behind, and an isolate process
        it started keeps running until that run's own time limit. ``--wait``
        blocks until such a process has finished, so that the box can be
        removed; the wait is bounded because isolate enforces the limit itself.
        A box that never existed is not an error. Once a box is gone, the
        metadata directory the killed worker kept for it is removed too.
        """
        problems: list[str] = []
        for box_id in self.box_ids():
            command = [self._config.isolate_path, "--cg", f"--box-id={box_id}", "--wait", "--cleanup"]
            try:
                completed = subprocess.run(  # noqa: S603 - fixed arguments, no shell
                    command, capture_output=True, text=True, timeout=RECOVER_TIMEOUT_SECONDS, check=False
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                problems.append(f"box {box_id}: {type(exc).__name__}: {exc}")
                continue
            if completed.returncode != 0:
                problems.append(f"box {box_id}: {completed.stderr.strip()[:200]}")
                continue
            remove_stale_meta_dirs(box_id)
        if problems:
            raise SandboxError("could not reset the boxes left by an earlier worker: " + "; ".join(problems))
