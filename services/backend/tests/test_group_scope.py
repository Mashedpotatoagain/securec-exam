"""Staff limited to one group must not see or hear about other groups.

These cover defects found while building the portal: live counters, alerts for
ungrouped students, and several lists were not narrowed to the caller's group.
"""

from __future__ import annotations

import pytest

from app.enums import Role
from app.services import monitoring, similarity
from app.services.realtime import Subscriber, _filter_for
from tests.helpers import API, HELLO, World

MIXED_ROSTER = """roll_number,name,email,group
CS001,Student One,cs001@college.edu,A
CS002,Student Two,cs002@college.edu,A
CS003,Student Three,cs003@college.edu,B
CS004,Student Four,cs004@college.edu,
"""


def _limited_invigilator(world: World, group: str = "A"):
    groups = {g["name"]: g["id"] for g in world.instructor.get(f"/exams/{world.exam_id}/groups").json()["data"]}
    invigilator = world.make_staff("inv@college.edu", "Ines", [Role.INVIGILATOR])
    world.instructor.post(
        f"/exams/{world.exam_id}/staff", {"user_id": invigilator.id, "duty": "INVIGILATOR", "group_id": groups[group]}
    )
    return invigilator, groups


def _mixed_exam(world: World) -> None:
    world.create_exam()
    world.add_question()
    world.import_roster(MIXED_ROSTER)
    world.instructor.post(f"/exams/{world.exam_id}/publish")


# ----- the delivery filter ---------------------------------------------------


def test_filter_delivers_by_exact_group_and_treats_ungrouped_as_someone_elses() -> None:
    limited = Subscriber(socket=None, group_id="A")  # type: ignore[arg-type]
    everyone = Subscriber(socket=None, group_id=None)  # type: ignore[arg-type]

    alert = {"type": "alert", "session_id": "s", "group_id": "A"}
    assert _filter_for(limited, alert) == alert
    assert _filter_for(limited, {**alert, "group_id": "B"}) is None
    # A student in no group is not in group A.
    assert _filter_for(limited, {**alert, "group_id": None}) is None
    for message in (alert, {**alert, "group_id": "B"}, {**alert, "group_id": None}):
        assert _filter_for(everyone, message) == message

    # Messages about the examination as a whole reach everybody.
    exam = {"type": "exam", "status": "ACTIVE"}
    assert _filter_for(limited, exam) == exam and _filter_for(everyone, exam) == exam

    rows = {"type": "sessions", "items": [{"id": 1, "group_id": "A"}, {"id": 2, "group_id": "B"}, {"id": 3, "group_id": None}]}
    assert _filter_for(limited, rows) == {"type": "sessions", "items": [{"id": 1, "group_id": "A"}]}
    assert _filter_for(limited, {"type": "sessions", "items": [{"id": 2, "group_id": "B"}]}) is None
    assert _filter_for(everyone, rows) == rows


def test_filter_gives_each_audience_its_own_counters() -> None:
    limited = Subscriber(socket=None, group_id="A")  # type: ignore[arg-type]
    everyone = Subscriber(socket=None, group_id=None)  # type: ignore[arg-type]
    whole = {"type": "overview", "group_id": None, "counts": {"registered": 4}}
    group_a = {"type": "overview", "group_id": "A", "counts": {"registered": 2}}
    group_b = {"type": "overview", "group_id": "B", "counts": {"registered": 1}}
    assert _filter_for(everyone, whole) == whole
    assert _filter_for(everyone, group_a) is None  # must not overwrite the whole-examination counters
    assert _filter_for(limited, group_a) == group_a
    assert _filter_for(limited, whole) is None
    assert _filter_for(limited, group_b) is None


# ----- over the socket -------------------------------------------------------


def _drain(socket, kinds: set[str], limit: int = 12) -> list[dict]:
    seen = []
    for _ in range(limit):
        message = socket.receive_json()
        seen.append(message)
        if message.get("type") in kinds:
            break
    return seen


def test_group_limited_socket_gets_group_counters_and_no_ungrouped_alerts(world: World) -> None:
    _mixed_exam(world)
    in_a, in_b, ungrouped = world.enter("CS001"), world.enter("CS003"), world.enter("CS004")
    world.start()
    invigilator, _ = _limited_invigilator(world)

    with world.client.websocket_connect(f"{API}/ws/monitor/{world.exam_id}") as socket:
        socket.send_json({"type": "auth", "token": invigilator.access_token})
        snapshot = socket.receive_json()
        assert snapshot["counts"]["registered"] == 2 and [i["roll_number"] for i in snapshot["items"]] == ["CS001"]

        # Activity in another group and by an ungrouped student, then in the invigilator's own group.
        in_b.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
        ungrouped.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
        in_a.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
        monitoring.flush_dirty()
        socket.send_json({"type": "ping"})
        messages = _drain(socket, {"pong"})

        alerts = [m for m in messages if m["type"] == "alert"]
        assert [a["session_id"] for a in alerts] == [in_a.session_id]
        rows = [item for m in messages if m["type"] == "sessions" for item in m["items"]]
        assert {r["roll_number"] for r in rows} == {"CS001"}
        overviews = [m for m in messages if m["type"] == "overview"]
        assert overviews, "the group's counters were not sent"
        # Counters describe the invigilator's group only, never the whole examination.
        assert all(o["counts"]["registered"] == 2 and o["counts"]["pending_incidents"] == 1 for o in overviews)


