from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import dto
from app.auth import passwords, require_roles
from app.db import courses, get_db, groups, lesson_revisions, lessons, subjects, terms, users
from app.errors import APIError
from app.read import course_dto, course_query, lesson_bounds

router = APIRouter(prefix="/admin", dependencies=[Depends(require_roles("admin"))])
PAGE = Path(__file__).with_name("admin.html")


def admin_page():
    return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


def abandon(db, status, code, message, fields=None):
    db.rollback()
    raise APIError(status, code, message, fields)


def persist(db):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        detail = str(exc.orig)
        if "retain role staff" in detail:
            message = "Преподаватель с назначениями должен оставаться преподавателем"
        elif "Course teacher must have role staff" in detail:
            message = "Назначить можно только преподавателя"
        else:
            message = "Запись конфликтует с уже существующими данными"
        raise APIError(409, "CONFLICT", message) from None


def cleaned(value, field):
    text = value.strip()
    if not text:
        raise APIError(
            422, "VALIDATION_ERROR", "Проверьте параметры запроса", {field: "Некорректное или отсутствующее значение"}
        )
    return text


def user_out(row):
    return dto.User(
        id=row["id"],
        data=dto.UserInput(
            login=row["login"],
            full_name=row["full_name"],
            role=row["role"],
            group_id=row["group_id"],
            year=row["year"],
            blocked=row["blocked"],
        ),
    )


def student_fields(body):
    if body.role == dto.Role.student:
        fields = {}
        if body.group_id is None:
            fields["groupId"] = "Для студента укажите группу"
        if body.year is None:
            fields["year"] = "Для студента укажите курс больше 0"
        if fields:
            raise APIError(422, "VALIDATION_ERROR", "Проверьте параметры запроса", fields)
        return body.group_id, body.year
    fields = {}
    if body.group_id is not None:
        fields["groupId"] = "Группа задаётся только студенту"
    if body.year is not None:
        fields["year"] = "Курс задаётся только студенту"
    if fields:
        raise APIError(422, "VALIDATION_ERROR", "Проверьте параметры запроса", fields)
    return None, None


def require_group(db, group_id):
    if group_id is None:
        return
    if not db.scalar(sa.select(groups.c.id).where(groups.c.id == group_id)):
        abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"groupId": "Группа не найдена"})


def aware(moment, field):
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "Проверьте параметры запроса",
            {field: "Укажите смещение часового пояса"},
        )


def lesson_values(body):
    place = cleaned(body.place, "place")
    aware(body.starts_at, "startsAt")
    aware(body.ends_at, "endsAt")
    if body.starts_at >= body.ends_at:
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "Проверьте параметры запроса",
            {"endsAt": "Окончание должно быть позже начала"},
        )
    return place


def require_course_row(db, course_id):
    if not db.scalar(sa.select(courses.c.id).where(courses.c.id == course_id)):
        abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"courseId": "Назначение не найдено"})


def list_named(db, table):
    rows = db.execute(sa.select(table).order_by(table.c.name, table.c.id)).mappings()
    return [dto.Ref(id=row["id"], name=row["name"]) for row in rows]


def save_named(db, table, item_id, name, missing, duplicate):
    name = cleaned(name, "name")
    clash = sa.select(table.c.id).where(table.c.name == name)
    if item_id is None:
        if db.scalar(clash):
            abandon(db, 409, "CONFLICT", duplicate)
        item_id = uuid4()
        db.execute(sa.insert(table).values(id=item_id, name=name))
    else:
        current = db.execute(sa.select(table).where(table.c.id == item_id).with_for_update()).mappings().first()
        if not current:
            abandon(db, 404, "NOT_FOUND", missing)
        if db.scalar(clash.where(table.c.id != item_id)):
            abandon(db, 409, "CONFLICT", duplicate)
        db.execute(sa.update(table).where(table.c.id == item_id).values(name=name))
    persist(db)
    return dto.Ref(id=item_id, name=name)


