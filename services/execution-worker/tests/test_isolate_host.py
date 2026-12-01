"""Validation of the isolate sandbox on a real Linux worker host.

STATUS: first run on 2026-11-26 on one host: a KVM guest with Ubuntu 24.04.5,
kernel 6.8, GCC 13.3 and isolate 2.7, set up by scripts/sandbox/setup-worker-host.sh.
The results, the evidence and what they do and do not show are in
``docs/SANDBOX_VALIDATION.md``. It has run on no other host, and never inside
the worker container. On the Windows development machine every test below is
skipped with the reason printed.

This suite was written before isolate had ever run, from isolate's source. The
first real runs corrected it in five places, each marked where it stands: a
fork bomb may also end at its memory limit; the "compile bomb" is over in a
fraction of a second, so tests that need a busy compiler use a large ordinary
source; the bound on a run's memory figure was too loose to mean anything;
several tests gained a control that shows their check can fail; and the test of
a killed worker now also looks for the metadata directory that worker leaves.

Run it on the worker host, as the unprivileged user that will run the worker,
with ``scripts/sandbox/run-sandbox-validation.sh`` (see
``docs/SANDBOX_VALIDATION.md``). That script sets
``SECUREC_REQUIRE_ISOLATE_HOST=1``, which turns "skipped" into an error: on the
host a skipped suite must never look like a passed one.

The tests drive the worker's real runner (``create_sandbox``, ``open``,
``compile``, ``run``, ``kill``, ``close``, ``recover``, ``process_job``). They
call isolate directly only to ask where its control groups live. Only synthetic
C programs are used (``host_programs.py``).

The numbers in the test names are the validation items of
``docs/SANDBOX_VALIDATION.md`` (items 1 to 4 are the environment and the
self-test, which the script runs). The self-test already checks, from inside a
single box, the plain cases of several limits; the tests here add what it
cannot see: the view from the host, more than one process, more than one run,
more than one job, cancellation, a killed worker and cleanup.

Boxes 900 to 905 are used by default, so a worker running on the same host
(boxes from 0) is not disturbed. Change with SECUREC_HOST_TEST_FIRST_BOX_ID.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import host_programs as programs
import pytest

from worker.config import WorkerConfig
from worker.sandbox import base
from worker.scheduler.runner import process_job

ISOLATE_PATH = os.environ.get("SECUREC_ISOLATE_PATH", "/usr/local/bin/isolate")
GCC_PATH = os.environ.get("SECUREC_GCC_PATH", "/usr/bin/gcc")
FIRST_BOX_ID = int(os.environ.get("SECUREC_HOST_TEST_FIRST_BOX_ID", "900"))
SLOTS = 6
REQUIRED = os.environ.get("SECUREC_REQUIRE_ISOLATE_HOST") == "1"
WORKER_DIR = Path(__file__).resolve().parents[1]
REPOSITORY = WORKER_DIR.parents[1]
MB = 1024  # kilobytes


def _why_this_cannot_run_here() -> str | None:
    if not sys.platform.startswith("linux"):
        return (
            f"needs a Linux kernel: the isolate sandbox cannot run on {sys.platform}. Nothing about the sandbox is "
            "tested by this run. On the worker host use scripts/sandbox/run-sandbox-validation.sh (docs/SANDBOX_VALIDATION.md)"
        )
    if not os.access(ISOLATE_PATH, os.X_OK):
        return f"isolate is not installed at {ISOLATE_PATH} (SECUREC_ISOLATE_PATH); install it with scripts/sandbox/setup-worker-host.sh"
    if not os.access(GCC_PATH, os.X_OK):
        return f"gcc is not installed at {GCC_PATH} (SECUREC_GCC_PATH); install it with scripts/sandbox/setup-worker-host.sh"
    if os.geteuid() == 0:
        return (
            "must run as the unprivileged user that will run the worker, not as root: "
            "for root, file permissions prove nothing and isolate may act on any user's boxes"
        )
    return None


SKIP_REASON = _why_this_cannot_run_here()
if SKIP_REASON and REQUIRED:
    raise RuntimeError(f"SECUREC_REQUIRE_ISOLATE_HOST=1, but the sandbox host suite cannot run: {SKIP_REASON}")

pytestmark = [pytest.mark.isolate_host, pytest.mark.skipif(SKIP_REASON is not None, reason=SKIP_REASON or "")]


# ----- fixtures and helpers ---------------------------------------------------------


@pytest.fixture(scope="module")
def config() -> WorkerConfig:
    return WorkerConfig(
        env="test", sandbox="isolate", isolate_path=ISOLATE_PATH, gcc_path=GCC_PATH,
        first_box_id=FIRST_BOX_ID, concurrency=SLOTS,
    )


@pytest.fixture(scope="module")
def sandbox(config: WorkerConfig):
    from worker.sandbox import create_sandbox

    made = create_sandbox(config)
    made.recover()  # start from clean boxes, as the worker does when it starts
    yield made
    made.recover()


@pytest.fixture(scope="module")
def box_root(sandbox) -> Path:
    """The directory under which isolate keeps its boxes, learnt from a real box."""
    box = sandbox.open(0)
    try:
        return box._box_dir.parent.parent
    finally:
        box.close()


@dataclass
class Secrets:
    marker: str
    var_tmp_file: str
    tmp_file: str


@pytest.fixture(scope="module")
def secrets():
    """Files any user of the host may read, holding a made-up worker token.

    Ordinary permissions do not protect them, so only the sandbox's own view of
    the file system can keep a program away from them.
    """
    marker = "SECUREC_HOST_TEST_" + uuid.uuid4().hex
    directories: list[str] = []
    files: list[str] = []
    for parent in ("/var/tmp", "/tmp"):
        directory = tempfile.mkdtemp(prefix="securec-host-test-", dir=parent)
        os.chmod(directory, 0o755)
        path = os.path.join(directory, "worker.env")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"SECUREC_WORKER_TOKEN={marker}\n")
        os.chmod(path, 0o644)
        directories.append(directory)
        files.append(path)
    yield Secrets(marker, files[0], files[1])
    for directory in directories:
        shutil.rmtree(directory, ignore_errors=True)


def box_id(slot: int) -> int:
    return FIRST_BOX_ID + slot


_cgroup_root: list[str] = []


def cgroup_root() -> str:
    """Where isolate keeps its control groups, asked of isolate itself."""
    if not _cgroup_root:
        done = subprocess.run([ISOLATE_PATH, "--print-cg-root"], capture_output=True, text=True, timeout=30, check=False)
        assert done.returncode == 0 and done.stdout.strip(), f"isolate --print-cg-root failed: {done.stderr.strip()}"
        _cgroup_root.append(done.stdout.strip())
    return _cgroup_root[0]


def box_cgroup(slot: int) -> Path:
    return Path(cgroup_root()) / f"box-{box_id(slot)}"


def processes_in_box(slot: int) -> list[dict]:
    """Processes whose control group is this box's, as the host sees them."""
    suffix = f"/box-{box_id(slot)}"
    found: list[dict] = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/cgroup", encoding="utf-8") as handle:
                if not any(line.strip().endswith(suffix) for line in handle):
                    continue
            uid = -1
            with open(f"/proc/{entry}/status", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("Uid:"):
                        uid = int(line.split()[1])
            with open(f"/proc/{entry}/comm", encoding="utf-8") as handle:
                name = handle.read().strip()
        except OSError:
            continue  # the process ended while it was being read
        found.append({"pid": int(entry), "uid": uid, "comm": name})
    return found


def isolate_processes(slot: int) -> list[int]:
    """isolate processes that are running something in this box, found by command line."""
    wanted = f"--box-id={box_id(slot)}"
    found: list[int] = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as handle:
                arguments = handle.read().decode("utf-8", errors="replace").split("\0")
        except OSError:
            continue
        if wanted in arguments and "--run" in arguments:
            found.append(int(entry))
    return found


def wait_for(probe, timeout: float, interval: float = 0.03):
    """Call ``probe`` until it returns something true or the time is up. Returns its last answer."""
    deadline = time.monotonic() + timeout
    while True:
        answer = probe()
        if answer or time.monotonic() >= deadline:
            return answer
        time.sleep(interval)


def nothing_left(slot: int, root: Path) -> list[str]:
    """What still exists of a box after its job. An empty list is the only good answer."""
    left: list[str] = []
    if (root / str(box_id(slot))).exists():
        left.append(f"box directory {root / str(box_id(slot))}")
    if box_cgroup(slot).exists():
        left.append(f"control group {box_cgroup(slot)}")
    left += [f"process {p['pid']} ({p['comm']}, uid {p['uid']})" for p in processes_in_box(slot)]
    left += [f"isolate process {pid}" for pid in isolate_processes(slot)]
    return left


def run_once(sandbox, source: str, stdin: str = "", slot: int = 0, **limit_overrides: int):
    """Compile and run one program in a fresh box through the runner's own interface."""
    limits = base.normalise_limits(limit_overrides)
    box = sandbox.open(slot)
    try:
        compiled = box.compile(source, "c17", limits)
        run = box.run(stdin, limits) if compiled.ok else None
    finally:
        box.close()
    return compiled, run


def job(source: str, inputs: list[str], kind: str = "EVALUATE", **limits: int) -> dict:
    return {
        "job_id": "host-test-" + uuid.uuid4().hex[:8], "kind": kind, "standard": "c17", "source": source,
        "limits": limits, "runs": [{"run_id": f"run-{index}", "stdin": text} for index, text in enumerate(inputs)],
    }


def fields(text: str) -> dict[str, str]:
    """``key=value`` lines of a program's output."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            found[key.strip()] = value.strip()
    return found


def last_megabytes(text: str, word: str) -> int:
    """The last "<word> N MB" a program printed, or -1."""
    value = -1
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == word and parts[2] == "MB" and parts[1].isdigit():
            value = int(parts[1])
    return value


def fresh_box_lines() -> set[str]:
    """What LIST_BOX prints in a box that holds nothing but the program itself."""
    return {"/box/main", "/box/main.c", "listed"}


# ----- 5: the compile stage is inside the boundary ----------------------------------------


# A legitimate source that keeps the compiler busy for a couple of seconds (1600 functions took 1.1 s on the
# first real run). The compile bomb is no use for this: it runs out of memory within a fraction of a second.
SLOW_TO_COMPILE = programs.many_warnings(3200)


def test_05_compiler_is_seen_from_the_host_as_the_box_user_in_the_box_group(sandbox, box_root) -> None:
    slot = 0
    limits = base.normalise_limits(None)
    box = sandbox.open(slot)
    outcome: dict = {}
    worker_thread = threading.Thread(target=lambda: outcome.update(compiled=box.compile(SLOW_TO_COMPILE, "c17", limits)))
    worker_thread.start()
    try:
        seen = wait_for(lambda: [p for p in processes_in_box(slot) if p["comm"].startswith("cc1")], timeout=8)
    finally:
        worker_thread.join(timeout=30)
        box.close()

    assert seen, "no compiler process was seen in the box's control group while a slow compile was in progress"
    assert all(p["uid"] not in (0, os.getuid()) for p in seen), f"the compiler ran as root or as the worker's user: {seen}"
    assert outcome["compiled"].outcome == base.COMPILE_WARNINGS, outcome["compiled"].outcome  # the compile itself was an ordinary one
    assert nothing_left(slot, box_root) == []


def test_05_compile_limits_stop_the_compiler(sandbox, box_root) -> None:
    # Memory: a source whose preprocessing needs gigabytes. It must be the limit that stops the compiler.
    started = time.monotonic()
    compiled, run = run_once(sandbox, programs.COMPILE_BOMB, compile_timeout_ms=10000, compile_memory_kb=256 * MB)
    assert compiled.outcome == base.COMPILE_ERROR and "memory limit" in compiled.diagnostics, (compiled.outcome, compiled.diagnostics[:200])
    assert run is None and time.monotonic() - started < 10
    # Time: a source that needs seconds, given a fraction of one.
    compiled, run = run_once(sandbox, SLOW_TO_COMPILE, compile_timeout_ms=300)
    assert compiled.outcome == base.COMPILE_TIMEOUT, (compiled.outcome, compiled.diagnostics[:200])
    assert run is None
    assert nothing_left(0, box_root) == []


def test_05_compiler_cannot_read_files_of_the_host(sandbox, secrets) -> None:
    candidates = ["/etc/passwd", "/etc/hostname", "/etc/os-release", secrets.var_tmp_file, secrets.tmp_file,
                  str(WORKER_DIR / "worker" / "config.py")]
    checked = 0
    for path in candidates:
        if not os.path.isfile(path) or not os.stat(path).st_mode & stat.S_IROTH:
            continue  # only files that ordinary permissions would let any user read say something here
        compiled, _run = run_once(sandbox, programs.include_host_file(path))
        assert not compiled.ok, f"a source that includes {path} compiled: the compiler can read that file"
        assert "No such file" in compiled.diagnostics, f"{path}: refused for another reason: {compiled.diagnostics[:200]!r}"
        assert secrets.marker not in compiled.diagnostics and "root:" not in compiled.diagnostics
        checked += 1
    assert checked >= 3, "too few readable host files were available for this test to mean anything"


def test_05_compiler_cannot_copy_a_host_file_into_the_program(sandbox, secrets) -> None:
    # Control: the same source, naming a file that IS in the box, builds a program that prints that file.
    # So when the host file below is refused, it is because it is not there, not because the trick is broken.
    compiled, run = run_once(sandbox, programs.embed_host_file("main.c"))
    assert compiled.ok and run.outcome == base.RUN_SUCCESS and ".incbin" in run.stdout, (compiled.diagnostics, run and run.stdout)

    compiled, run = run_once(sandbox, programs.embed_host_file(secrets.var_tmp_file))
    assert not compiled.ok, "the assembler read a host file into the program"
    assert "file not found" in compiled.diagnostics, compiled.diagnostics[:200]
    assert secrets.marker not in compiled.diagnostics
    assert run is None


def test_05_a_program_with_very_many_warnings_still_builds(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.many_warnings(1600))
    assert compiled.outcome == base.COMPILE_WARNINGS, f"{compiled.outcome}: {compiled.diagnostics[:300]!r}"
    assert compiled.warning_count >= 100
    assert len(compiled.diagnostics.encode("utf-8")) <= 64 * 1024 + 64  # cut to size, not passed on whole
    assert run is not None and (run.outcome, run.stdout) == (base.RUN_SUCCESS, "built\n")


# ----- 6: the run stage is inside the boundary ------------------------------------------------


def test_06_program_is_unprivileged_and_in_its_own_namespaces(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.IDENTITY)
    assert compiled.ok, compiled.diagnostics
    assert run.outcome == base.RUN_SUCCESS, (run.outcome, run.stderr)
    seen = fields(run.stdout)
    assert seen["uid"] == seen["euid"] and int(seen["uid"]) not in (0, os.getuid())
    assert seen["gid"] == seen["egid"] and int(seen["gid"]) not in (0, os.getgid())
    assert int(seen["pid"]) <= 5 and seen["ppid"] == "1", "the program is not in a process namespace of its own"
    assert seen["cwd"] == "/box"
    for attempt in ("setuid0", "setgid0", "mount", "sethostname", "chroot"):
        assert seen[attempt] == "refused", f"{attempt} was allowed"
    assert seen["mount_usr"] == "ro,nosuid" and seen["mount_box"] == "rw,nosuid" and seen["mount_tmp"] == "rw,nosuid"
    assert seen["mount_etc"] == "absent" and seen["mount_home"] == "absent"
    assert int(seen["CapEff"], 16) == 0 and int(seen["CapPrm"], 16) == 0, "the program holds capabilities"


def test_06_running_program_is_seen_from_the_host_as_the_box_user_in_the_box_group(sandbox, box_root) -> None:
    slot = 1
    limits = base.normalise_limits({"wall_time_ms": 8000, "cpu_time_ms": 2000})
    box = sandbox.open(slot)
    outcome: dict = {}
    try:
        assert box.compile(programs.SLEEPER, "c17", limits).ok
        runner = threading.Thread(target=lambda: outcome.update(run=box.run("", limits)))
        runner.start()
        seen = wait_for(lambda: [p for p in processes_in_box(slot) if p["comm"] == "main"], timeout=5)
        box.kill()
        runner.join(timeout=15)
    finally:
        box.close()

    assert seen, "the running program was not found in the box's control group"
    assert all(p["uid"] not in (0, os.getuid()) for p in seen), f"the program ran as root or as the worker's user: {seen}"
    assert outcome["run"].outcome == base.RUN_CANCELLED
    assert nothing_left(slot, box_root) == []


@pytest.mark.parametrize("program", programs.STUDENT_PROGRAMS, ids=lambda program: program.name)
def test_06_student_program_gives_its_expected_output_in_the_sandbox(sandbox, program) -> None:
    compiled, run = run_once(sandbox, program.source, program.stdin)
    assert compiled.ok, compiled.diagnostics
    assert (run.outcome, run.stdout, run.stderr, run.exit_code) == (base.RUN_SUCCESS, program.stdout, "", 0)
    assert run.cpu_time_ms is not None and run.wall_time_ms is not None
    # The figure is this run's, not the peak the compiler left in the same control group. On the first real
    # run these programs reported 1.4 to 1.9 MB and the compiler's peak was 6.4 to 7.2 MB, so 4 MB tells them apart.
    assert run.memory_kb is not None and 0 < run.memory_kb < 4 * MB, run.memory_kb


# ----- 7: limits ----------------------------------------------------------------------------------


def test_07_cpu_limit_stops_a_busy_loop_and_reports_the_time_used(sandbox) -> None:
    started = time.monotonic()
    compiled, run = run_once(sandbox, programs.SPIN, cpu_time_ms=1000, wall_time_ms=8000)
    assert compiled.ok and run.outcome == base.RUN_TLE, run.outcome
    assert 1000 <= run.cpu_time_ms <= 2500, run.cpu_time_ms  # at the limit, plus the half second allowed for reporting
    assert time.monotonic() - started < 8


def test_07_cpu_limit_counts_every_process_of_the_job(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.CPU_TREE, cpu_time_ms=2000, wall_time_ms=12000, max_processes=8)
    assert compiled.ok and run.outcome == base.RUN_TLE, run.outcome
    assert run.cpu_time_ms >= 2000
    # Four busy processes share one allowance: they are stopped long before four allowances have passed.
    assert run.wall_time_ms < 7000, run.wall_time_ms


def test_07_memory_limit_stops_a_program_that_keeps_allocating(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.MEMORY_HOG, "hog\n", memory_kb=64 * MB, cpu_time_ms=5000, wall_time_ms=12000)
    assert compiled.ok
    assert run.outcome in (base.RUN_MLE, base.RUN_RUNTIME_ERROR), run.outcome
    assert 0 < last_megabytes(run.stdout, "touched") <= 64 + 4, run.stdout[-200:]


def test_07_memory_limit_counts_every_process_of_the_job(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.MEMORY_TREE, memory_kb=64 * MB, max_processes=8, wall_time_ms=12000)
    assert compiled.ok and run.outcome == base.RUN_MLE, (run.outcome, run.stdout)
    survived = fields(run.stdout.replace(" ", "\n")).get("survived")
    assert survived is None or int(survived) <= 1, f"four processes of 40 MB each ran under a 64 MB limit: {run.stdout!r}"


def test_07_one_huge_allocation_is_not_honoured(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.HUGE_ALLOCATION, memory_kb=64 * MB, cpu_time_ms=5000, wall_time_ms=12000)
    assert compiled.ok
    assert "ALL TOUCHED" not in run.stdout
    assert run.stdout == "refused\n" or run.outcome in (base.RUN_MLE, base.RUN_RUNTIME_ERROR, base.RUN_SEGFAULT), run.outcome
    assert last_megabytes(run.stdout, "touched") <= 64 + 8


def test_07_a_run_after_a_memory_kill_is_judged_on_its_own(sandbox) -> None:
    result = process_job(sandbox, 0, job(programs.MEMORY_HOG, ["ok\n", "hog\n", "ok\n", "hog\n", "ok\n"], memory_kb=64 * MB,
                                         cpu_time_ms=5000, wall_time_ms=12000))
    assert result["compile"]["outcome"] == base.COMPILE_SUCCESS, result["compile"]
    outcomes = [run["outcome"] for run in result["runs"]]
    assert outcomes[0::2] == [base.RUN_SUCCESS] * 3, f"a run was blamed for the memory another run used: {outcomes}"
    assert all(outcome in (base.RUN_MLE, base.RUN_RUNTIME_ERROR) for outcome in outcomes[1::2]), outcomes
    assert [run["stdout"] for run in result["runs"][0::2]] == ["fine\n"] * 3


def test_07_wall_clock_limit_stops_a_program_that_only_waits(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.SLEEPER, cpu_time_ms=1000, wall_time_ms=1500)
    assert compiled.ok and run.outcome == base.RUN_TLE, run.outcome
    assert run.cpu_time_ms < 500 and 1500 <= run.wall_time_ms < 4000, (run.cpu_time_ms, run.wall_time_ms)


def test_07_a_background_child_can_neither_outlive_nor_hold_up_the_run(sandbox, box_root) -> None:
    slot = 0
    limits = base.normalise_limits({"wall_time_ms": 10000})
    box = sandbox.open(slot)
    try:
        assert box.compile(programs.BACKGROUND_CHILD, "c17", limits).ok
        run = box.run("", limits)
        still_running = processes_in_box(slot)
    finally:
        box.close()
    assert (run.outcome, run.stdout) == (base.RUN_SUCCESS, "parent done, child started\n")
    assert run.wall_time_ms < 3000, f"the run waited for a background child ({run.wall_time_ms} ms)"
    assert still_running == [], f"a child outlived the run: {still_running}"
    assert nothing_left(slot, box_root) == []


def test_07_file_size_limit_stops_one_file_from_growing(sandbox) -> None:
    compiled, run = run_once(sandbox, programs.ONE_BIG_FILE, "ignore\n", max_file_kb=1024)
    assert compiled.ok and run.outcome == base.RUN_SUCCESS, (run.outcome, run.stderr)
    assert "stopped=EFBIG" in run.stdout and 0 < int(fields(run.stdout)["written_kb"]) <= 1024, run.stdout

    compiled, run = run_once(sandbox, programs.ONE_BIG_FILE, "default\n", max_file_kb=1024)
    assert compiled.ok and (run.outcome, run.signal) == (base.RUN_OLE, 25), (run.outcome, run.signal)


def test_07_all_the_files_of_a_job_together_are_bounded(sandbox) -> None:
    # isolate limits each file (--fsize); nothing in the worker limits how many. The bound has to come from the
    # host: a box directory on a size-limited tmpfs, whose pages count against the job's memory limit.
    compiled, run = run_once(sandbox, programs.FILL_THE_DISK, memory_kb=64 * MB, max_file_kb=4096,
                             cpu_time_ms=10000, wall_time_ms=20000)
    assert compiled.ok
    written = max(0, last_megabytes(run.stdout, "wrote"), last_megabytes(run.stdout, "finished"))
    assert run.outcome != base.RUN_TLE, f"inconclusive: the time limit ended the run after {written} MB, before the question was settled"
    assert written < 192, (
        f"a job with a 64 MB memory limit wrote {written} MB of files (it tries 768 MB). Total file space is not bounded: "
        "put isolate's box directory on a size-limited tmpfs (scripts/sandbox/setup-worker-host.sh does) or use quotas"
    )


def test_07_a_box_full_of_files_and_special_files_is_still_removed(sandbox, box_root) -> None:
    slot = 0
    compiled, run = run_once(sandbox, programs.MANY_FILES, slot=slot, wall_time_ms=15000, cpu_time_ms=8000)
    assert compiled.ok and run.outcome == base.RUN_SUCCESS, (run.outcome, run.stderr)
    assert int(fields(run.stdout)["created"]) >= 1000, run.stdout
    assert nothing_left(slot, box_root) == []


def test_07_output_limit_applies_to_both_streams_and_the_box_can_still_be_used(sandbox) -> None:
    cap = 16384
    result = process_job(sandbox, 0, job(programs.OUTPUT_FLOOD, ["out\n", "err\n", "quiet\n"], max_output_bytes=cap,
                                         cpu_time_ms=3000, wall_time_ms=8000))
    assert result["compile"]["outcome"] == base.COMPILE_SUCCESS, result["compile"]
    flooded_out, flooded_err, quiet = result["runs"]
    assert (flooded_out["outcome"], flooded_err["outcome"]) == (base.RUN_OLE, base.RUN_OLE)
    assert flooded_out["output_truncated"] and flooded_err["output_truncated"]
    assert len(flooded_out["stdout"].encode("utf-8")) <= cap and len(flooded_err["stderr"].encode("utf-8")) <= cap
    # The worker stopped isolate twice in this box. The third run must still work and be judged normally.
    assert (quiet["outcome"], quiet["stdout"]) == (base.RUN_SUCCESS, "quiet\n")


# How a fork bomb may end. The process limit holds it to a handful of processes, which then spin until the
# CPU-time limit: TIME_LIMIT_EXCEEDED. But every refused fork leaves kernel memory behind that is freed
# late and is charged to the box, so the box can reach its memory limit first: MEMORY_LIMIT_EXCEEDED.
# The first real run showed both (kernel log: about 125 MB of unreclaimable kernel memory in a box that
# held four tiny processes). Either way the bomb was contained; this suite first expected only the former.
FORK_BOMB_ENDINGS = (base.RUN_TLE, base.RUN_MLE, base.RUN_RUNTIME_ERROR)


def test_07_process_limit_contains_a_fork_bomb(sandbox, box_root) -> None:
    slot = 0
    allowed = 8
    limits = base.normalise_limits({"max_processes": allowed, "cpu_time_ms": 1500, "wall_time_ms": 8000})
    box = sandbox.open(slot)
    outcome: dict = {}
    peak = 0
    try:
        assert box.compile(programs.FORK_BOMB, "c17", limits).ok
        runner = threading.Thread(target=lambda: outcome.update(run=box.run("", limits)))
        started = time.monotonic()
        runner.start()
        while runner.is_alive():
            peak = max(peak, len(processes_in_box(slot)))
            time.sleep(0.02)
        runner.join()
        elapsed = time.monotonic() - started
        after = processes_in_box(slot)
    finally:
        box.close()
    assert outcome["run"].outcome in FORK_BOMB_ENDINGS, outcome["run"].outcome
    assert 1 <= peak <= allowed, f"{peak} processes were seen in a box limited to {allowed}"
    assert elapsed < 8 and after == [], (elapsed, after)
    assert nothing_left(slot, box_root) == []


# ----- 8: no network ----------------------------------------------------------------------------------


def _an_address_of_this_host() -> str:
    """A non-loopback address of this host, or the loopback address if it has none."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # no packet is sent: this only asks the kernel which address it would use
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def test_08_a_program_has_no_network_and_cannot_reach_the_host(sandbox) -> None:
    name = "securec-host-test-" + uuid.uuid4().hex
    tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    local = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        tcp.bind(("0.0.0.0", 0))
        tcp.listen(8)
        port = tcp.getsockname()[1]
        udp.bind(("0.0.0.0", port))
        local.bind("\0" + name)
        local.listen(8)
        # Control: from this side of the boundary each listener can be reached, so silence later means something.
        for family, target in ((socket.AF_INET, ("127.0.0.1", port)), (socket.AF_UNIX, "\0" + name)):
            with socket.socket(family, socket.SOCK_STREAM) as check:
                check.connect(target)
        tcp.accept()[0].close()
        local.accept()[0].close()
        for listener in (tcp, udp, local):
            listener.setblocking(False)

        compiled, run = run_once(sandbox, programs.NETWORK, f"{port} {name} {_an_address_of_this_host()}\n", wall_time_ms=15000)

        arrived = []
        for label, receive in (("TCP", tcp.accept), ("UNIX", local.accept), ("UDP", lambda: udp.recvfrom(64))):
            try:
                receive()
                arrived.append(label)
            except BlockingIOError:
                pass
    finally:
        for listener in (tcp, udp, local):
            listener.close()

    assert compiled.ok, compiled.diagnostics
    assert run.outcome == base.RUN_SUCCESS and "done" in run.stdout, (run.outcome, run.stdout, run.stderr)
    seen = fields(run.stdout)
    assert seen["other_interfaces"] == "0", f"the program can see network interfaces other than loopback: {run.stdout!r}"
    assert "interface=lo" in run.stdout
    for attempt in ("tcp_host_loopback", "tcp_host_address", "unix_abstract", "tcp_public", "raw_socket", "packet_socket"):
        assert seen[attempt] == "0", f"{attempt} succeeded"
    assert arrived == [], f"the host received something from the program over: {arrived}"


# ----- 9: host files and other processes ------------------------------------------------------------------


def test_09_host_files_and_other_processes_are_out_of_reach(sandbox, secrets, box_root, monkeypatch: pytest.MonkeyPatch) -> None:
    # The worker's environment, as isolate's own processes inherit it. The program must not find it in /proc.
    monkeypatch.setenv("SECUREC_WORKER_TOKEN", secrets.marker)
    monkeypatch.setenv("SECUREC_INTERNAL_API_URL", f"https://internal.exam.example:8443/{secrets.marker}")
    paths = [
        "/etc", "/etc/passwd", "/etc/shadow", "/etc/hostname", "/etc/ssh", "/root", "/home", "/var", "/var/log", "/run",
        "/sys", "/opt", "/srv", "/mnt", "/boot",
        str(box_root), str(box_root / str(box_id(1))), "/var/lib/isolate", "/run/isolate/locks",
        str(WORKER_DIR), str(WORKER_DIR / "worker" / "config.py"), __file__, str(REPOSITORY), str(REPOSITORY / ".env"), sys.prefix,
        secrets.var_tmp_file, secrets.tmp_file, os.path.dirname(secrets.tmp_file),
        "/proc/1/environ", f"/proc/{os.getpid()}/environ", "/proc/1/cmdline", "/proc/1/cwd", "/proc/1/root", "/proc/1/exe",
        "/proc/kcore", "/dev/mem", "/dev/kmsg", "/dev/sda", "/dev/vda", "/dev/nvme0n1", "/dev/dm-0",
    ]
    # Controls: three things a program is meant to see. If the program did not report these, its silence
    # about the paths above would mean nothing.
    visible = {"/usr": {"opened", "listed"}, "/box/main.c": {"opened"}, "/dev/null": {"opened"}}
    paths += list(visible)

    limits = base.normalise_limits(None)
    box = sandbox.open(0)
    try:
        compiled = box.compile(programs.HOST_FILES, "c17", limits)
        assert compiled.ok, compiled.diagnostics
        # Control for the search itself: a word that is in the program's own source must be found there.
        control = box.run("ENVIRONMENT_LEAKS\n/box/main.c\n", limits)
        run = box.run(secrets.marker + "\n" + "\n".join(paths) + "\n", limits)
    finally:
        box.close()
    assert "MARKER 0" in control.stdout.splitlines(), f"the program cannot find a word in a file it can read: {control.stdout!r}"
    assert run.outcome == base.RUN_SUCCESS, (run.outcome, run.stderr)
    reached: dict[str, set[str]] = {}
    summary: dict[str, str] = {}
    for line in run.stdout.splitlines():
        word, _, rest = line.partition(" ")
        if word in ("OPENED", "LISTED", "MARKER"):
            reached.setdefault(paths[int(rest)], set()).add(word.lower())
        else:
            summary[word] = rest
    assert summary.get("CHECKED") == str(len(paths)), f"the program did not get through its list: {run.stdout[-300:]!r}"
    for path, how in visible.items():
        assert reached.pop(path, set()) == how, f"control failed: {path} should be {sorted(how)} from inside the box"
    assert reached == {}, f"a sandboxed program reached host paths: {reached}"
    assert summary["ENVIRONMENT_LEAKS"] == "0", "the worker's environment could be read through /proc"
    assert summary["VISIBLE_PROCESSES"].isdigit() and int(summary["VISIBLE_PROCESSES"]) <= 3, summary["VISIBLE_PROCESSES"]
    assert secrets.marker not in run.stdout  # the program reports positions in its list, never what it read


def test_09_nothing_of_the_worker_lives_where_programs_can_read() -> None:
    # isolate shows every program the host's /usr, /bin and /lib read-only. That is by design, and it means the
    # worker's code, its Python environment and above all its environment file must not be installed there.
    visible = ("/usr/", "/bin/", "/lib/", "/lib64/")
    candidates = [str(WORKER_DIR), str(REPOSITORY), sys.prefix, str(REPOSITORY / ".env")]
    candidates += [os.environ[name] for name in ("SECUREC_ENV_FILE",) if os.environ.get(name)]
    exposed = [path for path in candidates if (os.path.realpath(path) + "/").startswith(visible)]
    assert exposed == [], f"these are visible to every sandboxed program: {exposed}"


# ----- 10: one job against another -------------------------------------------------------------------------


def test_10_a_job_finds_nothing_that_an_earlier_job_left(sandbox, box_root) -> None:
    marker = "SECUREC_STUDENT_A_" + uuid.uuid4().hex
    # The first job writes, and then, as a second run of the same job, looks.
    first = process_job(sandbox, 0, job(programs.CROSS_JOB, [f"write {marker}\n", f"read {marker}\n"], max_processes=8))
    assert first["compile"]["outcome"] == base.COMPILE_SUCCESS, first["compile"]
    left = first["runs"][0]["stdout"]
    # Control: the first job really did leave things where it is allowed to write, and a process.
    assert first["runs"][0]["outcome"] == base.RUN_SUCCESS and "written" in left, first["runs"][0]
    assert "left /box: yes" in left and "left /tmp: yes" in left and "left process: yes" in left, left
    # And it could not write anywhere else.
    for place in ("/var/tmp", "/run", "/dev", "/usr/local"):
        assert f"left {place}: no" in left, left
    # Control for the looking: within the SAME job the files in /box and /tmp are still there and are found.
    # (That is intended: one job, one box. Shared memory and /dev/shm are fresh even between runs of one job.)
    same_job = first["runs"][1]["stdout"]
    assert "FOUND file in /box with the marker" in same_job and "FOUND file in /tmp with the marker" in same_job, same_job
    assert "sysv-shm" not in same_job and "/dev/shm" not in same_job and "processes=1" in same_job, same_job
    assert nothing_left(0, box_root) == [], "the first job's box, control group or process is still there"

    # The second job runs once in the same box (same box user as the first job) and once in another.
    for slot in (0, 1):
        second = process_job(sandbox, slot, job(programs.CROSS_JOB, [f"read {marker}\n"]))
        found = second["runs"][0]["stdout"]
        assert second["runs"][0]["outcome"] == base.RUN_SUCCESS, second["runs"][0]
        assert "found=0" in found and "FOUND" not in found, f"slot {slot}: {found!r}"
        assert int(fields(found)["processes"]) <= 3, found


# ----- 11: no application secrets in the job's environment ---------------------------------------------------


def test_11_nothing_of_the_workers_environment_reaches_the_program_or_the_compiler(sandbox, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = "SECUREC_ENV_" + uuid.uuid4().hex
    monkeypatch.setenv("SECUREC_WORKER_TOKEN", marker)
    monkeypatch.setenv("SECUREC_INTERNAL_API_URL", f"https://internal.exam.example:8443/{marker}")
    monkeypatch.setenv("SECUREC_WORKER_ID", marker)
    monkeypatch.setenv("SECUREC_HOST_TEST_CANARY", marker)
    # GCC takes __DATE__ from this variable when it is set. If the compiler saw the worker's environment,
    # the program would report that it was built in 1970.
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "86400")
    # Control: outside the sandbox, with this environment, this very GCC does say 1970.
    outside = subprocess.run([GCC_PATH, "-E", "-P", "-x", "c", "-"], input="__DATE__\n", capture_output=True, text=True, timeout=30, check=False)
    assert "1970" in outside.stdout, f"control failed: this GCC does not take __DATE__ from SOURCE_DATE_EPOCH: {outside.stdout!r} {outside.stderr!r}"

    compiled, run = run_once(sandbox, programs.ENVIRONMENT)
    assert compiled.ok, compiled.diagnostics
    assert run.outcome == base.RUN_SUCCESS
    environment = dict(line[4:].split("=", 1) for line in run.stdout.splitlines() if line.startswith("ENV "))
    environment.pop("LIBC_FATAL_STDERR_", None)  # isolate adds this one itself
    assert environment == {"PATH": "/usr/bin:/bin", "TMPDIR": "/tmp", "HOME": "/box", "LANG": "C", "LC_ALL": "C"}
    assert marker not in run.stdout and marker not in run.stderr and marker not in compiled.diagnostics
    built = [line for line in run.stdout.splitlines() if line.startswith("BUILD ")]
    assert built and "1970" not in built[0], f"the compiler ran with the worker's environment: {built}"


# ----- 12: cancellation ----------------------------------------------------------------------------------------


def test_12_cancelling_stops_a_running_program_and_all_its_children(sandbox, box_root) -> None:
    slot = 2
    cancel = threading.Event()
    seen: list[dict] = []

    def program_and_children() -> list[dict]:
        found = [p for p in processes_in_box(slot) if p["comm"] == "main"]
        return found if len(found) >= 4 else []

    def cancel_once_it_is_running() -> None:
        seen.extend(wait_for(program_and_children, timeout=30) or [])
        cancel.set()

    watcher = threading.Thread(target=cancel_once_it_is_running)
    watcher.start()
    started = time.monotonic()
    result = process_job(sandbox, slot, job(programs.STUBBORN, ["", ""], kind="RUN", wall_time_ms=20000, cpu_time_ms=5000,
                                            max_processes=8), cancel.is_set)
    elapsed = time.monotonic() - started
    watcher.join(timeout=35)

    assert len(seen) >= 4, f"the program and its three children were not all seen running before the cancel: {seen}"
    assert result.get("cancelled") is True, result
    assert [run["outcome"] for run in result["runs"]] == [base.RUN_CANCELLED, base.RUN_CANCELLED]
    assert elapsed < 15, f"the job was not stopped before its 20 s limit ({elapsed:.1f} s)"
    assert nothing_left(slot, box_root) == []
    # The slot can be used at once, and holds nothing of the cancelled job.
    compiled, run = run_once(sandbox, programs.LIST_BOX, slot=slot)
    assert compiled.ok and set(run.stdout.splitlines()) == fresh_box_lines(), run.stdout


def test_12_cancelling_during_compilation_stops_the_compiler(sandbox, box_root) -> None:
    slot = 3
    slow = job(SLOW_TO_COMPILE, [""], kind="COMPILE", max_source_bytes=256 * 1024)
    # Control: left alone, this compile runs to its end and takes clearly longer than the half second after
    # which the cancellation below arrives. So a "cancelled" result below is the cancellation's doing.
    # The bound is one and a half times that delay. It was 1.0 s, which the compile only just reached on a
    # faster machine (0.97 to 1.00 s in the worker container), so the control failed there for no reason
    # that had to do with the sandbox.
    started = time.monotonic()
    alone = process_job(sandbox, slot, slow)
    undisturbed = time.monotonic() - started
    assert alone["compile"]["outcome"] == base.COMPILE_WARNINGS and undisturbed > 0.75, (alone["compile"]["outcome"], undisturbed)

    started = time.monotonic()
    result = process_job(sandbox, slot, slow, lambda: True)  # the request is there from the first poll, half a second in
    elapsed = time.monotonic() - started
    assert result["compile"]["outcome"] == base.COMPILE_UNAVAILABLE and "cancelled" in result["compile"]["diagnostics"].lower(), result["compile"]
    assert result.get("cancelled") is True and result["runs"] == []
    assert elapsed < undisturbed, f"the cancelled compile took {elapsed:.1f} s, the undisturbed one {undisturbed:.1f} s"
    assert nothing_left(slot, box_root) == []


# ----- 13: a killed worker, and the next start ---------------------------------------------------------------------

DOOMED_WORKER = r"""
import json, sys
from worker.config import WorkerConfig
from worker.sandbox import base, create_sandbox

spec = json.loads(sys.argv[1])
config = WorkerConfig(env="test", sandbox="isolate", isolate_path=spec["isolate"], gcc_path=spec["gcc"],
                      first_box_id=spec["first_box_id"], concurrency=spec["concurrency"])
box = create_sandbox(config).open(spec["slot"])
limits = base.normalise_limits({"wall_time_ms": spec["wall_time_ms"], "cpu_time_ms": 2000})
compiled = box.compile(spec["source"], "c17", limits)
print("COMPILED" if compiled.ok else "COMPILE FAILED: " + compiled.diagnostics[:300], flush=True)
box.run("", limits)
print("RUN RETURNED", flush=True)
"""


def test_13_a_killed_worker_leaves_a_box_that_the_next_start_resets(sandbox, config, box_root) -> None:
    slot = 4
    wall_seconds = 12
    spec = {"isolate": ISOLATE_PATH, "gcc": GCC_PATH, "first_box_id": FIRST_BOX_ID, "concurrency": SLOTS, "slot": slot,
            "wall_time_ms": wall_seconds * 1000, "source": programs.SLEEPER}
    doomed = subprocess.Popen([sys.executable, "-c", DOOMED_WORKER, json.dumps(spec)], cwd=str(WORKER_DIR),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        first_line: list[str] = []
        reader = threading.Thread(target=lambda: first_line.append(doomed.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout=60)
        assert first_line and first_line[0].strip() == "COMPILED", f"the stand-in worker did not get as far as running: {first_line}"
        running = wait_for(lambda: [p for p in processes_in_box(slot) if p["comm"] == "main"], timeout=10)
        assert running, "the program was not seen running before the worker was killed"
        doomed.kill()  # SIGKILL: no handler runs, nothing is cleaned up
        doomed.wait(timeout=10)
    finally:
        if doomed.poll() is None:
            doomed.kill()
        for stream in (doomed.stdout, doomed.stderr):
            stream.close()

    # What a killed worker leaves: isolate and the program keep running, the box with the job's files remains,
    # and so does the directory in which the worker kept isolate's metadata file for that box.
    assert isolate_processes(slot) and processes_in_box(slot), "nothing was left running; this test would show nothing"
    assert (box_root / str(box_id(slot))).exists()
    left_metadata = os.path.join(tempfile.gettempdir(), f"securec-meta-{box_id(slot)}-*")
    assert glob.glob(left_metadata), "the killed worker's metadata directory was expected in the temporary directory"

    # What the next worker does first (Worker.serve calls this before its self-test). It waits for the run that
    # is still in progress, which isolate ends at that run's own limit with no worker to tell it to.
    started = time.monotonic()
    sandbox.recover()
    waited = time.monotonic() - started
    assert waited < wall_seconds + 10, f"resetting the boxes took {waited:.1f} s"
    for other in range(SLOTS):
        assert nothing_left(other, box_root) == [], f"slot {other}"
    assert glob.glob(left_metadata) == [], "the killed worker's metadata directory is still in the temporary directory"

    # The slot works again and holds nothing of the job that was interrupted.
    compiled, run = run_once(sandbox, programs.LIST_BOX, slot=slot)
    assert compiled.ok and run.outcome == base.RUN_SUCCESS
    assert set(run.stdout.splitlines()) == fresh_box_lines(), run.stdout


# ----- 14: cleanup after every kind of ending ------------------------------------------------------------------------

ENDINGS = [
    ("success", programs.LINKED_LIST, "5 1 4 2 8\n", {}, (base.RUN_SUCCESS,)),
    ("compile error", "int main(void){ return }\n", "", {}, None),
    ("non-zero exit", "int main(void){return 3;}\n", "", {}, (base.RUN_RUNTIME_ERROR,)),
    ("segmentation fault", "int main(void){volatile int *p=0;*p=1;return 0;}\n", "", {}, (base.RUN_SEGFAULT,)),
    ("time limit", programs.SPIN, "", {"cpu_time_ms": 500, "wall_time_ms": 4000}, (base.RUN_TLE,)),
    ("memory limit", programs.MEMORY_HOG, "hog\n", {"memory_kb": 32 * MB, "cpu_time_ms": 5000, "wall_time_ms": 12000},
     (base.RUN_MLE, base.RUN_RUNTIME_ERROR)),
    ("output limit", programs.OUTPUT_FLOOD, "out\n", {"max_output_bytes": 8192}, (base.RUN_OLE,)),
    ("files left behind", programs.CROSS_JOB, "write nothing-in-particular\n", {"max_processes": 8}, (base.RUN_SUCCESS,)),
]


@pytest.mark.parametrize(("name", "source", "stdin", "limits", "expected"), ENDINGS, ids=[ending[0] for ending in ENDINGS])
def test_14_nothing_is_left_after_a_job_however_it_ended(sandbox, box_root, name, source, stdin, limits, expected) -> None:
    slot = 5
    pattern = os.path.join(tempfile.gettempdir(), "securec-meta-*")
    before = set(glob.glob(pattern))
    result = process_job(sandbox, slot, job(source, [stdin], **limits))
    if expected is None:
        assert result["compile"]["outcome"] == base.COMPILE_ERROR and result["runs"] == [], result
    else:
        assert result["compile"]["outcome"] in (base.COMPILE_SUCCESS, base.COMPILE_WARNINGS), result["compile"]
        assert result["runs"][0]["outcome"] in expected, result["runs"][0]
    assert nothing_left(slot, box_root) == []
    assert set(glob.glob(pattern)) == before, "the worker left a metadata directory behind"


# ----- 15: jobs at the same time --------------------------------------------------------------------------------------


def test_15_simultaneous_jobs_see_nothing_of_each_other(sandbox, box_root) -> None:
    count = 4
    markers = ["SECUREC_JOB_" + uuid.uuid4().hex for _ in range(count)]
    results: list[dict | None] = [None] * count

    def work(index: int) -> None:
        results[index] = process_job(sandbox, index, job(programs.CONCURRENT, [f"{index} {count} {markers[index]}\n"],
                                                         wall_time_ms=15000, cpu_time_ms=3000))

    threads = [threading.Thread(target=work, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()

    def all_running() -> dict[int, set[int]] | None:
        users = {index: {p["uid"] for p in processes_in_box(index) if p["comm"] == "main"} for index in range(count)}
        return users if all(users.values()) else None

    together = wait_for(all_running, timeout=30)
    for thread in threads:
        thread.join(timeout=60)

    # Control: the four programs really were running at the same moment, each as a different user.
    assert together, "the jobs were never all running at once; this run shows nothing about simultaneous jobs"
    box_users = [next(iter(users)) for users in together.values()]
    assert len(set(box_users)) == count and not {0, os.getuid()} & set(box_users), box_users

    reported_users = set()
    for index, result in enumerate(results):
        assert result is not None and result["compile"]["outcome"] == base.COMPILE_SUCCESS, result
        run = result["runs"][0]
        assert run["outcome"] == base.RUN_SUCCESS, run
        text = run["stdout"]
        assert f"job={index} marker={markers[index]} seen=0" in text and "SEEN" not in text, text
        assert "listening=1,1" in text, text  # every job could listen on its own loopback: each has its own
        assert not any(other in text for other in markers if other != markers[index]), "one job's output holds another's marker"
        seen = fields(text)
        assert int(seen["processes"]) <= 3
        reported_users.add(seen["uid"])
        assert nothing_left(index, box_root) == []
    assert len(reported_users) == count


def test_15_hostile_neighbours_do_not_disturb_another_students_job(sandbox, box_root) -> None:
    quiet = programs.STUDENT_PROGRAMS[2]  # structs: sorts a small class list
    hostile_jobs = [
        (programs.FORK_BOMB, [""], {"max_processes": 8, "cpu_time_ms": 3000, "wall_time_ms": 10000}, FORK_BOMB_ENDINGS),
        (programs.MEMORY_HOG, ["hog\n"], {"memory_kb": 64 * MB, "cpu_time_ms": 5000, "wall_time_ms": 12000}, (base.RUN_MLE, base.RUN_RUNTIME_ERROR)),
        (programs.OUTPUT_FLOOD, ["out\n", "err\n"], {"max_output_bytes": 16384, "cpu_time_ms": 3000, "wall_time_ms": 8000}, (base.RUN_OLE,)),
    ]
    # Each hostile job is repeated in its own slot for this long, so that the well-behaved job, repeated in
    # a fourth slot over the same period, certainly runs alongside all three.
    deadline = time.monotonic() + 8
    hostile_results: list[list[dict]] = [[] for _ in hostile_jobs]
    student_results: list[dict] = []

    def hostile(index: int) -> None:
        source, inputs, limits, _expected = hostile_jobs[index]
        while time.monotonic() < deadline:
            hostile_results[index].append(process_job(sandbox, index, job(source, inputs, **limits)))

    def student() -> None:
        while time.monotonic() < deadline or len(student_results) < 2:
            student_results.append(process_job(sandbox, 3, job(quiet.source, [quiet.stdin] * 3)))

    threads = [threading.Thread(target=hostile, args=(index,)) for index in range(len(hostile_jobs))]
    for thread in threads:
        thread.start()
    wait_for(lambda: all(processes_in_box(index) for index in range(len(hostile_jobs))), timeout=20)
    threads.append(threading.Thread(target=student))
    threads[-1].start()
    for thread in threads:
        thread.join(timeout=120)

    assert len(student_results) >= 2
    for result in student_results:
        assert result["compile"]["outcome"] == base.COMPILE_SUCCESS, result["compile"]
        assert [(run["outcome"], run["stdout"]) for run in result["runs"]] == [(base.RUN_SUCCESS, quiet.stdout)] * 3, result["runs"]
    for index, (_source, _inputs, _limits, expected) in enumerate(hostile_jobs):
        assert hostile_results[index], f"hostile job {index} never completed"
        for result in hostile_results[index]:
            assert all(run["outcome"] in expected for run in result["runs"]), (index, [run["outcome"] for run in result["runs"]])
    for slot in range(len(hostile_jobs) + 1):
        assert nothing_left(slot, box_root) == []
