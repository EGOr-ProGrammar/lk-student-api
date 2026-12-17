import sqlalchemy as sa

from app import dto
from app.db import courses, lesson_revisions, lessons, users
from app.errors import APIError


def abandon(db, status, code, message, fields=None):
    db.rollback()
    raise APIError(status, code, message, fields)


def cleaned(value, field):
    text = value.strip()
    if not text:
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "Проверьте параметры запроса",
            {field: "Некорректное или отсутствующее значение"},
        )
    return text


def lock_users(db, *user_ids):
    """Lock account rows in id order. Call this before lesson or course locks."""
    locked = {}
    for user_id in sorted(set(user_ids), key=lambda item: item.int):
        locked[user_id] = (
            db.execute(sa.select(users).where(users.c.id == user_id).with_for_update()).mappings().first()
        )
    return locked


def lock_published(db, lesson_id):
    lesson = (
        db.execute(sa.select(lessons).where(lessons.c.id == lesson_id).with_for_update()).mappings().first()
    )
    if not lesson or lesson["published_revision_id"] is None:
        abandon(db, 404, "NOT_FOUND", "Занятие не найдено")
    course_id = db.scalar(
        sa.select(lesson_revisions.c.course_id).where(
            lesson_revisions.c.id == lesson["published_revision_id"]
        )
    )
    # Reassignment locks the course FOR UPDATE. Hold a shared lock until the mark
    # commits so the teacher/group cannot change between authorization and writing.
    db.execute(sa.select(courses.c.id).where(courses.c.id == course_id).with_for_update(read=True)).one()
    return (
        db.execute(
            sa.select(
                lesson_revisions.c.course_id,
                lesson_revisions.c.starts_at,
                lesson_revisions.c.ends_at,
                courses.c.group_id,
                courses.c.teacher_id,
            )
            .select_from(lesson_revisions.join(courses, courses.c.id == lesson_revisions.c.course_id))
            .where(lesson_revisions.c.id == lesson["published_revision_id"])
        )
        .mappings()
        .one()
    )


def attendance_out(user_id, name, status, updated_at):
    return dto.Attendance(
        person=dto.Ref(id=user_id, name=name),
        status=status,
        updated_at=updated_at,
    )


def open_for_check_in(starts_at, ends_at, moment):
    return starts_at <= moment < ends_at
