"""Real compile-and-run tests using the development runner.

These exercise the pipeline (fixed compile command, standard input, output
capture, limits and outcome classification) with a real C compiler. They do NOT
test isolation: the development runner has none. Isolation is covered by the
probes in ``worker.selftest``, which must be run on a Linux host with isolate.
"""

from __future__ import annotations

import threading
import time

import pytest

from worker import selftest
from worker.sandbox import base
from worker.sandbox.dev_unsafe import DevUnsafeSandbox
from worker.scheduler.runner import process_job

pytestmark = pytest.mark.compiler


def _run(sandbox: DevUnsafeSandbox, limits: dict, source: str, stdin: str = "", standard: str = "c17"):
    box = sandbox.open(0)
    try:
        compiled = box.compile(source, standard, limits)
        return compiled, (box.run(stdin, limits) if compiled.ok else None)
    finally:
        box.close()


def test_hello_world(dev_sandbox, limits) -> None:
    compiled, run = _run(dev_sandbox, limits, '#include <stdio.h>\nint main(void){printf("Hello, exam!\\n");return 0;}\n')
    assert compiled.outcome == base.COMPILE_SUCCESS and compiled.warning_count == 0
    assert run.outcome == base.RUN_SUCCESS and run.stdout == "Hello, exam!\n" and run.exit_code == 0


def test_standard_input_with_scanf_fgets_and_getchar(dev_sandbox, limits) -> None:
    source = (
        '#include <stdio.h>\n#include <string.h>\nint main(void){int n;long sum=0;char name[32];'
        'if(scanf("%d",&n)!=1)return 1;for(int i=0;i<n;i++){int v;if(scanf("%d",&v)!=1)return 2;sum+=v;}'
        'getchar();if(!fgets(name,sizeof name,stdin))return 3;name[strcspn(name,"\\n")]=0;'
        'int c=getchar();printf("%ld %s %c\\n",sum,name,c);return 0;}\n'
    )
    compiled, run = _run(dev_sandbox, limits, source, "4\n10 20 30 40\nAda Lovelace\nX\n")
    assert compiled.ok, compiled.diagnostics
    assert run.outcome == base.RUN_SUCCESS and run.stdout == "100 Ada Lovelace X\n"


def test_empty_stdin_reaches_eof_instead_of_blocking(dev_sandbox, limits) -> None:
    source = '#include <stdio.h>\nint main(void){int x;if(scanf("%d",&x)!=1){puts("no input");return 0;}return 1;}\n'
    _, run = _run(dev_sandbox, limits, source, "")
    assert run.outcome == base.RUN_SUCCESS and run.stdout == "no input\n" and run.wall_time_ms < 3000


@pytest.mark.parametrize("standard", ["c99", "c11", "c17"])
def test_each_supported_standard_compiles(dev_sandbox, limits, standard: str) -> None:
    source = '#include <stdio.h>\nint main(void){for(int i=0;i<3;i++)printf("%d",i);printf("\\n");return 0;}\n'
    compiled, run = _run(dev_sandbox, limits, source, standard=standard)
    assert compiled.ok and run.stdout == "012\n"


def test_standard_is_enforced_by_the_compiler(dev_sandbox, limits) -> None:
    # _Static_assert arrived in C11; under -std=c99 with -Wall -Wextra it still parses as an
    # extension, so use a construct C99 rejects outright: a C11 generic selection is accepted
    # by compilers as an extension too. The reliable check is the predefined version macro.
    source = '#include <stdio.h>\nint main(void){printf("%ld\\n",(long)__STDC_VERSION__);return 0;}\n'
    versions = {standard: _run(dev_sandbox, limits, source, standard=standard)[1].stdout.strip() for standard in ("c99", "c11", "c17")}
    assert versions == {"c99": "199901", "c11": "201112", "c17": "201710"}


def test_compile_error_reports_line_and_message(dev_sandbox, limits) -> None:
    compiled, run = _run(dev_sandbox, limits, "#include <stdio.h>\nint main(void){\n    printf(\"hi\")\n    return 0;\n}\n")
    assert compiled.outcome == base.COMPILE_ERROR and run is None
    assert "main.c:3" in compiled.diagnostics and "error" in compiled.diagnostics
    # Host paths of the build directory are removed from diagnostics.
    assert "securec-dev-box" not in compiled.diagnostics


def test_warnings_are_counted_but_the_program_still_runs(dev_sandbox, limits) -> None:
    compiled, run = _run(dev_sandbox, limits, '#include <stdio.h>\nint main(void){int unused;puts("ran");return 0;}\n')
    assert compiled.outcome == base.COMPILE_WARNINGS and compiled.warning_count >= 1
    assert "warning" in compiled.diagnostics and run.stdout == "ran\n"


def test_math_library_is_linked(dev_sandbox, limits) -> None:
    source = '#include <stdio.h>\n#include <math.h>\nint main(void){double x;scanf("%lf",&x);printf("%.3f\\n",sqrt(x));return 0;}\n'
    compiled, run = _run(dev_sandbox, limits, source, "2")
    assert compiled.ok, compiled.diagnostics
    assert run.stdout == "1.414\n"


def test_nonzero_exit_is_a_runtime_error(dev_sandbox, limits) -> None:
    _, run = _run(dev_sandbox, limits, "int main(void){return 7;}\n")
    assert run.outcome == base.RUN_RUNTIME_ERROR and run.exit_code == 7


