from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import clock, dto
from app.auth import course_scope, require_course, require_roles
from app.db import courses, get_db, grades, subjects, terms, users
from app.errors import APIError
from app.journal.common import abandon, cleaned, lock_users
from app.read import course_dto, course_query


def grade_out(row):
    return dto.Grade(
        id=row["id"],
        course_id=row["course_id"],
        data=dto.GradeInput(
            student_id=row["student_id"], title=row["title"], value=row["value"], date=row["grade_date"]
        ),
    )


def grade_rows(db, course_id, student_id=None):
    query = sa.select(grades).where(grades.c.course_id == course_id).order_by(
        grades.c.grade_date, grades.c.title, grades.c.id
    )
    if student_id is not None:
        query = query.where(grades.c.student_id == student_id)
    return [grade_out(row) for row in db.execute(query).mappings()]


def load_course(db, course_id):
    course = db.execute(sa.select(courses).where(courses.c.id == course_id)).mappings().first()
    if not course:
        raise APIError(404, "NOT_FOUND", "Назначение не найдено")
    return course


def sees_course(db, user, course_id):
    if user["role"] in ("student", "staff") and db.scalar(
        sa.select(courses.c.id).where(courses.c.id == course_id, course_scope(user))
    ):
        return True
    # A grade already given stays readable by that student after a group transfer.
    return user["role"] == "student" and db.scalar(
        sa.select(grades.c.id).where(grades.c.course_id == course_id, grades.c.student_id == user["id"])
    )


def list_for_course(db, user, course_id):
    load_course(db, course_id)
    if not sees_course(db, user, course_id):
        raise APIError(403, "FORBIDDEN", "Нет доступа к назначению")
    student_id = user["id"] if user["role"] == "student" else None
    return grade_rows(db, course_id, student_id)


def students_of(db, user, course_id):
    course = require_course(db, user, course_id)
    rows = db.execute(
        sa.select(users.c.id, users.c.full_name)
        .where(users.c.role == "student", users.c.group_id == course["group_id"])
        .order_by(users.c.full_name, users.c.id)
    ).mappings()
    return [dto.Ref(id=row["id"], name=row["full_name"]) for row in rows]


def create_grade(db, teacher_id, course_id, body):
    title = cleaned(body.title, "title")
    value = cleaned(body.value, "value")
    locked = lock_users(db, teacher_id, body.student_id)
    teacher, student = locked[teacher_id], locked[body.student_id]
    if not teacher or teacher["role"] != "staff":
        abandon(db, 403, "FORBIDDEN", "Оценку выставляет преподаватель назначения")
    if teacher["blocked"]:
        abandon(db, 403, "FORBIDDEN", "Учётная запись заблокирована")
    if not student or student["role"] != "student":
        abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"studentId": "Студент не найден"})
    course = db.execute(sa.select(courses).where(courses.c.id == course_id).with_for_update()).mappings().first()
    if not course:
        abandon(db, 404, "NOT_FOUND", "Назначение не найдено")
    if course["teacher_id"] != teacher_id:
        abandon(db, 403, "FORBIDDEN", "Нет доступа к назначению")
    if student["group_id"] != course["group_id"]:
        abandon(
            db,
            422,
            "VALIDATION_ERROR",
            "Проверьте параметры запроса",
            {"studentId": "Студент не из группы назначения"},
        )
    grade_id = uuid4()
    moment = clock.now()
    db.execute(
        sa.insert(grades).values(
            id=grade_id,
            course_id=course_id,
            student_id=body.student_id,
            title=title,
            value=value,
            grade_date=body.date,
            updated_by=teacher_id,
            updated_at=moment,
        )
    )
    db.commit()
    row = db.execute(sa.select(grades).where(grades.c.id == grade_id)).mappings().one()
    return grade_out(row)


