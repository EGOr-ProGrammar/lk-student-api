from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa

from app import clock
from app.db import attendance, grades
from app.seed import CONTROL_GROUP, CONTROL_STAFF, CONTROL_STUDENT, COURSE, GROUP, LESSON, STAFF, STUDENT, TERM
from tests.test_admin import BASE, auth, lesson_body, login

INSIDE = datetime(2026, 12, 7, 7, 30, tzinfo=UTC)
AT_START = datetime(2026, 12, 7, 7, 0, tzinfo=UTC)
AT_END = datetime(2026, 12, 7, 8, 30, tzinfo=UTC)
BEFORE = datetime(2026, 12, 7, 6, 59, tzinfo=UTC)


def at(monkeypatch, moment):
    monkeypatch.setattr(clock, "now", lambda: moment)


def tokens(client):
    return {
        "student": login(client, "student.demo", "Student-demo-2026!"),
        "staff": login(client, "staff.demo", "Staff-demo-2026!"),
        "control_student": login(client, "student.control", "Student-control-2026!"),
        "control_staff": login(client, "staff.control", "Staff-control-2026!"),
        "admin": login(client),
    }


def test_student_checks_in_once_during_the_lesson(client, db, monkeypatch):
    at(monkeypatch, BEFORE)
    who = tokens(client)
    closed = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert closed.status_code == 409 and closed.json()["code"] == "CHECK_IN_CLOSED"
    at(monkeypatch, AT_END)
    boundary = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert boundary.status_code == 409 and boundary.json()["code"] == "CHECK_IN_CLOSED"
    at(monkeypatch, AT_START)
    opened = client.get(f"{BASE}/me/lessons", params={"from": "2026-12-07", "to": "2026-12-07"}, headers=auth(who["student"]))
    lesson = next(row for row in opened.json() if row["id"] == str(LESSON))
    assert lesson["canCheckIn"] is True and lesson["myAttendance"] is None
    staff_view = client.get(
        f"{BASE}/me/lessons", params={"from": "2026-12-07", "to": "2026-12-07"}, headers=auth(who["staff"])
    )
    staff_lesson = next(row for row in staff_view.json() if row["id"] == str(LESSON))
    assert staff_lesson["canCheckIn"] is False and staff_lesson["myAttendance"] is None
    first = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "present"
    assert first.json()["person"]["id"] == str(STUDENT)
    again = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert again.status_code == 200
    assert again.json()["updatedAt"] == first.json()["updatedAt"]
    assert db.scalar(sa.select(sa.func.count()).select_from(attendance).where(attendance.c.lesson_id == LESSON)) == 1
    marked = client.get(f"{BASE}/me/lessons", params={"from": "2026-12-07", "to": "2026-12-07"}, headers=auth(who["student"]))
    marked_lesson = next(row for row in marked.json() if row["id"] == str(LESSON))
    assert marked_lesson["canCheckIn"] is False
    assert marked_lesson["myAttendance"]["status"] == "present"


