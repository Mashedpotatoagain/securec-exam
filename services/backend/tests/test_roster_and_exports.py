"""Roster import, question assignment and exports."""

from __future__ import annotations

import csv
import io
import json
import zipfile

from openpyxl import Workbook, load_workbook

from app.core.util import safe_filename
from tests.helpers import HELLO, ROSTER_CSV, World


def _upload(world: World, action: str, name: str, payload: bytes):
    return world.instructor.post(
        f"/exams/{world.exam_id}/roster/{action}", files={"file": (name, io.BytesIO(payload), "application/octet-stream")}
    )


# ----- roster ---------------------------------------------------------------


def test_preview_reports_every_problem_and_imports_nothing(world: World) -> None:
    world.create_exam()
    messy = (
        "Roll Number,Name,Email,Group\n"
        "CS001,Student One,cs001@college.edu,A\n"
        "CS001,Duplicate Roll,dup@college.edu,A\n"
        "CS003,,cs003@college.edu,B\n"
        "CS004,Bad Email,not-an-email,B\n"
        "CS005,Outsider,cs005@gmail.com,B\n"
        "CS006,Twin Email,cs001@college.edu,B\n"
        "CS 07!,Odd Roll,cs007@college.edu,B\n"
    )
    preview = _upload(world, "preview", "roster.csv", messy.encode()).json()["data"]
    assert (preview["total"], preview["valid"], preview["invalid"], preview["can_import"]) == (7, 1, 6, False)
    problems = {row["line"]: row["errors"] for row in preview["rows"] if row["errors"]}
    assert "Duplicate roll number (also on line 2)" in problems[3]
    assert problems[4] == ["Name is missing"]
    assert problems[5] == ["Email address is not valid"]
    assert problems[6] == ["Email is outside the institution's approved domains"]
    assert problems[7] == ["Duplicate email (also on line 2)"]
    assert problems[8] == ["Roll number contains unsupported characters"]

    refused = _upload(world, "import", "roster.csv", messy.encode())
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "ROSTER_INVALID"
    assert world.instructor.get(f"/exams/{world.exam_id}/roster").json()["meta"]["total"] == 0


def test_missing_columns_and_empty_files_are_explained(world: World) -> None:
    world.create_exam()
    missing = _upload(world, "preview", "roster.csv", b"name,email\nA,a@college.edu\n")
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "ROSTER_COLUMNS_MISSING"
    assert "roll_number" in missing.json()["error"]["message"]
    assert _upload(world, "preview", "roster.csv", b"\n\n").json()["error"]["code"] == "ROSTER_EMPTY"


def test_xlsx_import_with_optional_columns(world: World) -> None:
    world.create_exam()
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["roll_number", "name", "email", "group", "section", "department", "semester", "registration_number"])
    sheet.append(["cs010", "Asha Rao", "CS010@College.edu", "A", 1, "CSE", 3, 20261234])
    sheet.append(["CS011", "Ben Okoro", "cs011@college.edu", "B", 2, "CSE", 3, 20261235])
    buffer = io.BytesIO()
    workbook.save(buffer)

    imported = _upload(world, "import", "students.xlsx", buffer.getvalue())
    assert imported.status_code == 200, imported.text
    assert imported.json()["data"]["imported"]["users_created"] == 2 and imported.json()["data"]["groups"] == ["A", "B"]
    rows = world.instructor.get(f"/exams/{world.exam_id}/roster").json()["data"]
    first = rows[0]
    assert first["roll_number"] == "CS010" and first["email"] == "cs010@college.edu"  # normalised
    assert (first["section"], first["department"], first["semester"], first["registration_number"]) == ("1", "CSE", "3", "20261234")


def test_reimport_updates_instead_of_duplicating(world: World) -> None:
    world.create_exam()
    world.import_roster()
    changed = ROSTER_CSV.replace("Student One,cs001@college.edu,A", "Student Uno,cs001@college.edu,B")
    preview = _upload(world, "preview", "roster.csv", changed.encode()).json()["data"]
    assert preview["can_import"] and {r["action"] for r in preview["rows"]} == {"already_enrolled"}
    result = _upload(world, "import", "roster.csv", changed.encode()).json()["data"]["imported"]
    assert (result["users_created"], result["candidates_added"], result["candidates_updated"]) == (0, 0, 4)
    rows = world.instructor.get(f"/exams/{world.exam_id}/roster").json()
    assert rows["meta"]["total"] == 4 and (rows["data"][0]["name"], rows["data"][0]["group"]) == ("Student Uno", "B")


