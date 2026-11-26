"""Run a child process with bounded output, bounded time and a kill switch.

Output is read through pipes with a hard cap, so nothing a sandboxed program
writes is ever read back from a file it could have replaced with a link.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass


@dataclass
class Captured:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    output_truncated: bool
    timed_out: bool
    wall_ms: int
    killed: bool


class Handle:
    """Lets another thread stop the running process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self.kill_requested = False

    def attach(self, process: subprocess.Popen[bytes]) -> None:
        with self._lock:
            self._process = process
            if self.kill_requested:
                _terminate(process)

    def detach(self) -> None:
        with self._lock:
            self._process = None

    def kill(self) -> None:
        with self._lock:
            self.kill_requested = True
            if self._process is not None:
                _terminate(self._process)


def _terminate(process: subprocess.Popen[bytes]) -> None:
    """Kill the process and, where the platform allows, its whole group."""
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        else:
            subprocess.run(  # noqa: S603 - fixed arguments, no shell
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],  # noqa: S607
                capture_output=True, timeout=10, check=False,
            )
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
    except OSError:
        pass


def _pump(stream, cap: int, sink: list[bytes], overflow: threading.Event) -> None:  # type: ignore[no-untyped-def]
    total = 0
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                return
            if total < cap:
                sink.append(chunk[: cap - total])
            total += len(chunk)
            if total > cap:
                overflow.set()  # keep draining so the child cannot block on a full pipe
    except (OSError, ValueError):
        return


def _feed(stream, data: bytes) -> None:  # type: ignore[no-untyped-def]
    try:
        if data:
            stream.write(data)
        stream.close()
    except (OSError, ValueError):
        pass


def run_capped(
    args: list[str],
    stdin_data: bytes,
    wall_timeout: float,
    stdout_cap: int,
    stderr_cap: int,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    handle: Handle | None = None,
    kill_on_overflow: bool = True,
) -> Captured:
    """Run ``args`` (never through a shell) and capture bounded output."""
    started = time.monotonic()
    creation: dict = {}
    if os.name == "posix":
        creation["start_new_session"] = True
    else:
        creation["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
    process = subprocess.Popen(  # noqa: S603 - arguments are built by the worker, never by a job
        args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=cwd, env=env, shell=False, **creation,
    )
    if handle is not None:
        handle.attach(process)
    out: list[bytes] = []
    err: list[bytes] = []
    overflow = threading.Event()
    threads = [
        threading.Thread(target=_pump, args=(process.stdout, stdout_cap, out, overflow), daemon=True),
        threading.Thread(target=_pump, args=(process.stderr, stderr_cap, err, overflow), daemon=True),
        threading.Thread(target=_feed, args=(process.stdin, stdin_data), daemon=True),
    ]
    for thread in threads:
        thread.start()

    timed_out = False
    deadline = started + wall_timeout
    while process.poll() is None:
        if time.monotonic() >= deadline:
            timed_out = True
            _terminate(process)
            break
        if kill_on_overflow and overflow.is_set():
            _terminate(process)
            break
        time.sleep(0.01)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        _terminate(process)
    for thread in threads:
        thread.join(timeout=5)
    for stream in (process.stdout, process.stderr):
        try:
            if stream is not None:
                stream.close()
        except OSError:
            pass
    if handle is not None:
        handle.detach()
    return Captured(
        returncode=process.returncode,
        stdout=b"".join(out),
        stderr=b"".join(err),
        output_truncated=overflow.is_set(),
        timed_out=timed_out,
        wall_ms=int((time.monotonic() - started) * 1000),
        killed=bool(handle and handle.kill_requested),
    )
