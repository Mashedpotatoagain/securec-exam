"""Sandbox interface shared by every isolation back end."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# Outcome names match the backend's CompileOutcome and RunOutcome enums.
COMPILE_SUCCESS = "SUCCESS"
COMPILE_WARNINGS = "SUCCESS_WITH_WARNINGS"
COMPILE_ERROR = "ERROR"
COMPILE_TIMEOUT = "TIMEOUT"
COMPILE_UNAVAILABLE = "UNAVAILABLE"

RUN_SUCCESS = "SUCCESS"
RUN_RUNTIME_ERROR = "RUNTIME_ERROR"
RUN_SEGFAULT = "SEGMENTATION_FAULT"
RUN_TLE = "TIME_LIMIT_EXCEEDED"
RUN_MLE = "MEMORY_LIMIT_EXCEEDED"
RUN_OLE = "OUTPUT_LIMIT_EXCEEDED"
RUN_UNAVAILABLE = "SERVICE_UNAVAILABLE"
RUN_CANCELLED = "CANCELLED"

DEFAULT_LIMITS: dict[str, int] = {
    "compile_timeout_ms": 10_000,
    "compile_memory_kb": 512 * 1024,
    "cpu_time_ms": 2_000,
    "wall_time_ms": 5_000,
    "memory_kb": 128 * 1024,
    "max_source_bytes": 100 * 1024,
    "max_stdin_bytes": 64 * 1024,
    "max_output_bytes": 64 * 1024,
    "max_processes": 16,
    "max_file_kb": 4 * 1024,
}

# The worker enforces its own ceilings regardless of what a job asks for.
CEILINGS: dict[str, int] = {
    "compile_timeout_ms": 30_000,
    "compile_memory_kb": 1024 * 1024,
    "cpu_time_ms": 10_000,
    "wall_time_ms": 20_000,
    "memory_kb": 512 * 1024,
    "max_source_bytes": 256 * 1024,
    "max_stdin_bytes": 256 * 1024,
    "max_output_bytes": 256 * 1024,
    "max_processes": 64,
    "max_file_kb": 16 * 1024,
}


def normalise_limits(requested: dict | None, overrides: dict | None = None) -> dict[str, int]:
    limits = dict(DEFAULT_LIMITS)
    for source in (requested, overrides):
        for key, value in (source or {}).items():
            if key in DEFAULT_LIMITS and isinstance(value, int) and not isinstance(value, bool) and value > 0:
                limits[key] = min(value, CEILINGS[key])
    return limits


@dataclass
class CompileResult:
    outcome: str
    diagnostics: str = ""
    warning_count: int = 0

    @property
    def ok(self) -> bool:
        return self.outcome in (COMPILE_SUCCESS, COMPILE_WARNINGS)

    def as_dict(self) -> dict:
        return {"outcome": self.outcome, "diagnostics": self.diagnostics, "warning_count": self.warning_count}


@dataclass
class RunResult:
    outcome: str
    exit_code: int | None = None
    signal: int | None = None
    stdout: str = ""
    stderr: str = ""
    cpu_time_ms: int | None = None
    wall_time_ms: int | None = None
    memory_kb: int | None = None
    output_truncated: bool = False

    def as_dict(self, run_id: str) -> dict:
        return {
            "run_id": run_id,
            "outcome": self.outcome,
            "exit_code": self.exit_code,
            "signal": self.signal,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "cpu_time_ms": self.cpu_time_ms,
            "wall_time_ms": self.wall_time_ms,
            "memory_kb": self.memory_kb,
            "output_truncated": self.output_truncated,
        }


@dataclass
class SandboxInfo:
    name: str
    isolation: str  # human-readable summary of what is enforced
    enforces: dict[str, bool] = field(default_factory=dict)


class Box(Protocol):
    """One job's private workspace. Created empty, destroyed after the job."""

    def compile(self, source: str, standard: str, limits: dict[str, int]) -> CompileResult: ...

    def run(self, stdin: str, limits: dict[str, int]) -> RunResult: ...

    def kill(self) -> None:
        """Stop whatever is running in the box. Safe to call from another thread."""
        ...

    def close(self) -> None:
        """Destroy the workspace and everything in it."""
        ...


class Sandbox(Protocol):
    info: SandboxInfo

    def open(self, slot: int) -> Box: ...


def read_capped(path: str, limit: int) -> tuple[str, bool]:
    """Read at most ``limit`` bytes of a file as text. Returns ``(text, truncated)``."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return "", False
    truncated = len(data) > limit
    return data[:limit].decode("utf-8", errors="replace"), truncated
