from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import dto
from app.auth import current_principal, require_roles
from app.db import get_db
from app.schedule.service import ScheduleService


def schedule_routes(service: ScheduleService):
    router = APIRouter(tags=["schedule"])
    personal = require_roles("student", "staff")

    @router.get("/terms", response_model=list[dto.Term], summary="Семестры")
    def list_terms(principal=Depends(current_principal), db: Session = Depends(get_db)):
        return service.list_terms(db)

    @router.get(
        "/me/courses", response_model=list[dto.Course], summary="Назначения своей группы или преподавателя"
    )
    def my_courses(
        term_id: UUID = Query(alias="termId"), principal=Depends(personal), db: Session = Depends(get_db)
    ):
        return service.my_courses(db, principal.user, term_id)

    @router.get(
        "/me/lessons",
        response_model=list[dto.Lesson],
        summary="Опубликованное расписание",
        description="Обе query-даты включены по дате начала занятия в часовом поясе вуза. День и неделя отличаются диапазоном. canCheckIn=true только у студента своей группы во время занятия без сохранённой отметки. У staff myAttendance=null.",
    )
    def my_lessons(
        from_date: date = Query(alias="from"),
        to_date: date = Query(alias="to"),
        principal=Depends(personal),
        db: Session = Depends(get_db),
    ):
        return service.my_lessons(db, principal.user, from_date, to_date)

    return router