def test_segmentation_fault_is_identified(dev_sandbox, limits) -> None:
    _, run = _run(dev_sandbox, limits, "int main(void){volatile int *p=0;*p=42;return 0;}\n")
    assert run.outcome == base.RUN_SEGFAULT and "Segmentation fault" in run.stderr


def test_infinite_loop_hits_the_time_limit(dev_sandbox) -> None:
    limits = base.normalise_limits({"compile_timeout_ms": 30_000, "wall_time_ms": 1000, "cpu_time_ms": 500})
    started = time.monotonic()
    _, run = _run(dev_sandbox, limits, "int main(void){volatile unsigned long i=0;for(;;)i++;}\n")
    assert run.outcome == base.RUN_TLE
    assert time.monotonic() - started < 20  # the process was killed, not waited for


def test_blocking_on_input_that_never_comes_is_bounded(dev_sandbox) -> None:
    # Standard input is closed after the provided text, so reads see EOF; a program
    # that sleeps instead is stopped by the wall-clock limit.
    limits = base.normalise_limits({"compile_timeout_ms": 30_000, "wall_time_ms": 1000})
    source = "#include <stdio.h>\nint main(void){for(;;){int c=getchar();(void)c;}}\n"
    _, run = _run(dev_sandbox, limits, source, "abc")
    assert run.outcome == base.RUN_TLE


def test_output_flood_is_cut_off(dev_sandbox) -> None:
    limits = base.normalise_limits({"compile_timeout_ms": 30_000, "max_output_bytes": 8192, "wall_time_ms": 5000})
    source = '#include <stdio.h>\nint main(void){for(;;)puts("0123456789012345678901234567890123456789");}\n'
    _, run = _run(dev_sandbox, limits, source)
    assert run.outcome == base.RUN_OLE and run.output_truncated
    assert len(run.stdout.encode()) <= 8192


def test_stderr_is_captured_separately(dev_sandbox, limits) -> None:
    source = '#include <stdio.h>\nint main(void){fprintf(stderr,"to err\\n");printf("to out\\n");return 0;}\n'
    _, run = _run(dev_sandbox, limits, source)
    assert (run.stdout, run.stderr) == ("to out\n", "to err\n")


def test_worker_environment_is_not_passed_to_programs(dev_sandbox, limits, monkeypatch) -> None:
    monkeypatch.setenv("SECUREC_WORKER_TOKEN", "super-secret-token")
    source = '#include <stdio.h>\n#include <stdlib.h>\nint main(void){puts(getenv("SECUREC_WORKER_TOKEN")?"LEAKED":"absent");return 0;}\n'
    _, run = _run(dev_sandbox, limits, source)
    assert run.stdout == "absent\n"


def test_each_box_is_separate_and_removed_afterwards(dev_sandbox, limits) -> None:
    import os

    first, second = dev_sandbox.open(0), dev_sandbox.open(0)
    assert first._dir != second._dir
    first.compile("int main(void){return 0;}\n", "c17", limits)
    assert os.listdir(second._dir) == []  # nothing from the first box is visible in the second
    paths = (first._dir, second._dir)
    first.close()
    second.close()
    assert not any(os.path.exists(p) for p in paths)


def test_functional_selftest_probes_pass(dev_sandbox) -> None:
    results = selftest.run_probes(dev_sandbox, only_functional=True)
    assert [r.name for r in results if not r.passed] == [], [(r.name, r.detail) for r in results if not r.passed]
    assert len(results) >= 8 and not any(r.isolation for r in results)


def test_full_job_with_test_cases(dev_sandbox) -> None:
    job = {
        "job_id": "j", "kind": "EVALUATE", "standard": "c17", "limits": {"compile_timeout_ms": 30_000},
        "source": '#include <stdio.h>\nint main(void){int a,b;scanf("%d %d",&a,&b);printf("%d\\n",a+b);return 0;}\n',
        "runs": [{"run_id": "t1", "stdin": "1 2\n"}, {"run_id": "t2", "stdin": "40 2\n"}, {"run_id": "t3", "stdin": "-5 5\n"}],
    }
    result = process_job(dev_sandbox, 0, job)
    assert result["compile"]["outcome"] == "SUCCESS"
    assert [(r["run_id"], r["outcome"], r["stdout"]) for r in result["runs"]] == [
        ("t1", "SUCCESS", "3\n"), ("t2", "SUCCESS", "42\n"), ("t3", "SUCCESS", "0\n"),
    ]


def test_stop_execution_cancels_a_running_program(dev_sandbox) -> None:
    job = {"job_id": "j", "kind": "RUN", "standard": "c17",
           "limits": {"compile_timeout_ms": 30_000, "wall_time_ms": 15_000, "cpu_time_ms": 10_000},
           "source": "int main(void){volatile unsigned long i=0;for(;;)i++;}\n", "runs": [{"run_id": "custom", "stdin": ""}]}
    cancel = threading.Event()
    # Cancel once the program is certainly running (compilation comes first).
    watcher_started = time.monotonic()

    def is_cancelled() -> bool:
        return cancel.is_set()

    def trigger() -> None:
        time.sleep(4)
        cancel.set()

    threading.Thread(target=trigger, daemon=True).start()
    result = process_job(dev_sandbox, 0, job, is_cancelled)
    elapsed = time.monotonic() - watcher_started
    assert result.get("cancelled") is True and result["runs"][0]["outcome"] == "CANCELLED"
    assert elapsed < 13, "the program was not stopped before its time limit"
