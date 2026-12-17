from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import auth, clock
from app.config import Settings, settings
from app.db import courses, groups, lesson_revisions, lessons, metadata, sessions, terms, users
from app.seed import ACCOUNTS, COURSE, GROUP, LESSON, REVISION, STAFF, STUDENT, TERM, seed

BASE = "/api/v1"


def login(client, index=0):
    _, identifier, _, _, password = ACCOUNTS[index]
    response = client.post(BASE + "/auth/login", json={"identifier": identifier, "password": password})
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"accessToken", "refreshToken", "expiresAt"}
    return body


def headers(tokens):
    return {"Authorization": "Bearer " + tokens["accessToken"]}


@pytest.mark.parametrize("index", [0, 1, 2])
def test_accounts_profiles_courses(client, index):
    token = login(client, index)
    profile = client.get(BASE + "/me", headers=headers(token))
    assert profile.status_code == 200
    uid, _, name, role, _ = ACCOUNTS[index]
    assert profile.json() == {
        "id": str(uid),
        "fullName": name,
        "role": role,
        "group": {"id": str(GROUP), "name": "ДЕМО-101"} if index == 0 else None,
        "year": 1 if index == 0 else None,
    }
    response = client.get(BASE + "/terms", headers=headers(token))
    assert response.status_code == 200
    assert response.json()[0]["id"] == str(TERM)
    response = client.get(BASE + "/me/courses", params={"termId": str(TERM)}, headers=headers(token))
    if index == 2:
        assert response.status_code == 403
    else:
        assert response.status_code == 200
        assert response.json()[0]["teacher"]["id"] == str(STAFF)
        assert response.json()[0]["id"] == str(COURSE)


def test_errors_and_expiry(client, db):
    for identifier in ("student.demo", "unknown"):
        response = client.post(
            BASE + "/auth/login", json={"identifier": identifier, "password": "wrong-secret"}
        )
        assert response.status_code == 401
        assert "wrong-secret" not in response.text
        assert response.json()["code"] == "UNAUTHENTICATED"
    response = client.post(
        BASE + "/auth/login", json={"identifier": "student.demo", "password": {"secret": "hidden-secret"}}
    )
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message", "fieldErrors"}
    assert "hidden-secret" not in response.text
    assert "password" in response.json()["fieldErrors"]
    token = login(client)
    for value in (None, "invalid", "Bearer bad-token"):
        response = client.get(BASE + "/me", headers={"Authorization": value} if value else {})
        assert response.status_code == 401
        assert response.json()["code"] == "UNAUTHENTICATED"
    payload = jwt.decode(
        token["accessToken"],
        settings().jwt_secret.get_secret_value(),
        algorithms=["HS256"],
        audience="lk-student-app",
    )
    payload["exp"] = auth.now() - timedelta(seconds=1)
    expired = jwt.encode(payload, settings().jwt_secret.get_secret_value(), algorithm="HS256")
    assert client.get(BASE + "/me", headers={"Authorization": "Bearer " + expired}).status_code == 401
    db.execute(sa.update(sessions).values(expires_at=auth.now() - timedelta(seconds=1)))
    db.commit()
    assert client.get(BASE + "/me", headers=headers(token)).status_code == 401
    assert (
        client.post(BASE + "/auth/refresh", json={"refreshToken": token["refreshToken"]}).status_code == 401
    )


def test_rotation_logout_and_ownership(client, db):
    original = login(client)
    rotated = client.post(BASE + "/auth/refresh", json={"refreshToken": original["refreshToken"]})
    assert rotated.status_code == 200
    rotated = rotated.json()
    assert rotated["refreshToken"] != original["refreshToken"]
    assert (
        client.post(BASE + "/auth/refresh", json={"refreshToken": original["refreshToken"]}).status_code
        == 401
    )
    stored = db.scalar(sa.select(sessions.c.refresh_hash).where(sessions.c.user_id == STUDENT))
    assert stored == auth.digest(rotated["refreshToken"])
    other_student_session = login(client)
    staff = login(client, 1)
    assert (
        client.post(
            BASE + "/auth/logout", headers=headers(rotated), json={"refreshToken": staff["refreshToken"]}
        ).status_code
        == 403
    )
    assert (
        client.post(BASE + "/auth/logout", json={"refreshToken": rotated["refreshToken"]}).status_code == 401
    )
    response = client.post(
        BASE + "/auth/logout", headers=headers(rotated), json={"refreshToken": rotated["refreshToken"]}
    )
    assert response.status_code == 204 and response.content == b""
    assert (
        client.post(BASE + "/auth/refresh", json={"refreshToken": rotated["refreshToken"]}).status_code == 401
    )
    assert client.get(BASE + "/me", headers=headers(rotated)).status_code == 401
    assert client.get(BASE + "/me", headers=headers(other_student_session)).status_code == 200
    assert client.get(BASE + "/me", headers=headers(staff)).status_code == 200


