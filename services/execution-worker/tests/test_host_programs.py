"""Checks on the host suite's C programs that can be made without a Linux host.

Two things are checked here, and neither is the sandbox:

1. The programs of the kind students write produce exactly their expected
   output with the development runner. On the worker host the same programs run
   inside isolate (``test_isolate_host.py``); a difference there is then the
   sandbox's doing, not a mistake in the program or in its expected output.
2. Every Linux-only source (the self-test probes and the host suite's hostile
   programs) compiles for Linux under the worker's exact flags. This uses
   ``zig cc``, which is clang with the glibc headers bundled, cross-compiling
   from whatever machine this is. It caught a self-test probe that used
   ``struct timeval`` without its header and so would not have compiled on the
   host. On its own it does not show that GCC accepts the sources or what any
   program does when it runs; the first run on a real host (GCC 13.3, see
   ``docs/SANDBOX_VALIDATION.md``) showed both for that one compiler.
"""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import host_programs
import pytest

from worker import selftest
from worker.compiler import compile_arguments
from worker.sandbox import base

pytestmark = pytest.mark.compiler

# The C libraries of the two places the worker is meant to run: Debian 12 (the
# worker image) and Ubuntu 24.04 (the worker host set up by scripts/sandbox).
GLIBC_VERSIONS = ("2.36", "2.39")
# Probes that are meant not to compile.
NOT_MEANT_TO_COMPILE = {"compile_error", "compile_time_host_include", "compile_bomb"}


@pytest.mark.parametrize("program", host_programs.STUDENT_PROGRAMS, ids=lambda program: program.name)
def test_student_program_gives_its_expected_output_with_the_development_runner(dev_sandbox, limits, program) -> None:
    box = dev_sandbox.open(0)
    try:
        compiled = box.compile(program.source, "c17", limits)
        # "ok" and not "no warnings": the programs are warning-free with clang, which is the compiler
        # on the development machine. Whether GCC agrees has not been seen, and is not the point here.
        assert compiled.ok, compiled.diagnostics
        run = box.run(program.stdin, limits)
    finally:
        box.close()
    assert (run.outcome, run.stdout, run.stderr) == (base.RUN_SUCCESS, program.stdout, "")


def test_student_programs_cover_what_undergraduates_write() -> None:
    names = {program.name for program in host_programs.STUDENT_PROGRAMS}
    assert {"loops_and_arrays", "strings", "structs", "pointers", "linked_list", "malloc_matrix"} <= names
    assert len(names) == len(host_programs.STUDENT_PROGRAMS)  # no name used twice


def _linux_sources(directory: str) -> dict[str, str]:
    sources = {f"probe_{probe.name}": probe.source for probe in selftest.PROBES if probe.name not in NOT_MEANT_TO_COMPILE}
    sources.update(host_programs.LINUX_PROGRAMS)
    sources.update({f"student_{program.name}": program.source for program in host_programs.STUDENT_PROGRAMS})
    # The source that embeds a host file compiles only if that file can be read. Here it can:
    # this checks the C and the assembler directive, not the sandbox.
    readable = os.path.join(directory, "readable.txt").replace("\\", "/")
    with open(readable, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("nothing secret\n")
    sources["embed_host_file"] = host_programs.embed_host_file(readable)
    return sources


@pytest.mark.parametrize("glibc", GLIBC_VERSIONS)
def test_every_linux_only_source_compiles_for_linux(glibc: str, tmp_path) -> None:
    try:
        import ziglang  # noqa: F401
    except ImportError:
        pytest.skip("the ziglang package is not installed; it is the compiler here that carries the Linux headers")
    flags = [a.replace("-fmax-errors=", "-ferror-limit=") for a in compile_arguments("c17") if a not in ("-o", "main", "main.c", "-lm")]
    target = f"x86_64-linux-gnu.{glibc}"
    sources = _linux_sources(str(tmp_path))
    assert len(sources) >= 45

    def build(item: tuple[str, str]) -> str | None:
        name, source = item
        path = os.path.join(str(tmp_path), f"{name}.c")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(source)
        # An object file is asked for: `zig cc -fsyntax-only` reports a missing object file as an error.
        done = subprocess.run(
            [sys.executable, "-m", "ziglang", "cc", "-target", target, *flags, "-c", "-o", path[:-2] + ".o", path],
            capture_output=True, text=True, timeout=600, check=False,
        )
        return None if done.returncode == 0 else f"{name}: {(done.stderr + done.stdout).strip()[-1200:]}"

    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        failures = [failure for failure in pool.map(build, sources.items()) if failure]
    assert failures == [], "\n\n".join(failures)
