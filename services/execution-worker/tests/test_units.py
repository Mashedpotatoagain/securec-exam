"""Unit tests that need no compiler and no Linux: configuration, command
construction, metadata classification and job handling with a fake sandbox."""

from __future__ import annotations

import threading
import time

import pytest

from worker import selftest
from worker.compiler import (
    InvalidStandard,
    clean_diagnostics,
    compile_arguments,
    count_warnings,
    has_errors,
)
from worker.config import DEV_WORKER_TOKEN, WorkerConfig
from worker.sandbox import base, create_sandbox
from worker.sandbox.isolate import IsolateBox, classify_run, parse_meta
from worker.sandbox.procutil import Captured
from worker.scheduler.loop import Worker
from worker.scheduler.runner import process_job, validate_job

# ----- compile command ------------------------------------------------------


def test_compile_command_is_fixed() -> None:
    assert compile_arguments("c17") == [
        "-std=c17", "-Wall", "-Wextra", "-O0", "-fdiagnostics-color=never", "-fmax-errors=25",
        "-o", "main", "main.c", "-lm",
    ]
    assert compile_arguments("c99")[0] == "-std=c99" and compile_arguments("c11")[0] == "-std=c11"


@pytest.mark.parametrize(
    "standard",
    ["gnu17", "c++17", "c17 -fplugin=/tmp/x.so", "c17;rm -rf /", "", "c17\n-o/etc/passwd", None, "-wrapper,/bin/sh", "c2x"],
)
def test_only_allow_listed_standards_reach_the_compiler(standard) -> None:
    with pytest.raises(InvalidStandard):
        compile_arguments(standard)


def test_diagnostics_are_counted_cleaned_and_capped() -> None:
    text = (
        "/var/local/lib/isolate/3/box/main.c: In function 'main':\n"
        "/var/local/lib/isolate/3/box/main.c:2:9: warning: unused variable 'x' [-Wunused-variable]\n"
        "main.c:3:1: warning: control reaches end of non-void function [-Wreturn-type]\n"
        "main.c:4:5: error: expected ';' before '}' token\n"
    )
    assert count_warnings(text) == 2 and has_errors(text)
    assert not has_errors("main.c:2:9: warning: unused variable 'x'\n")
    cleaned = clean_diagnostics(text, ("/var/local/lib/isolate/3/box",))
    assert "/var/local" not in cleaned and cleaned.startswith("main.c: In function")
    huge = clean_diagnostics("x" * 200_000)
    assert len(huge) < 70_000 and huge.endswith("[diagnostics truncated]\n")


# ----- configuration --------------------------------------------------------


def test_dev_runner_is_refused_without_the_explicit_flag_and_in_production() -> None:
    assert WorkerConfig(env="development", sandbox="dev-unsafe").problems() == [
        "the dev-unsafe sandbox requires SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1"
    ]
    assert WorkerConfig(env="development", sandbox="dev-unsafe", allow_unsafe_dev_runner=True).problems() == []
    production = WorkerConfig(
        env="production", sandbox="dev-unsafe", allow_unsafe_dev_runner=True,
        worker_token="t" * 40, api_url="https://internal.exam.college.edu",
    )
    problems = " | ".join(production.problems())
    assert "cannot run in production" in problems and "must not be set in production" in problems
    with pytest.raises(RuntimeError, match="Refusing to start"):
        create_sandbox(production)


def test_production_requires_a_real_token_and_tls() -> None:
    weak = WorkerConfig(env="production", worker_token=DEV_WORKER_TOKEN, api_url="http://10.0.0.5:8100")
    problems = " | ".join(weak.problems())
    assert "SECUREC_WORKER_TOKEN" in problems and "https" in problems
    good = WorkerConfig(env="production", worker_token="t" * 40, api_url="https://internal.exam.college.edu")
    assert good.problems() == []
    assert WorkerConfig(sandbox="docker").problems() == ["unknown sandbox 'docker'"]
    assert WorkerConfig(concurrency=0).problems() == ["SECUREC_WORKER_CONCURRENCY must be between 1 and 64"]


