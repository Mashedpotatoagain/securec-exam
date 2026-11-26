"""Administration commands and the demonstration data set."""

from __future__ import annotations

import json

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


def test_check_config_reports_development_settings(client, capsys) -> None:
    assert cli.main(["check-config"]) == 0
    assert "For production the following would have to change" in capsys.readouterr().out
