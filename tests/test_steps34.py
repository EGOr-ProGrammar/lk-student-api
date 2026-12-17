from datetime import timedelta
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.config import settings
from app.db import attendance, grades, lesson_revisions, metadata, users
from app.seed import (
    CONTROL_COURSE,
    CONTROL_GROUP,
    CONTROL_STAFF,
    COURSE,
    GROUP,
    LESSON,
    STAFF,
    STUDENT,
    SUBJECT,
    TERM,
    seed,
)
from tests.test_admin import BASE, auth, lesson_body
from tests.test_journal import AT_END, AT_START, INSIDE, at, tokens


def grade_body(student=STUDENT, value="5"):
    return {"studentId": str(student), "title": "Проверочная работа", "value": value, "date": "2026-12-07"}


def test_republication_keeps_marks_and_refreshes_check_in_window(client, db, monkeypatch):
    who = tokens(client)
    at(monkeypatch, INSIDE)
    marked = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"]))
    assert marked.status_code == 200
    at(monkeypatch, AT_END)
    corrected = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}", json={"status": "absent"}, headers=auth(who["staff"])
    )
    assert corrected.status_code == 200
    changed = lesson_body(
        COURSE, "После повторной публикации", "2026-12-08T10:00:00+03:00", "2026-12-08T11:30:00+03:00"
    )
    draft = client.put(f"{BASE}/admin/lessons/{LESSON}", json=changed, headers=auth(who["admin"]))
    assert draft.status_code == 200
    day = client.get(f"{BASE}/me/lessons?from=2026-12-07&to=2026-12-07", headers=auth(who["student"])).json()
    assert day[0]["place"] == "Демо-аудитория 101"
    assert day[0]["myAttendance"] == corrected.json()
    assert (
        client.put(f"{BASE}/admin/lessons/{LESSON}/publication", headers=auth(who["admin"])).status_code
        == 200
    )
    at(monkeypatch, INSIDE + timedelta(days=1))
    assert (
        client.get(f"{BASE}/me/lessons?from=2026-12-07&to=2026-12-07", headers=auth(who["student"])).json()
        == []
    )
    student_week = client.get(
        f"{BASE}/me/lessons?from=2026-12-07&to=2026-12-13", headers=auth(who["student"])
    ).json()
    assert len(student_week) == 1
    assert student_week[0]["place"] == changed["place"]
    assert student_week[0]["myAttendance"] == corrected.json()
    assert student_week[0]["canCheckIn"] is False
    assert (
        client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"])).json()
        == corrected.json()
    )
    staff_week = client.get(
        f"{BASE}/me/lessons?from=2026-12-07&to=2026-12-13", headers=auth(who["staff"])
    ).json()
    assert staff_week[0]["canCheckIn"] is False and staff_week[0]["myAttendance"] is None
    assert db.scalar(sa.select(sa.func.count()).select_from(attendance)) == 1


def test_journal_unmarked_is_not_stored_and_mark_audit_is_updated(client, db, monkeypatch):
    who = tokens(client)
    board = client.get(f"{BASE}/lessons/{LESSON}/attendance", headers=auth(who["staff"]))
    assert board.status_code == 200
    assert board.json() == [
        {
            "person": {"id": str(STUDENT), "name": "Студент Демонстрационный"},
            "status": "unmarked",
            "updatedAt": None,
        }
    ]
    assert db.scalar(sa.select(sa.func.count()).select_from(attendance)) == 0
    at(monkeypatch, AT_START)
    assert (
        client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"])).status_code == 200
    )
    at(monkeypatch, AT_END + timedelta(hours=4))
    result = client.put(
        f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}", json={"status": "absent"}, headers=auth(who["staff"])
    )
    assert result.status_code == 200
    row = db.execute(sa.select(attendance)).mappings().one()
    assert row["updated_by"] == STAFF and row["updated_at"] == AT_END + timedelta(hours=4)
    seen = client.get(
        f"{BASE}/me/lessons?from=2026-12-07&to=2026-12-07", headers=auth(who["student"])
    ).json()[0]
    assert seen["myAttendance"] == result.json() and seen["canCheckIn"] is False