def lock_staff(db, teacher_id):
    # Share-lock the user before the course row. The teacher trigger locks users the same way.
    teacher = (
        db.execute(sa.select(users).where(users.c.id == teacher_id).with_for_update(read=True)).mappings().first()
    )
    if not teacher:
        abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"teacherId": "Пользователь не найден"})
    if teacher["role"] != dto.Role.staff:
        abandon(db, 409, "CONFLICT", "Назначить можно только преподавателя")
    return teacher


def require_refs(db, body):
    for table, ident, field, message in (
        (subjects, body.subject_id, "subjectId", "Дисциплина не найдена"),
        (groups, body.group_id, "groupId", "Группа не найдена"),
        (terms, body.term_id, "termId", "Семестр не найден"),
    ):
        if not db.scalar(sa.select(table.c.id).where(table.c.id == ident)):
            abandon(db, 422, "VALIDATION_ERROR", "Проверьте параметры запроса", {field: message})


def assignment_clash(db, body, course_id=None):
    query = sa.select(courses.c.id).where(
        courses.c.subject_id == body.subject_id,
        courses.c.group_id == body.group_id,
        courses.c.term_id == body.term_id,
    )
    if course_id is not None:
        query = query.where(courses.c.id != course_id)
    if db.scalar(query):
        abandon(db, 409, "CONFLICT", "Такое назначение уже есть")


