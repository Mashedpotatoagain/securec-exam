"""Unit tests for the isolate runner that need neither Linux nor isolate.

They cover what reading isolate's source (2.7, and 2.0) showed the runner must
get right: how a run is judged when the worker itself stopped isolate, why an
empty report is never a success, counters that belong to the box and not to the
run, and what happens to a box when isolate fails.

isolate is replaced by a stand-in that records the command line and writes a
metadata file. Most metadata texts below were written by hand from isolate's
source, before isolate had ever run. The section "reports recorded from a real
run" is different: those are files isolate 2.7 really wrote on the validation
host, and they agree with the hand-written ones. Whether isolate itself isolates
is checked only on a Linux host (``tests/test_isolate_host.py``).
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import types

import pytest

from worker.config import WorkerConfig
from worker.sandbox import base, procutil
from worker.sandbox import isolate as isolate_module
from worker.sandbox.isolate import (
    IsolateBox,
    IsolateSandbox,
    SandboxError,
    classify_compile,
    classify_run,
    memory_used_kb,
    parse_meta,
    was_interrupted,
)
from worker.sandbox.procutil import Captured, Handle

# What isolate writes when it is sent SIGTERM while a program runs (isolate.c, box_keeper):
# the signal it received, status SG, the note that it killed the program, then the statistics.
INTERRUPTED = "exitsig:15\nstatus:SG\nmessage:Interrupted\nkilled:1\ntime:0.412\ntime-wall:0.950\nmax-rss:1500\ncg-mem:2100\n"
OOM_KILLED = "time:0.300\ntime-wall:0.400\nmax-rss:64000\ncg-mem:65536\ncg-oom-killed:1\nexitsig:9\nstatus:SG\nmessage:Caught fatal signal 9\n"
LIMITS = base.normalise_limits(None)


def _captured(returncode: int | None = 0, truncated: bool = False, timed_out: bool = False, stderr: bytes = b"") -> Captured:
    return Captured(returncode, b"", stderr, truncated, timed_out, 12, False)


def _meta(text: str) -> dict[str, str]:
    return parse_meta(text)


# ----- a run the worker stopped itself ------------------------------------------


def test_a_run_the_worker_killed_outright_is_judged_without_a_report() -> None:
    # isolate killed with SIGKILL leaves an empty metadata file and a signal exit status.
    # Before this was handled, a program that flooded its output was reported as
    # "service unavailable", and the self-test's own output probe would have failed.
    assert classify_run({}, _captured(-9, truncated=True), False).outcome == base.RUN_OLE
    assert classify_run({}, _captured(-9, timed_out=True), False).outcome == base.RUN_TLE
    assert classify_run({}, _captured(-9), True).outcome == base.RUN_CANCELLED


def test_a_run_the_worker_asked_isolate_to_stop_is_judged_by_why_it_was_stopped() -> None:
    flooded = classify_run(_meta(INTERRUPTED), _captured(1, truncated=True), False)
    assert flooded.outcome == base.RUN_OLE and flooded.output_truncated
    # The signal in the report is the one sent to isolate. It is not the program's.
    assert flooded.signal is None and flooded.cpu_time_ms == 412 and flooded.wall_time_ms == 950
    assert classify_run(_meta(INTERRUPTED), _captured(1, timed_out=True), False).outcome == base.RUN_TLE
    cancelled = classify_run(_meta(INTERRUPTED), _captured(1), True)
    assert cancelled.outcome == base.RUN_CANCELLED and cancelled.signal is None


def test_a_run_interrupted_by_something_else_is_not_blamed_on_the_program() -> None:
    assert was_interrupted(_meta(INTERRUPTED))
    interrupted = classify_run(_meta(INTERRUPTED), _captured(1), False)
    assert interrupted.outcome == base.RUN_UNAVAILABLE and "interrupted" in interrupted.stderr
    # A program that sends itself the same signal has no "killed" line: that one is the program's doing.
    own = _meta("time:0.01\nexitsig:15\nstatus:SG\nmessage:Caught fatal signal 15\n")
    assert not was_interrupted(own)
    result = classify_run(own, _captured(1), False)
    assert (result.outcome, result.signal) == (base.RUN_RUNTIME_ERROR, 15)
    # isolate also writes "killed" when it enforces a time limit, with status TO: that stays a time limit.
    timed_out = _meta("status:TO\nmessage:Time limit exceeded\nkilled:1\ntime:2.100\n")
    assert not was_interrupted(timed_out) and classify_run(timed_out, _captured(1), False).outcome == base.RUN_TLE


# ----- no report is never a success ---------------------------------------------


@pytest.mark.parametrize("returncode", [0, 1, 2, 127, -9, None])
def test_an_empty_report_is_a_sandbox_failure_whatever_isolate_returned(returncode) -> None:
    # Exit status 0 or 1 with no metadata used to fall through to SUCCESS.
    result = classify_run({}, _captured(returncode), False)
    assert result.outcome == base.RUN_UNAVAILABLE and result.stdout == ""


def test_a_report_without_an_exit_status_is_not_a_success() -> None:
    assert classify_run(_meta("time:0.010\ntime-wall:0.020\nmax-rss:900\n"), _captured(0), False).outcome == base.RUN_UNAVAILABLE
    # Control: the same report with the exit status isolate writes on a normal exit.
    assert classify_run(_meta("time:0.010\ntime-wall:0.020\nmax-rss:900\nexitcode:0\n"), _captured(0), False).outcome == base.RUN_SUCCESS


# ----- counters that belong to the box, not to the run ----------------------------


def test_the_out_of_memory_flag_counts_once_per_box_unless_the_run_was_killed() -> None:
    stale_but_fine = _meta("time:0.010\nexitcode:0\ncg-mem:65536\ncg-oom-killed:1\nmax-rss:1400\n")
    stale_segfault = _meta("time:0.010\nexitsig:11\nstatus:SG\ncg-oom-killed:1\n")
    stale_timeout = _meta("time:2.100\nstatus:TO\nkilled:1\ncg-oom-killed:1\n")
    stale_exit = _meta("time:0.010\nexitcode:3\nstatus:RE\ncg-oom-killed:1\n")

    # First report of the flag in a box: the flag alone decides (a child may have been the one killed).
    assert classify_run(stale_but_fine, _captured(0), False).outcome == base.RUN_MLE
    # After that the flag is old news unless this run was itself killed with SIGKILL.
    seen = {"oom_seen_before": True}
    assert classify_run(stale_but_fine, _captured(0), False, **seen).outcome == base.RUN_SUCCESS
    assert classify_run(stale_segfault, _captured(1), False, **seen).outcome == base.RUN_SEGFAULT
    assert classify_run(stale_timeout, _captured(1), False, **seen).outcome == base.RUN_TLE
    assert classify_run(stale_exit, _captured(1), False, **seen).outcome == base.RUN_RUNTIME_ERROR
    assert classify_run(_meta(OOM_KILLED), _captured(1), False, **seen).outcome == base.RUN_MLE


def test_the_memory_figure_is_the_steps_own() -> None:
    both = _meta("cg-mem:50000\nmax-rss:1500\n")
    assert memory_used_kb(both) == 50000  # nothing known about earlier steps: the group's peak
    assert memory_used_kb(both, previous_peak_kb=50000) == 1500  # the peak is the compiler's, not this run's
    assert memory_used_kb(_meta("cg-mem:90000\nmax-rss:88000\n"), previous_peak_kb=50000) == 90000  # this run raised it
    assert memory_used_kb(_meta("max-rss:1500\n")) == 1500  # a kernel older than 5.19 reports no peak
    assert memory_used_kb(_meta("max-rss:1500\n"), previous_peak_kb=50000) == 1500
    assert memory_used_kb(_meta("cg-mem:50000\n"), previous_peak_kb=50000) is None  # nothing honest to report
    assert memory_used_kb({}) is None


# ----- the compiler ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("meta_text", "captured", "was_killed", "diagnostics", "expected"),
    [
        ("time:0.2\nexitcode:0\n", _captured(0), False, "", base.COMPILE_SUCCESS),
        ("time:0.2\nexitcode:0\n", _captured(0), False, "main.c:1:20: warning: unused variable 'u'\n", base.COMPILE_WARNINGS),
        ("time:0.2\nexitcode:1\nstatus:RE\n", _captured(1), False, "main.c:1:1: error: nope\n", base.COMPILE_ERROR),
        ("time:0.2\nexitsig:25\nstatus:SG\n", _captured(1), False, "", base.COMPILE_ERROR),
        ("status:TO\nmessage:Time limit exceeded\nkilled:1\n", _captured(1), False, "", base.COMPILE_TIMEOUT),
        ("", _captured(-9, timed_out=True), False, "", base.COMPILE_TIMEOUT),  # the worker's own backstop
        (INTERRUPTED, _captured(1, timed_out=True), False, "", base.COMPILE_TIMEOUT),
        ("status:XX\nmessage:Cannot run proxy, clone failed\n", _captured(2), False, "", base.COMPILE_UNAVAILABLE),
        ("", _captured(2), False, "", base.COMPILE_UNAVAILABLE),
        ("", _captured(0), False, "", base.COMPILE_UNAVAILABLE),  # no report is never a successful build
        ("time:0.2\n", _captured(0), False, "", base.COMPILE_UNAVAILABLE),  # half a report
        (INTERRUPTED, _captured(1), False, "", base.COMPILE_UNAVAILABLE),  # stopped from outside
        ("time:0.2\nexitcode:0\n", _captured(0), True, "", base.COMPILE_UNAVAILABLE),  # cancelled
    ],
)
def test_compile_report_maps_to_one_outcome(meta_text, captured, was_killed, diagnostics, expected) -> None:
    assert classify_compile(_meta(meta_text), captured, was_killed, diagnostics).outcome == expected


def test_compiler_killed_for_memory_says_so() -> None:
    result = classify_compile(_meta(OOM_KILLED), _captured(1), False, "cc1: out of memory\n")
    assert result.outcome == base.COMPILE_ERROR and "memory limit" in result.diagnostics and not result.ok
    cancelled = classify_compile(_meta("exitcode:0\n"), _captured(0), True, "")
    assert "cancelled" in cancelled.diagnostics


# ----- reports recorded from a real run ---------------------------------------------
#
# Unlike everything above, these were not written by hand. They are metadata files isolate 2.7
# (commit 8f185bb3) produced on 2026-11-26 on Ubuntu 24.04.5, kernel 6.8.0-147, GCC 13.3.0, for the
# programs of tests/host_programs.py, each with what the worker's process helper saw (exit status of
# isolate, whether the output cap was hit). The outcome is the one the runner gave on that host.

_OK = {"cg-mem": "6612", "csw-forced": "3", "csw-voluntary": "4", "exitcode": "0", "max-rss": "1792", "time": "0.001", "time-wall": "0.001"}
_CPU_LIMIT = {"cg-mem": "6720", "csw-forced": "7", "csw-voluntary": "4", "killed": "1", "max-rss": "1540",
              "message": "Time limit exceeded", "status": "TO", "time": "1.600", "time-wall": "1.601"}
_WALL_LIMIT = {"cg-mem": "6388", "csw-forced": "1", "csw-voluntary": "5", "killed": "1", "max-rss": "1540",
               "message": "Time limit exceeded (wall clock)", "status": "TO", "time": "0.002", "time-wall": "1.600"}
_MEMORY_KILL = {"cg-mem": "65536", "cg-oom-killed": "1", "csw-forced": "72", "csw-voluntary": "4", "exitsig": "9", "max-rss": "66944",
                "message": "Caught fatal signal 9", "status": "SG", "time": "0.033", "time-wall": "0.033"}
_FINE_AFTER_MEMORY_KILL = {"cg-mem": "65536", "cg-oom-killed": "1", "csw-forced": "1", "csw-voluntary": "4", "exitcode": "0",
                           "max-rss": "1664", "time": "0.001", "time-wall": "0.001"}
_CHILD_KILLED_FOR_MEMORY = {"cg-mem": "65536", "cg-oom-killed": "1", "csw-forced": "545", "csw-voluntary": "14", "exitcode": "0",
                            "max-rss": "41344", "time": "0.088", "time-wall": "1.034"}
_STOPPED_FOR_OUTPUT = {"cg-mem": "6964", "csw-forced": "0", "csw-voluntary": "3", "exitsig": "15", "killed": "1", "max-rss": "904",
                       "message": "Interrupted", "status": "SG", "time": "0.008", "time-wall": "0.008"}
_STOPPED_BY_CANCEL = {"cg-mem": "6768", "csw-forced": "0", "csw-voluntary": "3", "exitsig": "15", "killed": "1", "max-rss": "900",
                      "message": "Interrupted", "status": "SG", "time": "0.001", "time-wall": "0.998"}
_FILE_TOO_BIG = {"cg-mem": "6632", "csw-forced": "1", "csw-voluntary": "4", "exitsig": "25", "max-rss": "1664",
                 "message": "Caught fatal signal 25", "status": "SG", "time": "0.001", "time-wall": "0.001"}
_EXIT_3 = {"cg-mem": "6436", "csw-forced": "1", "csw-voluntary": "3", "exitcode": "3", "max-rss": "1412",
           "message": "Exited with error status 3", "status": "RE", "time": "0.001", "time-wall": "0.000"}
_SEGFAULT = {"cg-mem": "6956", "csw-forced": "1", "csw-voluntary": "4", "exitsig": "11", "max-rss": "1540",
             "message": "Caught fatal signal 11", "status": "SG", "time": "0.001", "time-wall": "0.000"}
# A fork bomb held to 8 processes, three runs in one box. The refused forks leave kernel memory behind
# that is charged to the box: the first run reached the CPU limit, the second also had a process killed
# for memory, the third was killed for memory outright.
_FORK_BOMB_CPU = {"cg-mem": "131072", "csw-forced": "631", "csw-voluntary": "8", "killed": "1", "max-rss": "1540",
                  "message": "Time limit exceeded", "status": "TO", "time": "3.975", "time-wall": "0.800"}
_FORK_BOMB_CPU_AND_MEMORY = {"cg-mem": "131072", "cg-oom-killed": "1", "csw-forced": "333", "csw-voluntary": "8", "max-rss": "1540",
                             "message": "Time limit exceeded", "status": "TO", "time": "3.855", "time-wall": "0.781"}
_FORK_BOMB_MEMORY = {"cg-mem": "131072", "cg-oom-killed": "1", "csw-forced": "124", "csw-voluntary": "10", "exitsig": "9", "max-rss": "1536",
                     "message": "Caught fatal signal 9", "status": "SG", "time": "2.069", "time-wall": "0.419"}

RECORDED_RUNS = [
    ("exits normally", _OK, _captured(0), {}, base.RUN_SUCCESS),
    ("busy loop at the CPU limit", _CPU_LIMIT, _captured(1), {}, base.RUN_TLE),
    ("sleeps past the wall-clock limit", _WALL_LIMIT, _captured(1), {}, base.RUN_TLE),
    ("allocates past the memory limit", _MEMORY_KILL, _captured(1), {}, base.RUN_MLE),
    ("a well-behaved run in the box where the previous run was killed for memory", _FINE_AFTER_MEMORY_KILL, _captured(0),
     {"oom_seen_before": True}, base.RUN_SUCCESS),
    ("children killed for memory, parent exits 0", _CHILD_KILLED_FOR_MEMORY, _captured(0), {}, base.RUN_MLE),
    ("endless output, stopped by the worker", _STOPPED_FOR_OUTPUT, _captured(1, truncated=True), {}, base.RUN_OLE),
    ("cancelled", _STOPPED_BY_CANCEL, _captured(1), {"was_killed": True}, base.RUN_CANCELLED),
    ("one file past the file-size limit", _FILE_TOO_BIG, _captured(1), {}, base.RUN_OLE),
    ("exit status 3", _EXIT_3, _captured(1), {}, base.RUN_RUNTIME_ERROR),
    ("null pointer", _SEGFAULT, _captured(1), {}, base.RUN_SEGFAULT),
    ("fork bomb, first run", _FORK_BOMB_CPU, _captured(1), {}, base.RUN_TLE),
    ("fork bomb, second run", _FORK_BOMB_CPU_AND_MEMORY, _captured(1), {}, base.RUN_MLE),
    ("fork bomb, third run", _FORK_BOMB_MEMORY, _captured(1), {"oom_seen_before": True}, base.RUN_MLE),
]


@pytest.mark.parametrize(("what", "meta", "captured", "state", "expected"), RECORDED_RUNS, ids=[case[0] for case in RECORDED_RUNS])
def test_a_report_recorded_from_real_isolate_is_judged_as_it_was_on_the_host(what, meta, captured, state, expected) -> None:
    result = classify_run(dict(meta), captured, state.get("was_killed", False), oom_seen_before=state.get("oom_seen_before", False))
    assert result.outcome == expected


def test_recorded_reports_carry_the_details_the_runner_relies_on() -> None:
    # isolate's report of being told to stop is what the hand-written sample above assumed.
    assert was_interrupted(_STOPPED_FOR_OUTPUT) and was_interrupted(_STOPPED_BY_CANCEL)
    assert not any(was_interrupted(meta) for meta in (_CPU_LIMIT, _WALL_LIMIT, _MEMORY_KILL, _FILE_TOO_BIG, _SEGFAULT, _FORK_BOMB_CPU))
    stopped = classify_run(dict(_STOPPED_FOR_OUTPUT), _captured(1, truncated=True), False)
    assert stopped.signal is None and stopped.cpu_time_ms == 8
    # Without the per-box memory of an earlier kill, the well-behaved run would be blamed for it.
    assert classify_run(dict(_FINE_AFTER_MEMORY_KILL), _captured(0), False).outcome == base.RUN_MLE
    # The control group's peak is the box's, not the run's: after a compile that peaked at 6612 KB, a small
    # program's report repeats 6612; the figure to give is its own 1792.
    assert memory_used_kb(dict(_OK), previous_peak_kb=6612) == 1792
    assert memory_used_kb(dict(_MEMORY_KILL), previous_peak_kb=6624) == 65536
    # A CPU-limited run is let half a second past its limit so that its real time is reported (limit 1.0 s).
    assert classify_run(dict(_CPU_LIMIT), _captured(1), False).cpu_time_ms == 1600


_GCC_OK = {"cg-mem": "6612", "csw-forced": "4", "csw-voluntary": "16", "exitcode": "0", "max-rss": "22912", "time": "0.034", "time-wall": "0.034"}
_GCC_ERROR = {"cg-mem": "3412", "csw-forced": "1", "csw-voluntary": "6", "exitcode": "1", "max-rss": "9984",
              "message": "Exited with error status 1", "status": "RE", "time": "0.005", "time-wall": "0.005"}
_GCC_OUT_OF_MEMORY = {"cg-mem": "262144", "cg-oom-killed": "1", "csw-forced": "179", "csw-voluntary": "7", "exitcode": "1", "max-rss": "268440",
                      "message": "Exited with error status 1", "status": "RE", "time": "0.135", "time-wall": "0.135"}
_GCC_MANY_WARNINGS = {"cg-mem": "31288", "csw-forced": "2", "csw-voluntary": "16", "exitcode": "0", "max-rss": "45196", "time": "1.098", "time-wall": "1.099"}
_MISSING_INCLUDE = 'main.c:1:10: fatal error: /etc/passwd: No such file or directory\n    1 | #include "/etc/passwd"\n      |          ^~~~~~~~~~~~~\ncompilation terminated.\n'
_ONE_WARNING = ("main.c: In function 'unused_function_0':\nmain.c:1:40: warning: unused variable 'unused_variable' [-Wunused-variable]\n"
                "    1 | static int unused_function_0(void){int unused_variable;return 0;}\n")


def test_compiler_reports_recorded_from_real_isolate_are_judged_as_they_were_on_the_host() -> None:
    assert classify_compile(dict(_GCC_OK), _captured(0), False, "").outcome == base.COMPILE_SUCCESS
    failed = classify_compile(dict(_GCC_ERROR), _captured(1), False, _MISSING_INCLUDE)
    assert failed.outcome == base.COMPILE_ERROR and "No such file" in failed.diagnostics
    exhausted = classify_compile(dict(_GCC_OUT_OF_MEMORY), _captured(1), False, "")
    assert exhausted.outcome == base.COMPILE_ERROR and exhausted.diagnostics.startswith("Compilation exceeded the memory limit.")
    # More compiler output than the worker keeps: the compiler was not stopped, and the build counts.
    noisy = classify_compile(dict(_GCC_MANY_WARNINGS), _captured(0, truncated=True), False, _ONE_WARNING)
    assert noisy.outcome == base.COMPILE_WARNINGS and noisy.warning_count == 1


# ----- a box, with isolate replaced by a stand-in ----------------------------------


class StandInIsolate:
    """Takes the place of ``run_capped`` in the isolate module.

    Each call records the command line and the keyword arguments, writes the
    next canned metadata text where ``--meta=`` points, and returns the next
    canned capture.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, steps: list[tuple[str | None, Captured]]) -> None:
        self.steps = list(steps)
        self.calls: list[tuple[list[str], dict]] = []
        monkeypatch.setattr(isolate_module, "run_capped", self)

    def __call__(self, args: list[str], **kwargs) -> Captured:
        meta_text, captured = self.steps.pop(0)
        self.calls.append((args, kwargs))
        meta_path = next(argument.split("=", 1)[1] for argument in args if argument.startswith("--meta="))
        if meta_text is not None:
            with open(meta_path, "w", encoding="utf-8") as handle:
                handle.write(meta_text)
        return captured