def test_unrestricted_socket_keeps_whole_examination_counters(world: World) -> None:
    _mixed_exam(world)
    student = world.enter("CS001")
    world.start()
    with world.client.websocket_connect(f"{API}/ws/monitor/{world.exam_id}") as socket:
        socket.send_json({"type": "auth", "token": world.instructor.access_token})
        assert socket.receive_json()["counts"]["registered"] == 4
        student.event("EXTERNAL_PASTE_BLOCKED", "CONFIRMED")
        monitoring.flush_dirty()
        socket.send_json({"type": "ping"})
        overviews = [m for m in _drain(socket, {"pong"}) if m["type"] == "overview"]
        assert overviews and all(o["counts"]["registered"] == 4 for o in overviews)


# ----- lists -----------------------------------------------------------------


def test_extensions_and_exceptions_lists_are_narrowed_to_the_group(world: World) -> None:
    _mixed_exam(world)
    in_a, in_b = world.enter("CS001"), world.enter("CS003")
    for student, reason in ((in_a, "Approved accommodation A"), (in_b, "Approved accommodation B")):
        world.instructor.post(f"/exams/{world.exam_id}/extensions", {"user_id": student.id, "minutes": 10, "reason": reason})
        world.instructor.post(
            f"/exams/{world.exam_id}/preflight-exceptions",
            {"user_id": student.id, "check_key": "display_configuration", "reason": reason},
        )
    invigilator, _ = _limited_invigilator(world)

    extensions = invigilator.get(f"/exams/{world.exam_id}/extensions").json()["data"]
    assert [(e["roll_number"], e["reason"]) for e in extensions] == [("CS001", "Approved accommodation A")]
    exceptions = invigilator.get(f"/exams/{world.exam_id}/preflight-exceptions").json()["data"]
    assert [(e["roll_number"], e["name"]) for e in exceptions] == [("CS001", "Student One")]
    # The instructor still sees everything.
    assert len(world.instructor.get(f"/exams/{world.exam_id}/extensions").json()["data"]) == 2
    assert len(world.instructor.get(f"/exams/{world.exam_id}/preflight-exceptions").json()["data"]) == 2


def test_announcements_respect_the_senders_group(world: World) -> None:
    _mixed_exam(world)
    in_a, in_b = world.enter("CS001"), world.enter("CS003")
    world.start()
    invigilator, _ = _limited_invigilator(world)

    world.instructor.post(f"/exams/{world.exam_id}/announcements", {"body": "For everyone"})
    assert invigilator.post(f"/exams/{world.exam_id}/announcements", {"body": "For group A only"}).status_code == 201
    world.instructor.post(f"/sessions/{in_b.session_id}/message", {"body": "Private to a student in B"})
    world.instructor.post(f"/sessions/{in_a.session_id}/message", {"body": "Private to a student in A"})

    def bodies(student) -> list[str]:
        return [a["body"] for a in student.get(f"/sessions/{student.session_id}/announcements").json()["data"]]

    assert bodies(in_a) == ["For everyone", "For group A only", "Private to a student in A"]
    assert bodies(in_b) == ["For everyone", "Private to a student in B"]

    seen = {a["body"] for a in invigilator.get(f"/exams/{world.exam_id}/announcements").json()["data"]}
    assert seen == {"For everyone", "For group A only", "Private to a student in A"}
    everything = world.instructor.get(f"/exams/{world.exam_id}/announcements").json()["data"]
    assert len(everything) == 4


def test_assistance_requests_cannot_be_answered_across_groups(world: World) -> None:
    _mixed_exam(world)
    in_b = world.enter("CS003")
    world.start()
    in_b.post(f"/sessions/{in_b.session_id}/assistance", {"message": "Help"})
    invigilator, _ = _limited_invigilator(world)
    assert invigilator.get(f"/exams/{world.exam_id}/assistance").json()["data"] == []
    request_id = world.instructor.get(f"/exams/{world.exam_id}/assistance").json()["data"][0]["id"]
    refused = invigilator.post(f"/exams/{world.exam_id}/assistance/{request_id}/respond", {"response": "ok"})
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "OUTSIDE_ASSIGNED_GROUP"


