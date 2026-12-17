from datetime import date
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, FastAPI, Query, Response
from sqlalchemy.orm import Session

from app import auth, clock, dto
from app.admin import admin_page, router as admin_router, static_files
from app.db import attendance, courses, get_db, groups, lesson_revisions, lessons, sessions, subjects, terms
from app.errors import APIError, install_handlers
from app.journal import router as journal_router
from app.journal.common import open_for_check_in
from app.read import course_dto, course_query, lesson_bounds

ERRORS = {code: {"model": dto.Error} for code in (401, 403, 404, 409, 422, 500)}
app = FastAPI(title="ЛК СПбГУТ — пилот", version="1.0.0", responses=ERRORS)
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
    start, end = lesson_bounds(from_date, to_date)
    student_id = principal.user["id"] if principal.user["role"] == "student" else None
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
    if student_id is not None:
        query = query.outerjoin(
            attendance,
            sa.and_(attendance.c.lesson_id == lessons.c.id, attendance.c.student_id == student_id),
        ).add_columns(
            attendance.c.status.label("my_status"),
            attendance.c.updated_at.label("my_updated_at"),
        )
    moment = clock.now()
    rows = []
    for record in db.execute(query).mappings():
        mine = None
        if student_id is not None and record["my_status"]:
            mine = dto.Attendance(
                person=dto.Ref(id=student_id, name=principal.user["full_name"]),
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


api.include_router(journal_router)
api.include_router(admin_router)
app.include_router(api)
app.get("/admin", include_in_schema=False)(admin_page)
app.mount("/admin/static", static_files(), name="admin-static")
