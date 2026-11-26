"""Administration commands and the demonstration data set."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import cli
from app.core.config import get_settings
from app.db import session_factory
from app.models import Examination, ExaminationCandidate, ExaminationQuestion, TestCase, User
from tests.helpers import API, token_id


@pytest.fixture
def demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "demo_mode", True)


def _login(client, email: str, password: str):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def test_seed_creates_the_specified_demonstration_set(client, demo_mode) -> None:
    assert cli.main(["seed-demo"]) == 0
    with session_factory()() as db:
        users = db.query(User).all()
        roles = [next(iter(u.role_names)) for u in users]
        assert roles.count("system_admin") == 1 and roles.count("instructor") == 1
        assert roles.count("invigilator") == 2 and roles.count("teaching_assistant") == 2
        assert roles.count("student") == 20
        exam = db.query(Examination).one()
        assert exam.name == "Practice Examination" and exam.is_mock and exam.status == "PUBLISHED"
        questions = db.query(ExaminationQuestion).order_by(ExaminationQuestion.position).all()
        assert [q.title for q in questions] == [
            "Grade from marks", "Sum of digits", "Second largest element",
            "Count primes with a function", "Palindrome check",
        ]
        kinds = [c.kind for c in db.query(TestCase).all()]
        assert kinds.count("SAMPLE") == 10 and kinds.count("HIDDEN") >= 25
        assert db.query(ExaminationCandidate).count() == 20
    groups = {"A": 0, "B": 0}
    admin = _login(client, "instructor@college.edu", cli.DEMO_STAFF_PASSWORD).json()["data"]
    exam_id = client.get(f"{API}/exams", headers={"Authorization": f"Bearer {admin['access_token']}"}).json()["data"][0]["id"]
    roster = client.get(f"{API}/exams/{exam_id}/roster", headers={"Authorization": f"Bearer {admin['access_token']}"}).json()["data"]
    for row in roster:
        groups[row["group"]] += 1
    assert groups == {"A": 10, "B": 10}


def test_seed_is_idempotent(client, demo_mode) -> None:
    assert cli.main(["seed-demo"]) == 0
    assert cli.main(["seed-demo"]) == 0
    with session_factory()() as db:
        assert db.query(User).count() == 26 and db.query(Examination).count() == 1
        assert db.query(ExaminationQuestion).count() == 5


def test_demonstration_student_can_join_the_practice_examination(client, demo_mode) -> None:
    cli.main(["seed-demo"])
    instance = token_id()
    signed_in = client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "CS007", "credential": cli.demo_credential("CS007"), "client_instance_id": instance},
    )
    assert signed_in.status_code == 200, signed_in.text
    token = signed_in.json()["data"]["access_token"]
    joined = client.post(
        f"{API}/sessions/join", headers={"Authorization": f"Bearer {token}"},
        json={"access_code": cli.DEMO_ACCESS_CODE, "client_instance_id": instance, "client_launch_id": token_id(),
              "platform": "windows", "app_version": "0.1.0"},
    )
    assert joined.status_code == 200, joined.text
    assert joined.json()["data"]["student"]["roll_number"] == "CS007" and joined.json()["data"]["student"]["group"] == "A"


def test_demonstration_accounts_are_refused_outside_demo_mode(client, demo_mode, monkeypatch) -> None:
    cli.main(["seed-demo"])
    assert _login(client, "admin@college.edu", cli.DEMO_STAFF_PASSWORD).status_code == 200
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    refused = _login(client, "admin@college.edu", cli.DEMO_STAFF_PASSWORD)
    assert refused.status_code == 401 and refused.json()["error"]["code"] == "INVALID_CREDENTIALS"
    student = client.post(
        f"{API}/auth/student/credential-login",
        json={"identifier": "CS001", "credential": cli.demo_credential("CS001"), "client_instance_id": token_id()},
    )
    assert student.status_code == 401


def test_seed_and_reset_refuse_without_demo_mode(client, capsys) -> None:
    for command in (["seed-demo"], ["reset-demo", "--yes"]):
        with pytest.raises(SystemExit) as stopped:
            cli.main(command)
        assert "SECUREC_DEMO_MODE" in str(stopped.value)
    with session_factory()() as db:
        assert db.query(User).count() == 0


def test_reset_requires_explicit_confirmation(client, demo_mode, capsys) -> None:
    cli.main(["seed-demo"])
    with session_factory()() as db:
        db.query(User).filter(User.email == "ta2@college.edu").one().full_name = "Changed"
        db.commit()
    assert cli.main(["reset-demo"]) == 1
    assert "--yes" in capsys.readouterr().err
    with session_factory()() as db:
        assert db.query(User).filter(User.email == "ta2@college.edu").one().full_name == "Changed"
    assert cli.main(["reset-demo", "--yes"]) == 0
    with session_factory()() as db:
        assert db.query(User).filter(User.email == "ta2@college.edu").one().full_name == "Tomas Assistant"


def test_create_admin_generates_a_one_time_password(client, capsys) -> None:
    assert cli.main(["create-admin", "--email", "root@college.edu", "--name", "Root Admin"]) == 0
    output = capsys.readouterr().out
    password = output.split("One-time password: ")[1].splitlines()[0].strip()
    signed_in = _login(client, "root@college.edu", password)
    assert signed_in.status_code == 200 and signed_in.json()["data"]["user"]["must_change_password"] is True
    assert signed_in.json()["data"]["user"]["roles"] == ["system_admin"]
    # A second administrator with the same email is refused, as is a weak password.
    assert cli.main(["create-admin", "--email", "root@college.edu", "--name", "Again"]) == 1
    assert cli.main(["create-admin", "--email", "x@college.edu", "--name", "X", "--password", "weak"]) == 1


def test_export_openapi_writes_the_contract(client, tmp_path) -> None:
    target = tmp_path / "openapi.json"
    assert cli.main(["export-openapi", str(target)]) == 0
    spec = json.loads(target.read_text(encoding="utf-8"))
    assert spec["info"]["title"] == "SecureC Exam" and "/api/v1/sessions/join" in spec["paths"]
    # The worker-facing API is never part of the public contract.
    assert not any(path.startswith("/internal") for path in spec["paths"])


# ----- importing a question paper ---------------------------------------------

PRACTICE_PAPER = Path(__file__).resolve().parents[3] / "sample-data" / "practice_exam.json"


def test_import_questions_adds_a_paper_to_an_examination_that_has_not_started(world, capsys) -> None:
    exam_id = world.create_exam()
    command = ["import-questions", "--exam", exam_id, "--file", str(PRACTICE_PAPER)]
    assert cli.main(command) == 0
    expected = json.loads(PRACTICE_PAPER.read_text(encoding="utf-8"))["questions"]
    assert f"Imported {len(expected)} question(s)" in capsys.readouterr().out

    listed = world.instructor.get(f"/exams/{exam_id}/questions").json()["data"]
    assert [q["title"] for q in listed] == [q["title"] for q in expected]
    assert [q["position"] for q in listed] == list(range(1, len(expected) + 1))
    for got, want in zip(listed, expected, strict=True):
        assert (got["marks"], got["starter_code"], got["body"]) == (want["marks"], want["starter_code"], want["body"])
        cases = want["samples"] + want["hidden"]
        assert [c["kind"] for c in got["test_cases"]] == ["SAMPLE"] * len(want["samples"]) + ["HIDDEN"] * len(want["hidden"])
        assert [(c["stdin_text"], c["expected_stdout"]) for c in got["test_cases"]] == [(c["stdin"], c["expected_stdout"]) for c in cases]
    audited = world.instructor.get(f"/exams/{exam_id}/audit").json()["data"]
    imported = [row for row in audited if row["action"] == "question.import"]
    assert len(imported) == 1 and imported[0]["details"]["questions"] == len(expected)

    # A second import would duplicate the paper, so it is refused unless asked for.
    with pytest.raises(SystemExit, match="already has"):
        cli.main(command)
    assert len(world.instructor.get(f"/exams/{exam_id}/questions").json()["data"]) == len(expected)
    assert cli.main([*command, "--append"]) == 0
    again = world.instructor.get(f"/exams/{exam_id}/questions").json()["data"]
    assert [q["position"] for q in again] == list(range(1, 2 * len(expected) + 1))


def test_an_imported_paper_reaches_students_without_its_hidden_cases(world) -> None:
    exam_id = world.create_exam()
    assert cli.main(["import-questions", "--exam", exam_id, "--file", str(PRACTICE_PAPER)]) == 0
    world.import_roster()
    assert world.instructor.post(f"/exams/{exam_id}/publish").status_code == 200
    student = world.active_student("CS001")
    paper = world.paper(student)
    expected = json.loads(PRACTICE_PAPER.read_text(encoding="utf-8"))["questions"]
    assert [q["title"] for q in paper] == [q["title"] for q in expected]
    text = json.dumps(paper)
    for question in expected:
        for hidden in question["hidden"]:
            if hidden["expected_stdout"] not in [s["expected_stdout"] for s in question["samples"]]:
                assert json.dumps(hidden["expected_stdout"]) not in text
    assert "HIDDEN" not in text


@pytest.mark.parametrize("name, questions, cases", [("pilot_a_exam.json", 3, 21), ("pilot_b_exam.json", 4, 28), ("pilot_c_exam.json", 6, 42)])
def test_the_pilot_papers_import_as_they_are(world, name: str, questions: int, cases: int) -> None:
    exam_id = world.create_exam()
    assert cli.main(["import-questions", "--exam", exam_id, "--file", str(PRACTICE_PAPER.parent / "pilot" / name)]) == 0
    listed = world.instructor.get(f"/exams/{exam_id}/questions").json()["data"]
    assert len(listed) == questions and sum(len(q["test_cases"]) for q in listed) == cases
    assert all(q["hidden_case_count"] == 5 for q in listed)


def test_import_questions_reads_a_paper_from_standard_input(world, capsys, monkeypatch) -> None:
    """In the deployed stack the file is on the host and the command runs in a read-only container."""
    import io
    import types

    exam_id = world.create_exam()
    paper = (PRACTICE_PAPER.parent / "pilot" / "pilot_a_exam.json").read_bytes()
    monkeypatch.setattr(cli.sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(paper)))
    assert cli.main(["import-questions", "--exam", exam_id, "--file", "-"]) == 0
    assert "Imported 3 question(s) with 21 test case(s)" in capsys.readouterr().out
    assert len(world.instructor.get(f"/exams/{exam_id}/questions").json()["data"]) == 3
    audited = world.instructor.get(f"/exams/{exam_id}/audit").json()["data"]
    assert [row["details"]["file"] for row in audited if row["action"] == "question.import"] == ["standard input"]

    monkeypatch.setattr(cli.sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(b"not a paper")))
    assert cli.main(["import-questions", "--exam", exam_id, "--file", "-", "--append"]) == 1
    assert "Could not read standard input" in capsys.readouterr().err


def test_import_questions_stores_nothing_from_a_file_with_a_mistake(world, tmp_path) -> None:
    exam_id = world.create_exam()
    paper = json.loads(PRACTICE_PAPER.read_text(encoding="utf-8"))
    paper["questions"][1]["marks"] = -5  # one bad value in the second question
    del paper["questions"][2]["hidden"]  # and a question that could not be evaluated
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps(paper), encoding="utf-8")

    with pytest.raises(SystemExit) as refused:
        cli.main(["import-questions", "--exam", exam_id, "--file", str(broken)])
    message = str(refused.value)
    assert "question 2" in message and "marks" in message and "question 3" in message and "no hidden test case" in message
    assert world.instructor.get(f"/exams/{exam_id}/questions").json()["data"] == []

    # Not after the examination has started, and not for an unknown examination.
    world.ready_exam()
    world.start()
    with pytest.raises(SystemExit, match="before the examination starts"):
        cli.main(["import-questions", "--exam", world.exam_id, "--file", str(PRACTICE_PAPER), "--append"])
    with pytest.raises(SystemExit, match="No examination has that id"):
        cli.main(["import-questions", "--exam", "00000000-0000-4000-8000-000000000000", "--file", str(PRACTICE_PAPER)])
    assert cli.main(["import-questions", "--exam", exam_id, "--file", str(tmp_path / "missing.json")]) == 1


def test_check_config_reports_development_settings(client, capsys) -> None:
    assert cli.main(["check-config"]) == 0
    assert "For production the following would have to change" in capsys.readouterr().out
