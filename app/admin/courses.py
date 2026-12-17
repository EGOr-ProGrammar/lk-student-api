from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import dto
from app.admin.common import abandon, persist
from app.db import courses, get_db, grades, groups, lesson_revisions, lessons, subjects, terms, users
from app.errors import APIError
from app.read import course_dto, course_query


class CourseService:
    def list_courses(self, db, term_id):
        if not db.scalar(sa.select(terms.c.id).where(terms.c.id == term_id)):
            raise APIError(404, "NOT_FOUND", "Семестр не найден")
        rows = db.execute(course_query().where(courses.c.term_id == term_id).order_by(subjects.c.name, courses.c.id))
        return [course_dto(row) for row in rows.mappings()]

    def create_course(self, db, body):
        self.lock_staff(db, body.teacher_id)
        self.require_refs(db, body)
        self.assignment_clash(db, body)
        course_id = uuid4()
        db.execute(
            sa.insert(courses).values(
                id=course_id,
                subject_id=body.subject_id,
                group_id=body.group_id,
                teacher_id=body.teacher_id,
                term_id=body.term_id,
            )
        )
        persist(db)
        return self.course_by_id(db, course_id)

    def update_course(self, db, course_id, body):
        self.lock_staff(db, body.teacher_id)
        course = db.execute(sa.select(courses).where(courses.c.id == course_id).with_for_update()).mappings().first()
        if not course:
            abandon(db, 404, "NOT_FOUND", "Назначение не найдено")
        self.require_refs(db, body)
        frozen = (
            course["subject_id"] != body.subject_id
            or course["group_id"] != body.group_id
            or course["term_id"] != body.term_id
        )
        if frozen and self.published_for(db, course_id):
            abandon(
                db,
                409,
                "CONFLICT",
                "У назначения есть опубликованные занятия или оценки: группу, дисциплину и семестр менять нельзя",
            )
        self.assignment_clash(db, body, course_id)
        db.execute(
            sa.update(courses)
            .where(courses.c.id == course_id)
            .values(
                subject_id=body.subject_id,
                group_id=body.group_id,
                teacher_id=body.teacher_id,
                term_id=body.term_id,
            )
        )
        persist(db)
        return self.course_by_id(db, course_id)

    def lock_staff(self, db, teacher_id):
        # Share-lock the user before the course row. The teacher trigger locks users the same way.
        teacher = (
            db.execute(sa.select(users).where(users.c.id == teacher_id).with_for_update(read=True)).mappings().first()
        )
        if not teacher:
            abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"teacherId": "Пользователь не найден"})
        if teacher["role"] != dto.Role.staff:
            abandon(db, 409, "CONFLICT", "Назначить можно только преподавателя")
        return teacher

    def require_refs(self, db, body):
        for table, ident, field, message in (
            (subjects, body.subject_id, "subjectId", "Дисциплина не найдена"),
            (groups, body.group_id, "groupId", "Группа не найдена"),
            (terms, body.term_id, "termId", "Семестр не найден"),
        ):
            if not db.scalar(sa.select(table.c.id).where(table.c.id == ident)):
                abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {field: message})

    def assignment_clash(self, db, body, course_id=None):
        query = sa.select(courses.c.id).where(
            courses.c.subject_id == body.subject_id,
            courses.c.group_id == body.group_id,
            courses.c.term_id == body.term_id,
        )
        if course_id is not None:
            query = query.where(courses.c.id != course_id)
        if db.scalar(query):
            abandon(db, 409, "CONFLICT", "Такое назначение уже есть")

    def published_for(self, db, course_id):
        published_lessons = db.scalar(
            sa.select(sa.func.count())
            .select_from(lessons)
            .join(
                lesson_revisions,
                sa.and_(
                    lesson_revisions.c.lesson_id == lessons.c.id,
                    lesson_revisions.c.id == lessons.c.published_revision_id,
                ),
            )
            .where(lesson_revisions.c.course_id == course_id)
        )
        recorded_grades = db.scalar(
            sa.select(sa.func.count()).select_from(grades).where(grades.c.course_id == course_id)
        )
        return (published_lessons or 0) + (recorded_grades or 0)

    def course_by_id(self, db, course_id):
        row = db.execute(course_query().where(courses.c.id == course_id)).mappings().first()
        if not row:
            raise APIError(404, "NOT_FOUND", "Назначение не найдено")
        return course_dto(row)


def course_routes(service: CourseService):
    router = APIRouter()

    @router.get("/courses", response_model=list[dto.Course])
    def list_courses(term_id: UUID = Query(alias="termId"), db: Session = Depends(get_db)):
        return service.list_courses(db, term_id)

    @router.post("/courses", status_code=201, response_model=dto.Course)
    def create_course(body: dto.CourseInput, db: Session = Depends(get_db)):
        return service.create_course(db, body)

    @router.put("/courses/{course_id}", response_model=dto.Course)
    def update_course(course_id: UUID, body: dto.CourseInput, db: Session = Depends(get_db)):
        return service.update_course(db, course_id, body)

    return router
