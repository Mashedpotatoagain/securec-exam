"""The complete examination workflow, through the public API only."""

from __future__ import annotations

import io
import zipfile

from openpyxl import load_workbook

from tests.helpers import HELLO, World, sha

SUM = '#include <stdio.h>\nint main(void){int a,b;scanf("%d %d",&a,&b);printf("%d\\n",a+b);return 0;}\n'
SUM_OUTPUTS = {"1 2\n": "3\n", "40 2\n": "42\n"}


def test_end_to_end_examination(world: World) -> None:
    exam_id = world.ready_exam(questions=2)

    # Entry: join, preflight, policy acknowledgement, waiting room.
    student = world.student("CS001")
    joined = world.join(student).json()["data"]
    assert joined["state"] == "PREFLIGHT_PENDING"
    assert joined["student"] == {
        "name": "Student One", "email": "cs001@college.edu", "roll_number": "CS001",
        "group": "A", "section": "1", "department": "",
    }
    assert len(joined["session_code"]) == 8

    result = world.preflight(student).json()["data"]
    assert result["passed"] is True
    # No worker is connected yet: reported as unverified, never as a pass.
    compiler = next(c for c in result["checks"] if c["key"] == "compiler_service")
    assert compiler["status"] == "UNABLE_TO_VERIFY" and compiler["outcome"] == "UNVERIFIED"

    # The waiting room needs the policy to be acknowledged first.
    refused = student.post(f"/sessions/{student.session_id}/enter-waiting-room")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "POLICY_NOT_ACKNOWLEDGED"
    assert student.post(f"/sessions/{student.session_id}/acknowledge-policy").status_code == 200
    waiting = student.post(f"/sessions/{student.session_id}/enter-waiting-room").json()["data"]
    assert waiting["state"] == "WAITING_ROOM"

    # Questions are not available before the instructor starts the examination.
    early = student.get(f"/sessions/{student.session_id}/paper")
    assert early.status_code == 403 and early.json()["error"]["code"] == "PAPER_NOT_AVAILABLE"

    world.start()
    view = student.get(f"/sessions/{student.session_id}").json()["data"]
    assert view["state"] == "EXAM_ACTIVE"
    assert 3590 <= view["remaining_seconds"] <= 3600

    paper = world.paper(student)
    assert [q["label"] for q in paper] == ["Q1", "Q2"]
    q1, q2 = paper[0]["id"], paper[1]["id"]
    assert len(paper[0]["samples"]) == 1  # the hidden case is absent

    # Autosave.
    ack = student.save(q1, HELLO).json()["data"]["acks"][0]
    assert ack["status"] == "STORED" and ack["sha256"] == sha(HELLO)

    # Compile and run against the sample tests through a worker.
    world.worker_alive()
    job = student.post(
        "/run",
        {"session_id": student.session_id, "question_id": q1, "source": SUM,
         "revision_no": student.next_revision(q1), "mode": "SAMPLES"},
    )
    assert job.status_code == 202, job.text
    job_id = job.json()["data"]["job_id"]
    assert job.json()["data"]["status"] == "QUEUED"

    claimed = world.worker_claim()
    assert claimed is not None and claimed["job_id"] == job_id
    assert claimed["source"] == SUM and claimed["standard"] == "c17"
    # The worker receives input only. Expected output stays on the server.
    assert claimed["runs"] == [{"run_id": claimed["runs"][0]["run_id"], "stdin": "1 2\n"}]
    assert world.worker_finish(claimed, outputs=SUM_OUTPUTS)

    done = student.get(f"/jobs/{job_id}").json()["data"]
    assert done["status"] == "COMPLETED" and done["compile"]["outcome"] == "SUCCESS"
    assert done["results"][0]["passed"] is True and done["results"][0]["stdout"] == "3\n"

    # Final submission with the last edits attached.
    receipt = student.submit({q1: SUM, q2: HELLO})
    assert receipt.status_code == 200, receipt.text
    data = receipt.json()["data"]
    assert data["status"] == "SUBMITTED" and data["submission_type"] == "MANUAL"
    assert data["student"]["roll_number"] == "CS001"
    assert [q["sha256"] for q in data["questions"]] == [sha(SUM), sha(HELLO)]
    assert student.state() == "SUBMITTED"

    # Editing after submission does not change the submission.
    late = student.save(q1, "int main(void){return 1;}\n").json()["data"]["acks"][0]
    assert late["status"] == "QUARANTINED"
    assert student.get(f"/sessions/{student.session_id}/receipt").json()["data"]["questions"][0]["sha256"] == sha(SUM)

    # Post-submission evaluation runs the hidden cases too.
    def behave(job: dict) -> dict[str, str]:
        return SUM_OUTPUTS if job["source"] == SUM else {"1 2\n": "hello\n", "40 2\n": "hello\n"}

    assert world.drain_worker(behave) == 2
    rows = world.instructor.get(f"/exams/{exam_id}/submissions").json()["data"]
    assert len(rows) == 2
    first = next(r for r in rows if r["question"] == "Q1")
    assert first["compile_status"] == "SUCCESS" and (first["tests_passed"], first["tests_total"]) == (2, 2)
    second = next(r for r in rows if r["question"] == "Q2")
    assert (second["tests_passed"], second["tests_total"]) == (0, 2)

    # Staff view and downloads.
    viewed = world.instructor.get(f"/submission-files/{first['file_id']}").json()["data"]
    assert viewed["source"] == SUM
    download = world.instructor.get(f"/submission-files/{first['file_id']}/download")
    assert download.content.decode() == SUM
    assert 'filename="CS001_Q1.c"' in download.headers["content-disposition"]

    archive = world.instructor.get(f"/exports/exams/{exam_id}/zip")
    assert archive.status_code == 200
    names = set(zipfile.ZipFile(io.BytesIO(archive.content)).namelist())
    assert names == {
        "CS101_Midterm/submission_manifest.csv",
        "CS101_Midterm/submission_summary.xlsx",
        "CS101_Midterm/Group_A/CS001/Q1.c",
        "CS101_Midterm/Group_A/CS001/Q2.c",
        "CS101_Midterm/Group_A/CS001/submission.json",
    }

    csv_export = world.instructor.get(f"/exports/exams/{exam_id}/summary.csv")
    assert "CS001" in csv_export.text and "Student One" in csv_export.text
    xlsx = world.instructor.get(f"/exports/exams/{exam_id}/summary.xlsx")
    sheet = load_workbook(io.BytesIO(xlsx.content)).active
    assert sheet.max_row == 3 and sheet["C2"].value == "CS001"


