from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import APIRouter, Depends, FastAPI, Query, Response
from sqlalchemy.orm import Session

from app import auth, dto
from app.config import settings
from app.db import courses, get_db, groups, lesson_revisions, lessons, sessions, subjects, terms, users
from app.errors import APIError, install_handlers

ERRORS = {code: {"model": dto.Error} for code in (401, 403, 404, 409, 422, 500)}
app = FastAPI(title="ЛК СПбГУТ — пилот, шаг 1", version="1.0.0", responses=ERRORS)
install_handlers(app)
api = APIRouter(prefix="/api/v1")
personal = auth.require_roles("student", "staff")


@api.post("/auth/login", response_model=dto.Session)
def login(body: dto.LoginInput, db: Session = Depends(get_db)):
    return auth.login(db, body.identifier, body.password)


@api.post("/auth/refresh", response_model=dto.Session)
def refresh(body: dto.RefreshInput, db: Session = Depends(get_db)):
    return auth.refresh_session(db, body.refresh_token)


@api.post("/auth/logout", status_code=204)
def logout(
    body: dto.RefreshInput,
    principal: auth.Principal = Depends(auth.current_principal),
    db: Session = Depends(get_db),
):
    target = (
        db.execute(sa.select(sessions).where(sessions.c.refresh_hash == auth.digest(body.refresh_token)))
        .mappings()
        .first()
    )
    if not target:
        raise auth.unauthenticated()
    if target["user_id"] != principal.user["id"]:
        raise APIError(403, "FORBIDDEN", "Нет доступа к сессии")
    db.execute(sa.update(sessions).where(sessions.c.id == target["id"]).values(revoked_at=auth.now()))
    db.commit()
    return Response(status_code=204)


@api.get("/me", response_model=dto.Profile)
def profile(principal: auth.Principal = Depends(auth.current_principal), db: Session = Depends(get_db)):
    user = principal.user
    group = None
    if user["role"] == "student":
        group = db.execute(sa.select(groups).where(groups.c.id == user["group_id"])).mappings().one()
    return dto.Profile(
        id=user["id"], full_name=user["full_name"], role=user["role"], group=group, year=user["year"]
    )


@api.get("/terms", response_model=list[dto.Term])
def list_terms(principal: auth.Principal = Depends(auth.current_principal), db: Session = Depends(get_db)):
    return [
        dto.Term(id=r.id, name=r.name, start=r.start_date, end=r.end_date)
        for r in db.execute(sa.select(terms).order_by(terms.c.start_date, terms.c.id))
    ]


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


@api.get("/me/courses", response_model=list[dto.Course])
def my_courses(
    term_id: UUID = Query(alias="termId"),
    principal: auth.Principal = Depends(personal),
    db: Session = Depends(get_db),
):
    if not db.scalar(sa.select(terms.c.id).where(terms.c.id == term_id)):
        raise APIError(404, "NOT_FOUND", "Семестр не найден")
    rows = db.execute(
        course_query()
        .where(courses.c.term_id == term_id, auth.course_scope(principal.user))
        .order_by(subjects.c.name, courses.c.id)
    ).mappings()
    return [course_dto(r) for r in rows]


@api.get("/me/lessons", response_model=list[dto.Lesson])
def my_lessons(
    from_date: date = Query(alias="from"),
    to_date: date = Query(alias="to"),
    principal: auth.Principal = Depends(personal),
    db: Session = Depends(get_db),
):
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
            auth.course_scope(principal.user),
        )
        .order_by(lesson_revisions.c.starts_at, lessons.c.id)
    )
    return [
        dto.Lesson(
            id=r["lesson_id"],
            course=course_dto(r),
            starts_at=r["starts_at"],
            ends_at=r["ends_at"],
            place=r["place"],
            can_check_in=False,
            my_attendance=None,
        )
        for r in db.execute(query).mappings()
    ]


app.include_router(api)