def test_roster_conflicts_with_existing_identities_are_caught(world: World) -> None:
    world.create_exam()
    world.import_roster()
    clash = (
        "roll_number,name,email\n"
        "CS999,New Roll Same Email,cs001@college.edu\n"
        "CS002,Same Roll New Email,someone@college.edu\n"
        "ST001,Staff Member,instructor@college.edu\n"
    )
    rows = _upload(world, "preview", "roster.csv", clash.encode()).json()["data"]["rows"]
    assert rows[0]["errors"] == ["This email is already registered with roll number CS001"]
    assert rows[1]["errors"] == ["This roll number is already registered with a different email"]
    assert rows[2]["errors"] == ["This email belongs to a staff account"]


def test_student_removal_only_before_joining(world: World) -> None:
    world.ready_exam()
    joined = world.enter("CS001")
    assert world.instructor.delete(f"/exams/{world.exam_id}/roster/{joined.id}").json()["error"]["code"] == "ALREADY_JOINED"
    absent = next(r for r in world.instructor.get(f"/exams/{world.exam_id}/roster").json()["data"] if r["roll_number"] == "CS004")
    assert world.instructor.delete(f"/exams/{world.exam_id}/roster/{absent['user_id']}").status_code == 200
    assert world.instructor.get(f"/exams/{world.exam_id}/roster").json()["meta"]["total"] == 3


# ----- question assignment --------------------------------------------------


def _titles(world: World, student) -> list[str]:
    return [q["title"] for q in world.paper(student)]


def test_group_specific_question_sets(world: World) -> None:
    world.create_exam(question_mode="GROUP_SETS")
    world.import_roster()
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    world.add_question("Common")
    world.add_question("Only A", group_id=groups["A"])
    world.add_question("Only B", group_id=groups["B"])
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    in_a, in_b = world.enter("CS001"), world.enter("CS003")
    world.start()
    assert _titles(world, in_a) == ["Common", "Only A"] and _titles(world, in_b) == ["Common", "Only B"]


def test_multiple_sets_are_balanced_and_recorded(world: World) -> None:
    world.create_exam(question_mode="MULTIPLE_SETS")
    for label in ("Set 1", "Set 2"):
        world.add_question(f"{label} Q1", set_label=label)
        world.add_question(f"{label} Q2", set_label=label)
    world.import_roster()
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    students = [world.enter(roll) for roll in ("CS001", "CS002", "CS003", "CS004")]
    world.start()
    papers = [tuple(_titles(world, s)) for s in students]
    assert all(len({t.split(" Q")[0] for t in paper}) == 1 for paper in papers)  # nobody mixes sets
    sets = [paper[0].split(" Q")[0] for paper in papers]
    assert sorted(sets) == ["Set 1", "Set 1", "Set 2", "Set 2"]
    stored = {r["roll_number"]: r["assigned_set"] for r in world.instructor.get(f"/exams/{world.exam_id}/roster").json()["data"]}
    assert [stored[roll] for roll in ("CS001", "CS002", "CS003", "CS004")] == sets