def test_limits_are_clamped_to_worker_ceilings() -> None:
    limits = base.normalise_limits({"cpu_time_ms": 10**9, "memory_kb": 10**9, "max_processes": -5, "bogus": 1, "wall_time_ms": True})
    assert limits["cpu_time_ms"] == 10_000 and limits["memory_kb"] == 512 * 1024
    assert limits["max_processes"] == 16 and "bogus" not in limits and limits["wall_time_ms"] == 5_000
    assert base.normalise_limits(None) == base.DEFAULT_LIMITS
    assert base.normalise_limits({"cpu_time_ms": 1000}, {"cpu_time_ms": 3000})["cpu_time_ms"] == 3000


# ----- isolate: command line and classification -----------------------------


def _box() -> IsolateBox:
    box = IsolateBox.__new__(IsolateBox)  # no isolate binary here: test argument construction only
    box._config = WorkerConfig(isolate_path="/usr/local/bin/isolate", gcc_path="/usr/bin/gcc")
    box._box_id = 7
    return box


def test_isolate_command_line_applies_every_limit_and_shares_nothing() -> None:
    args = _box().run_arguments(["./main"], cpu_ms=2000, wall_ms=5000, memory_kb=131072, processes=16, fsize_kb=4096,
                                meta_path="/tmp/meta/meta.txt")
    assert args[:3] == ["/usr/local/bin/isolate", "--cg", "--box-id=7"]
    for expected in ("--meta=/tmp/meta/meta.txt", "--time=2.000", "--wall-time=5.000", "--cg-mem=131072",
                     "--stack=65536", "--processes=16", "--fsize=4096", "--open-files=64", "--silent"):
        assert expected in args
    # isolate's --extra-time is an absolute time: it has an effect only above --time.
    assert "--extra-time=2.500" in args
    assert args[-3:] == ["--run", "--", "./main"]
    # Nothing that would widen the sandbox may ever appear.
    joined = " ".join(args)
    for forbidden in ("--share-net", "--full-env", "--dir", "--no-default-dirs", "--inherit-fds", "--special-files", "--tty-hack"):
        assert forbidden not in joined
    assert [a for a in args if a.startswith("--env=")] == [
        "--env=PATH=/usr/bin:/bin", "--env=TMPDIR=/tmp", "--env=HOME=/box", "--env=LANG=C", "--env=LC_ALL=C",
    ]
    small = _box().run_arguments(["./main"], 500, 1000, 16384, 4, 1024, "/m")
    assert "--stack=16384" in small  # the stack never exceeds the memory limit


def _captured(returncode: int = 0, truncated: bool = False, timed_out: bool = False) -> Captured:
    return Captured(returncode, b"", b"", truncated, timed_out, 12, False)


@pytest.mark.parametrize(
    ("meta_text", "expected"),
    [
        ("time:0.012\ntime-wall:0.020\nmax-rss:1024\ncg-mem:900\nexitcode:0\n", base.RUN_SUCCESS),
        ("time:0.01\nexitcode:3\nstatus:RE\nmessage:Exited with error status 3\n", base.RUN_RUNTIME_ERROR),
        ("time:0.01\nexitsig:11\nstatus:SG\nmessage:Caught fatal signal 11\n", base.RUN_SEGFAULT),
        ("time:0.01\nexitsig:7\nstatus:SG\n", base.RUN_SEGFAULT),
        ("time:0.01\nexitsig:8\nstatus:SG\n", base.RUN_RUNTIME_ERROR),
        ("time:0.01\nexitsig:6\nstatus:SG\n", base.RUN_RUNTIME_ERROR),
        ("time:2.05\ntime-wall:2.1\nstatus:TO\nmessage:Time limit exceeded\nkilled:1\n", base.RUN_TLE),
        ("time:0.3\ntime-wall:5.2\nstatus:TO\nmessage:Time limit exceeded (wall clock)\n", base.RUN_TLE),
        ("time:0.4\nexitsig:9\nstatus:SG\ncg-oom-killed:1\ncg-mem:131072\n", base.RUN_MLE),
        ("time:0.1\nexitsig:25\nstatus:SG\n", base.RUN_OLE),
        ("status:XX\nmessage:Cannot run proxy, clone failed\n", base.RUN_UNAVAILABLE),
    ],
)
def test_isolate_metadata_maps_to_one_outcome(meta_text: str, expected: str) -> None:
    assert classify_run(parse_meta(meta_text), _captured(1), was_killed=False).outcome == expected


