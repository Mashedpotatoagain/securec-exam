"""The fixed compile command and diagnostics handling.

Students supply source text and nothing else. The standard comes from the
examination's configuration and is checked against an allow-list here as well,
so no value from a job can become a compiler option.
"""

from __future__ import annotations

import re

ALLOWED_STANDARDS = ("c99", "c11", "c17")
SOURCE_NAME = "main.c"
BINARY_NAME = "main"
MAX_DIAGNOSTIC_BYTES = 64 * 1024

# Flags are fixed. -lm is linked so that <math.h> works as students expect.
_FLAGS = ("-Wall", "-Wextra", "-O0", "-fdiagnostics-color=never", "-fmax-errors=25")

# A warning about the student's source carries a file and line. Driver notes
# such as "cc1: warning: ..." are not counted against the program.
_WARNING = re.compile(r"(?m)^[^\s:][^\n:]*:\d+(?::\d+)?:\s*warning:")
_ERROR = re.compile(r"(?m)^[^\n]*:\s*(?:fatal )?error:")


class InvalidStandard(ValueError):
    pass


def compile_arguments(standard: str) -> list[str]:
    """Arguments after the compiler executable. Never includes job-supplied text."""
    if standard not in ALLOWED_STANDARDS:
        raise InvalidStandard(f"unsupported C standard: {standard!r}")
    return [f"-std={standard}", *_FLAGS, "-o", BINARY_NAME, SOURCE_NAME, "-lm"]


def count_warnings(diagnostics: str) -> int:
    return len(_WARNING.findall(diagnostics))


def has_errors(diagnostics: str) -> bool:
    return bool(_ERROR.search(diagnostics))


def clean_diagnostics(text: str, hidden_paths: tuple[str, ...] = ()) -> str:
    """Trim compiler output and remove host paths from it."""
    for path in hidden_paths:
        if path:
            text = text.replace(path.rstrip("/\\") + "/", "").replace(path.rstrip("/\\") + "\\", "").replace(path, "")
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) > MAX_DIAGNOSTIC_BYTES:
        text = encoded[:MAX_DIAGNOSTIC_BYTES].decode("utf-8", errors="ignore") + "\n[diagnostics truncated]\n"
    return text


def explain_signal(signal_number: int) -> str:
    """A short explanation of a fatal signal, for novice programmers."""
    return {
        4: "Illegal instruction.",
        6: "The program aborted (for example a failed assertion or heap corruption).",
        7: "Bus error: invalid memory access.",
        8: "Arithmetic error: most often an integer division by zero.",
        11: "Segmentation fault: the program accessed memory it does not own "
            "(check array indices, pointers and scanf arguments).",
    }.get(signal_number, f"The program was terminated by signal {signal_number}.")