def test_journal_is_private_and_teacher_can_correct_later(client, db, monkeypatch):
    at(monkeypatch, INSIDE)
    who = tokens(client)
    peer = client.post(
        f"{BASE}/admin/users",
        json={
            "login": "student.peer",
            "fullName": "Студент Согруппник",
            "role": "student",
            "groupId": str(GROUP),
            "year": 1,
            "blocked": False,
            "initialPassword": "Peer-student-2026!",
        },
        headers=auth(who["admin"]),
    )
    assert peer.status_code == 201, peer.text
    assert client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["staff"])).status_code == 403
    assert client.get(f"{BASE}/lessons/{LESSON}/attendance", headers=auth(who["student"])).status_code == 403
    assert client.get(f"{BASE}/lessons/{LESSON}/attendance", headers=auth(who["control_staff"])).status_code == 403
    assert client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["control_student"])).status_code == 403
    draft = client.post(
        f"{BASE}/admin/lessons",
        json=lesson_body(COURSE, "Черновик", "2026-12-07T12:00:00+03:00", "2026-12-07T13:00:00+03:00"),
        headers=auth(who["admin"]),
    )
    assert draft.status_code == 201, draft.text
    hidden = client.put(
        f"{BASE}/lessons/{draft.json()['id']}/attendance/me", headers=auth(who["student"])
    )
    assert hidden.status_code == 404
    missing = client.get(f"{BASE}/lessons/{uuid4()}/attendance", headers=auth(who["staff"]))
    assert missing.status_code == 404
    board = client.get(f"{BASE}/lessons/{LESSON}/attendance", headers=auth(who["staff"]))
    assert board.status_code == 200, board.text
    by_id = {row["person"]["id"]: row for row in board.json()}
    assert by_id[str(STUDENT)]["status"] == "unmarked" and by_id[str(STUDENT)]["updatedAt"] is None
    assert by_id[peer.json()["id"]]["status"] == "unmarked"
    assert str(CONTROL_STUDENT) not in by_id
    client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    at(monkeypatch, AT_END)
    fixed = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}",
        json={"status": "absent"},
        headers=auth(who["staff"]),
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["status"] == "absent"
    rejected = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}",
        json={"status": "unmarked"},
        headers=auth(who["staff"]),
    )
    assert rejected.status_code == 422
    unknown = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{uuid4()}",
        json={"status": "present"},
        headers=auth(who["staff"]),
    )
    assert unknown.status_code == 404
    other_group = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{CONTROL_STUDENT}",
        json={"status": "present"},
        headers=auth(who["staff"]),
    )
    assert other_group.status_code == 404
    peer_mark = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{peer.json()['id']}",
        json={"status": "present"},
        headers=auth(who["staff"]),
    )
    assert peer_mark.status_code == 200 and peer_mark.json()["status"] == "present"
    repeat = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert repeat.status_code == 200 and repeat.json()["status"] == "absent"
    assert db.scalar(sa.select(sa.func.count()).select_from(attendance).where(attendance.c.lesson_id == LESSON)) == 2
    seen = client.get(
        f"{BASE}/me/lessons", params={"from": "2026-12-07", "to": "2026-12-07"}, headers=auth(who["student"])
    )
    mine = next(row for row in seen.json() if row["id"] == str(LESSON))["myAttendance"]
    assert mine["status"] == "absent"


