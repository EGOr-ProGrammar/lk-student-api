from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import dto
from app.auth import require_roles
from app.db import get_db
from app.journal.attendance import AttendanceService
from app.journal.grades import GradeService


def journal_routes(attendance: AttendanceService, grades: GradeService):
    router = APIRouter(tags=["journal"])
    student = require_roles("student")
    staff = require_roles("staff")
    personal = require_roles("student", "staff")

    @router.put(
        "/lessons/{lesson_id}/attendance/me",
        response_model=dto.Attendance,
        summary="Отметить своё присутствие",
        description="Пустое тело. Только student своей группы, только опубликованная версия. Первая отметка при startsAt <= server now < endsAt. Повтор возвращает сохранённую запись, включая исправление staff, даже после endsAt. Вне окна новая отметка: 409 CHECK_IN_CLOSED.",
    )
    def check_in_me(lesson_id: UUID, principal=Depends(student), db: Session = Depends(get_db)):
        return attendance.check_in(db, principal.user["id"], lesson_id)

    @router.get(
        "/lessons/{lesson_id}/attendance",
        response_model=list[dto.Attendance],
        summary="Журнал своего занятия",
        description="Только назначенный staff. Все студенты группы и ранее сохранённые отметки переведённых студентов. Отсутствие записи представлено unmarked с updatedAt=null; строка в БД не создаётся.",
    )
    def lesson_journal(lesson_id: UUID, principal=Depends(staff), db: Session = Depends(get_db)):
        return attendance.journal(db, principal.user["id"], lesson_id)

    @router.put(
        "/lessons/{lesson_id}/attendance/{student_id}",
        response_model=dto.Attendance,
        summary="Исправить отметку своего занятия",
        description="Назначенный staff может исправить present/absent, в том числе после занятия. Обновляет ту же запись, автора и серверное время.",
    )
    def correct_mark(
        lesson_id: UUID,
        student_id: UUID,
        body: dto.AttendanceInput,
        principal=Depends(staff),
        db: Session = Depends(get_db),
    ):
        return attendance.correct(db, principal.user["id"], lesson_id, student_id, body.status)

    @router.get(
        "/courses/{course_id}/students",
        response_model=list[dto.Ref],
        summary="Студенты своего назначения",
        description="Только назначенный staff. Ref.id — UUID аккаунта студента. Студенту список одногруппников недоступен.",
    )
    def course_students(course_id: UUID, principal=Depends(staff), db: Session = Depends(get_db)):
        return grades.students_of(db, principal.user, course_id)

    @router.get(
        "/courses/{course_id}/grades",
        response_model=list[dto.Grade],
        summary="Оценки назначения",
        description="Staff видит оценки только своего назначения; student — только свои оценки. Свои сохранённые оценки доступны и после перевода группы.",
    )
    def course_grades(course_id: UUID, principal=Depends(personal), db: Session = Depends(get_db)):
        return grades.list_for_course(db, principal.user, course_id)

    @router.post(
        "/courses/{course_id}/grades",
        status_code=201,
        response_model=dto.Grade,
        summary="Выставить оценку",
        description="Только назначенный staff, студент текущей группы назначения. value — строка; сервер применяет GRADE_VALUES, если шкала явно настроена.",
    )
    def post_grade(
        course_id: UUID, body: dto.GradeInput, principal=Depends(staff), db: Session = Depends(get_db)
    ):
        return grades.create_grade(db, principal.user["id"], course_id, body)

    @router.put(
        "/courses/{course_id}/grades/{grade_id}",
        response_model=dto.Grade,
        summary="Исправить оценку",
        description="Только текущий назначенный staff. courseId и studentId неизменны. Замена studentId: 409 CONFLICT; оценка другого courseId: 404 NOT_FOUND.",
    )
    def put_grade(
        course_id: UUID,
        grade_id: UUID,
        body: dto.GradeInput,
        principal=Depends(staff),
        db: Session = Depends(get_db),
    ):
        return grades.update_grade(db, principal.user["id"], course_id, grade_id, body)

    @router.get(
        "/me/diary",
        response_model=dto.Diary,
        summary="Дневник выбранного семестра",
        description="У student current содержит только собственные сохранённые оценки, включая старые назначения после перевода. У staff — свои назначения и пустой current.",
    )
    def my_diary(
        term_id: UUID = Query(alias="termId"), principal=Depends(personal), db: Session = Depends(get_db)
    ):
        return grades.diary(db, principal.user, term_id)

    return router
