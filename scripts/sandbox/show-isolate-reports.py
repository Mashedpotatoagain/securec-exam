"""Show what isolate really reports on this host, and how the worker judges it.

    /opt/securec-worker/venv/bin/python scripts/sandbox/show-isolate-reports.py

For each of a set of synthetic programs (tests/host_programs.py) this runs the
compiler and the program through the worker's real runner and prints, for every
step, isolate's metadata file as it was written, the exit status of isolate as
the worker saw it, and the outcome the runner gave. Nothing is asserted: it is
for reading. Use it when a test of the host suite fails on a new host, kernel
or isolate, to see what changed, before changing any test or any code.

The metadata samples in tests/test_isolate_unit.py ("reports recorded from a
real run") were taken from this script's output on the validation host.

It uses boxes 880 to 883 and must run as the worker's ordinary user. Every
program it runs is confined to the sandbox, the hostile ones included.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

WORKER = Path(__file__).resolve().parents[2] / "services" / "execution-worker"
sys.path[:0] = [str(WORKER), str(WORKER / "tests")]

import host_programs as programs  # noqa: E402

from worker.config import WorkerConfig  # noqa: E402
from worker.sandbox import base, create_sandbox  # noqa: E402
from worker.sandbox import isolate as isolate_module  # noqa: E402

if not sys.platform.startswith("linux") or os.geteuid() == 0:
    sys.exit("show-isolate-reports: run this on the Linux worker host as the worker's ordinary user, not as root")

config = WorkerConfig(
    env="test", sandbox="isolate", first_box_id=880, concurrency=4,
    isolate_path=os.environ.get("SECUREC_ISOLATE_PATH", "/usr/local/bin/isolate"),
    gcc_path=os.environ.get("SECUREC_GCC_PATH", "/usr/bin/gcc"),
)
sandbox = create_sandbox(config)
sandbox.recover()

_execute = isolate_module.IsolateBox._execute


def _show_report(self, command, *args, **kwargs):
    meta, captured = _execute(self, command, *args, **kwargs)
    print(f"   isolate report [{Path(command[0]).name}] exit status {captured.returncode}, output cap hit: {captured.output_truncated}, "
          f"worker's own time-out: {captured.timed_out}")
    print(f"      {json.dumps(meta, sort_keys=True)}")
    return meta, captured


isolate_module.IsolateBox._execute = _show_report


def show(title: str, source: str, inputs: tuple[str, ...] = ("",), **limits: int) -> None:
    print(f"\n===== {title}")
    chosen = base.normalise_limits(limits)
    box = sandbox.open(0)
    try:
        started = time.monotonic()
        compiled = box.compile(source, "c17", chosen)
        print(f"   COMPILE {compiled.outcome}, {compiled.warning_count} warnings, {len(compiled.diagnostics)} bytes of diagnostics, "
              f"{time.monotonic() - started:.2f} s: {compiled.diagnostics[:200]!r}")
        if not compiled.ok:
            return
        for text in inputs:
            run = box.run(text, chosen)
            print(f"   RUN {run.outcome}: exit {run.exit_code}, signal {run.signal}, cpu {run.cpu_time_ms} ms, wall {run.wall_time_ms} ms, "
                  f"memory {run.memory_kb} KB, {len(run.stdout)} bytes of output: {run.stdout[:300]!r}")
    finally:
        box.close()


student = programs.STUDENT_PROGRAMS[4]
show("a student program (linked list)", student.source, (student.stdin,))
show("who am I, where am I, what may I do", programs.IDENTITY)
show("exit status 3", "int main(void){return 3;}\n")
show("null pointer", "int main(void){volatile int *p=0;*p=1;return 0;}\n")
show("busy loop, CPU limit 1 s", programs.SPIN, cpu_time_ms=1000, wall_time_ms=8000)
show("sleep, wall-clock limit 1.5 s", programs.SLEEPER, cpu_time_ms=1000, wall_time_ms=1500)
show("memory hog under 64 MB, then a well-behaved run in the same box", programs.MEMORY_HOG, ("hog\n", "ok\n"),
     memory_kb=65536, cpu_time_ms=5000, wall_time_ms=12000)
show("four children of 40 MB under 64 MB", programs.MEMORY_TREE, memory_kb=65536, max_processes=8, wall_time_ms=12000)
show("endless output to stdout, to stderr, then a quiet run in the same box", programs.OUTPUT_FLOOD, ("out\n", "err\n", "quiet\n"),
     max_output_bytes=16384, cpu_time_ms=3000, wall_time_ms=8000)
show("one file past a 1 MB file-size limit (signal ignored, then not)", programs.ONE_BIG_FILE, ("ignore\n", "default\n"), max_file_kb=1024)
show("many files under a 64 MB memory limit", programs.FILL_THE_DISK, memory_kb=65536, max_file_kb=4096, cpu_time_ms=10000, wall_time_ms=20000)
show("fork bomb held to 8 processes, three runs in one box", programs.FORK_BOMB, ("", "", ""), max_processes=8, cpu_time_ms=3000, wall_time_ms=10000)
show("a source that includes /etc/passwd", programs.include_host_file("/etc/passwd"))
show("a source that asks the assembler for /etc/passwd", programs.embed_host_file("/etc/passwd"))
show("compile bomb under 256 MB", programs.COMPILE_BOMB, compile_timeout_ms=10000, compile_memory_kb=262144)
show("a large source given 0.3 s to compile", programs.many_warnings(3200), compile_timeout_ms=300)
show("a source with thousands of warnings", programs.many_warnings(1600))

# What a program can learn about the host although it cannot reach it. isolate gives a box its own process,
# mount, IPC and network namespaces; the host's name, kernel and hardware figures are not hidden.
HOST_FACTS = r"""
#define _GNU_SOURCE
#include <dirent.h>
#include <stdio.h>
#include <string.h>
#include <sys/utsname.h>
#include <unistd.h>