# ----- other fixes from the same review --------------------------------------


def test_only_a_running_examination_can_be_ended(world: World) -> None:
    world.create_exam()
    world.add_question()
    draft = world.instructor.post(f"/exams/{world.exam_id}/end", {})
    assert draft.status_code == 409 and draft.json()["error"]["code"] == "INVALID_EXAM_STATE"
    world.instructor.post(f"/exams/{world.exam_id}/publish")
    assert world.instructor.post(f"/exams/{world.exam_id}/end", {}).status_code == 409
    # A published examination that will not take place is cancelled, with a reason.
    assert world.instructor.post(f"/exams/{world.exam_id}/cancel", {"reason": "Room unavailable"}).status_code == 200


def test_saving_marks_does_not_erase_notes_and_the_table_carries_them(world: World) -> None:
    student = world.active_student()
    student.submit({world.paper(student)[0]["id"]: HELLO})
    row = world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"][0]
    path = f"/submission-files/{row['file_id']}/evaluation"
    world.instructor.put(path, {"marks_awarded": 6, "notes": "Missing the edge case"})
    world.instructor.put(path, {"marks_awarded": 7})  # marks only
    again = world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"][0]
    assert (again["marks_awarded"], again["evaluator_notes"]) == (7, "Missing the edge case")
    world.instructor.put(path, {"notes": ""})  # an explicit empty string clears the notes, marks stay
    final = world.instructor.get(f"/exams/{world.exam_id}/submissions").json()["data"][0]
    assert (final["marks_awarded"], final["evaluator_notes"]) == (7, "")


def test_audit_entries_name_the_actor(world: World) -> None:
    world.create_exam()
    entries = world.instructor.get(f"/exams/{world.exam_id}/audit").json()["data"]
    assert entries[0]["actor_name"] == "Ivan Instructor" and entries[0]["actor_email"] == "instructor@college.edu"
    system_wide = world.admin.get("/audit-logs", params={"action": "exam.create"}).json()["data"]
    assert system_wide[0]["actor_name"] == "Ivan Instructor"


def test_emergency_exit_alert_carries_its_incident(world: World) -> None:
    student = world.active_student()
    with world.client.websocket_connect(f"{API}/ws/monitor/{world.exam_id}") as socket:
        socket.send_json({"type": "auth", "token": world.instructor.access_token})
        socket.receive_json()
        student.post(f"/sessions/{student.session_id}/emergency-exit", {"reason": "unwell"})
        socket.send_json({"type": "ping"})
        alerts = [m for m in _drain(socket, {"pong"}) if m["type"] == "alert"]
    assert alerts and alerts[0]["category"] == "EMERGENCY_EXIT"
    incident_ids = {i["id"] for i in world.instructor.get(f"/exams/{world.exam_id}/incidents").json()["data"]}
    assert alerts[0]["incident_id"] in incident_ids


@pytest.mark.parametrize("moved", [False, True])
def test_similarity_regions_pair_lines_that_actually_match(moved: bool) -> None:
    helper = ["int square(int v) {", "    int r = v * v;", "    return r;", "}"]
    main = ["int main(void) {", "    int n;", '    scanf("%d", &n);', '    printf("%d\\n", square(n) + square(n + 1));', "    return 0;", "}"]
    first = "\n".join(["#include <stdio.h>", *helper, *main]) + "\n"
    # The second program has the same two functions, optionally in the other order, with extra lines between.
    blocks = [main, helper] if moved else [helper, main]
    second = "\n".join(["#include <stdio.h>", "", "", *blocks[0], "", "", "", *blocks[1]]) + "\n"

    a = similarity.fingerprints(similarity.tokenize(first), k=5, window=2)
    b = similarity.fingerprints(similarity.tokenize(second), k=5, window=2)
    score, regions = similarity.compare(a, b)
    assert score > 0.8 and regions
    lines_a, lines_b = first.splitlines(), second.splitlines()

    def tokens(lines: list[str], start: int, end: int) -> set[str]:
        return {t.text for t in similarity.tokenize("\n".join(lines[start - 1 : end]))}

    for region in regions:
        (a_start, a_end), (b_start, b_end) = region["a"], region["b"]
        assert 1 <= a_start <= a_end <= len(lines_a) and 1 <= b_start <= b_end <= len(lines_b)
        # The two sides of a region share most of their vocabulary: they are the same code.
        left, right = tokens(lines_a, a_start, a_end), tokens(lines_b, b_start, b_end)
        assert len(left & right) / max(1, len(left | right)) >= 0.6, (region, left, right)
    if moved:
        assert len(regions) >= 2  # a block that moved is reported as its own region
