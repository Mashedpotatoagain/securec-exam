"""Development runner WITHOUT isolation (ADR-006).

Runs the compiler and the compiled program as ordinary subprocesses of the
current user. It exists so the compile and run pipeline can be exercised on a
developer machine that has no Linux kernel.

It enforces only a wall-clock limit and an output cap. It does NOT restrict
network access, file access, memory or process creation. Never point it at code
you would not run yourself. ``WorkerConfig.problems`` refuses it in production
and unless ``SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1`` is set.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import sys
import tempfile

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
from worker.sandbox.procutil import Handle, run_capped

log = logging.getLogger("securec.worker.dev")

# Windows exception codes reported as process exit statuses.
_WINDOWS_SEGV = {0xC0000005, 0xC00000FD, 0xC0000374, 0xC0000409}


def _no_crash_reporting_for_children() -> None:
    """Let a crashing program end at once on Windows.

    By default Windows hands a crashed process to its error reporting, which can keep the
    process alive for seconds, most of all the first time a given program crashes. The run then
    hit its time limit instead of being reported as a crash, and the worker's own self-test
    (which crashes a program on purpose) failed on a first start and the worker refused all work.
    Child processes inherit this setting.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        sem_failcriticalerrors, sem_nogpfaulterrorbox, sem_noopenfileerrorbox = 0x0001, 0x0002, 0x8000
        ctypes.windll.kernel32.SetErrorMode(sem_failcriticalerrors | sem_nogpfaulterrorbox | sem_noopenfileerrorbox)
    except Exception:  # noqa: BLE001 - a convenience; the runner works without it
        pass


_no_crash_reporting_for_children()
_WINDOWS_FPE = {0xC0000094, 0xC0000095}


def detect_compiler(configured: str = "") -> list[str] | None:
    """Find a C compiler: explicit setting, then gcc, clang, cc, then zig."""
    if configured.strip():
        return shlex.split(configured, posix=os.name == "posix")
    for name in ("gcc", "clang", "cc"):
        path = shutil.which(name)
        if path:
            return [path]
    try:
        import ziglang  # noqa: F401  (optional: `pip install ziglang`)

        return [sys.executable, "-m", "ziglang", "cc"]
    except ImportError:
        return None


class DevUnsafeBox:
    def __init__(self, compiler: list[str]) -> None:
        self._compiler = compiler
        self._clang_family = any("zig" in part.lower() or "clang" in part.lower() for part in compiler)
        self._dir = tempfile.mkdtemp(prefix="securec-dev-box-")
        self._handle = Handle()
        self._binary: str | None = None

    def compile(self, source: str, standard: str, limits: dict[str, int]) -> base.CompileResult:
        arguments = compile_arguments(standard)
        with open(os.path.join(self._dir, SOURCE_NAME), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(source)
        if os.name == "nt":
            arguments = [a if a != BINARY_NAME else BINARY_NAME + ".exe" for a in arguments]
        if self._clang_family:
            # The fixed command targets GCC (production). Clang spells one flag differently.
            arguments = [a.replace("-fmax-errors=", "-ferror-limit=") for a in arguments]
        captured = run_capped(
            self._compiler + arguments,
            stdin_data=b"",
            wall_timeout=limits["compile_timeout_ms"] / 1000,
            stdout_cap=256 * 1024,
            stderr_cap=256 * 1024,
            cwd=self._dir,
            handle=self._handle,
            kill_on_overflow=False,
        )
        diagnostics = clean_diagnostics(
            (captured.stderr + captured.stdout).decode("utf-8", errors="replace"), (self._dir,)
        )
        if captured.killed:
            return base.CompileResult(base.COMPILE_UNAVAILABLE, "Compilation was cancelled.")
        if captured.timed_out:
            return base.CompileResult(base.COMPILE_TIMEOUT, "Compilation exceeded the time limit.\n" + diagnostics)
        if captured.returncode != 0:
            return base.CompileResult(base.COMPILE_ERROR, diagnostics, count_warnings(diagnostics))
        binary = os.path.join(self._dir, BINARY_NAME + (".exe" if os.name == "nt" else ""))
        if not os.path.isfile(binary):
            return base.CompileResult(base.COMPILE_UNAVAILABLE, "The compiler produced no executable.\n" + diagnostics)
        self._binary = binary
        warnings = count_warnings(diagnostics)
        return base.CompileResult(base.COMPILE_WARNINGS if warnings else base.COMPILE_SUCCESS, diagnostics, warnings)

    def run(self, stdin: str, limits: dict[str, int]) -> base.RunResult:
        if self._binary is None:
            return base.RunResult(base.RUN_UNAVAILABLE, stderr="Nothing has been compiled in this box.")
        # A minimal environment: nothing from the worker's own environment is passed on.
        env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "LANG": "C"}
        captured = run_capped(
            [self._binary],
            stdin_data=stdin.encode("utf-8"),
            wall_timeout=limits["wall_time_ms"] / 1000,
            stdout_cap=limits["max_output_bytes"],
            stderr_cap=limits["max_output_bytes"],
            cwd=self._dir,
            env=env,
            handle=self._handle,
        )
        result = base.RunResult(
            outcome=base.RUN_SUCCESS,
            stdout=captured.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n"),
            stderr=captured.stderr.decode("utf-8", errors="replace").replace("\r\n", "\n"),
            wall_time_ms=captured.wall_ms,
            output_truncated=captured.output_truncated,
        )
        code = captured.returncode
        if captured.killed:
            result.outcome = base.RUN_CANCELLED
        elif captured.output_truncated:
            result.outcome = base.RUN_OLE
        elif captured.timed_out:
            result.outcome = base.RUN_TLE
        elif code is None:
            result.outcome = base.RUN_UNAVAILABLE
        elif code < 0:  # POSIX: killed by a signal
            result.signal = -code
            result.outcome = base.RUN_SEGFAULT if -code in (11, 7) else base.RUN_RUNTIME_ERROR
            result.stderr = (result.stderr + "\n" + explain_signal(-code)).strip()
        elif code & 0xFFFFFFFF in _WINDOWS_SEGV:
            result.signal = 11
            result.outcome = base.RUN_SEGFAULT
            result.stderr = (result.stderr + "\n" + explain_signal(11)).strip()
        elif code & 0xFFFFFFFF in _WINDOWS_FPE:
            result.signal = 8
            result.outcome = base.RUN_RUNTIME_ERROR
            result.stderr = (result.stderr + "\n" + explain_signal(8)).strip()
        elif code != 0:
            result.exit_code = code
            result.outcome = base.RUN_RUNTIME_ERROR
        else:
            result.exit_code = 0
        return result

    def kill(self) -> None:
        self._handle.kill()

    def close(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)


class DevUnsafeSandbox:
    def __init__(self, config: WorkerConfig) -> None:
        compiler = detect_compiler(config.dev_compiler)
        if compiler is None:
            raise RuntimeError(
                "No C compiler found for the development runner. Install gcc or clang, run "
                "`pip install ziglang`, or set SECUREC_DEV_COMPILER."
            )
        self._compiler = compiler
        self.info = base.SandboxInfo(
            name="dev-unsafe",
            isolation="NONE: development runner, programs run as the current user",
            enforces={"network": False, "filesystem": False, "memory": False, "cpu_time": False,
                      "wall_time": True, "processes": False, "output": True},
        )
        log.warning(
            "USING THE DEVELOPMENT RUNNER: student programs run WITHOUT ISOLATION as the current user. "
            "Compiler: %s", " ".join(compiler),
        )

    def open(self, slot: int) -> DevUnsafeBox:
        return DevUnsafeBox(self._compiler)
