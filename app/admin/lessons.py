from datetime import date
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import dto
from app.admin.common import abandon, cleaned, persist
from app.db import courses, get_db, lesson_revisions, lessons
from app.errors import APIError
from app.read import lesson_bounds


class LessonService:
    def list_lessons(self, db, from_date, to_date):
        start, end = lesson_bounds(from_date, to_date)
        published = lesson_revisions.alias("published_hit")
        draft = lesson_revisions.alias("draft_hit")
        matched = (
            sa.select(lessons.c.id.label("lesson_id"))
            .select_from(
                lessons.outerjoin(
                    published,
                    sa.and_(
                        published.c.lesson_id == lessons.c.id, published.c.id == lessons.c.published_revision_id
                    ),
                ).outerjoin(
                    draft, sa.and_(draft.c.lesson_id == lessons.c.id, draft.c.id == lessons.c.draft_revision_id)
                )
            )
            .where(
                sa.or_(
                    sa.and_(published.c.starts_at >= start, published.c.starts_at < end),
                    sa.and_(draft.c.starts_at >= start, draft.c.starts_at < end),
                )
            )
            .subquery("matched_lessons")
        )
        rows = [
            self.lesson_out(row)
            for row in db.execute(self.lesson_select().where(lessons.c.id.in_(sa.select(matched.c.lesson_id)))).mappings()
        ]
        rows.sort(key=lambda item: ((item.published or item.draft).starts_at, str(item.id)))
        return rows

    def create_lesson(self, db, body):
        place = self.lesson_values(body)
        self.require_course_row(db, body.course_id)
        lesson_id = uuid4()
        db.execute(sa.insert(lessons).values(id=lesson_id))
        self.add_revision(db, lesson_id, body, place)
        result = self.lesson_by_id(db, lesson_id)
        persist(db)
        return result

    def save_draft(self, db, lesson_id, body):
        place = self.lesson_values(body)
        lesson = self.lock_lesson(db, lesson_id)
        self.require_course_row(db, body.course_id)
        if lesson["published_revision_id"] is not None:
            published_course = db.scalar(
                sa.select(lesson_revisions.c.course_id).where(lesson_revisions.c.id == lesson["published_revision_id"])
            )
            if published_course != body.course_id:
                abandon(db, 409, "CONFLICT", "После публикации назначение занятия фиксируется")
        self.add_revision(db, lesson_id, body, place)
        result = self.lesson_by_id(db, lesson_id)
        persist(db)
        return result

    def publish(self, db, lesson_id):
        lesson = self.lock_lesson(db, lesson_id)
        if lesson["draft_revision_id"] is None:
            if lesson["published_revision_id"] is None:
                abandon(db, 409, "CONFLICT", "Нет версии для публикации")
            result = self.lesson_by_id(db, lesson_id)
            persist(db)
            return result
        draft_course = db.scalar(
            sa.select(lesson_revisions.c.course_id).where(lesson_revisions.c.id == lesson["draft_revision_id"])
        )
        # Course edits lock this row FOR UPDATE. Share-lock it here so publication cannot
        # commit between that edit's "no published lessons" check and its own commit.
        if db.scalar(sa.select(courses.c.id).where(courses.c.id == draft_course).with_for_update(read=True)) is None:
            abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"courseId": "Назначение не найдено"})
        if lesson["published_revision_id"] is not None:
            published_course = db.scalar(
                sa.select(lesson_revisions.c.course_id).where(lesson_revisions.c.id == lesson["published_revision_id"])
            )
            if published_course != draft_course:
                abandon(db, 409, "CONFLICT", "После публикации назначение занятия фиксируется")
        db.execute(
            sa.update(lessons)
            .where(lessons.c.id == lesson_id)
            .values(published_revision_id=lesson["draft_revision_id"], draft_revision_id=None)
        )
        result = self.lesson_by_id(db, lesson_id)
        persist(db)
        return result

    def lesson_values(self, body):
        place = cleaned(body.place, "place")
        self.aware(body.starts_at, "startsAt")
        self.aware(body.ends_at, "endsAt")
        if body.starts_at >= body.ends_at:
            raise APIError(
                422,
                "VALIDATION_ERROR",
                "Проверьте параметры запроса",
                {"endsAt": "Окончание должно быть позже начала"},
            )
        return place

    def aware(self, moment, field):
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise APIError(
                422,
                "VALIDATION_ERROR",
                "Проверьте параметры запроса",
                {field: "Укажите смещение часового пояса"},
            )

    def require_course_row(self, db, course_id):
        if not db.scalar(sa.select(courses.c.id).where(courses.c.id == course_id)):
            abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"courseId": "Назначение не найдено"})

    def lesson_input(self, course_id, starts_at, ends_at, place):
        if course_id is None:
            return None
        return dto.LessonInput(course_id=course_id, starts_at=starts_at, ends_at=ends_at, place=place)

    def lesson_select(self):
        published = lesson_revisions.alias("published_revision")
        draft = lesson_revisions.alias("draft_revision")
        return (
            sa.select(
                lessons.c.id,
                published.c.course_id.label("published_course_id"),
                published.c.starts_at.label("published_starts_at"),
                published.c.ends_at.label("published_ends_at"),
                published.c.place.label("published_place"),
                draft.c.course_id.label("draft_course_id"),
                draft.c.starts_at.label("draft_starts_at"),
                draft.c.ends_at.label("draft_ends_at"),
                draft.c.place.label("draft_place"),
            )
            .select_from(
                lessons.outerjoin(
                    published,
                    sa.and_(published.c.lesson_id == lessons.c.id, published.c.id == lessons.c.published_revision_id),
                ).outerjoin(
                    draft,
                    sa.and_(draft.c.lesson_id == lessons.c.id, draft.c.id == lessons.c.draft_revision_id),
                )
            )
        )

    def lesson_out(self, row):
        return dto.AdminLesson(
            id=row["id"],
            published=self.lesson_input(
                row["published_course_id"],
                row["published_starts_at"],
                row["published_ends_at"],
                row["published_place"],
            ),
            draft=self.lesson_input(
                row["draft_course_id"], row["draft_starts_at"], row["draft_ends_at"], row["draft_place"]
            ),
        )

    def lesson_by_id(self, db, lesson_id):
        row = db.execute(self.lesson_select().where(lessons.c.id == lesson_id)).mappings().first()
        if not row:
            raise APIError(404, "NOT_FOUND", "Занятие не найдено")
        return self.lesson_out(row)

    def lock_lesson(self, db, lesson_id):
        lesson = db.execute(sa.select(lessons).where(lessons.c.id == lesson_id).with_for_update()).mappings().first()
        if not lesson:
            abandon(db, 404, "NOT_FOUND", "Занятие не найдено")
        return lesson

    def add_revision(self, db, lesson_id, body, place):
        revision_id = uuid4()
        db.execute(
            sa.insert(lesson_revisions).values(
                id=revision_id,
                lesson_id=lesson_id,
                course_id=body.course_id,
                starts_at=body.starts_at,
                ends_at=body.ends_at,
                place=place,
            )
        )
        db.execute(sa.update(lessons).where(lessons.c.id == lesson_id).values(draft_revision_id=revision_id))


def lesson_routes(service: LessonService):
    router = APIRouter()

    @router.get("/lessons", response_model=list[dto.AdminLesson])
    def list_lessons(
        from_date: date = Query(alias="from"),
        to_date: date = Query(alias="to"),
        db: Session = Depends(get_db),
    ):
        return service.list_lessons(db, from_date, to_date)

    @router.post("/lessons", status_code=201, response_model=dto.AdminLesson)
    def create_lesson(body: dto.LessonInput, db: Session = Depends(get_db)):
        return service.create_lesson(db, body)

    @router.put("/lessons/{lesson_id}", response_model=dto.AdminLesson)
    def save_lesson_draft(lesson_id: UUID, body: dto.LessonInput, db: Session = Depends(get_db)):
        return service.save_draft(db, lesson_id, body)

    @router.put("/lessons/{lesson_id}/publication", response_model=dto.AdminLesson)
    def publish_lesson(lesson_id: UUID, db: Session = Depends(get_db)):
        return service.publish(db, lesson_id)

    return router
