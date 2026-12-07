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
ACCOUNTS = (
    (STUDENT, "student.demo", "Студент Демонстрационный", "student", "Student-demo-2026!"),
    (STAFF, "staff.demo", "Преподаватель Демонстрационный", "staff", "Staff-demo-2026!"),
    (ADMIN, "admin.demo", "Администратор Демонстрационный", "admin", "Admin-demo-2026!"),
)


def seed(db: Session):
    if settings().app_env != "local":
        raise RuntimeError("Seed is restricted to APP_ENV=local")
    db.execute(sa.text("SELECT pg_advisory_xact_lock(726021001)"))

    def add(table, **values):
        return db.scalar(insert(table).values(**values).on_conflict_do_nothing().returning(table.c.id))

    add(groups, id=GROUP, name="ДЕМО-101")
    add(subjects, id=SUBJECT, name="Демонстрационные основы программирования")
    for uid, login, name, role, password in ACCOUNTS:
        if not db.scalar(sa.select(users.c.id).where(sa.or_(users.c.id == uid, users.c.login == login))):
            add(
                users,
                id=uid,
                login=login,
                full_name=name,
                role=role,
                password_hash=passwords.hash(password),
                blocked=False,
                group_id=GROUP if role == "student" else None,
                year=1 if role == "student" else None,
            )
    add(terms, id=TERM, name="Демо: осень 2026", start_date=date(2026, 9, 1), end_date=date(2027, 1, 31))
    add(courses, id=COURSE, subject_id=SUBJECT, group_id=GROUP, teacher_id=STAFF, term_id=TERM)
    if add(lessons, id=LESSON):
        add(
            lesson_revisions,
            id=REVISION,
            lesson_id=LESSON,
            course_id=COURSE,
            starts_at=datetime.fromisoformat("2026-12-07T10:00:00+03:00"),
            ends_at=datetime.fromisoformat("2026-12-07T11:30:00+03:00"),
            place="Демо-аудитория 101",
        )
        db.execute(sa.update(lessons).where(lessons.c.id == LESSON).values(published_revision_id=REVISION))


def main():
    with Session(engine()) as db:
        seed(db)
        db.commit()
    print("Local seed v1 complete (existing records preserved)")


if __name__ == "__main__":
    main()