def test_random_pool_assignment_is_deterministic_and_frozen(world: World) -> None:
    world.create_exam(question_mode="RANDOM_POOL", pool_draw_count=2, shuffle_questions=True)
    world.add_question("Compulsory", in_pool=False)
    for index in range(6):
        world.add_question(f"Pool {index}")
    world.import_roster()
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    student = world.enter("CS001")
    predicted = world.instructor.get(
        f"/exams/{world.exam_id}/assignment-preview", params={"user_id": student.id}
    ).json()["data"]
    assert predicted["stored"] is False and len(predicted["questions"]) == 3
    world.start()
    received = _titles(world, student)
    assert received == [q["title"] for q in predicted["questions"]] and "Compulsory" in received
    # Fetching again, or editing the bank afterwards, does not change what was issued.
    assert _titles(world, student) == received
    refused = world.instructor.patch(f"/questions/{world.paper(student)[0]['id']}", {"title": "Changed"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "QUESTION_IN_USE"
    after = world.instructor.get(f"/exams/{world.exam_id}/assignment-preview", params={"user_id": student.id}).json()["data"]
    assert after["stored"] is True and [q["title"] for q in after["questions"]] == received


def test_individual_assignment(world: World) -> None:
    world.create_exam(question_mode="INDIVIDUAL")
    first, second, third = (world.add_question(title) for title in ("One", "Two", "Three"))
    world.import_roster()
    roster = world.instructor.get(f"/exams/{world.exam_id}/roster").json()["data"]
    user_id = next(r["user_id"] for r in roster if r["roll_number"] == "CS001")
    path = f"/exams/{world.exam_id}/assignments/{user_id}"
    assert world.instructor.put(path, {"question_ids": [third["id"], first["id"]]}).status_code == 200
    assert world.instructor.put(path, {"question_ids": [first["id"], first["id"]]}).status_code == 400
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    student = world.enter("CS001")
    world.start()
    assert _titles(world, student) == ["Three", "One"]
    del second


def test_publishing_requires_questions(world: World) -> None:
    world.create_exam()
    refused = world.instructor.post(f"/exams/{world.exam_id}/publish")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "NO_QUESTIONS"


# ----- exports --------------------------------------------------------------


def _finish_two_groups(world: World) -> None:
    world.ready_exam(questions=1)
    for roll in ("CS001", "CS003"):
        student = world.active_student(roll) if roll == "CS001" else world.enter(roll)
        student.submit({world.paper(student)[0]["id"]: HELLO})


def test_group_and_student_archives(world: World) -> None:
    _finish_two_groups(world)
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    whole = zipfile.ZipFile(io.BytesIO(world.instructor.get(f"/exports/exams/{world.exam_id}/zip").content))
    assert {n for n in whole.namelist() if n.endswith(".c")} == {
        "CS101_Midterm/Group_A/CS001/Q1.c", "CS101_Midterm/Group_B/CS003/Q1.c",
    }
    manifest = json.loads(whole.read("CS101_Midterm/Group_A/CS001/submission.json"))
    assert manifest["student"]["roll_number"] == "CS001" and manifest["submission_type"] == "MANUAL"
    assert manifest["files"][0]["filename"] == "Q1.c" and len(manifest["files"][0]["sha256"]) == 64
    assert whole.read("CS101_Midterm/Group_A/CS001/Q1.c").decode() == HELLO

    only_b = world.instructor.get(f"/exports/exams/{world.exam_id}/zip", params={"group_id": groups["B"]})
    assert 'filename="CS101_Midterm_Group_B.zip"' in only_b.headers["content-disposition"]
    assert {n for n in zipfile.ZipFile(io.BytesIO(only_b.content)).namelist() if n.endswith(".c")} == {
        "CS101_Midterm/Group_B/CS003/Q1.c"
    }
    student_id = world.instructor.get(f"/exams/{world.exam_id}/submissions", params={"q": "CS001"}).json()["data"][0]["user_id"]
    single = zipfile.ZipFile(io.BytesIO(world.instructor.get(
        f"/exports/exams/{world.exam_id}/zip", params={"user_id": student_id}).content))
    assert set(single.namelist()) == {"CS101_Midterm/Group_A/CS001/Q1.c", "CS101_Midterm/Group_A/CS001/submission.json"}


def test_export_paths_cannot_escape_the_archive(world: World, db) -> None:
    from app.models import Course, Submission

    _finish_two_groups(world)
    # Force hostile values into every component a path is built from.
    course = db.query(Course).one()
    course.code = "../../etc"
    for index, submission in enumerate(db.query(Submission).all()):
        submission.roll_number = ["..\\..\\windows\\system32", "/abs/../../x"][index]
        submission.group_name = "../../../tmp"
        submission.files[0].filename = "../../evil.c"
    db.commit()
    archive = zipfile.ZipFile(io.BytesIO(world.instructor.get(f"/exports/exams/{world.exam_id}/zip").content))
    for name in archive.namelist():
        assert not name.startswith(("/", "\\")) and "\\" not in name
        assert ".." not in name.split("/"), name
        assert name.startswith("etc_Midterm/")
    assert safe_filename("../../etc/passwd") == "etc_passwd"
    assert safe_filename("...") == "item" and safe_filename("") == "item"
    assert safe_filename("C:\\Users\\x\\a.c") == "C_Users_x_a.c"
    assert safe_filename("a\x00b\nc") == "a_b_c"


def test_spreadsheet_formulas_are_neutralised(world: World, db) -> None:
    from app.models import Submission

    _finish_two_groups(world)
    submission = db.query(Submission).first()
    submission.student_name = '=HYPERLINK("http://evil.example","click")'
    submission.termination_reason = "+cmd|' /C calc'!A0"
    db.commit()
    text = world.instructor.get(f"/exports/exams/{world.exam_id}/summary.csv").content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    hostile = next(r for r in rows if "HYPERLINK" in r["name"])
    assert hostile["name"].startswith("'=") and hostile["termination_reason"].startswith("'+")
    sheet = load_workbook(io.BytesIO(world.instructor.get(f"/exports/exams/{world.exam_id}/summary.xlsx").content)).active
    names = [sheet.cell(row=r, column=2).value for r in range(2, sheet.max_row + 1)]
    assert any(n.startswith("'=") for n in names) and all(not n.startswith("=") for n in names)
    assert all(sheet.cell(row=r, column=2).data_type == "s" for r in range(2, sheet.max_row + 1))


def test_incident_export_is_separately_authorised(world: World) -> None:
    from app.enums import Role

    student = world.active_student()
    student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
    report = world.instructor.get(f"/exports/exams/{world.exam_id}/incidents.csv")
    assert report.status_code == 200 and "EXTERNAL_PASTE_BLOCKED" in report.text and "CS001" in report.text
    invigilator = world.make_staff("inv@college.edu", "Ines", [Role.INVIGILATOR])
    world.instructor.post(f"/exams/{world.exam_id}/staff", {"user_id": invigilator.id, "duty": "INVIGILATOR"})
    assert invigilator.get(f"/exams/{world.exam_id}/incidents").status_code == 200
    assert invigilator.get(f"/exports/exams/{world.exam_id}/incidents.csv").status_code == 403


def test_group_limited_teaching_assistant_exports_only_that_group(world: World) -> None:
    from app.enums import Role

    _finish_two_groups(world)
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    ta = world.make_staff("ta@college.edu", "Tara", [Role.TEACHING_ASSISTANT])
    world.instructor.post(
        f"/exams/{world.exam_id}/staff", {"user_id": ta.id, "duty": "TEACHING_ASSISTANT", "group_id": groups["A"]}
    )
    rows = ta.get(f"/exams/{world.exam_id}/submissions").json()["data"]
    assert {r["roll_number"] for r in rows} == {"CS001"}
    names = zipfile.ZipFile(io.BytesIO(ta.get(f"/exports/exams/{world.exam_id}/zip").content)).namelist()
    assert all("Group_A" in n for n in names if n.endswith(".c"))
    assert ta.get(f"/exports/exams/{world.exam_id}/zip", params={"group_id": groups["B"]}).status_code == 403
    other = world.instructor.get(f"/exams/{world.exam_id}/submissions", params={"q": "CS003"}).json()["data"][0]
    assert ta.get(f"/submission-files/{other['file_id']}").status_code == 403
    assert ta.get(f"/submission-files/{other['file_id']}/download").status_code == 403


def test_marks_can_be_recorded_within_the_question_maximum(world: World) -> None:
    _finish_two_groups(world)
    row = world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"][0]
    path = f"/submission-files/{row['file_id']}/evaluation"
    assert world.instructor.put(path, {"marks_awarded": 11}).json()["error"]["code"] == "MARKS_EXCEED_MAXIMUM"
    assert world.instructor.put(path, {"marks_awarded": 8.5, "notes": "Off-by-one in the loop"}).status_code == 200
    viewed = world.instructor.get(f"/submission-files/{row['file_id']}").json()["data"]
    assert (viewed["marks_awarded"], viewed["evaluator_notes"]) == (8.5, "Off-by-one in the loop")
