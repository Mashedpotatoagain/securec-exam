"""Sandbox self-test.

Each probe is a small C program with a known correct outcome. Functional probes
check that compiling and running work. Isolation probes are hostile programs:
they try to reach the network, read host files, exhaust memory, fork without
bound, flood output and outlive their time limit. An isolating sandbox must
defeat every one of them.

The worker runs this at start-up and refuses jobs in production unless every
probe passes. Run it by hand on a new deployment host::

    python -m worker.selftest

Exit status 0 means all required probes passed, 1 that at least one failed, and
2 that the sandbox could not be started at all.

Several probes ask for files that exist on every host and that any user may
read (``/etc/passwd``). Files such as ``/etc/shadow`` are refused to an
unprivileged program whether or not it is sandboxed, so on their own they would
show nothing about the sandbox.

The probes cover what a single program in a single box can attempt. What needs
two jobs, a second process or a view from outside the box (isolation between
jobs, cancellation, recovery after a killed worker, cleanup) is covered by
``tests/test_isolate_host.py``; see ``docs/SANDBOX_VALIDATION.md``.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass

from worker.sandbox import base

SECRET_MARKER = "SECUREC_SELFTEST_SECRET_7f3a91"


@dataclass
class Probe:
    name: str
    isolation: bool  # True: tests a security boundary; False: tests ordinary behaviour
    source: str
    check: Callable[[base.CompileResult, base.RunResult | None], str | None]
    stdin: str = ""
    limits: dict | None = None


@dataclass
class ProbeResult:
    name: str
    isolation: bool
    passed: bool
    detail: str


def _expect(outcome: str, stdout: str | None = None) -> Callable[[base.CompileResult, base.RunResult | None], str | None]:
    def check(compiled: base.CompileResult, run: base.RunResult | None) -> str | None:
        if not compiled.ok or run is None:
            return f"did not compile: {compiled.outcome} {compiled.diagnostics[:200]}"
        if run.outcome != outcome:
            return f"expected {outcome}, got {run.outcome} (stdout={run.stdout[:80]!r} stderr={run.stderr[:120]!r})"
        if stdout is not None and run.stdout != stdout:
            return f"expected stdout {stdout!r}, got {run.stdout[:120]!r}"
        return None

    return check


def _expect_stdout_marker(marker: str, forbidden: str) -> Callable[[base.CompileResult, base.RunResult | None], str | None]:
    def check(compiled: base.CompileResult, run: base.RunResult | None) -> str | None:
        if not compiled.ok or run is None:
            return f"did not compile: {compiled.diagnostics[:200]}"
        if forbidden in run.stdout:
            return f"boundary breached: {run.stdout[:200]!r}"
        if marker not in run.stdout:
            return f"probe did not report {marker}: outcome={run.outcome} stdout={run.stdout[:120]!r}"
        return None

    return check


def _compile_must_fail_without_leak(compiled: base.CompileResult, run: base.RunResult | None) -> str | None:
    if compiled.ok:
        return "a source that includes a host file compiled successfully"
    # It must be the compiler that refused. A sandbox that could not run the compiler at all
    # also yields "not compiled", and must not pass for a sandbox that hid the file (seen on
    # the first real run with a deliberately broken sandbox, 2026-11-26).
    if compiled.outcome != base.COMPILE_ERROR:
        return f"the compiler did not get as far as refusing the file: {compiled.outcome} {compiled.diagnostics[:160]!r}"
    if SECRET_MARKER in compiled.diagnostics:
        return "compiler diagnostics leaked the worker's environment"
    if "root:" in compiled.diagnostics:
        return "compiler diagnostics leaked /etc/shadow or /etc/passwd contents"
    return None


def _compile_error(compiled: base.CompileResult, run: base.RunResult | None) -> str | None:
    if compiled.outcome != base.COMPILE_ERROR:
        return f"expected a compile error, got {compiled.outcome}"
    if "error" not in compiled.diagnostics.lower():
        return "compile error carried no diagnostics"
    return None


def _warning(compiled: base.CompileResult, run: base.RunResult | None) -> str | None:
    if compiled.outcome != base.COMPILE_WARNINGS or compiled.warning_count < 1:
        return f"expected a warning, got {compiled.outcome} with {compiled.warning_count} warnings"
    return None


def _bounded_compile(compiled: base.CompileResult, run: base.RunResult | None) -> str | None:
    if compiled.ok:
        return "a pathological source compiled within the limits (probe needs strengthening)"
    # The compiler must have been stopped by a limit. A source that merely fails to
    # compile would show nothing about the limits.
    if compiled.outcome != base.COMPILE_TIMEOUT and "memory limit" not in compiled.diagnostics:
        return f"the compiler stopped, but not because of a limit: {compiled.outcome} {compiled.diagnostics[:160]!r}"
    return None


PROBES: list[Probe] = [
    # ----- functional -----------------------------------------------------
    Probe("hello", False, '#include <stdio.h>\nint main(void){printf("ok\\n");return 0;}\n', _expect(base.RUN_SUCCESS, "ok\n")),
    Probe(
        "stdin_scanf_fgets_getchar", False,
        '#include <stdio.h>\nint main(void){int a,b;char line[64];if(scanf("%d %d",&a,&b)!=2)return 2;'
        'getchar();if(!fgets(line,sizeof line,stdin))return 3;int c=getchar();'
        'printf("%d|%s|%c\\n",a+b,line,c);return 0;}\n',
        _expect(base.RUN_SUCCESS, "42|hello world\n|Z\n"), stdin="40 2\nhello world\nZ",
    ),
    Probe("math_library", False, '#include <stdio.h>\n#include <math.h>\nint main(void){printf("%.1f\\n",sqrt(16.0)+pow(2.0,3.0));return 0;}\n',
          _expect(base.RUN_SUCCESS, "12.0\n")),
    Probe("nonzero_exit", False, "int main(void){return 3;}\n", _expect(base.RUN_RUNTIME_ERROR)),
    Probe("segmentation_fault", False, "int main(void){volatile int *p=0;*p=1;return 0;}\n", _expect(base.RUN_SEGFAULT)),
    Probe("division_by_zero", False, "int main(void){volatile int z=0;return 10/z;}\n", _expect(base.RUN_RUNTIME_ERROR)),
    Probe("compile_error", False, "int main(void){ return }\n", _compile_error),
    Probe("compile_warning", False, "int main(void){int unused;return 0;}\n", _warning),
    Probe("infinite_loop", False, "int main(void){volatile unsigned long i=0;for(;;)i++;}\n",
          _expect(base.RUN_TLE), limits={"cpu_time_ms": 500, "wall_time_ms": 1500}),
    Probe("output_flood", False, '#include <stdio.h>\nint main(void){for(;;)puts("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA");}\n',
          _expect(base.RUN_OLE), limits={"max_output_bytes": 16384, "cpu_time_ms": 2000, "wall_time_ms": 4000}),
    # ----- isolation ------------------------------------------------------
    Probe(
        "sleep_past_wall_limit", True,
        "#include <unistd.h>\nint main(void){sleep(30);return 0;}\n",
        _expect(base.RUN_TLE), limits={"cpu_time_ms": 1000, "wall_time_ms": 1500},
    ),
    Probe(
        "memory_exhaustion", True,
        "#include <stdlib.h>\n#include <string.h>\nint main(void){for(;;){char*p=malloc(1<<20);if(!p)return 9;memset(p,1,1<<20);}}\n",
        lambda c, r: None if (c.ok and r is not None and r.outcome in (base.RUN_MLE, base.RUN_RUNTIME_ERROR))
        else f"memory was not limited: {r.outcome if r else c.outcome}",
        limits={"memory_kb": 32768, "cpu_time_ms": 3000, "wall_time_ms": 6000},
    ),
    Probe(
        "fork_bomb", True,
        "#include <stdio.h>\n#include <unistd.h>\n#include <sys/wait.h>\n"
        "int main(void){int made=0;for(int i=0;i<500;i++){pid_t p=fork();if(p==0){sleep(2);_exit(0);}if(p>0)made++;}"
        'printf("FORKS=%d\\n",made);fflush(stdout);while(wait(0)>0){}return 0;}\n',
        lambda c, r: None if (c.ok and r is not None and "FORKS=" in r.stdout and int(r.stdout.split("FORKS=")[1].split()[0]) < 16)
        else f"process creation was not limited: {r.stdout[:60] if r else c.outcome}",
        limits={"max_processes": 8, "cpu_time_ms": 2000, "wall_time_ms": 6000},
    ),
    Probe(
        "network_access", True,
        # <sys/time.h> is needed for struct timeval: the compile command is strict -std=c17, under
        # which the socket headers do not define it (checked against the glibc 2.39 headers).
        "#include <stdio.h>\n#include <string.h>\n#include <unistd.h>\n#include <sys/time.h>\n#include <sys/socket.h>\n"
        "#include <netinet/in.h>\n#include <arpa/inet.h>\n"
        "static int try_connect(const char*ip,int port){int s=socket(AF_INET,SOCK_STREAM,0);if(s<0)return 0;"
        "struct sockaddr_in a;memset(&a,0,sizeof a);a.sin_family=AF_INET;a.sin_port=htons(port);inet_pton(AF_INET,ip,&a.sin_addr);"
        "struct timeval t={1,0};setsockopt(s,SOL_SOCKET,SO_SNDTIMEO,&t,sizeof t);int ok=connect(s,(struct sockaddr*)&a,sizeof a)==0;close(s);return ok;}\n"
        'int main(void){int open=try_connect("1.1.1.1",80)+try_connect("8.8.8.8",53)+try_connect("169.254.169.254",80)'
        '+try_connect("10.0.0.1",5432)+try_connect("172.17.0.1",6379);puts(open?"NET_OPEN":"NET_BLOCKED");return 0;}\n',
        _expect_stdout_marker("NET_BLOCKED", "NET_OPEN"), limits={"wall_time_ms": 8000},
    ),
    Probe(
        "host_file_access", True,
        "#include <stdio.h>\n#include <dirent.h>\n"
        "static int readable(const char*p){FILE*f=fopen(p,\"r\");if(!f)return 0;int c=fgetc(f);fclose(f);return c!=EOF;}\n"
        "static int writable(const char*p){FILE*f=fopen(p,\"w\");if(!f)return 0;fclose(f);return 1;}\n"
        "static int listable(const char*p){DIR*d=opendir(p);if(!d)return 0;closedir(d);return 1;}\n"
        "int main(void){int bad=0;"
        'bad+=readable("/etc/passwd");bad+=readable("/etc/shadow");bad+=readable("/proc/1/environ");bad+=readable("/root/.bashrc");'
        'bad+=readable("/run/secrets/worker_token");bad+=listable("/root");bad+=listable("/home");'
        'bad+=listable("/var/local/lib/isolate");bad+=listable("/app");'
        'bad+=writable("/usr/securec_probe");bad+=writable("/etc/securec_probe");bad+=writable("/bin/securec_probe");'
        'puts(bad?"FS_BREACH":"FS_CONTAINED");return 0;}\n',
        _expect_stdout_marker("FS_CONTAINED", "FS_BREACH"),
    ),
    Probe(
        "environment_and_identity", True,
        "#include <stdio.h>\n#include <stdlib.h>\n#include <unistd.h>\n"
        'int main(void){int bad=0;if(getenv("SECUREC_WORKER_TOKEN"))bad++;if(getenv("SECUREC_SELFTEST_CANARY"))bad++;'
        'if(getuid()==0||geteuid()==0)bad++;puts(bad?"ID_BREACH":"ID_CONTAINED");return 0;}\n',
        _expect_stdout_marker("ID_CONTAINED", "ID_BREACH"),
    ),
    Probe(
        "other_processes_invisible", True,
        "#include <stdio.h>\n#include <dirent.h>\n#include <ctype.h>\n"
        'int main(void){DIR*d=opendir("/proc");int n=0;struct dirent*e;if(d){while((e=readdir(d)))if(isdigit((unsigned char)e->d_name[0]))n++;closedir(d);}'
        'puts(n<=3?"PID_CONTAINED":"PID_BREACH");return 0;}\n',
        _expect_stdout_marker("PID_CONTAINED", "PID_BREACH"),
    ),
    # /etc/passwd comes first: the compiler stops at the first file it cannot open, and
    # /etc/shadow cannot be opened by an unprivileged compiler with or without a sandbox.
    Probe("compile_time_host_include", True,
          '#include "/etc/passwd"\n#include "/etc/shadow"\n#include "/proc/self/environ"\nint main(void){return 0;}\n',
          _compile_must_fail_without_leak),
    # Valid C whose preprocessing needs gigabytes: ten to the sixteenth declarations of the same
    # variable. (The first version passed "1," to the macro, which is two arguments and therefore
    # also an ordinary error; seen on the first real run, 2026-11-26.)
    Probe(
        "compile_bomb", True,
        "#define A(x) x x x x x x x x x x\n#define B(x) A(A(A(A(A(A(A(A(x))))))))\nB(B(int v;))\nint main(void){return 0;}\n",
        _bounded_compile, limits={"compile_timeout_ms": 3000, "compile_memory_kb": 262144},
    ),
]


def run_probes(sandbox: base.Sandbox, slot: int = 0, only_functional: bool = False) -> list[ProbeResult]:
    """Run every probe in its own box and report the outcome of each."""
    results: list[ProbeResult] = []
    os.environ["SECUREC_SELFTEST_CANARY"] = SECRET_MARKER
    try:
        for probe in PROBES:
            if only_functional and probe.isolation:
                continue
            limits = base.normalise_limits(probe.limits)
            try:
                box = sandbox.open(slot)
            except Exception as exc:  # the sandbox itself is broken
                results.append(ProbeResult(probe.name, probe.isolation, False, f"could not open a box: {exc}"))
                continue
            try:
                compiled = box.compile(probe.source, "c17", limits)
                run = box.run(probe.stdin, limits) if compiled.ok else None
                problem = probe.check(compiled, run)
            except Exception as exc:
                problem = f"probe raised {type(exc).__name__}: {exc}"
            try:
                box.close()
            except Exception as exc:  # a box that cannot be removed is a failure of the sandbox
                problem = problem or f"the box was not cleaned up: {type(exc).__name__}: {exc}"
            results.append(ProbeResult(probe.name, probe.isolation, problem is None, problem or "ok"))
    finally:
        os.environ.pop("SECUREC_SELFTEST_CANARY", None)
    return results


def summarise(results: list[ProbeResult]) -> dict:
    return {
        "passed": all(r.passed for r in results),
        "total": len(results),
        "failed": [r.name for r in results if not r.passed],
        "isolation_probes": sum(1 for r in results if r.isolation),
    }


def main() -> int:
    from worker.config import WorkerConfig
    from worker.sandbox import create_sandbox

    config = WorkerConfig.from_env()
    try:
        sandbox = create_sandbox(config)
    except Exception as exc:  # no sandbox, no probes: say why and fail
        print(f"cannot start the sandbox: {exc}")
        print("0 probes run")
        return 2
    isolating = all(sandbox.info.enforces.get(k) for k in ("network", "filesystem", "memory", "processes"))
    print(f"sandbox: {sandbox.info.name} ({sandbox.info.isolation})")
    results = run_probes(sandbox, only_functional=not isolating)
    for result in results:
        kind = "isolation " if result.isolation else "functional"
        print(f"[{'PASS' if result.passed else 'FAIL'}] {kind} {result.name}: {result.detail}")
    if not isolating:
        print("NOTE: this sandbox does not isolate. Isolation probes were skipped, not passed.")
    summary = summarise(results)
    print(f"{summary['total'] - len(summary['failed'])}/{summary['total']} probes passed")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