def test_diary_filters_semester_and_reflects_latest_grade(client, db):
    who = tokens(client)
    admin = auth(who["admin"])
    term = client.post(
        f"{BASE}/admin/terms",
        json={"name": "Изолированный семестр", "start": "2027-02-01", "end": "2027-06-30"},
        headers=admin,
    ).json()
    course = client.post(
        f"{BASE}/admin/courses",
        json={
            "subjectId": str(SUBJECT),
            "groupId": str(GROUP),
            "teacherId": str(STAFF),
            "termId": term["id"],
        },
        headers=admin,
    ).json()
    original = client.post(f"{BASE}/courses/{COURSE}/grades", json=grade_body(), headers=auth(who["staff"]))
    assert original.status_code == 201
    gid = original.json()["id"]
    future = client.post(
        f"{BASE}/courses/{course['id']}/grades", json=grade_body(value="зачтено"), headers=auth(who["staff"])
    )
    assert future.status_code == 201
    changed = client.put(
        f"{BASE}/courses/{COURSE}/grades/{gid}", json=grade_body(value="4"), headers=auth(who["staff"])
    )
    assert changed.status_code == 200
    diary = client.get(f"{BASE}/me/diary?termId={TERM}", headers=auth(who["student"]))
    assert diary.status_code == 200
    assert diary.json()["current"] == [changed.json()]
    assert {row["id"] for row in diary.json()["courses"]} == {str(COURSE)}
    assert client.get(f"{BASE}/me/diary?termId={term['id']}", headers=auth(who["student"])).json()[
        "current"
    ] == [future.json()]
    wrong_course = client.put(
        f"{BASE}/courses/{course['id']}/grades/{gid}", json=grade_body(value="2"), headers=auth(who["staff"])
    )
    assert wrong_course.status_code == 404
    wrong_student = client.put(
        f"{BASE}/courses/{COURSE}/grades/{gid}",
        json=grade_body(student=uuid4(), value="2"),
        headers=auth(who["staff"]),
    )
    assert wrong_student.status_code == 409
    row = db.execute(sa.select(grades).where(grades.c.id == UUID(gid))).mappings().one()
    assert row["student_id"] == STUDENT and row["course_id"] == COURSE and row["value"] == "4"
    assert row["updated_by"] == STAFF


def test_replacement_teacher_gets_all_journal_access(client, monkeypatch):
    who = tokens(client)
    at(monkeypatch, INSIDE)
    assert (
        client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"])).status_code == 200
    )
    grade = client.post(
        f"{BASE}/courses/{COURSE}/grades", json=grade_body(), headers=auth(who["staff"])
    ).json()
    body = {
        "subjectId": str(SUBJECT),
        "groupId": str(GROUP),
        "teacherId": str(CONTROL_STAFF),
        "termId": str(TERM),
    }
    assert (
        client.put(f"{BASE}/admin/courses/{COURSE}", json=body, headers=auth(who["admin"])).status_code == 200
    )
    old, new = auth(who["staff"]), auth(who["control_staff"])
    for path in (f"/lessons/{LESSON}/attendance", f"/courses/{COURSE}/students", f"/courses/{COURSE}/grades"):
        assert client.get(BASE + path, headers=old).status_code == 403
        assert client.get(BASE + path, headers=new).status_code == 200
    assert (
        client.put(
            f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}", json={"status": "absent"}, headers=old
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{BASE}/courses/{COURSE}/grades/{grade['id']}", json=grade_body(value="4"), headers=old
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}", json={"status": "absent"}, headers=new
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"{BASE}/courses/{COURSE}/grades/{grade['id']}", json=grade_body(value="4"), headers=new
        ).status_code
        == 200
    )
    assert (
        client.get(f"{BASE}/me/diary?termId={TERM}", headers=auth(who["student"])).json()["current"][0][
            "data"
        ]["value"]
        == "4"
    )


def test_explicit_grade_scale_applies_to_create_and_edit(client, monkeypatch):
    who = tokens(client)
    # This is an isolated test policy, not an assertion of the university's scale.
    monkeypatch.setattr(settings(), "grade_values", ["допущен", "не допущен"])
    rejected = client.post(f"{BASE}/courses/{COURSE}/grades", json=grade_body(), headers=auth(who["staff"]))
    assert rejected.status_code == 422 and "value" in rejected.json()["fieldErrors"]
    created = client.post(
        f"{BASE}/courses/{COURSE}/grades", json=grade_body(value="допущен"), headers=auth(who["staff"])
    )
    assert created.status_code == 201
    gid = created.json()["id"]
    assert (
        client.put(
            f"{BASE}/courses/{COURSE}/grades/{gid}", json=grade_body(value="4"), headers=auth(who["staff"])
        ).status_code
        == 422
    )
    assert (
        client.get(f"{BASE}/me/diary?termId={TERM}", headers=auth(who["student"])).json()["current"][0][
            "data"
        ]["value"]
        == "допущен"
    )


@pytest.mark.parametrize("field", ["groupId", "subjectId", "termId"])
def test_grade_only_assignment_freezes_identity(client, field):
    who = tokens(client)
    admin = auth(who["admin"])
    subject = client.post(
        f"{BASE}/admin/subjects", json={"name": "Без опубликованных занятий"}, headers=admin
    ).json()
    body = {"subjectId": subject["id"], "groupId": str(GROUP), "teacherId": str(STAFF), "termId": str(TERM)}
    course = client.post(f"{BASE}/admin/courses", json=body, headers=admin).json()
    assert (
        client.post(
            f"{BASE}/courses/{course['id']}/grades", json=grade_body(), headers=auth(who["staff"])
        ).status_code
        == 201
    )
    other_term = client.post(
        f"{BASE}/admin/terms",
        json={"name": "Другой семестр", "start": "2027-01-01", "end": "2027-07-01"},
        headers=admin,
    ).json()
    replacements = {"groupId": str(CONTROL_GROUP), "subjectId": str(SUBJECT), "termId": other_term["id"]}
    response = client.put(
        f"{BASE}/admin/courses/{course['id']}", json=body | {field: replacements[field]}, headers=admin
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("put", f"/lessons/{LESSON}/attendance/me", None),
        ("get", f"/lessons/{LESSON}/attendance", None),
        ("put", f"/lessons/{LESSON}/attendance/{STUDENT}", {"status": "present"}),
        ("get", f"/courses/{COURSE}/students", None),
        ("get", f"/courses/{COURSE}/grades", None),
        ("post", f"/courses/{COURSE}/grades", grade_body()),
        ("put", f"/courses/{COURSE}/grades/{UUID(int=42)}", grade_body()),
        ("get", f"/me/diary?termId={TERM}", None),
    ],
)
def test_journal_requires_authentication(client, method, path, body):
    response = client.request(method, BASE + path, **({"json": body} if body else {}))
    assert response.status_code == 401
    assert set(response.json()) == {"code", "message", "fieldErrors"}