def test_isolate_classification_edge_cases() -> None:
    ok = classify_run(parse_meta("time:0.250\ntime-wall:0.300\ncg-mem:2048\nexitcode:0\n"), _captured(0), False)
    assert (ok.cpu_time_ms, ok.wall_time_ms, ok.memory_kb, ok.exit_code) == (250, 300, 2048, 0)
    # Output that overflowed the pipe cap is an output-limit failure even if the program exited normally.
    assert classify_run(parse_meta("exitcode:0\n"), _captured(0, truncated=True), False).outcome == base.RUN_OLE
    # Memory exhaustion outranks the signal it arrives with.
    assert classify_run(parse_meta("exitsig:9\nstatus:SG\ncg-oom-killed:1\n"), _captured(1, truncated=True), False).outcome == base.RUN_MLE
    # A missing metadata file after an abnormal exit is a sandbox failure, never a success.
    assert classify_run({}, _captured(2), False).outcome == base.RUN_UNAVAILABLE
    assert classify_run(parse_meta("exitcode:0\n"), _captured(0), was_killed=True).outcome == base.RUN_CANCELLED
    assert parse_meta("garbage line\nkey:value:with:colons\n") == {"key": "value:with:colons"}


# ----- job handling with a fake sandbox -------------------------------------


class FakeBox:
    def __init__(self, owner: FakeSandbox) -> None:
        self.owner = owner
        self.killed = threading.Event()
        owner.opened += 1

    def compile(self, source: str, standard: str, limits: dict[str, int]) -> base.CompileResult:
        self.owner.compiled.append((source, standard))
        if self.owner.explode_on == "compile":
            raise OSError("disk on fire")
        if "syntax error" in source:
            return base.CompileResult(base.COMPILE_ERROR, "main.c:1:1: error: nope")
        return base.CompileResult(base.COMPILE_SUCCESS)

    def run(self, stdin: str, limits: dict[str, int]) -> base.RunResult:
        self.owner.runs.append((stdin, dict(limits)))
        if self.owner.block:
            self.killed.wait(10)
            return base.RunResult(base.RUN_CANCELLED)
        return base.RunResult(base.RUN_SUCCESS, exit_code=0, stdout=stdin.upper())

    def kill(self) -> None:
        self.killed.set()

    def close(self) -> None:
        self.owner.closed += 1


class FakeSandbox:
    def __init__(self, isolating: bool = True) -> None:
        self.info = base.SandboxInfo("fake", "fake", dict.fromkeys(
            ("network", "filesystem", "memory", "cpu_time", "wall_time", "processes", "output"), isolating))
        self.opened = self.closed = 0
        self.compiled: list[tuple[str, str]] = []
        self.runs: list[tuple[str, dict[str, int]]] = []
        self.block = False
        self.explode_on = ""

    def open(self, slot: int) -> FakeBox:
        if self.explode_on == "open":
            raise RuntimeError("no boxes")
        return FakeBox(self)


def _job(**overrides) -> dict:
    return {"job_id": "j1", "kind": "RUN", "standard": "c17", "source": "int main(void){return 0;}",
            "limits": {}, "runs": [{"run_id": "custom", "stdin": "abc"}], **overrides}