def published_for(db, course_id):
    # Grades will join this check when that table exists: any published lesson freezes the assignment.
    return db.scalar(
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


def course_by_id(db, course_id):
    row = db.execute(course_query().where(courses.c.id == course_id)).mappings().first()
    if not row:
        raise APIError(404, "NOT_FOUND", "Назначение не найдено")
    return course_dto(row)


def lesson_input(course_id, starts_at, ends_at, place):
    if course_id is None:
        return None
    return dto.LessonInput(course_id=course_id, starts_at=starts_at, ends_at=ends_at, place=place)


def lesson_select():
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


def lesson_out(row):
    return dto.AdminLesson(
        id=row["id"],
        published=lesson_input(
            row["published_course_id"], row["published_starts_at"], row["published_ends_at"], row["published_place"]
        ),
        draft=lesson_input(row["draft_course_id"], row["draft_starts_at"], row["draft_ends_at"], row["draft_place"]),
    )


def lesson_by_id(db, lesson_id):
    row = db.execute(lesson_select().where(lessons.c.id == lesson_id)).mappings().first()
    if not row:
        raise APIError(404, "NOT_FOUND", "Занятие не найдено")
    return lesson_out(row)


def lock_lesson(db, lesson_id):
    lesson = db.execute(sa.select(lessons).where(lessons.c.id == lesson_id).with_for_update()).mappings().first()
    if not lesson:
        abandon(db, 404, "NOT_FOUND", "Занятие не найдено")
    return lesson


def add_revision(db, lesson_id, body, place):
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


@router.get("/users", response_model=list[dto.User])
def list_users(
    role: dto.Role | None = None,
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
):
    query = sa.select(users).order_by(users.c.full_name, users.c.login)
    if role is not None:
        query = query.where(users.c.role == role)
    if q and q.strip():
        pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(
            sa.or_(users.c.full_name.ilike(pattern, escape="\\"), users.c.login.ilike(pattern, escape="\\"))
        )
    return [user_out(row) for row in db.execute(query).mappings()]


@router.post("/users", status_code=201, response_model=dto.User)
def create_user(body: dto.UserCreate, db: Session = Depends(get_db)):
    login = cleaned(body.login, "login")
    full_name = cleaned(body.full_name, "fullName")
    group_id, year = student_fields(body)
    require_group(db, group_id)
    if db.scalar(sa.select(users.c.id).where(users.c.login == login)):
        abandon(db, 409, "CONFLICT", "Логин уже занят")
    user_id = uuid4()
    db.execute(
        sa.insert(users).values(
            id=user_id,
            login=login,
            full_name=full_name,
            password_hash=passwords.hash(body.initial_password),
            role=body.role,
            group_id=group_id,
            year=year,
            blocked=body.blocked,
        )
    )
    persist(db)
    row = db.execute(sa.select(users).where(users.c.id == user_id)).mappings().one()
    return user_out(row)


@router.put("/users/{user_id}", response_model=dto.User)
def update_user(user_id: UUID, body: dto.UserInput, db: Session = Depends(get_db)):
    login = cleaned(body.login, "login")
    full_name = cleaned(body.full_name, "fullName")
    group_id, year = student_fields(body)
    user = db.execute(sa.select(users).where(users.c.id == user_id).with_for_update()).mappings().first()
    if not user:
        abandon(db, 404, "NOT_FOUND", "Пользователь не найден")
    require_group(db, group_id)
    if db.scalar(sa.select(users.c.id).where(users.c.login == login, users.c.id != user_id)):
        abandon(db, 409, "CONFLICT", "Логин уже занят")
    if body.role != dto.Role.staff and db.scalar(sa.select(courses.c.id).where(courses.c.teacher_id == user_id)):
        abandon(db, 409, "CONFLICT", "Преподаватель с назначениями должен оставаться преподавателем")
    db.execute(
        sa.update(users)
        .where(users.c.id == user_id)
        .values(login=login, full_name=full_name, role=body.role, group_id=group_id, year=year, blocked=body.blocked)
    )
    persist(db)
    row = db.execute(sa.select(users).where(users.c.id == user_id)).mappings().one()
    return user_out(row)


@router.get("/groups", response_model=list[dto.Ref])
def list_groups(db: Session = Depends(get_db)):
    return list_named(db, groups)


@router.post("/groups", status_code=201, response_model=dto.Ref)
def create_group(body: dto.NameInput, db: Session = Depends(get_db)):
    return save_named(db, groups, None, body.name, "Группа не найдена", "Группа с таким названием уже есть")


@router.put("/groups/{group_id}", response_model=dto.Ref)
def update_group(group_id: UUID, body: dto.NameInput, db: Session = Depends(get_db)):
    return save_named(db, groups, group_id, body.name, "Группа не найдена", "Группа с таким названием уже есть")


@router.get("/subjects", response_model=list[dto.Ref])
def list_subjects(db: Session = Depends(get_db)):
    return list_named(db, subjects)


@router.post("/subjects", status_code=201, response_model=dto.Ref)
def create_subject(body: dto.NameInput, db: Session = Depends(get_db)):
    return save_named(
        db, subjects, None, body.name, "Дисциплина не найдена", "Дисциплина с таким названием уже есть"
    )


@router.put("/subjects/{subject_id}", response_model=dto.Ref)
def update_subject(subject_id: UUID, body: dto.NameInput, db: Session = Depends(get_db)):
    return save_named(
        db, subjects, subject_id, body.name, "Дисциплина не найдена", "Дисциплина с таким названием уже есть"
    )


@router.post("/terms", status_code=201, response_model=dto.Term)
def create_term(body: dto.TermInput, db: Session = Depends(get_db)):
    name = cleaned(body.name, "name")
    if body.start > body.end:
        raise APIError(
            422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"end": "Дата окончания не раньше начала"}
        )
    term_id = uuid4()
    db.execute(sa.insert(terms).values(id=term_id, name=name, start_date=body.start, end_date=body.end))
    persist(db)
    return dto.Term(id=term_id, name=name, start=body.start, end=body.end)


@router.get("/courses", response_model=list[dto.Course])
def list_courses(term_id: UUID = Query(alias="termId"), db: Session = Depends(get_db)):
    if not db.scalar(sa.select(terms.c.id).where(terms.c.id == term_id)):
        raise APIError(404, "NOT_FOUND", "Семестр не найден")
    rows = db.execute(course_query().where(courses.c.term_id == term_id).order_by(subjects.c.name, courses.c.id))
    return [course_dto(row) for row in rows.mappings()]


