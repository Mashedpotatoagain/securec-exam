"""Backend and worker together: a student's C program is really compiled and run.

Path under test: student API -> revision saved -> job row -> worker claims over
the internal API -> compiler and program run -> result posted -> server compares
against test cases -> student and staff views.
"""

from __future__ import annotations

SUM = (
    '#include <stdio.h>\n'
    'int main(void) {\n'
    '    int a, b;\n'
    '    if (scanf("%d %d", &a, &b) != 2) return 1;\n'
    '    printf("%d\\n", a + b);\n'
    '    return 0;\n'
    '}\n'
)
WRONG = SUM.replace("a + b", "a - b")
BROKEN = '#include <stdio.h>\nint main(void) {\n    printf("oops")\n    return 0;\n}\n'
GREETER = (
    '#include <stdio.h>\n#include <string.h>\n'
    'int main(void) {\n'
    '    char name[64];\n'
    '    if (!fgets(name, sizeof name, stdin)) return 1;\n'
    '    name[strcspn(name, "\\n")] = 0;\n'
    '    int c, extra = 0;\n'
    '    while ((c = getchar()) != EOF) extra++;\n'
    '    printf("Hello, %s! (%d more bytes)\\n", name, extra);\n'
    '    return 0;\n'
    '}\n'
)


def _execute(student, live_worker, path: str, body: dict) -> dict:
    response = student.post(path, body)
    assert response.status_code == 202, response.text
    job_id = response.json()["data"]["job_id"]
    assert live_worker.run_pending() == 1
    return student.get(f"/jobs/{job_id}").json()["data"]


def test_student_runs_a_program_with_custom_standard_input(world, live_worker) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    done = _execute(student, live_worker, "/run", {
        "session_id": student.session_id, "question_id": question, "source": GREETER,
        "revision_no": student.next_revision(question), "stdin": "Grace Hopper\nabc",
    })
    assert done["status"] == "COMPLETED" and done["compile"]["outcome"] == "SUCCESS"
    result = done["results"][0]
    assert result["outcome"] == "SUCCESS" and result["stdout"] == "Hello, Grace Hopper! (3 more bytes)\n"
    assert result["exit_code"] == 0 and result["wall_time_ms"] is not None
    # Compiling saved the code first.
    saved = student.get(f"/sessions/{student.session_id}/revisions/latest").json()["data"]
    assert saved[0]["source"] == GREETER


def test_sample_tests_are_judged_by_the_server(world, live_worker) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    body = {"session_id": student.session_id, "question_id": question, "mode": "SAMPLES"}

    correct = _execute(student, live_worker, "/run", {**body, "source": SUM, "revision_no": student.next_revision(question)})
    assert [(r["passed"], r["stdout"], r["expected_stdout"]) for r in correct["results"]] == [(True, "3\n", "3\n")]

    wrong = _execute(student, live_worker, "/run", {**body, "source": WRONG, "revision_no": student.next_revision(question)})
    assert [(r["passed"], r["stdout"]) for r in wrong["results"]] == [(False, "-1\n")]
    row = world.instructor.get(f"/exams/{world.exam_id}/monitor").json()["data"][0]
    assert (row["compile_count"], row["compile_error_count"], row["run_success_count"]) == (2, 0, 2)


def test_compile_errors_reach_the_student_with_line_numbers(world, live_worker) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    done = _execute(student, live_worker, "/compile", {
        "session_id": student.session_id, "question_id": question, "source": BROKEN,
        "revision_no": student.next_revision(question),
    })
    assert done["compile"]["outcome"] == "ERROR" and done["results"] == []
    assert "main.c:3" in done["compile"]["diagnostics"] and "error" in done["compile"]["diagnostics"]
    row = world.instructor.get(f"/exams/{world.exam_id}/monitor").json()["data"][0]
    assert row["compile_error_count"] == 1


def test_runtime_failures_are_reported_distinctly(world, live_worker) -> None:
    student = world.active_student()
    world.instructor.put(f"/exams/{world.exam_id}/policy", {"limits": {"wall_time_ms": 1500, "cpu_time_ms": 1000}})
    question = world.paper(student)[0]["id"]
    programs = {
        "SEGMENTATION_FAULT": "int main(void){volatile int *p=0;*p=1;return 0;}\n",
        "RUNTIME_ERROR": "int main(void){return 4;}\n",
        "TIME_LIMIT_EXCEEDED": "int main(void){volatile unsigned long i=0;for(;;)i++;}\n",
    }
    for expected, source in programs.items():
        done = _execute(student, live_worker, "/run", {
            "session_id": student.session_id, "question_id": question, "source": source,
            "revision_no": student.next_revision(question), "stdin": "",
        })
        assert done["results"][0]["outcome"] == expected, (expected, done)


def test_submission_is_evaluated_against_hidden_cases(world, live_worker) -> None:
    world.ready_exam(questions=2)
    good, poor = world.active_student("CS001"), world.enter("CS002")
    for student, first_answer in ((good, SUM), (poor, WRONG)):
        q1, q2 = (q["id"] for q in world.paper(student))
        assert student.submit({q1: first_answer, q2: BROKEN}).status_code == 200
    assert live_worker.run_pending() == 4  # two files per student

    rows = {(r["roll_number"], r["question"]): r for r in world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"]}
    assert (rows["CS001", "Q1"]["compile_status"], rows["CS001", "Q1"]["tests_passed"], rows["CS001", "Q1"]["tests_total"]) == ("SUCCESS", 2, 2)
    assert (rows["CS002", "Q1"]["compile_status"], rows["CS002", "Q1"]["tests_passed"]) == ("SUCCESS", 0)
    assert rows["CS001", "Q2"]["compile_status"] == "ERROR" and rows["CS001", "Q2"]["tests_passed"] is None

    # Staff see per-test verdicts, including hidden cases; students see none of it.
    viewed = world.instructor.get(f"/submission-files/{rows['CS001', 'Q1']['file_id']}").json()["data"]
    assert [(r["hidden"], r["passed"]) for r in viewed["evaluation"]["results"]] == [(False, True), (True, True)]
    receipt_text = good.get(f"/sessions/{good.session_id}/receipt").text
    assert "tests_passed" not in receipt_text and "40 2" not in receipt_text


def test_preflight_reports_the_compiler_service_as_available(world, live_worker) -> None:
    world.ready_exam()
    student = world.student("CS001")
    world.join(student)
    checks = world.preflight(student).json()["data"]["checks"]
    compiler = next(c for c in checks if c["key"] == "compiler_service")
    assert compiler["status"] == "SUPPORTED_ACTIVE" and "1 worker" in compiler["detail"]
    workers = world.instructor.get(f"/exams/{world.exam_id}/workers").json()["data"]["workers"]
    assert workers[0]["worker_id"] == "integration-worker" and workers[0]["sandbox"] == "dev-unsafe" and workers[0]["alive"]