def test_job_runs_each_input_and_always_cleans_up() -> None:
    sandbox = FakeSandbox()
    result = process_job(sandbox, 0, _job(kind="EVALUATE", runs=[
        {"run_id": "t1", "stdin": "a"}, {"run_id": "t2", "stdin": "b", "cpu_time_ms": 500, "memory_kb": 20000},
    ]))
    assert result["compile"]["outcome"] == "SUCCESS"
    assert [(r["run_id"], r["stdout"]) for r in result["runs"]] == [("t1", "A"), ("t2", "B")]
    assert sandbox.runs[0][1]["cpu_time_ms"] == 2000 and sandbox.runs[1][1]["cpu_time_ms"] == 500
    assert sandbox.runs[1][1]["memory_kb"] == 20000
    assert (sandbox.opened, sandbox.closed) == (1, 1)


def test_compile_only_and_compile_errors_do_not_run_anything() -> None:
    sandbox = FakeSandbox()
    assert process_job(sandbox, 0, _job(kind="COMPILE"))["runs"] == []
    failed = process_job(sandbox, 0, _job(source="syntax error"))
    assert failed["compile"]["outcome"] == "ERROR" and failed["runs"] == [] and sandbox.runs == []
    assert sandbox.opened == sandbox.closed == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"standard": "gnu17"}, {"standard": "c17 -fplugin=x"}, {"kind": "SHELL"}, {"source": None},
        {"runs": "not-a-list"}, {"runs": [{"stdin": "no id"}]}, {"runs": [{"run_id": 1, "stdin": 5}]},
        {"runs": [{"run_id": str(i), "stdin": ""} for i in range(65)]},
    ],
)
def test_malformed_jobs_never_reach_the_sandbox(bad: dict) -> None:
    sandbox = FakeSandbox()
    job = _job(**bad)
    assert validate_job(job) is not None
    result = process_job(sandbox, 0, job)
    assert result["compile"]["outcome"] == "UNAVAILABLE" and result["error"]
    assert sandbox.opened == 0


def test_oversized_source_and_stdin_are_refused() -> None:
    sandbox = FakeSandbox()
    big = process_job(sandbox, 0, _job(source="x" * 200_000))
    assert big["compile"]["outcome"] == "ERROR" and sandbox.opened == 0
    result = process_job(sandbox, 0, _job(runs=[{"run_id": "r", "stdin": "y" * 100_000}]))
    assert result["runs"][0]["outcome"] == "RUNTIME_ERROR" and sandbox.runs == []


def test_sandbox_failures_become_service_unavailable_and_still_clean_up() -> None:
    broken = FakeSandbox()
    broken.explode_on = "open"
    assert process_job(broken, 0, _job())["compile"]["outcome"] == "UNAVAILABLE"
    crashing = FakeSandbox()
    crashing.explode_on = "compile"
    result = process_job(crashing, 0, _job())
    assert result["compile"]["outcome"] == "UNAVAILABLE" and "OSError" in result["error"]
    assert "disk on fire" not in str(result)  # internal details stay in the worker's log
    assert crashing.closed == 1


def test_cancellation_kills_the_running_program() -> None:
    sandbox = FakeSandbox()
    sandbox.block = True
    flag = threading.Event()
    threading.Timer(0.3, flag.set).start()
    started = time.monotonic()
    result = process_job(sandbox, 0, _job(runs=[{"run_id": "a", "stdin": ""}, {"run_id": "b", "stdin": ""}]), flag.is_set)
    assert time.monotonic() - started < 5
    assert result["cancelled"] is True and [r["outcome"] for r in result["runs"]] == ["CANCELLED", "CANCELLED"]
    assert sandbox.closed == 1


# ----- self-test gating -----------------------------------------------------