def test_block_revokes_all_sessions_even_after_unblock(client, db):
    tokens = [login(client), login(client)]
    db.execute(sa.update(users).where(users.c.id == STUDENT).values(blocked=True))
    db.commit()
    assert (
        db.scalar(
            sa.select(sa.func.count())
            .select_from(sessions)
            .where(sessions.c.user_id == STUDENT, sessions.c.revoked_at.is_(None))
        )
        == 0
    )
    for token in tokens:
        assert client.get(BASE + "/me", headers=headers(token)).status_code == 403
        assert (
            client.post(BASE + "/auth/refresh", json={"refreshToken": token["refreshToken"]}).status_code
            == 403
        )
    response = client.post(
        BASE + "/auth/login", json={"identifier": ACCOUNTS[0][1], "password": ACCOUNTS[0][4]}
    )
    assert response.status_code == 403
    db.execute(sa.update(users).where(users.c.id == STUDENT).values(blocked=False))
    db.commit()
    assert client.get(BASE + "/me", headers=headers(tokens[0])).status_code == 401
    assert (
        client.post(BASE + "/auth/refresh", json={"refreshToken": tokens[0]["refreshToken"]}).status_code
        == 401
    )


def add_lesson(db, course_id=COURSE, published=True, starts="2026-12-07T10:00:00+03:00"):
    from datetime import datetime

    lid, rid = uuid4(), uuid4()
    starts = datetime.fromisoformat(starts)
    db.execute(sa.insert(lessons).values(id=lid))
    db.execute(
        sa.insert(lesson_revisions).values(
            id=rid,
            lesson_id=lid,
            course_id=course_id,
            starts_at=starts,
            ends_at=starts + timedelta(hours=1),
            place="Изолированное тестовое занятие",
        )
    )
    db.execute(
        sa.update(lessons)
        .where(lessons.c.id == lid)
        .values(**{"published_revision_id" if published else "draft_revision_id": rid})
    )
    return lid