def test_grades_follow_the_account_and_freeze_the_assignment(client, db):
    who = tokens(client)
    peer = client.post(
        f"{BASE}/admin/users",
        json={
            "login": "student.peer",
            "fullName": "Студент Согруппник",
            "role": "student",
            "groupId": str(GROUP),
            "year": 1,
            "blocked": False,
            "initialPassword": "Peer-student-2026!",
        },
        headers=auth(who["admin"]),
    ).json()
    peer_token = login(client, "student.peer", "Peer-student-2026!")
    roster = client.get(f"{BASE}/courses/{COURSE}/students", headers=auth(who["staff"]))
    assert roster.status_code == 200, roster.text
    assert {row["id"] for row in roster.json()} == {str(STUDENT), peer["id"]}
    assert client.get(f"{BASE}/courses/{COURSE}/students", headers=auth(who["control_student"])).status_code == 403
    assert client.get(f"{BASE}/me/diary", params={"termId": str(uuid4())}, headers=auth(who["student"])).status_code == 404
    assert client.get(f"{BASE}/me/diary", params={"termId": str(TERM)}, headers=auth(who["admin"])).status_code == 403
    body = {"studentId": str(STUDENT), "title": "  Контрольная  ", "value": "5", "date": "2026-12-07"}
    denied = client.post(f"{BASE}/courses/{COURSE}/grades", json=body, headers=auth(who["student"]))
    assert denied.status_code == 403
    foreign = client.post(f"{BASE}/courses/{COURSE}/grades", json=body, headers=auth(who["control_staff"]))
    assert foreign.status_code == 403
    outsider = client.post(
        f"{BASE}/courses/{COURSE}/grades",
        json=body | {"studentId": str(CONTROL_STUDENT)},
        headers=auth(who["staff"]),
    )
    assert outsider.status_code == 422 and "studentId" in outsider.json()["fieldErrors"]
    blank = client.post(
        f"{BASE}/courses/{COURSE}/grades",
        json=body | {"value": "   "},
        headers=auth(who["staff"]),
    )
    assert blank.status_code == 422 and "value" in blank.json()["fieldErrors"]
    created = client.post(f"{BASE}/courses/{COURSE}/grades", json=body, headers=auth(who["staff"]))
    assert created.status_code == 201, created.text
    grade_id = created.json()["id"]
    assert created.json()["data"]["title"] == "Контрольная"
    assert created.json()["courseId"] == str(COURSE)
    own = client.get(f"{BASE}/courses/{COURSE}/grades", headers=auth(who["student"]))
    assert [row["id"] for row in own.json()] == [grade_id]
    peer_grades = client.get(f"{BASE}/courses/{COURSE}/grades", headers=auth(peer_token))
    assert peer_grades.json() == []
    teacher_grades = client.get(f"{BASE}/courses/{COURSE}/grades", headers=auth(who["staff"]))
    assert [row["id"] for row in teacher_grades.json()] == [grade_id]
    diary = client.get(f"{BASE}/me/diary", params={"termId": str(TERM)}, headers=auth(who["student"]))
    assert diary.status_code == 200, diary.text
    assert diary.json()["term"]["id"] == str(TERM)
    assert str(COURSE) in {row["id"] for row in diary.json()["courses"]}
    assert [row["id"] for row in diary.json()["current"]] == [grade_id]
    staff_diary = client.get(f"{BASE}/me/diary", params={"termId": str(TERM)}, headers=auth(who["staff"]))
    assert staff_diary.json()["current"] == []
    changed = client.put(
        f"{BASE}/courses/{COURSE}/grades/{grade_id}",
        json={"studentId": str(STUDENT), "title": "Контрольная", "value": "4", "date": "2026-12-08"},
        headers=auth(who["staff"]),
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["value"] == "4"
    kept = client.put(
        f"{BASE}/courses/{COURSE}/grades/{grade_id}",
        json={"studentId": peer["id"], "title": "Контрольная", "value": "2", "date": "2026-12-08"},
        headers=auth(who["staff"]),
    )
    assert kept.status_code == 409
    assert db.scalar(sa.select(grades.c.student_id).where(grades.c.id == grade_id)) == STUDENT
    profile = {
        "login": "student.demo",
        "fullName": "Студент Демонстрационный",
        "role": "student",
        "year": 1,
        "blocked": False,
    }
    moved_student = client.put(
        f"{BASE}/admin/users/{STUDENT}",
        json=profile | {"groupId": str(CONTROL_GROUP)},
        headers=auth(who["admin"]),
    )
    assert moved_student.status_code == 200, moved_student.text
    after_transfer = client.put(
        f"{BASE}/courses/{COURSE}/grades/{grade_id}",
        json={"studentId": str(STUDENT), "title": "Контрольная", "value": "3", "date": "2026-12-08"},
        headers=auth(who["staff"]),
    )
    assert after_transfer.status_code == 200, after_transfer.text
    restored = client.put(
        f"{BASE}/admin/users/{STUDENT}",
        json=profile | {"groupId": str(GROUP)},
        headers=auth(who["admin"]),
    )
    assert restored.status_code == 200, restored.text
    subject = client.post(f"{BASE}/admin/subjects", json={"name": "Без пар"}, headers=auth(who["admin"])).json()
    fresh = client.post(
        f"{BASE}/admin/courses",
        json={"subjectId": subject["id"], "groupId": str(GROUP), "teacherId": str(STAFF), "termId": str(TERM)},
        headers=auth(who["admin"]),
    )
    assert fresh.status_code == 201, fresh.text
    fresh_id = fresh.json()["id"]
    recorded = client.post(
        f"{BASE}/courses/{fresh_id}/grades",
        json={"studentId": str(STUDENT), "title": "Зачёт", "value": "зачтено", "date": "2026-12-09"},
        headers=auth(who["staff"]),
    )
    assert recorded.status_code == 201, recorded.text
    other = client.post(f"{BASE}/admin/subjects", json={"name": "Другая"}, headers=auth(who["admin"])).json()
    frozen = client.put(
        f"{BASE}/admin/courses/{fresh_id}",
        json={"subjectId": other["id"], "groupId": str(GROUP), "teacherId": str(STAFF), "termId": str(TERM)},
        headers=auth(who["admin"]),
    )
    assert frozen.status_code == 409
    moved = client.put(
        f"{BASE}/admin/courses/{fresh_id}",
        json={
            "subjectId": subject["id"],
            "groupId": str(GROUP),
            "teacherId": str(CONTROL_STAFF),
            "termId": str(TERM),
        },
        headers=auth(who["admin"]),
    )
    assert moved.status_code == 200, moved.text
    assert client.post(
        f"{BASE}/courses/{fresh_id}/grades",
        json={"studentId": str(STUDENT), "title": "Ещё", "value": "3", "date": "2026-12-10"},
        headers=auth(who["staff"]),
    ).status_code == 403
    assert client.post(
        f"{BASE}/courses/{fresh_id}/grades",
        json={"studentId": str(STUDENT), "title": "Ещё", "value": "3", "date": "2026-12-10"},
        headers=auth(who["control_staff"]),
    ).status_code == 201


def account(group_id):
    return {
        "login": "student.demo",
        "fullName": "Студент Демонстрационный",
        "role": "student",
        "groupId": str(group_id),
        "year": 1,
        "blocked": False,
    }


def test_saved_mark_and_grade_survive_a_group_transfer(client, monkeypatch):
    at(monkeypatch, INSIDE)
    who = tokens(client)
    marked = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert marked.status_code == 200, marked.text
    peer = client.post(
        f"{BASE}/admin/users",
        json={
            "login": "student.peer",
            "fullName": "Студент Согруппник",
            "role": "student",
            "groupId": str(GROUP),
            "year": 1,
            "blocked": False,
            "initialPassword": "Peer-student-2026!",
        },
        headers=auth(who["admin"]),
    )
    assert peer.status_code == 201, peer.text
    own = client.post(
        f"{BASE}/courses/{COURSE}/grades",
        json={"studentId": str(STUDENT), "title": "Контрольная", "value": "5", "date": "2026-12-07"},
        headers=auth(who["staff"]),
    )
    assert own.status_code == 201, own.text
    classmate = client.post(
        f"{BASE}/courses/{COURSE}/grades",
        json={"studentId": peer.json()["id"], "title": "Контрольная", "value": "4", "date": "2026-12-07"},
        headers=auth(who["staff"]),
    )
    assert classmate.status_code == 201, classmate.text
    transferred = client.put(
        f"{BASE}/admin/users/{STUDENT}", json=account(CONTROL_GROUP), headers=auth(who["admin"])
    )
    assert transferred.status_code == 200, transferred.text
    assert client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"])).status_code == 403
    assert client.get(f"{BASE}/courses/{COURSE}/students", headers=auth(who["student"])).status_code == 403
    visible = client.get(f"{BASE}/courses/{COURSE}/grades", headers=auth(who["student"]))
    assert [row["id"] for row in visible.json()] == [own.json()["id"]]
    diary = client.get(f"{BASE}/me/diary", params={"termId": str(TERM)}, headers=auth(who["student"]))
    assert diary.status_code == 200, diary.text
    assert str(COURSE) in {row["id"] for row in diary.json()["courses"]}
    assert [row["id"] for row in diary.json()["current"]] == [own.json()["id"]]
    board = client.get(f"{BASE}/lessons/{LESSON}/attendance", headers=auth(who["staff"]))
    assert board.status_code == 200, board.text
    by_id = {row["person"]["id"]: row["status"] for row in board.json()}
    assert by_id[str(STUDENT)] == "present"
    assert by_id[peer.json()["id"]] == "unmarked"
    fixed = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}",
        json={"status": "absent"},
        headers=auth(who["staff"]),
    )
    assert fixed.status_code == 200 and fixed.json()["status"] == "absent"
    peer_profile = {
        "login": "student.peer",
        "fullName": "Студент Согруппник",
        "role": "student",
        "groupId": str(CONTROL_GROUP),
        "year": 1,
        "blocked": False,
    }
    assert client.put(
        f"{BASE}/admin/users/{peer.json()['id']}", json=peer_profile, headers=auth(who["admin"])
    ).status_code == 200
    after = client.get(f"{BASE}/lessons/{LESSON}/attendance", headers=auth(who["staff"]))
    ids = {row["person"]["id"] for row in after.json()}
    assert str(STUDENT) in ids
    assert peer.json()["id"] not in ids