def _prepared_box(tmp_path) -> IsolateBox:
    """A box as ``__init__`` leaves it, without running isolate."""
    box = IsolateBox.__new__(IsolateBox)
    box._config = WorkerConfig(isolate_path="/usr/local/bin/isolate", gcc_path="/usr/bin/gcc")
    box._box_id = 7
    box._handle = Handle(graceful=True)
    box._compiled = False
    box._oom_seen = False
    box._peak_kb = None
    box._meta_dir = str(tmp_path / "meta")
    os.makedirs(box._meta_dir)
    box._box_dir = tmp_path / "box"
    box._box_dir.mkdir()
    return box


COMPILED = ("time:0.350\ntime-wall:0.400\nmax-rss:41000\ncg-mem:50000\nexitcode:0\n", _captured(0))
RAN_FINE_AFTER_OOM = ("time:0.010\ntime-wall:0.020\nmax-rss:1400\ncg-mem:65536\ncg-oom-killed:1\nexitcode:0\n", _captured(0))


def test_one_run_killed_for_memory_does_not_condemn_the_next(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # One job, one box: compile, then three test cases. The second exhausts memory.
    # The box's out-of-memory counter is never reset, so isolate reports the flag
    # for the third as well; before this was handled every later test case of the
    # job was reported as MEMORY_LIMIT_EXCEEDED.
    box = _prepared_box(tmp_path)
    StandInIsolate(monkeypatch, [
        COMPILED,
        ("time:0.010\ntime-wall:0.020\nmax-rss:1400\ncg-mem:50000\nexitcode:0\n", _captured(0)),
        (OOM_KILLED, _captured(1)),
        RAN_FINE_AFTER_OOM,
        (OOM_KILLED, _captured(1)),
    ])
    assert box.compile("int main(void){return 0;}\n", "c17", LIMITS).outcome == base.COMPILE_SUCCESS
    outcomes = [box.run("", LIMITS) for _ in range(4)]
    assert [run.outcome for run in outcomes] == [base.RUN_SUCCESS, base.RUN_MLE, base.RUN_SUCCESS, base.RUN_MLE]
    # The first run did not raise the compiler's peak, so its own resident size is reported;
    # the second did raise it; the third did not.
    assert [run.memory_kb for run in outcomes[:3]] == [1400, 65536, 1400]


def test_the_compiler_gets_its_own_limits_and_is_not_stopped_for_long_diagnostics(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    box = _prepared_box(tmp_path)
    isolate = StandInIsolate(monkeypatch, [COMPILED, ("time:0.010\nexitcode:0\n", _captured(0))])
    source = "#include <stdio.h>\r\nint main(void){puts(\"x\");return 0;}\n"
    assert box.compile(source, "c17", LIMITS).ok
    assert box.run("abc", LIMITS).outcome == base.RUN_SUCCESS

    compile_args, compile_kwargs = isolate.calls[0]
    assert compile_args[:3] == ["/usr/local/bin/isolate", "--cg", "--box-id=7"]
    for expected in ("--time=10.000", "--wall-time=12.000", "--extra-time=10.500", "--cg-mem=524288", "--processes=32", "--fsize=4096"):
        assert expected in compile_args
    assert compile_args[compile_args.index("--run"):] == [
        "--run", "--", "/usr/bin/gcc", "-std=c17", "-Wall", "-Wextra", "-O0", "-fdiagnostics-color=never",
        "-fmax-errors=25", "-o", "main", "main.c", "-lm",
    ]
    # A source with thousands of warnings must not get the compiler killed (and the build called "unavailable").
    assert compile_kwargs["kill_on_overflow"] is False and compile_kwargs["stdin_data"] == b""
    assert compile_kwargs["handle"].graceful is True
    # The source reaches the box byte for byte.
    assert (box._box_dir / "main.c").read_bytes() == source.encode("utf-8")

    run_args, run_kwargs = isolate.calls[1]
    assert run_args[run_args.index("--run"):] == ["--run", "--", "./main"]
    assert run_kwargs["kill_on_overflow"] is True and run_kwargs["stdin_data"] == b"abc"
    assert run_kwargs["stdout_cap"] == LIMITS["max_output_bytes"] and run_kwargs["wall_timeout"] == LIMITS["wall_time_ms"] / 1000 + 5.0


def test_a_failed_compile_leaves_nothing_to_run(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    box = _prepared_box(tmp_path)
    isolate = StandInIsolate(monkeypatch, [("time:0.2\nexitcode:1\nstatus:RE\n", _captured(1, stderr=b"main.c:1:1: error: nope\n"))])
    compiled = box.compile("nope\n", "c17", LIMITS)
    assert compiled.outcome == base.COMPILE_ERROR and "main.c:1:1: error" in compiled.diagnostics
    assert box.run("", LIMITS).outcome == base.RUN_UNAVAILABLE
    assert len(isolate.calls) == 1  # isolate was not asked to run anything


def test_a_sandbox_failure_is_logged_for_the_operator_and_not_shown_to_the_student(
    monkeypatch: pytest.MonkeyPatch, tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    box = _prepared_box(tmp_path)
    reason = "Cannot write /sys/fs/cgroup/isolate/box-7/memory.max: No such file or directory"
    StandInIsolate(monkeypatch, [COMPILED, (f"status:XX\nmessage:{reason}\n", _captured(2, stderr=reason.encode()))])
    assert box.compile("int main(void){return 0;}\n", "c17", LIMITS).ok
    with caplog.at_level(logging.ERROR, logger="securec.worker.isolate"):
        result = box.run("", LIMITS)
    assert result.outcome == base.RUN_UNAVAILABLE
    assert "cgroup" not in result.stderr and result.stdout == ""  # host paths stay out of what a student sees
    assert any("memory.max" in record.getMessage() and "box 7" in record.getMessage() for record in caplog.records)


def test_an_unknown_standard_never_reaches_isolate(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    box = _prepared_box(tmp_path)
    isolate = StandInIsolate(monkeypatch, [])
    with pytest.raises(ValueError):
        box.compile("int main(void){return 0;}\n", "c17 -fplugin=/tmp/x.so", LIMITS)
    assert isolate.calls == [] and not (box._box_dir / "main.c").exists()


# ----- creating, destroying and recovering boxes ----------------------------------


class StandInControl:
    """Takes the place of ``subprocess.run`` for ``isolate --init``, ``--cleanup`` and friends."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, answer) -> None:
        self.commands: list[list[str]] = []
        self.timeouts: list[float] = []
        self._answer = answer
        monkeypatch.setattr(isolate_module.subprocess, "run", self)

    def __call__(self, command: list[str], **kwargs) -> subprocess.CompletedProcess:
        self.commands.append(command)
        self.timeouts.append(kwargs.get("timeout"))
        outcome = self._answer(command)
        if isinstance(outcome, BaseException):
            raise outcome
        returncode, stdout, stderr = outcome
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)


CONFIG = WorkerConfig(isolate_path="/usr/local/bin/isolate", gcc_path="/usr/bin/gcc", first_box_id=20, concurrency=3)


def test_a_box_is_created_reset_first_and_removed_afterwards(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    (tmp_path / "isolate" / "21" / "box").mkdir(parents=True)
    control = StandInControl(monkeypatch, lambda command: (0, f"{tmp_path / 'isolate' / '21'}\n" if "--init" in command else "", ""))

    box = IsolateBox(CONFIG, 21)
    prefix = ["/usr/local/bin/isolate", "--cg", "--box-id=21"]
    assert control.commands == [prefix + ["--cleanup"], prefix + ["--init"]]
    assert box._box_dir == tmp_path / "isolate" / "21" / "box"
    # A real box stops isolate by asking, never by killing it outright: isolate must get the chance to
    # kill the program, write its report and restore the box. (The other box tests build this handle
    # themselves, so this is the one place that checks what the constructor does.)
    assert box._handle.graceful is True
    assert (box._compiled, box._oom_seen, box._peak_kb) == (False, False, None)
    meta_dirs = list((tmp_path / "tmp").iterdir())
    # The name carries the box number, so that a later worker can find and remove it if this one is killed.
    assert len(meta_dirs) == 1 and meta_dirs[0].name.startswith("securec-meta-21-")

    box.close()
    assert control.commands[-1] == prefix + ["--cleanup"]
    assert list((tmp_path / "tmp").iterdir()) == []


@pytest.mark.parametrize(
    ("init_answer", "message"),
    [
        ((2, "", "Control group root /run/isolate/cgroup does not exist\n"), "does not exist"),
        ((2, "", "This box is currently in use by another process\n"), "in use by another process"),
        ((0, "", ""), "did not print a box directory"),
        ((0, "/nonexistent/securec/21\n", ""), "did not create a box"),
        (FileNotFoundError("isolate"), "could not be run"),
        (subprocess.TimeoutExpired("isolate", 30), "could not be run"),
    ],
)
def test_a_box_that_cannot_be_created_raises_and_leaves_nothing_behind(monkeypatch: pytest.MonkeyPatch, tmp_path, init_answer, message) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    StandInControl(monkeypatch, lambda command: init_answer if "--init" in command else (0, "", ""))
    with pytest.raises(SandboxError, match=message):
        IsolateBox(CONFIG, 21)
    assert list(tmp_path.iterdir()) == []  # the metadata directory used to be left behind on every failure


def test_a_box_isolate_cannot_remove_is_reported_after_one_more_try(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(isolate_module.time, "sleep", lambda _seconds: None)
    box = _prepared_box(tmp_path)
    control = StandInControl(monkeypatch, lambda command: (2, "", "Cannot remove control group /sys/fs/cgroup/isolate/box-7: Device or resource busy\n"))
    with pytest.raises(SandboxError, match="Cannot remove control group"):
        box.close()
    assert len(control.commands) == 2 and not os.path.exists(box._meta_dir)

    # A control group that was only busy for a moment: the second attempt succeeds and nothing is raised.
    box = _prepared_box(tmp_path / "again")
    answers = [(2, "", "Device or resource busy\n"), (0, "", "")]
    control = StandInControl(monkeypatch, lambda command: answers.pop(0))
    box.close()
    assert len(control.commands) == 2 and answers == []


def _sandbox() -> IsolateSandbox:
    sandbox = IsolateSandbox.__new__(IsolateSandbox)  # skip the "is this Linux, is isolate here" checks
    sandbox._config = CONFIG
    return sandbox


def test_recovery_resets_every_box_of_this_worker_and_waits_for_a_run_still_in_progress(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    control = StandInControl(monkeypatch, lambda command: (0, "", ""))
    sandbox = _sandbox()
    assert list(sandbox.box_ids()) == [20, 21, 22]
    sandbox.recover()
    assert control.commands == [
        ["/usr/local/bin/isolate", "--cg", f"--box-id={box_id}", "--wait", "--cleanup"] for box_id in (20, 21, 22)
    ]
    # --wait blocks while an isolate process left by a killed worker is still running. That process ends
    # at its own time limit, so the time allowed must be longer than the longest limit the worker accepts.
    longest = max(base.CEILINGS["wall_time_ms"], base.CEILINGS["compile_timeout_ms"] + isolate_module.COMPILE_WALL_MARGIN_MS) / 1000
    assert all(timeout > longest for timeout in control.timeouts)


def test_recovery_removes_what_a_killed_worker_left_in_the_temporary_directory(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # Seen on the first real run: a worker killed in the middle of a job leaves the directory that held
    # isolate's metadata file for its box, and nothing removed it. This worker owns boxes 20, 21 and 22.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    StandInControl(monkeypatch, lambda command: (2, "", "busy\n") if "--box-id=22" in command else (0, "", ""))
    left_for_20 = tmp_path / "securec-meta-20-a1b2c3"
    left_for_21 = tmp_path / "securec-meta-21-d4e5f6"
    box_not_reset = tmp_path / "securec-meta-22-g7h8i9"       # isolate could not reset box 22: its directory stays
    another_workers = tmp_path / "securec-meta-200-j1k2l3"    # box 200 belongs to some other worker
    for directory in (left_for_20, left_for_21, box_not_reset, another_workers):
        directory.mkdir()
        (directory / "meta.txt").write_text("time:0.031\nexitcode:0\n")
    not_a_directory = tmp_path / "securec-meta-20-file"
    not_a_directory.write_text("someone else's file with a similar name")

    with pytest.raises(SandboxError, match="box 22"):
        _sandbox().recover()
    assert not left_for_20.exists() and not left_for_21.exists()
    assert box_not_reset.exists() and another_workers.exists() and not_a_directory.exists()

    # The temporary directory is shared. A directory with the right name that belongs to another user is
    # not this worker's to remove, whatever its permissions would allow.
    someone_elses = tmp_path / "securec-meta-20-someone-else"
    someone_elses.mkdir()
    (someone_elses / "meta.txt").write_text("not ours")
    monkeypatch.setattr(isolate_module.os, "getuid", lambda: someone_elses.stat().st_uid + 1, raising=False)
    assert isolate_module.remove_stale_meta_dirs(20) == 0
    assert (someone_elses / "meta.txt").exists()


def test_recovery_names_the_boxes_it_could_not_reset_and_still_tries_the_rest(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def answer(command: list[str]):
        if "--box-id=20" in command:
            return subprocess.TimeoutExpired(command, 47)
        if "--box-id=21" in command:
            return (2, "", "This box was initialized with an incompatible control group mode\n")
        return (0, "", "")

    control = StandInControl(monkeypatch, answer)
    with pytest.raises(SandboxError) as raised:
        _sandbox().recover()
    assert "box 20" in str(raised.value) and "box 21: This box was initialized" in str(raised.value) and "box 22" not in str(raised.value)
    assert len(control.commands) == 3


# ----- stopping isolate ------------------------------------------------------------


class ProcessStandIn:
    def __init__(self, exits_when_asked: bool) -> None:
        self.pid = 4242
        self.returncode: int | None = None
        self.signals: list[int] = []
        self.killed = False
        self._exits_when_asked = exits_when_asked

    def poll(self) -> int | None:
        return self.returncode

    def send_signal(self, number: int) -> None:
        self.signals.append(number)
        if self._exits_when_asked:
            self.returncode = 1

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            raise subprocess.TimeoutExpired("isolate", timeout)
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


@pytest.fixture
def posix(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Make the process helper take its POSIX path on any machine, with the system calls recorded."""
    group_kills: list[tuple[int, int]] = []
    monkeypatch.setattr(procutil, "os", types.SimpleNamespace(
        name="posix", getpgid=lambda pid: pid, killpg=lambda group, number: group_kills.append((group, number))))
    monkeypatch.setattr(procutil, "signal", types.SimpleNamespace(SIGTERM=15, SIGKILL=9))
    return group_kills


def test_isolate_is_asked_to_stop_and_killed_only_if_it_does_not(posix) -> None:
    obliging = ProcessStandIn(exits_when_asked=True)
    procutil._terminate(obliging, graceful=True)
    assert obliging.signals == [15] and posix == [] and not obliging.killed

    stubborn = ProcessStandIn(exits_when_asked=False)
    procutil._terminate(stubborn, graceful=True)
    assert stubborn.signals == [15] and posix == [(4242, 9)] and stubborn.killed


def test_the_development_runners_program_is_still_killed_outright(posix) -> None:
    program = ProcessStandIn(exits_when_asked=True)
    procutil._terminate(program)
    assert program.signals == [] and posix == [(4242, 9)] and program.killed
    assert Handle().graceful is False  # what the development runner constructs


def test_a_process_that_has_already_exited_is_left_alone(posix) -> None:
    finished = ProcessStandIn(exits_when_asked=True)
    finished.returncode = 0
    procutil._terminate(finished, graceful=True)
    assert finished.signals == [] and posix == [] and not finished.killed


def test_a_kill_requested_before_the_process_exists_is_applied_when_it_starts(posix) -> None:
    handle = Handle(graceful=True)
    handle.kill()
    assert handle.kill_requested
    late = ProcessStandIn(exits_when_asked=True)
    handle.attach(late)
    assert late.signals == [15]