def test_published_scope_timezone_boundaries(client, db, monkeypatch):
    # The seed lesson is on 7 Dec 2026. Keep the check-in window closed no matter when the suite runs.
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 12, 1, 9, tzinfo=UTC))
    group, teacher, course = uuid4(), uuid4(), uuid4()
    db.execute(sa.insert(groups).values(id=group, name="Чужая группа"))
    db.execute(
        sa.insert(users).values(
            id=teacher,
            login="other.staff",
            full_name="Чужой преподаватель",
            password_hash=auth.passwords.hash("fictional"),
            role="staff",
            blocked=False,
        )
    )
    db.execute(
        sa.insert(courses).values(
            id=course,
            subject_id=db.scalar(sa.select(courses.c.subject_id).where(courses.c.id == COURSE)),
            group_id=group,
            teacher_id=teacher,
            term_id=TERM,
        )
    )
    add_lesson(db, course_id=course)  # foreign group and teacher
    add_lesson(db, published=False)  # draft only
    boundary_start = add_lesson(db, starts="2026-12-06T21:00:00+00:00")
    boundary_end = add_lesson(db, starts="2026-12-07T20:59:59+00:00")
    add_lesson(db, starts="2026-12-07T21:00:00+00:00")  # next Moscow day
    add_lesson(db, starts="2026-12-06T20:59:59+00:00")  # previous Moscow day
    # A draft of the published seed lesson must not replace the published location.
    draft = uuid4()
    db.execute(
        sa.insert(lesson_revisions).values(
            id=draft,
            lesson_id=LESSON,
            course_id=COURSE,
            starts_at=auth.now(),
            ends_at=auth.now() + timedelta(hours=1),
            place="НЕ ОПУБЛИКОВАНО",
        )
    )
    db.execute(sa.update(lessons).where(lessons.c.id == LESSON).values(draft_revision_id=draft))
    db.commit()
    for index in (0, 1):
        token = login(client, index)
        response = client.get(
            BASE + "/me/lessons", params={"from": "2026-12-07", "to": "2026-12-07"}, headers=headers(token)
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert {r["id"] for r in data} == {str(LESSON), str(boundary_start), str(boundary_end)}
        assert all(r["canCheckIn"] is False and r["myAttendance"] is None for r in data)
        assert next(r for r in data if r["id"] == str(LESSON))["place"] == "Демо-аудитория 101"
        bad = client.get(
            BASE + "/me/lessons", params={"from": "2026-12-08", "to": "2026-12-07"}, headers=headers(token)
        )
        assert bad.status_code == 422
        assert (
            client.get(
                BASE + "/me/courses", params={"termId": "not-uuid"}, headers=headers(token)
            ).status_code
            == 422
        )
    # Reassignment transfers access to the current teacher without changing lesson revisions.
    db.execute(sa.update(courses).where(courses.c.id == COURSE).values(teacher_id=teacher))
    db.commit()
    assert (
        client.get(
            BASE + "/me/lessons?from=2026-12-07&to=2026-12-07", headers=headers(login(client, 1))
        ).json()
        == []
    )
    new_teacher = client.post(
        BASE + "/auth/login", json={"identifier": "other.staff", "password": "fictional"}
    )
    assert new_teacher.status_code == 200
    visible = client.get(
        BASE + "/me/lessons?from=2026-12-07&to=2026-12-07", headers=headers(new_teacher.json())
    )
    assert str(LESSON) in {row["id"] for row in visible.json()}


def test_seed_preserves_edits_and_counts(db):
    counts = {t.name: db.scalar(sa.select(sa.func.count()).select_from(t)) for t in metadata.tables.values()}
    changed_hash = auth.passwords.hash("changed-password")
    db.execute(
        sa.update(users)
        .where(users.c.id == STUDENT)
        .values(password_hash=changed_hash, full_name="Новое имя")
    )
    db.execute(
        sa.update(lesson_revisions)
        .where(lesson_revisions.c.id == REVISION)
        .values(place="Изменённая аудитория")
    )
    seed(db)
    seed(db)
    assert counts == {
        t.name: db.scalar(sa.select(sa.func.count()).select_from(t)) for t in metadata.tables.values()
    }
    assert db.scalar(sa.select(users.c.password_hash).where(users.c.id == STUDENT)) == changed_hash
    assert (
        db.scalar(sa.select(lesson_revisions.c.place).where(lesson_revisions.c.id == REVISION))
        == "Изменённая аудитория"
    )


def test_database_constraints(db):
    invalid = [
        sa.update(users).where(users.c.id == STUDENT).values(year=None),
        sa.update(users).where(users.c.id == STUDENT).values(year=0),
        sa.update(users).where(users.c.id == STUDENT).values(group_id=None),
        sa.update(users).where(users.c.id == STAFF).values(group_id=GROUP),
        sa.update(courses).where(courses.c.id == COURSE).values(teacher_id=STUDENT),
        sa.update(users).where(users.c.id == STAFF).values(role="admin"),
        sa.update(terms).where(terms.c.id == TERM).values(start_date="2028-01-01"),
        sa.update(lesson_revisions)
        .where(lesson_revisions.c.id == REVISION)
        .values(ends_at="2020-01-01T00:00:00Z"),
        sa.delete(groups).where(groups.c.id == GROUP),
    ]
    other_lesson = add_lesson(db)
    other_revision = db.scalar(sa.select(lessons.c.published_revision_id).where(lessons.c.id == other_lesson))
    for column in (lessons.c.published_revision_id, lessons.c.draft_revision_id):
        invalid.append(sa.update(lessons).where(lessons.c.id == LESSON).values({column: other_revision}))
    for statement in invalid:
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(statement)


def test_production_seed_guard():
    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://unused",
            jwt_secret="x" * 40,
            app_env="production",
            auto_seed=True,
        )


def test_openapi_contract(client):
    schema = client.get("/openapi.json").json()
    models = schema["components"]["schemas"]
    expected = {
        "LoginInput": {"identifier", "password"},
        "Session": {"accessToken", "refreshToken", "expiresAt"},
        "Profile": {"id", "fullName", "role", "group", "year"},
        "Error": {"code", "message", "fieldErrors"},
        "Term": {"id", "name", "start", "end"},
        "Course": {"id", "subject", "group", "teacher", "termId"},
        "Lesson": {"id", "course", "startsAt", "endsAt", "place", "canCheckIn", "myAttendance"},
    }
    for model, fields in expected.items():
        assert set(models[model]["properties"]) == fields
        assert set(models[model]["required"]) == fields
    assert models["Role"]["enum"] == ["student", "staff", "admin"]
    for route in schema["paths"].values():
        for operation in route.values():
            assert operation["responses"]["422"]["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/Error"
            }


def test_concurrent_refresh_consumed_once(pg_engine):
    # Separate committed transactions and connections, not the per-test savepoint.
    from app.main import app

    with Session(pg_engine) as db:
        seed(db)
        db.commit()
    with TestClient(app) as client:
        original = login(client)

    def consume():
        with TestClient(app) as client:
            return client.post(
                BASE + "/auth/refresh", json={"refreshToken": original["refreshToken"]}
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: consume(), range(2)))
    assert sorted(codes) == [200, 401]