def test_blocked_staff_and_foreign_course_are_denied(client, db):
    who = tokens(client)
    assert (
        client.get(f"{BASE}/courses/{CONTROL_COURSE}/grades", headers=auth(who["staff"])).status_code == 403
    )
    assert (
        client.get(f"{BASE}/courses/{CONTROL_COURSE}/students", headers=auth(who["staff"])).status_code == 403
    )
    db.execute(sa.update(users).where(users.c.id == STAFF).values(blocked=True))
    db.commit()
    for path in (f"/courses/{COURSE}/grades", f"/courses/{COURSE}/students", f"/lessons/{LESSON}/attendance"):
        assert client.get(BASE + path, headers=auth(who["staff"])).status_code == 403
    assert (
        client.post(
            f"{BASE}/courses/{COURSE}/grades", json=grade_body(), headers=auth(who["staff"])
        ).status_code
        == 403
    )


def test_journal_openapi_matches_pdf(client):
    schema = client.get("/openapi.json").json()
    models = schema["components"]["schemas"]
    for name, fields in {
        "Attendance": {"person", "status", "updatedAt"},
        "GradeInput": {"studentId", "title", "value", "date"},
        "Grade": {"id", "courseId", "data"},
        "Diary": {"term", "courses", "current"},
    }.items():
        assert set(models[name]["properties"]) == set(models[name]["required"]) == fields
    assert models["GradeInput"]["properties"]["value"]["type"] == "string"
    assert set(models["AttendanceStatus"]["enum"]) == {"unmarked", "present", "absent"}
    assert schema["paths"]["/api/v1/courses/{course_id}/grades"]["post"]["responses"]["201"]["content"][
        "application/json"
    ]["schema"] == {"$ref": "#/components/schemas/Grade"}


@pytest.mark.parametrize("isolated_pg", ["0001_step1"], indirect=True)
def test_upgrade_existing_database_preserves_edits(isolated_pg):
    engine = isolated_pg
    with Session(engine) as db:
        seed(db)
        db.execute(sa.update(users).where(users.c.id == STUDENT).values(full_name="Сохранённое имя"))
        db.execute(sa.update(lesson_revisions).values(place="Сохранённая аудитория"))
        db.commit()
        common = [t for t in metadata.tables.values() if t.name not in {"attendance", "grades"}]
        before = {t.name: db.scalar(sa.select(sa.func.count()).select_from(t)) for t in common}
        password_hash = db.scalar(sa.select(users.c.password_hash).where(users.c.id == STUDENT))
    with engine.begin() as conn:
        config = Config("alembic.ini")
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        command.check(config)
    with Session(engine) as db:
        seed(db)
        db.commit()
        assert before == {t.name: db.scalar(sa.select(sa.func.count()).select_from(t)) for t in common}
        assert db.scalar(sa.select(users.c.full_name).where(users.c.id == STUDENT)) == "Сохранённое имя"
        assert db.scalar(sa.select(users.c.password_hash).where(users.c.id == STUDENT)) == password_hash
        assert set(db.scalars(sa.select(lesson_revisions.c.place))) == {"Сохранённая аудитория"}
        assert db.scalar(sa.select(sa.func.count()).select_from(attendance)) == 0
        assert db.scalar(sa.select(sa.func.count()).select_from(grades)) == 0


def test_seed_preserves_existing_journal_records(client, db, monkeypatch):
    who = tokens(client)
    at(monkeypatch, INSIDE)
    assert (
        client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(who["student"])).status_code == 200
    )
    at(monkeypatch, AT_END)
    assert (
        client.put(
            f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}",
            json={"status": "absent"},
            headers=auth(who["staff"]),
        ).status_code
        == 200
    )
    created = client.post(
        f"{BASE}/courses/{COURSE}/grades",
        json=grade_body(value="Сохранённый текст"),
        headers=auth(who["staff"]),
    )
    assert created.status_code == 201
    marks_before = db.execute(sa.select(attendance)).all()
    grades_before = db.execute(sa.select(grades)).all()
    seed(db)
    seed(db)
    assert db.execute(sa.select(attendance)).all() == marks_before
    assert db.execute(sa.select(grades)).all() == grades_before