static int entries(const char *path) {
    DIR *d = opendir(path);
    if (!d) return -1;
    int n = 0;
    struct dirent *e;
    while ((e = readdir(d))) if (strcmp(e->d_name, ".") && strcmp(e->d_name, "..")) n++;
    closedir(d);
    return n;
}

int main(void) {
    struct utsname u;
    char name[128] = "?", line[256];
    gethostname(name, sizeof name - 1);
    uname(&u);
    printf("hostname=%s\nkernel=%s\nprocessors=%ld\n", name, u.release, sysconf(_SC_NPROCESSORS_ONLN));
    FILE *f = fopen("/proc/meminfo", "r");
    if (f) { if (fgets(line, sizeof line, f)) printf("meminfo=%s", line); fclose(f); }
    printf("entries: /dev=%d /dev/pts=%d /dev/mqueue=%d /dev/shm=%d /tmp=%d /proc/sys=%d\n",
           entries("/dev"), entries("/dev/pts"), entries("/dev/mqueue"), entries("/dev/shm"), entries("/tmp"), entries("/proc/sys"));
    return 0;
}
"""
show("what a program can learn about the host", HOST_FACTS)

print("\n===== endless output with isolate KILLED OUTRIGHT, as the worker did before 2026-11-26")
print("   (the worker now asks isolate to stop; this shows what the old way left behind)")
chosen = base.normalise_limits({"max_output_bytes": 16384, "cpu_time_ms": 3000, "wall_time_ms": 8000})
box = sandbox.open(2)
try:
    box.compile(programs.OUTPUT_FLOOD, "c17", chosen)
    box._handle = isolate_module.Handle(graceful=False)
    run = box.run("out\n", chosen)
    print(f"   RUN {run.outcome} (with an empty report the worker used to say SERVICE_UNAVAILABLE here)")
    time.sleep(0.3)
    box._handle = isolate_module.Handle(graceful=True)
    run = box.run("quiet\n", chosen)
    print(f"   the next run in the same box: {run.outcome} {run.stdout!r}")
finally:
    box.close()

print("\n===== a sleeping program, cancelled after one second")
chosen = base.normalise_limits({"wall_time_ms": 10000})
box = sandbox.open(1)
try:
    box.compile(programs.SLEEPER, "c17", chosen)
    result: dict = {}
    runner = threading.Thread(target=lambda: result.update(run=box.run("", chosen)))
    runner.start()
    time.sleep(1.0)
    asked = time.monotonic()
    box.kill()
    runner.join()
    print(f"   RUN {result['run'].outcome}; isolate had stopped {time.monotonic() - asked:.2f} s after it was asked to")
finally:
    box.close()
print("\ndone")
