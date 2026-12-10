from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import dto
from app.admin.common import abandon, cleaned, persist, require_group, student_fields, user_out
from app.auth import passwords
from app.db import courses, get_db, users


class UserService:
    def list_users(self, db, role, q):
        query = sa.select(users).order_by(users.c.full_name, users.c.login)
        if role is not None:
            query = query.where(users.c.role == role)
        if q and q.strip():
            pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            query = query.where(
                sa.or_(users.c.full_name.ilike(pattern, escape="\\"), users.c.login.ilike(pattern, escape="\\"))
            )
        return [user_out(row) for row in db.execute(query).mappings()]

    def create_user(self, db, body):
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

    def update_user(self, db, user_id, body):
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
            .values(
                login=login, full_name=full_name, role=body.role, group_id=group_id, year=year, blocked=body.blocked
            )
        )
        persist(db)
        row = db.execute(sa.select(users).where(users.c.id == user_id)).mappings().one()
        return user_out(row)


def user_routes(service: UserService):
    router = APIRouter()

    @router.get("/users", response_model=list[dto.User])
    def list_users(
        role: dto.Role | None = None,
        q: str | None = Query(default=None, max_length=200),
        db: Session = Depends(get_db),
    ):
        return service.list_users(db, role, q)

    @router.post("/users", status_code=201, response_model=dto.User)
    def create_user(body: dto.UserCreate, db: Session = Depends(get_db)):
        return service.create_user(db, body)

    @router.put("/users/{user_id}", response_model=dto.User)
    def update_user(user_id: UUID, body: dto.UserInput, db: Session = Depends(get_db)):
        return service.update_user(db, user_id, body)

    return router
