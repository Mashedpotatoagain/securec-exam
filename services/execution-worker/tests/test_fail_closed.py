"""Production fails closed.

What the worker does when it cannot isolate student code: it refuses to start,
or it starts, reports itself as not accepted and claims no job. It never runs
student code with the development runner unless that runner was asked for by
name, outside production, with its explicit switch.

None of this needs Linux or isolate. These tests drive the real entry point,
the real configuration check, the real sandbox factory and the real start-up
sequence, with the sandbox absent, broken or failing its self-test. Whether
isolate itself isolates is a different question, answered only on a Linux host
(``tests/test_isolate_host.py`` and ``docs/SANDBOX_VALIDATION.md``).
"""

from __future__ import annotations

import os
import sys

import pytest

import worker.__main__ as entry
from worker import selftest
from worker.config import WorkerConfig
from worker.sandbox import base, create_sandbox, dev_unsafe
from worker.sandbox import isolate as isolate_module
from worker.sandbox.isolate import IsolateSandbox, SandboxError
from worker.scheduler.loop import Worker

GOOD_TOKEN = "t" * 40
GOOD_URL = "https://internal.exam.example:8443"


@pytest.fixture
def production_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """A complete, valid production environment for the worker, and nothing else."""
    for name in list(os.environ):
        if name.startswith("SECUREC_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("SECUREC_ENV", "production")
    monkeypatch.setenv("SECUREC_WORKER_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("SECUREC_INTERNAL_API_URL", GOOD_URL)
    return monkeypatch


class Tripwires:
    """Records anything that must not happen while the worker is refusing to start."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.events: list[str] = []
        real_create = entry.create_sandbox

        def counting_create(config: WorkerConfig):
            self.events.append("create_sandbox")
            return real_create(config)

        def no_dev_runner(*_args, **_kwargs) -> None:
            self.events.append("DevUnsafeSandbox")
            raise AssertionError("the development runner was constructed")

        def no_worker(*_args, **_kwargs) -> None:
            self.events.append("Worker")
            raise AssertionError("a worker loop was constructed")

        def no_client(*_args, **_kwargs) -> None:
            self.events.append("BackendClient")
            raise AssertionError("a connection to the server was prepared")

        monkeypatch.setattr(entry, "create_sandbox", counting_create)
        monkeypatch.setattr(dev_unsafe.DevUnsafeSandbox, "__init__", no_dev_runner)
        monkeypatch.setattr(entry, "Worker", no_worker)
        monkeypatch.setattr(entry, "BackendClient", no_client)


# ----- the development runner in production -------------------------------------


@pytest.mark.parametrize("allow_flag", [None, "1"])
def test_entry_point_refuses_the_development_runner_in_production(production_env, allow_flag) -> None:
    production_env.setenv("SECUREC_SANDBOX", "dev-unsafe")
    if allow_flag:
        production_env.setenv("SECUREC_ALLOW_UNSAFE_DEV_RUNNER", allow_flag)
    trip = Tripwires(production_env)

    assert entry.main() == 2
    # Refused by the configuration check alone: no sandbox, no loop, no connection.
    assert trip.events == []


def test_the_explicit_switch_alone_is_refused_in_production(production_env) -> None:
    # The sandbox is isolate, but the switch that permits the unsafe runner is set.
    production_env.setenv("SECUREC_ALLOW_UNSAFE_DEV_RUNNER", "1")
    trip = Tripwires(production_env)
    assert entry.main() == 2
    assert trip.events == []


@pytest.mark.parametrize("name", ["Production", "PRODUCTION", "prod", "production ", "staging", "live", ""])
def test_a_misspelt_environment_is_refused_and_never_read_as_not_production(production_env, name: str) -> None:
    # Before this guard existed any name other than exactly "production" switched the
    # production checks off, so "Production" plus the two development settings ran
    # student code without isolation.
    production_env.setenv("SECUREC_ENV", name)
    production_env.setenv("SECUREC_SANDBOX", "dev-unsafe")
    production_env.setenv("SECUREC_ALLOW_UNSAFE_DEV_RUNNER", "1")
    trip = Tripwires(production_env)

    assert any("unknown environment" in problem for problem in WorkerConfig.from_env().problems())
    assert entry.main() == 2
    assert trip.events == []
    with pytest.raises(RuntimeError, match="Refusing to start"):
        create_sandbox(WorkerConfig.from_env())


def test_known_environment_names_are_accepted() -> None:
    for name in ("development", "test"):
        assert WorkerConfig(env=name).problems() == []
    assert WorkerConfig(env="production", worker_token=GOOD_TOKEN, api_url=GOOD_URL).problems() == []


# ----- isolate absent -----------------------------------------------------------


def test_the_default_sandbox_is_isolate(production_env) -> None:
    assert WorkerConfig.from_env().sandbox == "isolate"
    assert WorkerConfig().sandbox == "isolate"
    # An empty value is not a request for the default and certainly not for the development runner.
    production_env.setenv("SECUREC_SANDBOX", "")
    assert WorkerConfig.from_env().problems() == ["unknown sandbox ''"]
    assert entry.main() == 2


def test_entry_point_exits_when_isolate_is_absent_and_does_not_fall_back(production_env, tmp_path) -> None:
    # On Windows the reason is "requires Linux"; on Linux without isolate it is
    # "isolate was not found". Either way: status 2, and nothing else is started.
    production_env.setenv("SECUREC_ISOLATE_PATH", str(tmp_path / "no-such-isolate"))
    trip = Tripwires(production_env)

    assert entry.main() == 2
    assert trip.events == ["create_sandbox"]  # isolate was tried; nothing was substituted, nothing was started


def _as_platform(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Make ``IsolateSandbox`` believe it is on the named kind of system.

    Only ``os.name`` is replaced, and only inside the isolate module, so that
    both sides of its platform check, and the checks that follow it (is isolate
    there, is gcc there), can be exercised on any machine.
    """

    class StandInOs:
        X_OK = os.X_OK
        access = staticmethod(os.access)

    StandInOs.name = name
    monkeypatch.setattr(isolate_module, "os", StandInOs)


def _as_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_platform(monkeypatch, "posix")


def test_isolate_sandbox_refuses_on_a_platform_without_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_platform(monkeypatch, "nt")
    present = sys.executable  # even with "isolate" and "gcc" present, Windows is refused
    with pytest.raises(SandboxError, match="requires Linux"):
        IsolateSandbox(WorkerConfig(isolate_path=present, gcc_path=present))


def test_isolate_sandbox_refuses_when_isolate_or_gcc_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    _as_linux(monkeypatch)
    missing = str(tmp_path / "missing")
    present = sys.executable  # any file this user may execute stands in for an installed program

    with pytest.raises(SandboxError, match="isolate was not found"):
        IsolateSandbox(WorkerConfig(isolate_path=missing, gcc_path=present))
    with pytest.raises(SandboxError, match="gcc was not found"):
        IsolateSandbox(WorkerConfig(isolate_path=present, gcc_path=missing))
    # Control: with both present the same call succeeds, so the refusals above are the checks at work.
    sandbox = IsolateSandbox(WorkerConfig(isolate_path=present, gcc_path=present))
    assert sandbox.info.name == "isolate" and all(sandbox.info.enforces.values())


@pytest.mark.parametrize(
    "config",
    [
        WorkerConfig(env="production", worker_token=GOOD_TOKEN, api_url=GOOD_URL),
        WorkerConfig(env="development"),
        WorkerConfig(env="test"),
        # The switch permits choosing the development runner by name. It is not a fallback.
        WorkerConfig(env="development", allow_unsafe_dev_runner=True),
        WorkerConfig(env="test", allow_unsafe_dev_runner=True),
    ],
    ids=["production", "development", "test", "development+switch", "test+switch"],
)
def test_the_factory_never_substitutes_the_development_runner(monkeypatch: pytest.MonkeyPatch, tmp_path, config) -> None:
    config.isolate_path = str(tmp_path / "no-such-isolate")
    built: list[str] = []
    monkeypatch.setattr(dev_unsafe.DevUnsafeSandbox, "__init__", lambda self, *_a, **_k: built.append("dev-unsafe"))

    assert config.problems() == []
    with pytest.raises(SandboxError):
        create_sandbox(config)
    _as_linux(monkeypatch)
    with pytest.raises(SandboxError, match="isolate was not found"):
        create_sandbox(config)
    assert built == []


def test_the_selftest_command_fails_when_isolate_is_absent(production_env, tmp_path, capsys) -> None:
    # `python -m worker.selftest` is what the operator runs by hand on the host.
    production_env.setenv("SECUREC_ISOLATE_PATH", str(tmp_path / "no-such-isolate"))
    assert selftest.main() == 2
    output = capsys.readouterr().out
    assert "cannot start the sandbox" in output and "probes passed" not in output and "PASS" not in output


# ----- self-test failing --------------------------------------------------------


class Box:
    def __init__(self, owner: Sandbox) -> None:
        self.owner = owner

    def compile(self, source: str, standard: str, limits: dict[str, int]) -> base.CompileResult:
        if self.owner.broken == "compile":
            return base.CompileResult(base.COMPILE_UNAVAILABLE, "The sandbox reported an internal error.")
        return base.CompileResult(base.COMPILE_SUCCESS)

    def run(self, stdin: str, limits: dict[str, int]) -> base.RunResult:
        if self.owner.broken == "run":
            return base.RunResult(base.RUN_UNAVAILABLE, stderr="The sandbox reported an internal error.")
        return base.RunResult(base.RUN_SUCCESS, exit_code=0, stdout="ok\n")

    def kill(self) -> None:
        pass

    def close(self) -> None:
        self.owner.closed += 1
        if self.owner.fail_close:
            raise SandboxError("isolate --cleanup failed: Cannot remove control group")


class Sandbox:
    """A stand-in that claims to isolate, so that only the self-test stands between it and jobs."""

    def __init__(self, fail_open: bool = False, fail_close: bool = False, broken: str = "") -> None:
        self.info = base.SandboxInfo("isolate", "stand-in", dict.fromkeys(
            ("network", "filesystem", "memory", "cpu_time", "wall_time", "processes", "output"), True))
        self.fail_open = fail_open
        self.fail_close = fail_close
        self.broken = broken  # "compile": every compile is a sandbox failure; "run": every run is
        self.closed = 0
        self.events: list[str] = []

    def open(self, slot: int) -> Box:
        self.events.append("open")
        if self.fail_open:
            raise SandboxError("isolate --init failed: Control group root /run/isolate/cgroup does not exist")
        return Box(self)

    def recover(self) -> None:
        self.events.append("recover")


class Server:
    """Records what the worker told the server and whether it asked for work.

    A worker that asks for work at all is told to stop. A test that expects a
    refusal then fails at once, instead of waiting for ever on a worker that
    went on to serve.
    """

    def __init__(self) -> None:
        self.heartbeats: list[tuple[str, bool, dict]] = []
        self.claims = 0
        self.worker: Worker | None = None
        self.order: list[str] = []

    def heartbeat(self, sandbox: str, selftest_passed: bool, info: dict) -> None:
        self.heartbeats.append((sandbox, selftest_passed, info))
        self.order.append("heartbeat")

    def claim(self, wait_seconds: float):
        self.claims += 1
        self.order.append("claim")
        if self.worker is not None:
            self.worker.stop_event.set()
        return None

    def is_cancelled(self, job_id: str) -> bool:
        return False

    def submit_result(self, job_id: str, result: dict) -> bool:
        return True


def _production() -> WorkerConfig:
    return WorkerConfig(env="production", worker_token=GOOD_TOKEN, api_url=GOOD_URL)


def _worker(sandbox: Sandbox, server: Server) -> Worker:
    """A production worker wired to the recording server."""
    worker = Worker(_production(), sandbox, server)
    server.worker = worker
    return worker


def test_a_failed_isolation_probe_means_not_accepted_and_no_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    results = [
        selftest.ProbeResult("hello", False, True, "ok"),
        selftest.ProbeResult("host_file_access", True, False, "boundary breached: 'FS_BREACH'"),
    ]
    monkeypatch.setattr(selftest, "run_probes", lambda *a, **k: results)
    server = Server()
    worker = _worker(Sandbox(), server)

    assert worker.serve() == 2
    assert server.claims == 0
    assert [(name, passed) for name, passed, _ in server.heartbeats] == [("isolate", False)]
    assert server.heartbeats[0][2]["selftest"]["failed"] == ["host_file_access"]
    assert worker.selftest_passed is False


def test_a_failed_functional_probe_also_stops_a_production_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    results = [selftest.ProbeResult("hello", False, False, "did not compile"), selftest.ProbeResult("network_access", True, True, "ok")]
    monkeypatch.setattr(selftest, "run_probes", lambda *a, **k: results)
    server = Server()
    assert _worker(Sandbox(), server).serve() == 2
    assert server.claims == 0 and server.heartbeats[0][1] is False


def test_a_sandbox_that_cannot_open_a_box_fails_every_probe() -> None:
    # The real probes against a sandbox whose every box fails to open, as when
    # isolate is installed but its control group is not set up.
    server = Server()
    sandbox = Sandbox(fail_open=True)
    worker = _worker(sandbox, server)

    assert worker.serve() == 2
    assert server.claims == 0 and server.heartbeats[0][1] is False
    summary = server.heartbeats[0][2]["selftest"]
    assert summary["passed"] is False and len(summary["failed"]) == len(selftest.PROBES) == summary["total"]


@pytest.mark.parametrize("broken", ["compile", "run"])
def test_a_sandbox_that_cannot_run_anything_passes_no_probe_at_all(broken: str) -> None:
    # Boxes open, but isolate fails inside them: every compile, or every run, is reported as a sandbox
    # failure. (On the real host this is what a missing memory controller looks like.) No probe may pass,
    # not even those that expect "this must not compile": a compiler that never ran proves nothing.
    # Before the first real run, compile_time_host_include passed in exactly this situation.
    results = selftest.run_probes(Sandbox(broken=broken))
    assert len(results) == len(selftest.PROBES)
    assert [result.name for result in results if result.passed] == []

    server = Server()
    assert _worker(Sandbox(broken=broken), server).serve() == 2
    assert server.claims == 0 and server.heartbeats[0][1] is False
    assert len(server.heartbeats[0][2]["selftest"]["failed"]) == len(selftest.PROBES)


def test_the_two_compile_probes_pass_only_when_the_compiler_itself_was_what_stopped() -> None:
    probes = {probe.name: probe.check for probe in selftest.PROBES}
    refused = base.CompileResult(base.COMPILE_ERROR, "main.c:1:10: fatal error: /etc/passwd: No such file or directory\n")
    assert probes["compile_time_host_include"](refused, None) is None
    for outcome in (base.COMPILE_UNAVAILABLE, base.COMPILE_TIMEOUT):
        assert probes["compile_time_host_include"](base.CompileResult(outcome, "x"), None) is not None
    leaked = base.CompileResult(base.COMPILE_ERROR, "main.c:1: error: root:x:0:0:root:/root:/bin/bash\n")
    assert "leaked" in probes["compile_time_host_include"](leaked, None)

    out_of_memory = base.CompileResult(base.COMPILE_ERROR, "Compilation exceeded the memory limit.\n")
    assert probes["compile_bomb"](out_of_memory, None) is None
    assert probes["compile_bomb"](base.CompileResult(base.COMPILE_TIMEOUT, "Compilation exceeded the time limit.\n"), None) is None
    # An ordinary compile error is not a limit doing its work, and neither is a sandbox failure.
    assert probes["compile_bomb"](base.CompileResult(base.COMPILE_ERROR, "main.c:3:20: error: macro \"B\" passed 2 arguments\n"), None) is not None
    assert probes["compile_bomb"](base.CompileResult(base.COMPILE_UNAVAILABLE, "The sandbox reported an internal error."), None) is not None
    assert probes["compile_bomb"](base.CompileResult(base.COMPILE_SUCCESS), None) is not None


def test_a_selftest_that_cannot_be_completed_counts_as_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args, **_kwargs):
        raise OSError("isolate vanished while the probes were running")

    monkeypatch.setattr(selftest, "run_probes", broken)
    server = Server()
    worker = _worker(Sandbox(), server)

    assert worker.serve() == 2  # an exit status, not a crash
    assert server.claims == 0 and [h[1] for h in server.heartbeats] == [False]
    assert worker.selftest_summary["failed"] == ["selftest"]


def test_a_box_that_cannot_be_removed_fails_its_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    hello = [probe for probe in selftest.PROBES if probe.name == "hello"]
    monkeypatch.setattr(selftest, "PROBES", hello)

    clean = selftest.run_probes(Sandbox())
    assert [(r.name, r.passed) for r in clean] == [("hello", True)]  # control: the stand-in passes this probe

    dirty = selftest.run_probes(Sandbox(fail_close=True))
    assert [(r.name, r.passed) for r in dirty] == [("hello", False)]
    assert "not cleaned up" in dirty[0].detail

    server = Server()
    assert _worker(Sandbox(fail_close=True), server).serve() == 2
    assert server.claims == 0 and server.heartbeats[0][1] is False


def test_the_unreported_worker_state_is_not_accepted() -> None:
    # Before the self-test has run, a worker object does not claim to have passed it.
    worker = Worker(_production(), Sandbox(), Server())
    assert worker.selftest_passed is False


# ----- start-up order -----------------------------------------------------------


def test_a_healthy_worker_introduces_itself_before_it_asks_for_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server refuses a claim from a worker it has not heard from, so the heartbeat goes first."""
    monkeypatch.setattr(selftest, "run_probes", lambda *a, **k: [selftest.ProbeResult("hello", False, True, "ok")])
    server = Server()
    worker = _worker(Sandbox(), server)
    assert worker.serve() == 0  # the recording server stops the worker at its first claim
    assert server.order[0] == "heartbeat" and "claim" in server.order
    assert server.heartbeats[0][:2] == ("isolate", True)


def test_start_up_resets_the_boxes_before_the_selftest(monkeypatch: pytest.MonkeyPatch) -> None:
    sandbox = Sandbox()

    def probes(_sandbox, slot=0, only_functional=False):
        sandbox.events.append("selftest")
        return [selftest.ProbeResult("hello", False, False, "stop here")]

    monkeypatch.setattr(selftest, "run_probes", probes)
    assert _worker(sandbox, Server()).serve() == 2
    assert sandbox.events == ["recover", "selftest"]


def test_a_failed_reset_does_not_replace_or_skip_the_selftest(monkeypatch: pytest.MonkeyPatch) -> None:
    sandbox = Sandbox()

    def cannot_reset() -> None:
        sandbox.events.append("recover")
        raise SandboxError("could not reset the boxes left by an earlier worker: box 0: busy")

    def probes(_sandbox, slot=0, only_functional=False):
        sandbox.events.append("selftest")
        return [selftest.ProbeResult("hello", False, False, "could not open a box")]

    monkeypatch.setattr(sandbox, "recover", cannot_reset)
    monkeypatch.setattr(selftest, "run_probes", probes)
    server = Server()
    assert _worker(sandbox, server).serve() == 2
    assert sandbox.events == ["recover", "selftest"] and server.claims == 0