class RecordingClient:
    def __init__(self) -> None:
        self.heartbeats: list[tuple[str, bool]] = []
        self.claims = 0
        self.stop = None

    def heartbeat(self, sandbox: str, selftest_passed: bool, info: dict) -> None:
        self.heartbeats.append((sandbox, selftest_passed))

    def claim(self, wait_seconds: float):
        # Reached only by a worker that went on to serve. Tell it to stop, so that
        # a test expecting a refusal fails at once instead of waiting for ever.
        self.claims += 1
        if self.stop is not None:
            self.stop()
        return None


def test_selftest_has_isolation_probes_for_every_boundary() -> None:
    names = {p.name for p in selftest.PROBES if p.isolation}
    assert {"network_access", "host_file_access", "memory_exhaustion", "fork_bomb", "sleep_past_wall_limit",
            "environment_and_identity", "other_processes_invisible", "compile_time_host_include", "compile_bomb"} <= names
    assert sum(1 for p in selftest.PROBES if not p.isolation) >= 8


def test_worker_refuses_jobs_when_an_isolation_probe_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    failing = [selftest.ProbeResult("hello", False, True, "ok"), selftest.ProbeResult("network_access", True, False, "NET_OPEN")]
    monkeypatch.setattr(selftest, "run_probes", lambda *a, **k: failing)
    client = RecordingClient()
    worker = Worker(WorkerConfig(env="production", worker_token="t" * 40, api_url="https://x"), FakeSandbox(), client)
    client.stop = worker.stop_event.set
    assert worker.serve() == 2
    assert client.heartbeats == [("fake", False)]  # reported as unavailable,
    assert client.claims == 0  # and no job was claimed


def test_non_isolating_sandbox_is_never_accepted_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {}

    def fake_probes(sandbox, slot=0, only_functional=False):
        calls["only_functional"] = only_functional
        return [selftest.ProbeResult("hello", False, True, "ok")]

    monkeypatch.setattr(selftest, "run_probes", fake_probes)
    production = Worker(WorkerConfig(env="production"), FakeSandbox(isolating=False), RecordingClient())
    assert production.run_selftest() is False and calls["only_functional"] is True
    development = Worker(WorkerConfig(env="development"), FakeSandbox(isolating=False), RecordingClient())
    assert development.run_selftest() is True
    isolating = Worker(WorkerConfig(env="production"), FakeSandbox(isolating=True), RecordingClient())
    assert isolating.run_selftest() is True and calls["only_functional"] is False


# ----- TLS settings for the connection to the internal API ------------------------


def test_tls_verification_follows_the_configuration(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ssl

    assert WorkerConfig().tls_verification() is True  # the system trust store
    assert WorkerConfig(verify_tls=False).tls_verification() is False

    seen: list[str] = []

    def fake_context(cafile: str | None = None):  # type: ignore[no-untyped-def]
        seen.append(str(cafile))
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    monkeypatch.setattr(ssl, "create_default_context", fake_context)
    bundle = tmp_path / "institution-ca.pem"
    bundle.write_text("placeholder")
    context = WorkerConfig(ca_bundle=str(bundle)).tls_verification()
    assert isinstance(context, ssl.SSLContext) and seen == [str(bundle)]


def test_ca_bundle_is_read_from_the_environment_and_must_exist(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("placeholder")
    monkeypatch.setenv("SECUREC_INTERNAL_CA_BUNDLE", f"  {bundle}  ")
    config = WorkerConfig.from_env()
    assert config.ca_bundle == str(bundle)
    assert not [p for p in config.problems() if "CA_BUNDLE" in p]

    monkeypatch.setenv("SECUREC_INTERNAL_CA_BUNDLE", str(tmp_path / "missing.pem"))
    assert any("SECUREC_INTERNAL_CA_BUNDLE" in p for p in WorkerConfig.from_env().problems())


def test_production_refuses_to_run_without_certificate_verification() -> None:
    config = WorkerConfig(
        env="production", api_url="https://internal.exam.example", worker_token="x" * 40, sandbox="isolate", verify_tls=False
    )
    assert any("SECUREC_VERIFY_TLS" in p for p in config.problems())
    config.verify_tls = True
    assert config.problems() == []
