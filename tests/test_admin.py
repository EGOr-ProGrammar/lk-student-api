from datetime import datetime

import sqlalchemy as sa

from app.auth import passwords
from app.db import lesson_revisions, lessons, users
from app.seed import (
    CONTROL_LESSON,
    CONTROL_STAFF,
    CONTROL_STUDENT,
    COURSE,
    GROUP,
    LESSON,
    STAFF,
    SUBJECT,
    TERM,
)

BASE = "/api/v1"


def login(client, identifier="admin.demo", password="Admin-demo-2026!"):
    response = client.post(BASE + "/auth/login", json={"identifier": identifier, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def auth(token):
    return {"Authorization": "Bearer " + token["accessToken"]}


def lesson_body(course_id, place, start, end):
    return {"courseId": str(course_id), "startsAt": start, "endsAt": end, "place": place}


def visible_ids(client, token, day):
    response = client.get(BASE + "/me/lessons", params={"from": day, "to": day}, headers=auth(token))
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()}


def test_admin_is_closed_for_other_roles(client):
    assert client.get(BASE + "/admin/users").status_code == 401
    for identifier, password in (("student.demo", "Student-demo-2026!"), ("staff.demo", "Staff-demo-2026!")):
        response = client.get(BASE + "/admin/groups", headers=auth(login(client, identifier, password)))
        assert response.status_code == 403
        assert response.json()["code"] == "FORBIDDEN"
    admin = auth(login(client))
    response = client.get(BASE + "/admin/users", params={"q": "КОНТРОЛ", "role": "student"}, headers=admin)
    assert response.status_code == 200, response.text
    assert [row["data"]["login"] for row in response.json()] == ["student.control"]
    assert "$argon2" not in response.text


def test_catalog_accounts_and_profile_update(client, db):
    admin = auth(login(client))
    created = client.post(BASE + "/admin/groups", json={"name": "  Пилот-301  "}, headers=admin)
    assert created.status_code == 201, created.text
    group_id = created.json()["id"]
    assert created.json()["name"] == "Пилот-301"
    assert client.post(BASE + "/admin/groups", json={"name": "Пилот-301"}, headers=admin).status_code == 409
    renamed = client.put(BASE + f"/admin/groups/{group_id}", json={"name": "Пилот-302"}, headers=admin)
    assert renamed.status_code == 200 and renamed.json()["name"] == "Пилот-302"
    subject = client.post(BASE + "/admin/subjects", json={"name": "Пилотный предмет"}, headers=admin)
    assert subject.status_code == 201, subject.text
    password = "Visible-secret-2026!"
    user = client.post(
        BASE + "/admin/users",
        json={
            "login": "student.pilot",
            "fullName": "Студент Пилотный",
            "role": "student",
            "groupId": group_id,
            "year": 2,
            "blocked": False,
            "initialPassword": password,
        },
        headers=admin,
    )
    assert user.status_code == 201, user.text
    assert password not in user.text and "$argon2" not in user.text
    assert user.json()["data"]["groupId"] == group_id
    bare = {
        "login": "student.pilot",
        "fullName": "Студент Пилотный",
        "role": "student",
        "year": 2,
        "blocked": False,
    }
    assert client.post(BASE + "/admin/users", json=bare | {"initialPassword": password}, headers=admin).status_code == 422
    staff_body = {
        "login": "staff.bad",
        "fullName": "Ошибочный",
        "role": "staff",
        "groupId": group_id,
        "year": None,
        "blocked": False,
        "initialPassword": password,
    }
    assert client.post(BASE + "/admin/users", json=staff_body, headers=admin).status_code == 422
    duplicate = client.post(
        BASE + "/admin/users",
        json=bare | {"groupId": group_id, "initialPassword": password},
        headers=admin,
    )
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "CONFLICT"
    token = login(client, "student.pilot", password)
    profile = client.get(BASE + "/me", headers=auth(token)).json()
    assert profile["fullName"] == "Студент Пилотный"
    assert profile["group"]["name"] == "Пилот-302"
    assert profile["year"] == 2
    renamed_user = bare | {"groupId": group_id, "fullName": "Студент После правки"}
    updated = client.put(BASE + "/admin/users/" + user.json()["id"], json=renamed_user, headers=admin)
    assert updated.status_code == 200, updated.text
    assert client.get(BASE + "/me", headers=auth(token)).json()["fullName"] == "Студент После правки"
    stored = db.scalar(sa.select(users.c.password_hash).where(users.c.login == "student.pilot"))
    assert passwords.verify(password, stored)
    blocked = renamed_user | {"blocked": True}
    assert client.put(BASE + "/admin/users/" + user.json()["id"], json=blocked, headers=admin).status_code == 200
    assert client.get(BASE + "/me", headers=auth(token)).status_code == 403
    assert client.post(
        BASE + "/auth/login", json={"identifier": "student.pilot", "password": password}
    ).status_code == 403
    assert client.put(
        BASE + "/admin/users/" + user.json()["id"], json=renamed_user | {"blocked": False}, headers=admin
    ).status_code == 200
    assert client.get(BASE + "/me", headers=auth(token)).status_code == 401
    assert login(client, "student.pilot", password)["accessToken"]
    staff = next(row for row in client.get(BASE + "/admin/users", headers=admin).json() if row["id"] == str(STAFF))
    staff["data"]["role"] = "admin"
    rejected = client.put(BASE + "/admin/users/" + str(STAFF), json=staff["data"], headers=admin)
    assert rejected.status_code == 409
    assert db.scalar(sa.select(users.c.role).where(users.c.id == STAFF)) == "staff"
    term = client.post(
        BASE + "/admin/terms",
        json={"name": " ", "start": "2026-02-01", "end": "2026-01-01"},
        headers=admin,
    )
    assert term.status_code == 422
    term = client.post(
        BASE + "/admin/terms",
        json={"name": "Весна 2027", "start": "2027-02-01", "end": "2027-06-30"},
        headers=admin,
    )
    assert term.status_code == 201, term.text
    assert client.get(BASE + "/terms", headers=admin).json()[-1]["name"] == "Весна 2027"


def test_draft_stays_hidden_until_republication(client, db):
    admin = auth(login(client))
    subject = client.post(BASE + "/admin/subjects", json={"name": "Публикуемый предмет"}, headers=admin).json()
    course = client.post(
        BASE + "/admin/courses",
        json={"subjectId": subject["id"], "groupId": str(GROUP), "teacherId": str(STAFF), "termId": str(TERM)},
        headers=admin,
    )
    assert course.status_code == 201, course.text
    course_id = course.json()["id"]
    created = client.post(
        BASE + "/admin/lessons",
        json=lesson_body(course_id, "Аудитория А", "2026-12-10T10:00:00+03:00", "2026-12-10T11:30:00+03:00"),
        headers=admin,
    )
    assert created.status_code == 201, created.text
    lesson_id = created.json()["id"]
    assert created.json()["published"] is None
    assert created.json()["draft"]["place"] == "Аудитория А"
    student = login(client, "student.demo", "Student-demo-2026!")
    teacher = login(client, "staff.demo", "Staff-demo-2026!")
    assert lesson_id not in visible_ids(client, student, "2026-12-10")
    assert lesson_id not in visible_ids(client, teacher, "2026-12-10")
    published = client.put(BASE + f"/admin/lessons/{lesson_id}/publication", headers=admin)
    assert published.status_code == 200, published.text
    assert published.json()["draft"] is None and published.json()["published"]["place"] == "Аудитория А"
    assert lesson_id in visible_ids(client, student, "2026-12-10")
    assert lesson_id in visible_ids(client, teacher, "2026-12-10")
    assert lesson_id not in visible_ids(client, login(client, "student.control", "Student-control-2026!"), "2026-12-10")
    first_revision = db.scalar(sa.select(lessons.c.published_revision_id).where(lessons.c.id == lesson_id))
    again = client.put(BASE + f"/admin/lessons/{lesson_id}/publication", headers=admin)
    assert again.status_code == 200 and again.json()["published"]["place"] == "Аудитория А"
    assert db.scalar(sa.select(lessons.c.published_revision_id).where(lessons.c.id == lesson_id)) == first_revision
    moved = client.put(
        BASE + f"/admin/lessons/{lesson_id}",
        json=lesson_body(course_id, "Аудитория Б", "2026-12-11T12:00:00+03:00", "2026-12-11T13:00:00+03:00"),
        headers=admin,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["published"]["place"] == "Аудитория А"
    assert moved.json()["draft"]["place"] == "Аудитория Б"
    assert visible_ids(client, student, "2026-12-10") >= {lesson_id}
    assert lesson_id not in visible_ids(client, student, "2026-12-11")
    admin_day = client.get(
        BASE + "/admin/lessons", params={"from": "2026-12-11", "to": "2026-12-11"}, headers=admin
    )
    assert lesson_id in {row["id"] for row in admin_day.json()}
    republished = client.put(BASE + f"/admin/lessons/{lesson_id}/publication", headers=admin)
    assert republished.status_code == 200, republished.text
    assert republished.json()["draft"] is None and republished.json()["published"]["place"] == "Аудитория Б"
    assert lesson_id not in visible_ids(client, student, "2026-12-10")
    seen = client.get(
        BASE + "/me/lessons", params={"from": "2026-12-11", "to": "2026-12-11"}, headers=auth(student)
    ).json()
    row = next(item for item in seen if item["id"] == lesson_id)
    assert row["place"] == "Аудитория Б"
    assert datetime.fromisoformat(row["startsAt"]) == datetime.fromisoformat("2026-12-11T12:00:00+03:00")
    assert db.scalar(
        sa.select(sa.func.count()).select_from(lesson_revisions).where(lesson_revisions.c.lesson_id == lesson_id)
    ) == 2
    rejected = client.put(
        BASE + f"/admin/lessons/{lesson_id}",
        json=lesson_body(COURSE, "Чужое", "2026-12-11T12:00:00+03:00", "2026-12-11T13:00:00+03:00"),
        headers=admin,
    )
    assert rejected.status_code == 409
    assert db.scalar(
        sa.select(sa.func.count()).select_from(lesson_revisions).where(lesson_revisions.c.lesson_id == lesson_id)
    ) == 2


def test_published_assignment_changes_teacher_only(client):
    admin = auth(login(client))
    replacement = client.post(BASE + "/admin/subjects", json={"name": "Другая дисциплина"}, headers=admin)
    assert replacement.status_code == 201, replacement.text
    blocked = client.put(
        BASE + f"/admin/courses/{COURSE}",
        json={
            "subjectId": replacement.json()["id"],
            "groupId": str(GROUP),
            "teacherId": str(STAFF),
            "termId": str(TERM),
        },
        headers=admin,
    )
    assert blocked.status_code == 409
    open_subject = client.post(BASE + "/admin/subjects", json={"name": "Ещё без пар"}, headers=admin).json()
    fresh = client.post(
        BASE + "/admin/courses",
        json={
            "subjectId": open_subject["id"],
            "groupId": str(GROUP),
            "teacherId": str(STAFF),
            "termId": str(TERM),
        },
        headers=admin,
    )
    assert fresh.status_code == 201, fresh.text
    moved = client.put(
        BASE + f"/admin/courses/{fresh.json()['id']}",
        json={
            "subjectId": replacement.json()["id"],
            "groupId": str(GROUP),
            "teacherId": str(STAFF),
            "termId": str(TERM),
        },
        headers=admin,
    )
    assert moved.status_code == 200, moved.text
    switched = client.put(
        BASE + f"/admin/courses/{COURSE}",
        json={
            "subjectId": str(SUBJECT),
            "groupId": str(GROUP),
            "teacherId": str(CONTROL_STAFF),
            "termId": str(TERM),
        },
        headers=admin,
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["teacher"]["id"] == str(CONTROL_STAFF)
    demo_staff = login(client, "staff.demo", "Staff-demo-2026!")
    control_staff = login(client, "staff.control", "Staff-control-2026!")
    assert str(LESSON) not in visible_ids(client, demo_staff, "2026-12-07")
    assert str(LESSON) in visible_ids(client, control_staff, "2026-12-07")
    assert str(LESSON) in visible_ids(client, login(client, "student.demo", "Student-demo-2026!"), "2026-12-07")
    student_teacher = client.post(
        BASE + "/admin/courses",
        json={"subjectId": open_subject["id"], "groupId": str(GROUP), "teacherId": str(CONTROL_STUDENT), "termId": str(TERM)},
        headers=admin,
    )
    assert student_teacher.status_code == 409


def test_control_accounts_stay_on_their_own_schedule(client):
    demo_student = login(client, "student.demo", "Student-demo-2026!")
    control_student = login(client, "student.control", "Student-control-2026!")
    demo_staff = login(client, "staff.demo", "Staff-demo-2026!")
    control_staff = login(client, "staff.control", "Staff-control-2026!")
    assert visible_ids(client, demo_student, "2026-12-07") == {str(LESSON)}
    assert str(CONTROL_LESSON) not in visible_ids(client, demo_student, "2026-12-08")
    assert visible_ids(client, control_student, "2026-12-08") == {str(CONTROL_LESSON)}
    assert str(LESSON) not in visible_ids(client, control_student, "2026-12-07")
    assert str(CONTROL_LESSON) not in visible_ids(client, demo_staff, "2026-12-08")
    assert visible_ids(client, control_staff, "2026-12-08") == {str(CONTROL_LESSON)}
    assert str(LESSON) not in visible_ids(client, control_staff, "2026-12-07")


def test_lesson_validation_and_page(client):
    admin = auth(login(client))
    assert client.get("/admin").status_code == 200
    page = client.get("/admin")
    assert "text/html" in page.headers["content-type"]
    assert "login-form" in page.text
    assert "Веб-панель администратора" in page.text
    assert "/admin/static/boot.js" in page.text
    script = client.get("/admin/static/lessons.js")
    assert script.status_code == 200
    assert "Опубликовать" in script.text
    assert "Admin-demo-2026!" not in page.text
    assert "Admin-demo-2026!" not in script.text
    bad_range = client.get(BASE + "/admin/lessons", params={"from": "2026-12-12", "to": "2026-12-07"}, headers=admin)
    assert bad_range.status_code == 422
    naive = client.post(
        BASE + "/admin/lessons",
        json=lesson_body(COURSE, "Аудитория", "2026-12-10T10:00:00", "2026-12-10T11:00:00"),
        headers=admin,
    )
    assert naive.status_code == 422 and "startsAt" in naive.json()["fieldErrors"]
    order = client.post(
        BASE + "/admin/lessons",
        json=lesson_body(COURSE, "Аудитория", "2026-12-10T12:00:00+03:00", "2026-12-10T11:00:00+03:00"),
        headers=admin,
    )
    assert order.status_code == 422 and "endsAt" in order.json()["fieldErrors"]
    missing = client.put(
        BASE + "/admin/lessons/00000000-0000-4000-8000-000000000099",
        json=lesson_body(COURSE, "Аудитория", "2026-12-10T10:00:00+03:00", "2026-12-10T11:00:00+03:00"),
        headers=admin,
    )
    assert missing.status_code == 404
    assert client.post(
        BASE + "/admin/lessons",
        json=lesson_body(COURSE, "Аудитория", "2026-12-10T10:00:00+03:00", "2026-12-10T11:00:00+03:00"),
        headers=auth(login(client, "student.demo", "Student-demo-2026!")),
    ).status_code == 403
    schema = client.get("/openapi.json").json()
    models = schema["components"]["schemas"]
    assert set(models["AdminLesson"]["properties"]) == {"id", "published", "draft"}
    assert set(models["LessonInput"]["properties"]) == {"courseId", "startsAt", "endsAt", "place"}
    assert set(models["UserInput"]["properties"]) == {"login", "fullName", "role", "groupId", "year", "blocked"}
    assert "initialPassword" in models["UserCreate"]["properties"]
    publication = schema["paths"]["/api/v1/admin/lessons/{lesson_id}/publication"]["put"]
    assert publication["responses"]["422"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/Error"
    }
    assert "/admin" not in schema["paths"]