@router.post("/courses", status_code=201, response_model=dto.Course)
def create_course(body: dto.CourseInput, db: Session = Depends(get_db)):
    lock_staff(db, body.teacher_id)
    require_refs(db, body)
    assignment_clash(db, body)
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
    return course_by_id(db, course_id)


@router.put("/courses/{course_id}", response_model=dto.Course)
def update_course(course_id: UUID, body: dto.CourseInput, db: Session = Depends(get_db)):
    lock_staff(db, body.teacher_id)
    course = db.execute(sa.select(courses).where(courses.c.id == course_id).with_for_update()).mappings().first()
    if not course:
        abandon(db, 404, "NOT_FOUND", "Назначение не найдено")
    require_refs(db, body)
    frozen = (
        course["subject_id"] != body.subject_id or course["group_id"] != body.group_id or course["term_id"] != body.term_id
    )
    if frozen and published_for(db, course_id):
        abandon(
            db,
            409,
            "CONFLICT",
            "У назначения есть опубликованные занятия: группу, дисциплину и семестр менять нельзя",
        )
    assignment_clash(db, body, course_id)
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
    return course_by_id(db, course_id)


@router.get("/lessons", response_model=list[dto.AdminLesson])
def list_lessons(
    from_date: date = Query(alias="from"),
    to_date: date = Query(alias="to"),
    db: Session = Depends(get_db),
):
    start, end = lesson_bounds(from_date, to_date)
    published = lesson_revisions.alias("published_hit")
    draft = lesson_revisions.alias("draft_hit")
    matched = (
        sa.select(lessons.c.id.label("lesson_id"))
        .select_from(
            lessons.outerjoin(
                published,
                sa.and_(published.c.lesson_id == lessons.c.id, published.c.id == lessons.c.published_revision_id),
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
        lesson_out(row)
        for row in db.execute(lesson_select().where(lessons.c.id.in_(sa.select(matched.c.lesson_id)))).mappings()
    ]
    rows.sort(key=lambda item: ((item.published or item.draft).starts_at, str(item.id)))
    return rows


@router.post("/lessons", status_code=201, response_model=dto.AdminLesson)
def create_lesson(body: dto.LessonInput, db: Session = Depends(get_db)):
    place = lesson_values(body)
    require_course_row(db, body.course_id)
    lesson_id = uuid4()
    db.execute(sa.insert(lessons).values(id=lesson_id))
    add_revision(db, lesson_id, body, place)
    result = lesson_by_id(db, lesson_id)
    persist(db)
    return result


@router.put("/lessons/{lesson_id}", response_model=dto.AdminLesson)
def save_lesson_draft(lesson_id: UUID, body: dto.LessonInput, db: Session = Depends(get_db)):
    place = lesson_values(body)
    lesson = lock_lesson(db, lesson_id)
    require_course_row(db, body.course_id)
    if lesson["published_revision_id"] is not None:
        published_course = db.scalar(
            sa.select(lesson_revisions.c.course_id).where(lesson_revisions.c.id == lesson["published_revision_id"])
        )
        if published_course != body.course_id:
            abandon(db, 409, "CONFLICT", "После публикации назначение занятия фиксируется")
    add_revision(db, lesson_id, body, place)
    result = lesson_by_id(db, lesson_id)
    persist(db)
    return result


@router.put("/lessons/{lesson_id}/publication", response_model=dto.AdminLesson)
def publish_lesson(lesson_id: UUID, db: Session = Depends(get_db)):
    lesson = lock_lesson(db, lesson_id)
    if lesson["draft_revision_id"] is None:
        if lesson["published_revision_id"] is None:
            abandon(db, 409, "CONFLICT", "Нет версии для публикации")
        result = lesson_by_id(db, lesson_id)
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
    result = lesson_by_id(db, lesson_id)
    persist(db)
    return result