def update_grade(db, teacher_id, course_id, grade_id, body):
    title = cleaned(body.title, "title")
    value = cleaned(body.value, "value")
    locked = lock_users(db, teacher_id, body.student_id)
    teacher, student = locked[teacher_id], locked[body.student_id]
    if not teacher or teacher["role"] != "staff":
        abandon(db, 403, "FORBIDDEN", "Оценку исправляет преподаватель назначения")
    if teacher["blocked"]:
        abandon(db, 403, "FORBIDDEN", "Учётная запись заблокирована")
    course = db.execute(sa.select(courses).where(courses.c.id == course_id).with_for_update()).mappings().first()
    if not course:
        abandon(db, 404, "NOT_FOUND", "Назначение не найдено")
    if course["teacher_id"] != teacher_id:
        abandon(db, 403, "FORBIDDEN", "Нет доступа к назначению")
    grade = (
        db.execute(sa.select(grades).where(grades.c.id == grade_id).with_for_update()).mappings().first()
    )
    if not grade or grade["course_id"] != course_id:
        abandon(db, 404, "NOT_FOUND", "Оценка не найдена")
    if grade["student_id"] != body.student_id:
        abandon(db, 409, "CONFLICT", "Студента и назначение у оценки менять нельзя")
    if not student:
        abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"studentId": "Студент не найден"})
    db.execute(
        sa.update(grades)
        .where(grades.c.id == grade_id)
        .values(title=title, value=value, grade_date=body.date, updated_by=teacher_id, updated_at=clock.now())
    )
    db.commit()
    row = db.execute(sa.select(grades).where(grades.c.id == grade_id)).mappings().one()
    return grade_out(row)


def diary(db, user, term_id):
    term = db.execute(sa.select(terms).where(terms.c.id == term_id)).mappings().first()
    if not term:
        raise APIError(404, "NOT_FOUND", "Семестр не найден")
    if user["role"] not in ("student", "staff"):
        raise APIError(403, "FORBIDDEN", "Учебные данные доступны студентам и преподавателям")
    scope = course_scope(user)
    if user["role"] == "student":
        own = sa.select(grades.c.course_id).where(grades.c.student_id == user["id"])
        scope = sa.or_(scope, courses.c.id.in_(own))
    course_rows = db.execute(
        course_query().where(courses.c.term_id == term_id, scope).order_by(subjects.c.name, courses.c.id)
    ).mappings()
    course_list = [course_dto(row) for row in course_rows]
    course_ids = [course.id for course in course_list]
    current = []
    if course_ids:
        current = grade_rows_for(db, user["id"], course_ids)
    return dto.Diary(
        term=dto.Term(id=term["id"], name=term["name"], start=term["start_date"], end=term["end_date"]),
        courses=course_list,
        current=current,
    )


def grade_rows_for(db, student_id, course_ids):
    rows = db.execute(
        sa.select(grades)
        .where(grades.c.student_id == student_id, grades.c.course_id.in_(course_ids))
        .order_by(grades.c.grade_date, grades.c.title, grades.c.id)
    ).mappings()
    return [grade_out(row) for row in rows]


def grade_routes():
    router = APIRouter()
    personal = require_roles("student", "staff")

    @router.get("/courses/{course_id}/students", response_model=list[dto.Ref])
    def course_students(
        course_id: UUID,
        principal=Depends(personal),
        db: Session = Depends(get_db),
    ):
        return students_of(db, principal.user, course_id)

    @router.get("/courses/{course_id}/grades", response_model=list[dto.Grade])
    def course_grades(
        course_id: UUID,
        principal=Depends(personal),
        db: Session = Depends(get_db),
    ):
        return list_for_course(db, principal.user, course_id)

    @router.post("/courses/{course_id}/grades", status_code=201, response_model=dto.Grade)
    def post_grade(
        course_id: UUID,
        body: dto.GradeInput,
        principal=Depends(require_roles("staff")),
        db: Session = Depends(get_db),
    ):
        return create_grade(db, principal.user["id"], course_id, body)

    @router.put("/courses/{course_id}/grades/{grade_id}", response_model=dto.Grade)
    def put_grade(
        course_id: UUID,
        grade_id: UUID,
        body: dto.GradeInput,
        principal=Depends(require_roles("staff")),
        db: Session = Depends(get_db),
    ):
        return update_grade(db, principal.user["id"], course_id, grade_id, body)

    @router.get("/me/diary", response_model=dto.Diary)
    def my_diary(
        term_id: UUID = Query(alias="termId"),
        principal=Depends(personal),
        db: Session = Depends(get_db),
    ):
        return diary(db, principal.user, term_id)

    return router