def test_student_who_joins_after_the_start_is_admitted_directly(world: World) -> None:
    world.ready_exam()
    world.start()
    student = world.enter("CS002")
    assert student.state() == "EXAM_ACTIVE"


def test_late_entry_window_closes_and_staff_can_admit(world: World, db) -> None:
    from datetime import timedelta

    from app.core.util import utcnow
    from app.models import Examination

    world.ready_exam(late_entry_minutes=10)
    world.start()
    exam = db.query(Examination).one()
    exam.actual_start_at = utcnow() - timedelta(minutes=30)
    db.commit()

    student = world.enter("CS003")
    assert student.state() == "WAITING_ROOM"
    admitted = world.instructor.post(f"/sessions/{student.session_id}/admit", {"reason": "bus was late"})
    assert admitted.status_code == 200, admitted.text
    assert student.state() == "EXAM_ACTIVE"
    # Late entrants do not get extra time: the deadline is the common one.
    assert student.get(f"/sessions/{student.session_id}").json()["data"]["remaining_seconds"] <= 30 * 60


def test_question_submit_marks_completion(world: World) -> None:
    student = world.active_student()
    question = world.paper(student)[0]["id"]
    response = student.put(f"/sessions/{student.session_id}/questions/{question}/status", {"status": "SUBMITTED"})
    assert response.status_code == 200
    assert world.paper(student)[0]["status"] == "SUBMITTED"
