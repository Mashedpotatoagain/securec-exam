"""The demonstration question bank is internally consistent.

Every reference solution is compiled with the examination's fixed command and
run against every sample and hidden test case of its question. This guards the
sample data: a wrong expected output would make the practice examination
unfair and the demonstration misleading.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.jobs import outputs_match
from worker.sandbox import base

SAMPLE_DATA = Path(__file__).resolve().parents[2] / "sample-data"
EXAM = json.loads((SAMPLE_DATA / "practice_exam.json").read_text(encoding="utf-8"))


def test_question_bank_covers_the_required_topics() -> None:
    topics = [q["topic"] for q in EXAM["questions"]]
    assert topics == ["Conditional statements", "Loops", "Arrays", "Functions", "Strings"]
    for question in EXAM["questions"]:
        assert len(question["samples"]) >= 2 and len(question["hidden"]) >= 5
        assert question["starter_code"].strip() and question["marks"] > 0


@pytest.mark.parametrize("question", EXAM["questions"], ids=[q["title"] for q in EXAM["questions"]])
def test_reference_solution_passes_every_test_case(sandbox, question: dict) -> None:
    source = (SAMPLE_DATA / "reference_solutions" / question["solution_file"]).read_text(encoding="utf-8")
    limits = base.normalise_limits({"compile_timeout_ms": 30_000})
    box = sandbox.open(0)
    try:
        compiled = box.compile(source, EXAM["examination"]["compiler_standard"], limits)
        assert compiled.outcome == base.COMPILE_SUCCESS, compiled.diagnostics  # no warnings under -Wall -Wextra
        for case in question["samples"] + question["hidden"]:
            run = box.run(case["stdin"], limits)
            assert run.outcome == base.RUN_SUCCESS, (case["stdin"], run.outcome, run.stderr)
            assert outputs_match(run.stdout, case["expected_stdout"], "WHITESPACE_NORMALIZED"), (
                f"input {case['stdin']!r}: expected {case['expected_stdout']!r}, got {run.stdout!r}"
            )
    finally:
        box.close()


@pytest.mark.parametrize("question", EXAM["questions"], ids=[q["title"] for q in EXAM["questions"]])
def test_starter_code_compiles_but_does_not_already_solve_the_question(sandbox, question: dict) -> None:
    limits = base.normalise_limits({"compile_timeout_ms": 30_000})
    box = sandbox.open(0)
    try:
        compiled = box.compile(question["starter_code"], "c17", limits)
        assert compiled.ok, compiled.diagnostics
        passed = 0
        for case in question["hidden"]:
            run = box.run(case["stdin"], limits)
            passed += run.outcome == base.RUN_SUCCESS and outputs_match(run.stdout, case["expected_stdout"], "WHITESPACE_NORMALIZED")
        assert passed == 0, "the starter code already passes hidden cases"
    finally:
        box.close()
