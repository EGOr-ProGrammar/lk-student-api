import sqlalchemy as sa

from app import auth, clock, dto
from app.db import attendance, courses, lesson_revisions, lessons, subjects, terms
from app.errors import APIError
from app.journal.common import open_for_check_in
from app.read import course_dto, course_query, lesson_bounds


class ScheduleService:
    def list_terms(self, db):
        return [
            dto.Term(id=r.id, name=r.name, start=r.start_date, end=r.end_date)
            for r in db.execute(sa.select(terms).order_by(terms.c.start_date, terms.c.id))
        ]

    def my_courses(self, db, user, term_id):
        if not db.scalar(sa.select(terms.c.id).where(terms.c.id == term_id)):
            raise APIError(404, "NOT_FOUND", "Семестр не найден")
        rows = db.execute(
            course_query()
            .where(courses.c.term_id == term_id, auth.course_scope(user))
            .order_by(subjects.c.name, courses.c.id)
        ).mappings()
        return [course_dto(r) for r in rows]

    def my_lessons(self, db, user, from_date, to_date):
        start, end = lesson_bounds(from_date, to_date)
        student_id = user["id"] if user["role"] == "student" else None
        query = (
            course_query()
            .add_columns(
                lessons.c.id.label("lesson_id"),
                lesson_revisions.c.starts_at,
                lesson_revisions.c.ends_at,
                lesson_revisions.c.place,
            )
            .join(lesson_revisions, lesson_revisions.c.course_id == courses.c.id)
            .join(
                lessons,
                sa.and_(
                    lessons.c.id == lesson_revisions.c.lesson_id,
                    lessons.c.published_revision_id == lesson_revisions.c.id,
                ),
            )
            .where(
                lesson_revisions.c.starts_at >= start,
                lesson_revisions.c.starts_at < end,
                auth.course_scope(user),
            )
            .order_by(lesson_revisions.c.starts_at, lessons.c.id)
        )
        if student_id is not None:
            query = query.outerjoin(
                attendance,
                sa.and_(attendance.c.lesson_id == lessons.c.id, attendance.c.student_id == student_id),
            ).add_columns(
                attendance.c.status.label("my_status"),
                attendance.c.updated_at.label("my_updated_at"),
            )
        records = db.execute(query).mappings().all()
        moment = clock.now()
        rows = []
        for record in records:
            mine = None
            if student_id is not None and record["my_status"]:
                mine = dto.Attendance(
                    person=dto.Ref(id=student_id, name=user["full_name"]),
                    status=record["my_status"],
                    updated_at=record["my_updated_at"],
                )
            rows.append(
                dto.Lesson(
                    id=record["lesson_id"],
                    course=course_dto(record),
                    starts_at=record["starts_at"],
                    ends_at=record["ends_at"],
                    place=record["place"],
                    can_check_in=student_id is not None
                    and mine is None
                    and open_for_check_in(record["starts_at"], record["ends_at"], moment),
                    my_attendance=mine,
                )
            )
        return rows
