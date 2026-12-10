"""Local fixture v1: insert missing records only; never repair or reset user data."""

from datetime import date, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth import passwords
from app.config import settings
from app.db import courses, engine, groups, lesson_revisions, lessons, subjects, terms, users


def seed_id(number: int):
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


GROUP, SUBJECT, STUDENT, STAFF, ADMIN, TERM, COURSE, LESSON, REVISION = [seed_id(n) for n in range(1, 10)]
CONTROL_GROUP, CONTROL_SUBJECT, CONTROL_STUDENT, CONTROL_STAFF = [seed_id(n) for n in range(10, 14)]
CONTROL_COURSE, CONTROL_LESSON, CONTROL_REVISION = [seed_id(n) for n in range(14, 17)]
ACCOUNTS = (
    (STUDENT, "student.demo", "Студент Демонстрационный", "student", "Student-demo-2026!"),
    (STAFF, "staff.demo", "Преподаватель Демонстрационный", "staff", "Staff-demo-2026!"),
    (ADMIN, "admin.demo", "Администратор Демонстрационный", "admin", "Admin-demo-2026!"),
)
CONTROL_ACCOUNTS = (
    (CONTROL_STUDENT, "student.control", "Студент Контрольный", "student", "Student-control-2026!"),
    (CONTROL_STAFF, "staff.control", "Преподаватель Контрольный", "staff", "Staff-control-2026!"),
)


def seed(db: Session):
    if settings().app_env != "local":
        raise RuntimeError("Seed is restricted to APP_ENV=local")
    db.execute(sa.text("SELECT pg_advisory_xact_lock(726021001)"))

    def add(table, **values):
        return db.scalar(insert(table).values(**values).on_conflict_do_nothing().returning(table.c.id))

    def ensure_user(uid, login, name, role, password, group_id, year):
        if not db.scalar(sa.select(users.c.id).where(sa.or_(users.c.id == uid, users.c.login == login))):
            add(
                users,
                id=uid,
                login=login,
                full_name=name,
                role=role,
                password_hash=passwords.hash(password),
                blocked=False,
                group_id=group_id,
                year=year,
            )

    def publish(lesson_id, revision_id, course_id, starts, ends, place):
        if not add(lessons, id=lesson_id):
            return
        add(
            lesson_revisions,
            id=revision_id,
            lesson_id=lesson_id,
            course_id=course_id,
            starts_at=datetime.fromisoformat(starts),
            ends_at=datetime.fromisoformat(ends),
            place=place,
        )
        db.execute(
            sa.update(lessons).where(lessons.c.id == lesson_id).values(published_revision_id=revision_id)
        )

    add(groups, id=GROUP, name="ДЕМО-101")
    add(groups, id=CONTROL_GROUP, name="КОНТРОЛЬ-201")
    add(subjects, id=SUBJECT, name="Демонстрационные основы программирования")
    add(subjects, id=CONTROL_SUBJECT, name="Контрольная дисциплина")
    for uid, login, name, role, password in ACCOUNTS:
        group_id = GROUP if role == "student" else None
        year = 1 if role == "student" else None
        ensure_user(uid, login, name, role, password, group_id, year)
    for uid, login, name, role, password in CONTROL_ACCOUNTS:
        ensure_user(
            uid,
            login,
            name,
            role,
            password,
            CONTROL_GROUP if role == "student" else None,
            1 if role == "student" else None,
        )
    add(terms, id=TERM, name="Демо: осень 2026", start_date=date(2026, 9, 1), end_date=date(2027, 1, 31))
    add(courses, id=COURSE, subject_id=SUBJECT, group_id=GROUP, teacher_id=STAFF, term_id=TERM)
    add(
        courses,
        id=CONTROL_COURSE,
        subject_id=CONTROL_SUBJECT,
        group_id=CONTROL_GROUP,
        teacher_id=CONTROL_STAFF,
        term_id=TERM,
    )
    publish(
        LESSON, REVISION, COURSE, "2026-12-07T10:00:00+03:00", "2026-12-07T11:30:00+03:00", "Демо-аудитория 101"
    )
    publish(
        CONTROL_LESSON,
        CONTROL_REVISION,
        CONTROL_COURSE,
        "2026-12-08T10:00:00+03:00",
        "2026-12-08T11:30:00+03:00",
        "Контрольная аудитория 201",
    )


def main():
    with Session(engine()) as db:
        seed(db)
        db.commit()
    print("Local seed v1 complete (existing records preserved)")


if __name__ == "__main__":
    main()
