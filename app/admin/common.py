import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app import dto
from app.db import groups
from app.errors import APIError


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
