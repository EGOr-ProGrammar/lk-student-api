from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from app import dto
from app.config import settings
from app.db import courses, groups, subjects, users
from app.errors import APIError


def course_query():
    return sa.select(
        courses,
        subjects.c.name.label("subject_name"),
        groups.c.name.label("group_name"),
        users.c.full_name.label("teacher_name"),
    ).select_from(courses.join(subjects).join(groups).join(users, courses.c.teacher_id == users.c.id))


def course_dto(row):
    return dto.Course(
        id=row["id"],
        subject=dto.Ref(id=row["subject_id"], name=row["subject_name"]),
        group=dto.Ref(id=row["group_id"], name=row["group_name"]),
        teacher=dto.Ref(id=row["teacher_id"], name=row["teacher_name"]),
        term_id=row["term_id"],
    )


def lesson_bounds(from_date: date, to_date: date):
    """Inclusive calendar dates in the university timezone, matched by lesson start."""
    if from_date > to_date or to_date == date.max:
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "Некорректный диапазон дат",
            {"to": "Дата должна быть не раньше from и меньше 9999-12-31"},
        )
    zone = ZoneInfo(settings().university_timezone)
    start = datetime.combine(from_date, time.min, zone)
    end = datetime.combine(to_date + timedelta(days=1), time.min, zone)
    return start, end
