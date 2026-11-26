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

STATUS: this module has not been executed on the development machine, which
has no Linux kernel. Argument construction and metadata classification are
unit-tested; the isolation itself must be validated with
``python -m worker.selftest`` on the deployment host before first use.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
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

SIGXCPU, SIGXFSZ, SIGKILL, SIGSEGV, SIGBUS = 24, 25, 9, 11, 7
SANDBOX_ENV = ("PATH=/usr/bin:/bin", "TMPDIR=/tmp", "HOME=/box", "LANG=C", "LC_ALL=C")
MAX_STACK_KB = 64 * 1024


class SandboxError(RuntimeError):
    pass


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


def classify_run(meta: dict[str, str], captured: Captured, was_killed: bool) -> base.RunResult:
    """Turn isolate's metadata into one unambiguous outcome."""
    result = base.RunResult(
        outcome=base.RUN_SUCCESS,
        exit_code=_int(meta, "exitcode"),
        signal=_int(meta, "exitsig"),
        cpu_time_ms=_ms(meta, "time"),
        wall_time_ms=_ms(meta, "time-wall"),
        memory_kb=_int(meta, "cg-mem") or _int(meta, "max-rss"),
        output_truncated=captured.output_truncated,
    )
    status = meta.get("status", "")
    if was_killed:
        result.outcome = base.RUN_CANCELLED
    elif status == "XX" or (not meta and captured.returncode not in (0, 1)):
        result.outcome = base.RUN_UNAVAILABLE
        result.stderr = "The sandbox reported an internal error."
        return result
    elif meta.get("cg-oom-killed") == "1":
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
    elif status == "RE" or (result.exit_code not in (None, 0)):
        result.outcome = base.RUN_RUNTIME_ERROR
    return result


class IsolateBox:
    def __init__(self, config: WorkerConfig, box_id: int) -> None:
        self._config = config
        self._box_id = box_id
        self._handle = Handle()
        self._meta_dir = tempfile.mkdtemp(prefix="securec-meta-")
        os.chmod(self._meta_dir, 0o700)
        self._control(["--cleanup"], check=False)
        root = self._control(["--init"]).strip().splitlines()[-1]
        self._box_dir = Path(root) / "box"
        if not self._box_dir.is_dir():
            raise SandboxError(f"isolate did not create a box at {self._box_dir}")
        self._compiled = False

    # ----- isolate invocation --------------------------------------------

    def _prefix(self) -> list[str]:
        return [self._config.isolate_path, "--cg", f"--box-id={self._box_id}"]

    def _control(self, arguments: list[str], check: bool = True) -> str:
        completed = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            self._prefix() + arguments, capture_output=True, text=True, timeout=30, check=False
        )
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
            "--extra-time=0.500",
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
        processes: int, fsize_kb: int, output_cap: int,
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
        )
        try:
            with open(meta_path, encoding="utf-8", errors="replace") as handle:
                meta = parse_meta(handle.read())
        except OSError:
            meta = {}
        return meta, captured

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
            wall_ms=limits["compile_timeout_ms"] + 2000,
            memory_kb=limits["compile_memory_kb"],
            processes=32,
            fsize_kb=limits["max_file_kb"],
            output_cap=256 * 1024,
        )
        diagnostics = clean_diagnostics(
            (captured.stderr + captured.stdout).decode("utf-8", errors="replace"), ("/box",)
        )
        status = meta.get("status", "")
        if self._handle.kill_requested:
            return base.CompileResult(base.COMPILE_UNAVAILABLE, "Compilation was cancelled.")
        if status == "XX" or not meta:
            return base.CompileResult(base.COMPILE_UNAVAILABLE, "The sandbox reported an internal error.")
        if status == "TO" or captured.timed_out:
            return base.CompileResult(base.COMPILE_TIMEOUT, "Compilation exceeded the time limit.\n" + diagnostics)
        if meta.get("cg-oom-killed") == "1":
            return base.CompileResult(base.COMPILE_ERROR, "Compilation exceeded the memory limit.\n" + diagnostics)
        if status or _int(meta, "exitcode") not in (None, 0):
            return base.CompileResult(base.COMPILE_ERROR, diagnostics, count_warnings(diagnostics))
        self._compiled = True
        warnings = count_warnings(diagnostics)
        return base.CompileResult(base.COMPILE_WARNINGS if warnings else base.COMPILE_SUCCESS, diagnostics, warnings)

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
        result = classify_run(meta, captured, self._handle.kill_requested)
        if result.outcome != base.RUN_UNAVAILABLE:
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
        self._control(["--cleanup"], check=False)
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

    def open(self, slot: int) -> IsolateBox:
        return IsolateBox(self._config, self._config.first_box_id + slot)
